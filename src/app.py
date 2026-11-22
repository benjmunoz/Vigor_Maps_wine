"""
Plataforma de Análisis de Vegetación y Zonificación para Viñedos y Frutales.
100% Código Abierto con imágenes satelitales Sentinel-2 L2A (Sin Google Earth Engine).
Diseñado para máxima facilidad de uso por usuarios no programadores.
"""

import math

import streamlit as st
import folium
from streamlit_folium import st_folium
from folium.plugins import Draw
import pandas as pd
import numpy as np
import altair as alt
from datetime import datetime, date, timedelta
import warnings
import os
import sys
import faulthandler

# Silenciar advertencias secundarias de reproyección
warnings.filterwarnings("ignore")
# Si una librería nativa cierra el proceso, la causa queda en la ventana negra.
faulthandler.enable()

# Asegurar que reconozca los módulos internos
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.data.stac_loader import search_sentinel2_scenes, load_sentinel2_bands, load_sentinel2_visual
from src.processing.indices import compute_vegetation_index
from src.processing.clustering import (
    ZONE_THRESHOLDS,
    calculate_zonal_surface,
    classify_index_zones,
    polygon_area_hectares,
    zonal_areas_from_map,
)
from src.processing.visualization import (
    INDEX_STYLES,
    array_to_png_data_uri,
    build_field_maps_pdf,
    index_to_rgba,
    rgb_to_png_data_uri,
)
from src.storage.field_storage import load_saved_fields, save_field, delete_field
from src.utils.geo_helpers import (
    GeocodeError,
    get_polygon_center,
    looks_like_coordinate_query,
    normalize_polygon,
    parse_coordinates,
    polygon_latlon_ring,
    search_places,
)

DRAW_NEW_FIELD = "✏️ Dibujar nuevo polígono en el mapa"

st.set_page_config(
    page_title="Viticultura de Precisión — Sentinel-2",
    page_icon="🍇",
    layout="wide",
    initial_sidebar_state="expanded"
)

# ── Estado de Sesión ────────────────────────────────────────────────────────
if "map_center" not in st.session_state:
    st.session_state.map_center = [-33.92, -70.61]
if "map_zoom" not in st.session_state:
    st.session_state.map_zoom = 14
if "current_polygon" not in st.session_state:
    # El mapa abre vacío. El cuartel de ejemplo queda disponible en la lista,
    # pero no se dibuja solo: era un rectángulo que no se podía borrar.
    st.session_state.current_polygon = None
    st.session_state.selected_field_name = None
    st.session_state.polygon_source = None
if "polygon_source" not in st.session_state:
    st.session_state.polygon_source = None
if "map_height" not in st.session_state:
    st.session_state.map_height = 760
if "map_layout" not in st.session_state:
    st.session_state.map_layout = "Amplio"
if "results" not in st.session_state:
    st.session_state.results = None
if "map_view_token" not in st.session_state:
    st.session_state.map_view_token = 0
if "search_marker" not in st.session_state:
    st.session_state.search_marker = None
if "place_results" not in st.session_state:
    st.session_state.place_results = []


def _remember_map_target(lat: float, lon: float, zoom: int, label: str) -> None:
    """Guarda el punto buscado y obliga al mapa a abrirse de nuevo en ese lugar."""
    short_label = label if len(label) <= 90 else label[:87] + "..."
    st.session_state.map_center = [float(lat), float(lon)]
    st.session_state.map_zoom = int(zoom)
    st.session_state.map_view_token = int(st.session_state.get("map_view_token", 0)) + 1
    st.session_state.search_marker = {
        "lat": float(lat),
        "lon": float(lon),
        "label": short_label,
    }
    st.session_state.location_notice = f"Mapa centrado en {short_label}"


def _geometry_key(geometry):
    polygon = normalize_polygon(geometry)
    if not polygon:
        return None
    return str(polygon["coordinates"])


def _apply_pending_polygon_edits(field_options) -> None:
    """Aplica borrados o dibujos nuevos antes de que el selector vuelva a imponer un cuartel."""
    if st.session_state.pop("pending_clear_polygon", False):
        st.session_state.field_selector = DRAW_NEW_FIELD
        st.session_state.current_polygon = None
        st.session_state.polygon_source = None
        st.session_state.selected_field_name = None
        st.session_state.map_view_token = int(st.session_state.get("map_view_token", 0)) + 1

    pending_saved = st.session_state.pop("pending_saved_field", None)
    if pending_saved and pending_saved in field_options:
        st.session_state.field_selector = pending_saved

    pending_drawn = st.session_state.pop("pending_drawn_polygon", None)
    if pending_drawn is not None:
        st.session_state.field_selector = DRAW_NEW_FIELD
        st.session_state.current_polygon = pending_drawn
        st.session_state.polygon_source = "draw"
        st.session_state.selected_field_name = None
        center_lat, center_lon = get_polygon_center(pending_drawn)
        st.session_state.map_center = [center_lat, center_lon]

    if (
        "field_selector" in st.session_state
        and st.session_state.field_selector not in field_options
    ):
        st.session_state.field_selector = DRAW_NEW_FIELD


def _capture_map_drawing(map_interaction) -> None:
    """Toma el polígono dibujado y deja de usar el cuartel guardado si había uno fijo."""
    if not isinstance(map_interaction, dict):
        return
    drawings = map_interaction.get("all_drawings")
    if drawings is None:
        return
    if len(drawings) == 0:
        if st.session_state.current_polygon is not None:
            st.session_state.pending_clear_polygon = True
            st.rerun()
        return

    current_key = _geometry_key(st.session_state.current_polygon)
    chosen = None
    for feature in drawings:
        if not isinstance(feature, dict):
            continue
        geom = normalize_polygon(feature.get("geometry", feature))
        if geom is not None and _geometry_key(geom) != current_key:
            chosen = geom
    if chosen is None:
        return
    st.session_state.pending_drawn_polygon = chosen
    st.rerun()

# ── Encabezado Principal ───────────────────────────────────────────────────
st.title("🍇 Plataforma de Análisis de Vigor para Viñedos y Frutales")
st.caption(
    "Monitoreo con **Sentinel-2 L2A** · tres mapas a la vez: vigor (NDVI o NDRE), vista satelital y NDMI · Sin Google Earth Engine"
)

# ── Barra Lateral (Configuración y Selección) ──────────────────────────────
with st.sidebar:
    st.header("📍 1. Localización del Predio")

    with st.expander("🔍 Buscar ubicación en el mapa", expanded=True):
        st.caption("Busca una comuna, valle o ciudad, o entra directo a un punto con latitud y longitud.")
        notice = st.session_state.pop("location_notice", None)
        if notice:
            st.success(notice)

        search_mode = st.radio(
            "Buscar por",
            ["Nombre o localidad", "Coordenadas"],
            horizontal=True,
            key="location_search_mode",
        )

        if search_mode == "Nombre o localidad":
            with st.form("search_place_form", clear_on_submit=False):
                lugar_buscar = st.text_input(
                    "Comuna, valle o ciudad",
                    placeholder="Ej: Curicó, Colchagua, Mendoza",
                    help="También puedes pegar coordenadas, por ejemplo -34.98, -71.24",
                    key="search_place_query",
                )
                search_place = st.form_submit_button(
                    "Buscar en el mapa",
                    use_container_width=True,
                    key="search_place_submit",
                )

            if search_place:
                query = (lugar_buscar or "").strip()
                if len(query) < 2:
                    st.warning("Escribe el lugar que quieres encontrar.")
                elif looks_like_coordinate_query(query):
                    coords = parse_coordinates(query)
                    if coords is None:
                        st.warning(
                            "Esas coordenadas no son válidas. La latitud va de -90 a 90 "
                            "y la longitud de -180 a 180."
                        )
                    else:
                        lat, lon = coords
                        st.session_state.place_results = []
                        _remember_map_target(lat, lon, 16, f"{lat:.6f}, {lon:.6f}")
                        st.rerun()
                else:
                    with st.spinner("Buscando el lugar en el mapa..."):
                        try:
                            found = search_places(query, limit=5)
                        except GeocodeError as exc:
                            found = None
                            st.error(str(exc))
                    if found:
                        st.session_state.place_results = found
                        st.session_state.place_results_token = (
                            int(st.session_state.get("place_results_token", 0)) + 1
                        )
                        first = found[0]
                        _remember_map_target(first["lat"], first["lon"], 13, first["name"])
                        st.rerun()
                    elif found is not None:
                        st.session_state.place_results = []
                        st.warning(
                            f"No se encontró «{query}». Prueba con la comuna o la ciudad, "
                            "por ejemplo Curicó, Chile."
                        )

            place_results = st.session_state.get("place_results") or []
            if len(place_results) > 1:
                labels = [item["name"] for item in place_results]
                picked = st.selectbox(
                    "Otras coincidencias",
                    options=list(range(len(labels))),
                    format_func=lambda index: labels[index],
                    key=f"place_result_idx_{st.session_state.get('place_results_token', 0)}",
                )
                if st.button(
                    "Centrar esta coincidencia",
                    use_container_width=True,
                    key="center_place_match",
                ):
                    chosen = place_results[picked]
                    _remember_map_target(chosen["lat"], chosen["lon"], 13, chosen["name"])
                    st.rerun()
        else:
            with st.form("search_coords_form", clear_on_submit=False):
                st.caption("Primero la latitud y después la longitud. Ejemplo: -34.9828, -71.2394")
                coords_text = st.text_input(
                    "Latitud, longitud",
                    placeholder="-34.9828, -71.2394",
                    help="También vale 33.45S, 70.66W o pegar el par con un espacio.",
                    key="search_coords_query",
                )
                col_lat, col_lon = st.columns(2)
                with col_lat:
                    lat_text = st.text_input("Latitud", placeholder="-34.9828", key="search_lat")
                with col_lon:
                    lon_text = st.text_input("Longitud", placeholder="-71.2394", key="search_lon")
                search_coords = st.form_submit_button(
                    "Ir a estas coordenadas",
                    use_container_width=True,
                    key="search_coords_submit",
                )

            if search_coords:
                lat_text = (lat_text or "").strip()
                lon_text = (lon_text or "").strip()
                coords_text = (coords_text or "").strip()
                parsed = None
                if lat_text or lon_text:
                    coord_query = f"{lat_text}, {lon_text}" if lat_text and lon_text else ""
                    if not coord_query:
                        st.warning("Escribe la latitud y la longitud.")
                    else:
                        parsed = parse_coordinates(coord_query)
                elif coords_text:
                    coord_query = coords_text
                    parsed = parse_coordinates(coord_query)
                else:
                    coord_query = ""
                    st.warning("Ingresa las coordenadas del punto que quieres ver.")

                if coord_query and parsed is None:
                    st.warning(
                        "Esas coordenadas no son válidas. La latitud va de -90 a 90 "
                        "y la longitud de -180 a 180. El orden es latitud, longitud."
                    )
                elif parsed is not None:
                    lat, lon = parsed
                    st.session_state.place_results = []
                    _remember_map_target(lat, lon, 16, f"{lat:.6f}, {lon:.6f}")
                    st.rerun()

        marker = st.session_state.get("search_marker")
        if marker:
            st.caption(
                f"Punto marcado: {marker['label']} "
                f"({marker['lat']:.5f}, {marker['lon']:.5f})"
            )

    # Selección de Cuarteles Guardados
    saved_fields = load_saved_fields()
    field_options = [DRAW_NEW_FIELD] + list(saved_fields.keys())
    _apply_pending_polygon_edits(field_options)

    select_kwargs = {"key": "field_selector"}
    if "field_selector" not in st.session_state:
        select_kwargs["index"] = 0

    cuartel_seleccionado = st.selectbox(
        "Cuartel a Analizar:",
        field_options,
        help="Elige un cuartel guardado o dibuja uno nuevo directamente sobre el mapa.",
        **select_kwargs,
    )

    previous_field = st.session_state.get("_applied_field")
    if cuartel_seleccionado != DRAW_NEW_FIELD:
        geom = normalize_polygon(saved_fields[cuartel_seleccionado]) or saved_fields[cuartel_seleccionado]
        st.session_state.current_polygon = geom
        st.session_state.polygon_source = "saved"
        st.session_state.selected_field_name = cuartel_seleccionado
        # Recentra solo al cambiar de cuartel. Hacerlo en cada recarga
        # devolvía el mapa al polígono y anulaba la búsqueda.
        if previous_field != cuartel_seleccionado:
            center_lat, center_lon = get_polygon_center(geom)
            st.session_state.map_center = [center_lat, center_lon]
            st.session_state.map_zoom = 16
            st.session_state.map_view_token = int(st.session_state.get("map_view_token", 0)) + 1
            st.session_state.search_marker = None
    else:
        st.session_state.selected_field_name = None
        if (
            previous_field not in (None, DRAW_NEW_FIELD)
            and st.session_state.get("polygon_source") != "draw"
        ):
            st.session_state.current_polygon = None
            st.session_state.polygon_source = None
    st.session_state._applied_field = cuartel_seleccionado

    st.divider()

    # ── Configuración Satelital ─────────────────────────────────────────────
    st.header("⚙️ 2. Parámetros del Análisis")

    st.caption(
        "Cada análisis arma tres mapas: **NDVI**, la **foto satelital de esa fecha** y **NDMI**. "
        "La foto no lleva índice ni escala de colores. "
        "Después puedes cambiar el NDVI por NDRE sin volver a descargar la imagen. "
        "Las estadísticas y las hectáreas por zona se calculan para ese índice y también para el NDMI. "
        "Bajo, medio y alto usan umbrales fijos, los mismos en cualquier cuartel."
    )

    # Rango de fechas por defecto: temporada reciente
    hoy = date.today()
    hace_60_dias = hoy - timedelta(days=60)
    col_f1, col_f2 = st.columns(2)
    with col_f1:
        fecha_inicio = st.date_input("Fecha Inicio:", value=date(2024, 1, 1))
    with col_f2:
        fecha_fin = st.date_input("Fecha Fin:", value=date(2024, 3, 1))

    max_nubes = st.slider("Nubosidad Máxima de Escena (%):", 0, 50, 15)

    st.divider()

    btn_analizar = st.button("🛰️ Analizar mapas del cuartel", type="primary", use_container_width=True)

def _render_field_status() -> None:
    st.subheader("📋 Estado del Cuartel")
    saved_notice = st.session_state.pop("field_saved_notice", None)
    if saved_notice:
        st.success(f"Cuartel '{saved_notice}' guardado.")
    if st.session_state.current_polygon:
        if st.session_state.get("polygon_source") == "saved":
            st.success("✅ Cuartel guardado cargado. Si dibujas otro polígono, ese pasa a ser el activo.")
        else:
            st.success("✅ Polígono listo para procesar.")
    else:
        st.info("Dibuja un polígono con **⬟** o **▭**, o elige un cuartel guardado. El mapa abre sin polígono.")

    if st.session_state.current_polygon:
        if st.button("Quitar polígono del mapa", use_container_width=True, key="clear_polygon_btn"):
            st.session_state.pending_clear_polygon = True
            st.rerun()

        saved_name = st.session_state.get("selected_field_name")
        if st.session_state.get("polygon_source") == "saved" and saved_name:
            if st.button(
                "Eliminar cuartel guardado",
                use_container_width=True,
                key="delete_saved_field_btn",
            ):
                delete_field(saved_name)
                st.session_state.pending_clear_polygon = True
                st.rerun()

        with st.expander("💾 Guardar este cuartel"):
            nombre_guardar = st.text_input("Nombre del cuartel:", placeholder="Ej: Cuartel 3 - Carmenere")
            if st.button("Guardar en Mis Cuarteles", use_container_width=True):
                if nombre_guardar.strip():
                    save_field(nombre_guardar.strip(), st.session_state.current_polygon)
                    st.session_state.pending_saved_field = nombre_guardar.strip()
                    st.session_state.field_saved_notice = nombre_guardar.strip()
                    st.rerun()
                else:
                    st.warning("Escribe un nombre para identificar el cuartel.")


def _render_field_map() -> None:
    st.markdown("**Mapa de Visualización y Trazado:**")
    st.caption("La papelera del mapa borra el polígono activo. Se analiza solo ese polígono, no los que hayas quitado.")
    m = folium.Map(
        location=st.session_state.map_center,
        zoom_start=st.session_state.map_zoom,
        tiles=None
    )

    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        attr="Esri World Imagery",
        name="Satélite (ESRI)",
        overlay=False,
        control=True
    ).add_to(m)

    folium.TileLayer(
        tiles="OpenStreetMap",
        name="Mapa de Calles (OSM)",
        overlay=False,
        control=True
    ).add_to(m)

    # El polígono vive dentro de la capa de dibujo para poder editarlo y borrarlo.
    # Antes se pintaba como una capa fija y la papelera no lo alcanzaba.
    drawn_items = folium.FeatureGroup(name="Polígono activo", control=False, show=True)
    drawn_items.add_to(m)
    ring = polygon_latlon_ring(st.session_state.current_polygon)
    if ring:
        folium.Polygon(
            locations=ring,
            color="#00aa00",
            weight=2.5,
            fill=True,
            fill_color="#00ff00",
            fill_opacity=0.15,
        ).add_to(drawn_items)

    Draw(
        export=False,
        feature_group=drawn_items,
        show_geometry_on_click=False,
        draw_options={
            "polyline": False,
            "circle": False,
            "circlemarker": False,
            "marker": False,
            "polygon": {"allowIntersection": False, "shapeOptions": {"color": "#00ff00", "weight": 2}},
            "rectangle": {"shapeOptions": {"color": "#00ff00", "weight": 2}},
        },
        edit_options={"edit": True, "remove": True}
    ).add_to(m)

    search_marker = st.session_state.get("search_marker")
    if search_marker:
        folium.CircleMarker(
            location=[search_marker["lat"], search_marker["lon"]],
            radius=8,
            color="#c0392b",
            weight=2,
            fill=True,
            fill_color="#e74c3c",
            fill_opacity=0.95,
            tooltip=search_marker["label"],
            popup=folium.Popup(str(search_marker["label"]), max_width=320),
        ).add_to(m)

    folium.LayerControl().add_to(m)
    map_interaction = st_folium(
        m,
        height=int(st.session_state.map_height),
        width=None,
        use_container_width=True,
        returned_objects=["all_drawings"],
        key=f"field_map_{st.session_state.map_view_token}",
    )
    _capture_map_drawing(map_interaction)


# ── Área Central: Mapa y Resultados ─────────────────────────────────────────
size_col, layout_col = st.columns([3, 1])
with size_col:
    st.slider(
        "Altura del mapa",
        min_value=520,
        max_value=1100,
        step=20,
        key="map_height",
        help="Arrastra para agrandar el mapa y trazar el cuartel con más precisión.",
    )
with layout_col:
    st.radio(
        "Ancho",
        ["Amplio", "Ancho completo"],
        horizontal=True,
        key="map_layout",
        help="Ancho completo deja el mapa en todo el espacio de la página.",
    )

if st.session_state.map_layout == "Ancho completo":
    _render_field_status()
    _render_field_map()
else:
    col_mapa, col_info = st.columns([4.2, 1])
    with col_mapa:
        _render_field_map()
    with col_info:
        _render_field_status()

ANALYSIS_BANDS = ["B04", "B05", "B08", "B8A", "B11", "SCL"]


def _ndmi_reading(mean_value: float) -> str:
    """Traduce el NDMI promedio a una lectura de estrés hídrico."""
    if not np.isfinite(mean_value):
        return "No hay píxeles válidos para estimar el estrés hídrico."
    if mean_value < 0.10:
        return "El promedio indica estrés hídrico marcado en el dosel."
    if mean_value < 0.25:
        return "El promedio indica humedad intermedia. Conviene mirar las zonas rojas y amarillas del mapa."
    return "El promedio indica un dosel con humedad adecuada."


def _pdf_filename(field_name: str, scene_datetime: str, vigor_name: str) -> str:
    raw = field_name or "cuartel"
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in raw).strip("_") or "cuartel"
    day = (scene_datetime or "")[:10].replace("-", "") or "fecha"
    return f"mapas_{safe}_{vigor_name}_{day}.pdf"


def _threshold_zones(bundle: dict, index_name: str, area_ha: float | None) -> dict:
    """Recalcula las hectáreas con umbrales fijos si el análisis guardó el índice."""
    index_arr = bundle.get("index_arr")
    if index_arr is None or area_ha is None:
        return bundle
    cluster_map, cluster_means, _stats = classify_index_zones(index_arr, index_name)
    updated = dict(bundle)
    updated["zonal_areas"] = zonal_areas_from_map(cluster_map, area_ha, num_clusters=3)
    updated["cluster_means"] = cluster_means
    updated["zone_method"] = "threshold"
    return updated


def _zone_caption(index_name: str) -> str:
    low, high = ZONE_THRESHOLDS[index_name]
    if index_name == "NDMI":
        return (
            f"Umbral fijo de humedad: menor que {low:.2f} es estrés, "
            f"de {low:.2f} a {high:.2f} es intermedia y mayor que {high:.2f} es adecuada. "
            "Una clase puede quedar en 0 ha."
        )
    return (
        f"Umbral fijo de {index_name}: bajo es menor que {low:.2f}, "
        f"medio va de {low:.2f} a {high:.2f} y alto es mayor que {high:.2f}. "
        "Una clase puede quedar en 0 ha."
    )


def _vigor_bundle(index_arr, geom, index_name: str) -> dict:
    """Estadísticas, clases fijas y las dos versiones de color (mapa y PDF) de un índice."""
    style = INDEX_STYLES[index_name]
    cluster_map, cluster_means, stats = classify_index_zones(index_arr, index_name)
    zonal_areas = calculate_zonal_surface(cluster_map, geom, num_clusters=3)
    overlay_rgba = index_to_rgba(
        index_arr,
        vmin=style["vmin"],
        vmax=style["vmax"],
        colormap_name=style["colormap"],
        opacity=0.92,
    )
    pdf_rgba = index_to_rgba(
        index_arr,
        vmin=style["vmin"],
        vmax=style["vmax"],
        colormap_name=style["colormap"],
        opacity=1.0,
    )
    return {
        "stats": stats,
        "zonal_areas": zonal_areas,
        "cluster_means": cluster_means,
        "overlay_uri": array_to_png_data_uri(overlay_rgba),
        "index_arr": index_arr,
        "rgba": pdf_rgba,
        "zone_method": "threshold",
    }


def _variability_note(cv: float, noun: str) -> None:
    if cv < 12:
        st.success(f"🟢 **Cuartel homogéneo**: {noun} es uniforme en el cuartel.")
    elif cv < 22:
        st.warning(f"🟡 **Variabilidad moderada**: hay diferencias apreciables de {noun} dentro del cuartel.")
    else:
        st.error(f"🔴 **Alta variabilidad interna**: conviene manejar {noun} de forma diferenciada.")


def _polygon_area_ha(res: dict) -> float | None:
    stored = res.get("area_ha")
    if stored is not None:
        return float(stored)
    geom = st.session_state.get("current_polygon")
    if not geom:
        return None
    try:
        return polygon_area_hectares(geom)
    except Exception:
        return None


def _map_color_name(value: float, index_name: str) -> str:
    """Nombre del color que ese valor tiene en la escala fija del mapa."""
    style = INDEX_STYLES[index_name]
    span = style["vmax"] - style["vmin"]
    position = (value - style["vmin"]) / span if span else 0.0
    if index_name == "NDMI":
        names = ("rojo", "naranjo", "amarillo", "celeste", "azul")
    else:
        names = ("rojo", "naranjo", "amarillo", "verde claro", "verde")
    if position < 0.20:
        return names[0]
    if position < 0.40:
        return names[1]
    if position < 0.60:
        return names[2]
    if position < 0.80:
        return names[3]
    return names[4]


def _render_index_stats(title: str, stats: dict, noun: str, area_ha: float | None) -> None:
    st.subheader(title)
    if area_ha is not None:
        st.metric("Superficie del polígono", f"{area_ha:.2f} ha")
    col1, col2, col3, col4, col5 = st.columns(5)
    col1.metric("Promedio", f"{stats['mean']:.4f}")
    col2.metric("Desv. Estándar", f"{stats['stdDev']:.4f}")
    col3.metric("Mínimo", f"{stats['min']:.4f}")
    col4.metric("Máximo", f"{stats['max']:.4f}")
    col5.metric("Coef. Variación (CV)", f"{stats['cv']:.1f} %")
    _variability_note(stats["cv"], noun)


def _histogram_color(value: float, index_name: str) -> str:
    style = INDEX_STYLES[index_name]
    span = style["vmax"] - style["vmin"]
    position = (value - style["vmin"]) / span if span else 0.0
    if index_name == "NDMI":
        stops = ("#d73027", "#fc8d59", "#fee090", "#91bfdb", "#4575b4")
    else:
        stops = ("#d73027", "#f46d43", "#fee08b", "#d9ef8b", "#1a9850")
    if position < 0.20:
        return stops[0]
    if position < 0.40:
        return stops[1]
    if position < 0.60:
        return stops[2]
    if position < 0.80:
        return stops[3]
    return stops[4]


def _render_index_histogram(title: str, index_arr, index_name: str) -> None:
    st.markdown(title)
    if index_arr is None:
        st.info("Vuelve a analizar el cuartel para ver esta distribución.")
        return
    valid_vals = index_arr[np.isfinite(index_arr)]
    if len(valid_vals) == 0:
        st.info("No hay píxeles válidos para armar el histograma.")
        return
    counts, bin_edges = np.histogram(valid_vals, bins=35)
    bin_centers = 0.5 * (bin_edges[:-1] + bin_edges[1:])
    value_name = "Humedad" if index_name == "NDMI" else "Vigor"
    df_hist = pd.DataFrame({
        value_name: bin_centers,
        "Píxeles": counts,
        "Color": [_histogram_color(b, index_name) for b in bin_centers],
    })
    chart = alt.Chart(df_hist).mark_bar().encode(
        x=alt.X(f"{value_name}:Q", title=f"Valor del {index_name}"),
        y=alt.Y("Píxeles:Q", title="Cantidad de píxeles"),
        color=alt.Color("Color:N", scale=None, legend=None),
        tooltip=[alt.Tooltip(f"{value_name}:Q", format=".3f"), alt.Tooltip("Píxeles:Q", format=",")],
    ).properties(height=260)
    st.altair_chart(chart, use_container_width=True)


def _render_zone_areas(title: str, bundle: dict, labels: dict, index_name: str) -> None:
    st.markdown(title)
    st.caption(_zone_caption(index_name))
    if bundle.get("zone_method") != "threshold":
        st.info("Vuelve a analizar el cuartel para calcular estas superficies con umbrales fijos.")
        return
    cols_zones = st.columns(3)
    color_emoji = {
        "rojo": "🔴",
        "naranjo": "🟠",
        "amarillo": "🟡",
        "verde claro": "🟢",
        "verde": "🟢",
        "celeste": "🔵",
        "azul": "🔵",
    }
    for z in range(3):
        ha = bundle["zonal_areas"].get(z, 0.0)
        mean_v = bundle["cluster_means"].get(z)
        base = labels.get(z, f"Zona {z}")
        if mean_v is None:
            label = base
            delta = "Sin píxeles en este rango"
        else:
            color = _map_color_name(mean_v, index_name)
            label = f"{color_emoji.get(color, '')} {base}"
            delta = f"Promedio {mean_v:.3f} · en el mapa: {color}"
        with cols_zones[z]:
            st.metric(label=label, value=f"{ha:.2f} ha", delta=delta, delta_color="off")


def _zoom_for_bounds(bounds, pixels: int = 500, fill: float = 1.0) -> int:
    """Zoom para que el recuadro ocupe `fill` del alto del mapa."""
    lat_span = abs(float(bounds[1][0]) - float(bounds[0][0]))
    mid_lat = (float(bounds[0][0]) + float(bounds[1][0])) / 2.0
    lon_span = abs(float(bounds[1][1]) - float(bounds[0][1])) * max(math.cos(math.radians(mid_lat)), 0.25)
    span = max(lat_span, lon_span, 1e-6) / max(fill, 0.2)
    zoom = math.log2((pixels * 360.0) / (256.0 * span))
    return int(max(13, min(18, round(zoom))))


def _render_product_map(
    center,
    bounds,
    image_uri,
    map_key: str,
    plain_photo: bool = False,
    focus_bounds=None,
) -> None:
    """Mapa de un resultado. plain_photo muestra solo la imagen de la fecha."""
    if plain_photo:
        center_lat, center_lon = float(center[0]), float(center[1])
        zoom = _zoom_for_bounds(focus_bounds or bounds, pixels=500, fill=0.55)
        max_zoom = 18
        min_zoom = zoom
    else:
        center_lat, center_lon = center
        zoom = 16
        max_zoom = 18
        min_zoom = 2
    product_map = folium.Map(
        location=[center_lat, center_lon],
        zoom_start=zoom,
        min_zoom=min_zoom,
        max_zoom=max_zoom,
        tiles=None,
        zoom_control=True,
    )
    if not plain_photo:
        folium.TileLayer(
            tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
            attr="Esri",
            name="Satélite",
            overlay=False,
            control=False,
        ).add_to(product_map)
    if image_uri:
        folium.raster_layers.ImageOverlay(
            image=image_uri,
            bounds=bounds,
            opacity=1.0,
            name="Recorte",
            interactive=False,
            pixelated=not plain_photo,
        ).add_to(product_map)
    if not plain_photo:
        ring = polygon_latlon_ring(st.session_state.current_polygon)
        if ring:
            folium.Polygon(
                locations=ring,
                color="#ffffff",
                weight=2,
                fill=False,
            ).add_to(product_map)
    if not plain_photo:
        product_map.fit_bounds(bounds, padding=(12, 12))
    folium_kwargs = {
        "height": 500,
        "width": None,
        "use_container_width": True,
        "returned_objects": [],
        "key": map_key,
    }
    if plain_photo:
        folium_kwargs["center"] = (center_lat, center_lon)
        folium_kwargs["zoom"] = zoom
    st_folium(product_map, **folium_kwargs)


# ── Ejecución del Procesamiento Satelital ───────────────────────────────────
if btn_analizar:
    geom = st.session_state.current_polygon
    if not geom:
        st.error("⚠️ Debes seleccionar o dibujar un polígono en el mapa antes de analizar.")
    elif fecha_inicio >= fecha_fin:
        st.error("⚠️ La fecha de inicio debe ser anterior a la fecha de fin.")
    else:
        with st.spinner("🛰️ Conectando con catálogo STAC abierto y buscando escenas Sentinel-2 L2A..."):
            try:
                # 1. Búsqueda de imágenes en catálogo STAC (Planetary Computer)
                scenes = search_sentinel2_scenes(
                    geom,
                    str(fecha_inicio),
                    str(fecha_fin),
                    max_cloud_cover=max_nubes,
                    limit=5
                )

                if not scenes:
                    st.error(
                        f"No se encontraron imágenes Sentinel-2 libres de nubes (<{max_nubes}%) "
                        f"entre {fecha_inicio} y {fecha_fin}. Prueba ampliar el rango de fechas."
                    )
                else:
                    best_scene = scenes[0]
                    st.toast(f"Escena encontrada: {best_scene.datetime.strftime('%d-%m-%Y')} con {best_scene.properties.get('eo:cloud_cover', 0):.1f}% de nubes.")

                    with st.spinner("Descargando el recorte del cuartel (vigor y humedad)..."):
                        band_arrays, bounds, meta = load_sentinel2_bands(
                            best_scene,
                            geom,
                            bands=ANALYSIS_BANDS,
                        )

                    required = ["B04", "B05", "B08", "B8A", "B11"]
                    missing = [name for name in required if name not in band_arrays]
                    if missing:
                        raise ValueError(
                            "La escena no trajo las bandas "
                            + ", ".join(missing)
                            + ". Prueba con otro rango de fechas."
                        )

                    with st.spinner("Leyendo la vista satelital de esa fecha y calculando NDVI, NDRE y NDMI..."):
                        photo_rgb, photo_bounds = load_sentinel2_visual(best_scene, geom)
                        ndvi_arr = compute_vegetation_index(band_arrays, index_name="NDVI")
                        ndre_arr = compute_vegetation_index(band_arrays, index_name="NDRE")
                        ndmi_arr = compute_vegetation_index(band_arrays, index_name="NDMI")
                        field_name = st.session_state.get("selected_field_name") or "Cuartel dibujado"
                        st.session_state.analysis_token = int(st.session_state.get("analysis_token", 0)) + 1
                        st.session_state.maps_pdf_key = None
                        st.session_state.results = {
                            "scene_meta": meta,
                            "bounds": bounds,
                            "center": get_polygon_center(geom),
                            "area_ha": polygon_area_hectares(geom),
                            "field_name": field_name,
                            "vigor": {
                                "NDVI": _vigor_bundle(ndvi_arr, geom, "NDVI"),
                                "NDRE": _vigor_bundle(ndre_arr, geom, "NDRE"),
                            },
                            "ndmi": _vigor_bundle(ndmi_arr, geom, "NDMI"),
                            "scene_photo": {
                                "uri": rgb_to_png_data_uri(photo_rgb),
                                "rgb": photo_rgb,
                                "bounds": photo_bounds,
                            },
                        }

            except Exception as err:
                st.error(f"Ocurrió un error al procesar las imágenes satelitales: {err}")

# ── Despliegue de Resultados ────────────────────────────────────────────────
if st.session_state.results and "vigor" not in st.session_state.results:
    st.session_state.results = None

if st.session_state.results:
    res = st.session_state.results
    meta = res["scene_meta"]
    token = int(st.session_state.get("analysis_token", 0))

    st.divider()
    st.success(
        f"✅ **Análisis satelital completado** | Imagen: **{meta['datetime']}** | "
        f"Nubosidad en escena: **{meta['cloud_cover']:.1f}%** | Píxeles procesados: **{meta['valid_pixels']:,}**"
    )

    st.markdown("### Mapas del cuartel")
    scene_day = str(meta.get("datetime") or "")[:10]
    scene_photo = res.get("scene_photo") or {}
    if scene_photo.get("uri"):
        st.caption(
            f"NDVI y NDMI son de la imagen Sentinel-2 del {scene_day}. "
            "La vista del centro es solo esa foto, sin gráfico."
        )
    else:
        st.caption("Vuelve a analizar para ver la foto satelital de la fecha elegida.")
    control_col, download_col = st.columns([2, 1])
    with control_col:
        vigor_name = st.radio(
            "Mapa de vigor",
            ["NDVI", "NDRE"],
            horizontal=True,
            key="vigor_index_choice",
            help="NDVI resume el vigor general. NDRE usa el borde rojo y se satura menos cuando el follaje es denso.",
        )
    area_ha = _polygon_area_ha(res)
    vigor = _threshold_zones(res["vigor"][vigor_name], vigor_name, area_ha)
    ndmi_view = _threshold_zones(res["ndmi"], "NDMI", area_ha)
    stats = vigor["stats"]
    ndmi_mean = ndmi_view["stats"]["mean"]
    pdf_key = (meta.get("id"), vigor_name, res.get("field_name"), token)
    if st.session_state.get("maps_pdf_key") != pdf_key:
        try:
            st.session_state.maps_pdf_bytes = build_field_maps_pdf(
                vigor["rgba"],
                res["ndmi"]["rgba"],
                vigor_name=vigor_name,
                field_name=res.get("field_name") or "Cuartel dibujado",
                scene_datetime=meta["datetime"],
                cloud_cover=float(meta["cloud_cover"]),
                bounds=res["bounds"],
                vigor_mean=float(stats["mean"]),
                ndmi_mean=float(ndmi_mean),
                polygon_ring=polygon_latlon_ring(st.session_state.current_polygon),
                scene_photo=scene_photo.get("rgb"),
            )
            st.session_state.maps_pdf_error = None
        except Exception:
            st.session_state.maps_pdf_bytes = None
            st.session_state.maps_pdf_error = (
                "No se pudo armar el PDF con el fondo satelital. Revisa la conexión e inténtalo de nuevo."
            )
        st.session_state.maps_pdf_key = pdf_key
    with download_col:
        if st.session_state.get("maps_pdf_bytes"):
            st.download_button(
                "Descargar estos mapas en PDF",
                data=st.session_state.maps_pdf_bytes,
                file_name=_pdf_filename(res.get("field_name") or "cuartel", meta["datetime"], vigor_name),
                mime="application/pdf",
                use_container_width=True,
                key="download_maps_pdf",
            )
        else:
            st.warning(st.session_state.get("maps_pdf_error") or "El PDF no está listo.")
            if st.button("Reintentar el PDF", use_container_width=True, key="retry_maps_pdf"):
                st.session_state.maps_pdf_key = None
                st.rerun()

    map_ndvi, map_rgb, map_ndmi = st.columns(3)
    with map_ndvi:
        st.markdown(f"**{vigor_name}**")
        st.caption("Rojo: vigor bajo. Verde: vigor alto.")
        _render_product_map(
            res["center"],
            res["bounds"],
            vigor["overlay_uri"],
            f"map_vigor_{vigor_name}_{token}",
        )
    with map_rgb:
        st.markdown("**Vista satelital**")
        if scene_photo.get("uri"):
            st.caption(
                f"Imagen Sentinel-2 del {scene_day}. Cada pixel mide 10 metros; "
                "por eso no se ve tan nítida como el mapa de fondo."
            )
            _render_product_map(
                res["center"],
                scene_photo.get("bounds") or res["bounds"],
                scene_photo["uri"],
                f"map_true_{token}_fill",
                plain_photo=True,
                focus_bounds=res["bounds"],
            )
        else:
            st.caption("Vuelve a analizar para cargar la imagen de la fecha.")
    with map_ndmi:
        st.markdown("**NDMI · estrés hídrico**")
        st.caption("Rojo: estrés hídrico. Azul: mayor humedad del dosel.")
        _render_product_map(
            res["center"],
            res["bounds"],
            res["ndmi"]["overlay_uri"],
            f"map_ndmi_{token}",
        )
    if np.isfinite(ndmi_mean):
        st.info(f"NDMI promedio: **{ndmi_mean:.3f}**. {_ndmi_reading(ndmi_mean)}")

    # ── Tarjetas de Métricas Estadísticas ───────────────────────────────────
    stat_left, stat_right = st.columns(2)
    with stat_left:
        _render_index_stats(f"📊 Estadísticas del {vigor_name}", stats, "el vigor", area_ha)
    with stat_right:
        _render_index_stats("📊 Estadísticas del NDMI", ndmi_view["stats"], "la humedad", area_ha)

    vigor_labels = {
        0: "Vigor bajo",
        1: "Vigor medio",
        2: "Vigor alto",
        3: "Zona 4",
        4: "Zona 5",
    }
    ndmi_labels = {
        0: "Menor humedad",
        1: "Humedad media",
        2: "Mayor humedad",
        3: "Zona 4",
        4: "Zona 5",
    }
    zone_left, zone_right = st.columns(2)
    with zone_left:
        _render_zone_areas(
            f"### Superficie por zona de prescripción ({vigor_name})",
            vigor,
            vigor_labels,
            vigor_name,
        )
    with zone_right:
        _render_zone_areas(
            "### Superficie por zona de prescripción (NDMI)",
            ndmi_view,
            ndmi_labels,
            "NDMI",
        )

    hist_left, hist_right = st.columns(2)
    with hist_left:
        _render_index_histogram(
            f"### Distribución de frecuencia del {vigor_name}",
            vigor.get("index_arr"),
            vigor_name,
        )
    with hist_right:
        _render_index_histogram(
            "### Distribución de frecuencia del NDMI",
            ndmi_view.get("index_arr"),
            "NDMI",
        )
