"""
Módulo para la generación de capas visuales raster (RGBA) con transparencia.
Genera imágenes optimizadas listas para renderizarse sobre mapas de Folium / Leaflet
mediante ImageOverlay.
"""

import io
import base64
import math
import numpy as np
import requests
import matplotlib
try:
    matplotlib.use("Agg", force=True)
except Exception:
    pass
import matplotlib.pyplot as plt
from matplotlib.cm import ScalarMappable
from matplotlib.colors import Normalize
from PIL import Image, ImageDraw
from typing import Sequence

# Rampas compartidas por el mapa interactivo y el PDF.
INDEX_STYLES = {
    "NDVI": {"vmin": 0.15, "vmax": 0.85, "colormap": "RdYlGn"},
    "NDRE": {"vmin": 0.05, "vmax": 0.55, "colormap": "RdYlGn"},
    "NDMI": {"vmin": -0.10, "vmax": 0.50, "colormap": "RdYlBu"},
}

def rgb_to_png_data_uri(rgb_uint8: np.ndarray) -> str:
    """Imagen RGB tal como viene, sin rampa de color."""
    image = np.asarray(rgb_uint8)
    if image.ndim != 3 or image.shape[-1] < 3:
        raise ValueError("La vista satelital no es una imagen de color.")
    alpha = np.full(image.shape[:2] + (1,), 255, dtype=np.uint8)
    rgba = np.concatenate([image[..., :3].astype(np.uint8), alpha], axis=-1)
    return array_to_png_data_uri(rgba)


def array_to_png_data_uri(rgba_uint8: np.ndarray) -> str:
    """Convierte un array RGBA de tipo uint8 (H, W, 4) a una cadena Data URI base64."""
    img = Image.fromarray(rgba_uint8, mode="RGBA")
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    b64_str = base64.b64encode(buffer.getvalue()).decode("utf-8")
    return f"data:image/png;base64,{b64_str}"

def index_to_rgba(
    index_2d: np.ndarray,
    vmin: float = 0.1,
    vmax: float = 0.7,
    colormap_name: str = "RdYlGn",
    opacity: float = 0.85
) -> np.ndarray:
    """
    Colorea una matriz de índice. Los NaN quedan transparentes.
    Devuelve un array uint8 de forma (alto, ancho, 4).
    """
    valid_mask = np.isfinite(index_2d)
    safe = np.where(valid_mask, index_2d, vmin)
    norm_data = np.clip((safe - vmin) / (vmax - vmin + 1e-6), 0.0, 1.0)

    cmap = plt.get_cmap(colormap_name)
    rgba = cmap(norm_data)
    rgba[..., 3] = np.where(valid_mask, opacity, 0.0)
    return (rgba * 255).astype(np.uint8)

def render_index_overlay(
    index_2d: np.ndarray,
    vmin: float = 0.1,
    vmax: float = 0.7,
    colormap_name: str = "RdYlGn",
    opacity: float = 0.85
) -> str:
    """
    Convierte una matriz continua de índice (con NaNs) a una imagen PNG Data URI.
    Los píxeles fuera del cuartel o con nubes (NaN) son 100% transparentes.
    """
    return array_to_png_data_uri(
        index_to_rgba(index_2d, vmin=vmin, vmax=vmax, colormap_name=colormap_name, opacity=opacity)
    )

def _as_reflectance(band: np.ndarray) -> np.ndarray:
    """Pasa la banda a reflectancia 0–1. Sentinel-2 L2A suele venir escalada x10000."""
    refl = band.astype(np.float32, copy=True)
    valid = np.isfinite(refl)
    if not np.any(valid):
        return refl
    peak = float(np.nanpercentile(refl[valid], 99))
    if peak > 2.0:
        refl = refl / 10000.0
    return refl

def true_color_to_rgba(red: np.ndarray, green: np.ndarray, blue: np.ndarray) -> np.ndarray:
    """
    Foto en color natural de Sentinel-2 (rojo B04, verde B03, azul B02).

    Usa la misma escala para los tres canales, como una cámara. No estira
    cada banda por separado: eso convierte el cuartel en una rampa de colores.
    """
    refls = [_as_reflectance(band) for band in (red, green, blue)]
    valid = np.isfinite(red) & np.isfinite(green) & np.isfinite(blue)
    samples = [refl[valid] for refl in refls if np.any(valid)]
    if samples:
        hi = float(np.percentile(np.concatenate(samples), 98))
        hi = float(np.clip(hi, 0.12, 0.40))
    else:
        hi = 0.30

    channels = []
    for refl in refls:
        scaled = np.clip(refl / hi, 0.0, 1.0)
        scaled = np.power(scaled, 0.9)
        scaled = np.where(valid, scaled, 0.0)
        channels.append(scaled.astype(np.float32))

    rgb = np.stack(channels, axis=-1)
    alpha = np.where(valid, 1.0, 0.0).astype(np.float32)
    rgba = np.dstack([rgb, alpha])
    return (np.clip(rgba, 0.0, 1.0) * 255).astype(np.uint8)

def render_true_color_overlay(red: np.ndarray, green: np.ndarray, blue: np.ndarray) -> str:
    """Color real del cuartel como PNG Data URI, transparente fuera del polígono."""
    return array_to_png_data_uri(true_color_to_rgba(red, green, blue))

ESRI_WORLD_IMAGERY = (
    "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
)
_TILE_PX = 256


class SatelliteImageError(RuntimeError):
    """El fondo satelital no pudo descargarse."""


def expand_map_bounds(bounds, pad_fraction: float = 0.45, min_pad_deg: float = 0.0014):
    """Amplía el recuadro para que el PDF muestre terreno alrededor del gráfico."""
    lat0, lon0 = float(bounds[0][0]), float(bounds[0][1])
    lat1, lon1 = float(bounds[1][0]), float(bounds[1][1])
    if lat1 < lat0:
        lat0, lat1 = lat1, lat0
    if lon1 < lon0:
        lon0, lon1 = lon1, lon0
    lat_pad = max((lat1 - lat0) * pad_fraction, min_pad_deg)
    lon_pad = max((lon1 - lon0) * pad_fraction, min_pad_deg)
    return [[lat0 - lat_pad, lon0 - lon_pad], [lat1 + lat_pad, lon1 + lon_pad]]


def _web_mercator_tile(lat: float, lon: float, zoom: int):
    lat = min(max(lat, -85.05112878), 85.05112878)
    scale = 2.0 ** zoom
    x_tile = (lon + 180.0) / 360.0 * scale
    lat_rad = math.radians(lat)
    y_tile = (1.0 - math.log(math.tan(lat_rad) + 1.0 / math.cos(lat_rad)) / math.pi) / 2.0 * scale
    return x_tile, y_tile


def _tile_window(bounds, zoom: int):
    x_west, y_south = _web_mercator_tile(bounds[0][0], bounds[0][1], zoom)
    x_east, y_north = _web_mercator_tile(bounds[1][0], bounds[1][1], zoom)
    nx = int(math.floor(x_east)) - int(math.floor(x_west)) + 1
    ny = int(math.floor(y_south)) - int(math.floor(y_north)) + 1
    return nx, ny, x_west, y_north, x_east, y_south


def _choose_satellite_zoom(bounds) -> int:
    for zoom in range(17, 12, -1):
        nx, ny, *_rest = _tile_window(bounds, zoom)
        if nx * ny <= 12 and max(nx, ny) <= 4:
            return zoom
    return 13


def _download_tile(zoom: int, x_tile: int, y_tile: int) -> Image.Image:
    url = ESRI_WORLD_IMAGERY.format(z=zoom, y=y_tile, x=x_tile)
    response = requests.get(
        url,
        timeout=12,
        headers={"User-Agent": "ViticulturaPrecision/1.0"},
    )
    response.raise_for_status()
    return Image.open(io.BytesIO(response.content)).convert("RGB")


def fetch_satellite_mosaic(bounds):
    """
    Descarga el satélite natural (Esri World Imagery) del recuadro.
    Devuelve la imagen RGB norte-arriba y la ventana mercator con la que se recortó.
    """
    zoom = _choose_satellite_zoom(bounds)
    _nx, _ny, x_west, y_north, x_east, y_south = _tile_window(bounds, zoom)
    tile_x0 = int(math.floor(x_west))
    tile_y0 = int(math.floor(y_north))
    tile_x1 = int(math.floor(x_east))
    tile_y1 = int(math.floor(y_south))
    mosaic = Image.new("RGB", ((tile_x1 - tile_x0 + 1) * _TILE_PX, (tile_y1 - tile_y0 + 1) * _TILE_PX))
    try:
        for tx in range(tile_x0, tile_x1 + 1):
            for ty in range(tile_y0, tile_y1 + 1):
                tile = _download_tile(zoom, tx, ty)
                mosaic.paste(tile, ((tx - tile_x0) * _TILE_PX, (ty - tile_y0) * _TILE_PX))
    except Exception as err:
        raise SatelliteImageError(
            "No se pudo descargar el fondo satelital para el PDF."
        ) from err

    left = int(round((x_west - tile_x0) * _TILE_PX))
    upper = int(round((y_north - tile_y0) * _TILE_PX))
    right = int(round((x_east - tile_x0) * _TILE_PX))
    lower = int(round((y_south - tile_y0) * _TILE_PX))
    left = max(0, min(left, mosaic.width - 2))
    upper = max(0, min(upper, mosaic.height - 2))
    right = max(left + 1, min(right, mosaic.width))
    lower = max(upper + 1, min(lower, mosaic.height))
    cropped = np.asarray(mosaic.crop((left, upper, right, lower)))
    mercator = (
        tile_x0 + left / _TILE_PX,
        tile_y0 + upper / _TILE_PX,
        tile_x0 + right / _TILE_PX,
        tile_y0 + lower / _TILE_PX,
        zoom,
    )
    return cropped, mercator


def _pixel_mapper(image_shape, frame_bounds, mercator=None):
    height, width = image_shape[:2]

    if mercator is not None:
        x0, y0, x1, y1, zoom = mercator

        def mapper(lat, lon):
            x_tile, y_tile = _web_mercator_tile(lat, lon, zoom)
            px = (x_tile - x0) / (x1 - x0) * width
            py = (y_tile - y0) / (y1 - y0) * height
            return px, py

        return mapper

    lat0, lon0 = frame_bounds[0]
    lat1, lon1 = frame_bounds[1]

    def mapper(lat, lon):
        px = (float(lon) - lon0) / (lon1 - lon0) * width
        py = (lat1 - float(lat)) / (lat1 - lat0) * height
        return px, py

    return mapper


def compose_map_panel(
    satellite_rgb: np.ndarray,
    frame_bounds,
    overlay_rgba: np.ndarray = None,
    overlay_bounds=None,
    polygon_ring=None,
    mercator=None,
) -> np.ndarray:
    """Pone el gráfico del cuartel sobre el satélite y dibuja el polígono."""
    rgb = np.asarray(satellite_rgb)[..., :3]
    if rgb.dtype != np.uint8:
        rgb = np.clip(rgb, 0, 255).astype(np.uint8)
    image = Image.fromarray(rgb, mode="RGB").convert("RGBA")
    mapper = _pixel_mapper(image.size[::-1], frame_bounds, mercator)

    if overlay_rgba is not None and overlay_bounds is not None:
        left, top = mapper(overlay_bounds[1][0], overlay_bounds[0][1])
        right, bottom = mapper(overlay_bounds[0][0], overlay_bounds[1][1])
        box_w = max(1, int(round(abs(right - left))))
        box_h = max(1, int(round(abs(bottom - top))))
        overlay = Image.fromarray(np.asarray(overlay_rgba), mode="RGBA")
        overlay = overlay.resize((box_w, box_h), Image.Resampling.NEAREST)
        image.alpha_composite(overlay, (int(round(min(left, right))), int(round(min(top, bottom)))))

    if polygon_ring:
        points = [mapper(lat, lon) for lat, lon in polygon_ring]
        if len(points) >= 2 and points[0] != points[-1]:
            points.append(points[0])
        if len(points) >= 3:
            draw_layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
            pen = ImageDraw.Draw(draw_layer)
            pen.line(points, fill=(0, 0, 0, 230), width=4, joint="curve")
            pen.line(points, fill=(255, 255, 255, 255), width=2, joint="curve")
            image.alpha_composite(draw_layer)

    return np.asarray(image.convert("RGB"))


def build_field_maps_pdf(
    vigor_rgba: np.ndarray,
    ndmi_rgba: np.ndarray,
    *,
    vigor_name: str,
    field_name: str,
    scene_datetime: str,
    cloud_cover: float,
    bounds: Sequence[Sequence[float]],
    vigor_mean: float,
    ndmi_mean: float,
    polygon_ring=None,
    satellite_rgb: np.ndarray = None,
    mercator=None,
    true_color_rgba: np.ndarray = None,
    scene_photo: np.ndarray = None,
) -> bytes:
    """
    Arma un PDF con tres mapas sobre el satélite natural.
    El recuadro es más amplio que el gráfico del índice.
    """
    frame_bounds = expand_map_bounds(bounds)
    if satellite_rgb is None:
        satellite_rgb, mercator = fetch_satellite_mosaic(frame_bounds)

    vigor_panel = compose_map_panel(
        satellite_rgb, frame_bounds, vigor_rgba, bounds, polygon_ring, mercator
    )
    if scene_photo is not None:
        satellite_panel = np.asarray(scene_photo)[..., :3]
    else:
        satellite_panel = compose_map_panel(
            satellite_rgb,
            frame_bounds,
            true_color_rgba,
            bounds if true_color_rgba is not None else None,
            polygon_ring,
            mercator,
        )
    ndmi_panel = compose_map_panel(
        satellite_rgb, frame_bounds, ndmi_rgba, bounds, polygon_ring, mercator
    )

    vigor_style = INDEX_STYLES[vigor_name]
    ndmi_style = INDEX_STYLES["NDMI"]
    fig, axes = plt.subplots(1, 3, figsize=(11.69, 5.15), constrained_layout=True)
    fig.patch.set_facecolor("white")

    panels = [
        (axes[0], vigor_panel, f"Vigor ({vigor_name})", vigor_style),
        (axes[1], satellite_panel, "Vista satelital", None),
        (axes[2], ndmi_panel, "NDMI (estrés hídrico)", ndmi_style),
    ]
    for ax, image, label, style in panels:
        ax.imshow(np.asarray(image), interpolation="bilinear")
        ax.set_title(label, fontsize=12, pad=8)
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_facecolor("#d9d3c5")
        ax.text(
            0.02, 0.98, "N",
            transform=ax.transAxes,
            va="top", ha="left",
            fontsize=8, color="#222222", fontweight="bold",
            bbox={"boxstyle": "round,pad=0.15", "fc": "white", "ec": "none", "alpha": 0.9},
        )
        if style is not None:
            sm = ScalarMappable(
                norm=Normalize(vmin=style["vmin"], vmax=style["vmax"]),
                cmap=style["colormap"],
            )
            sm.set_array([])
            cbar = fig.colorbar(sm, ax=ax, fraction=0.046, pad=0.04)
            cbar.ax.tick_params(labelsize=8)

    lat_min, lon_min = frame_bounds[0]
    lat_max, lon_max = frame_bounds[1]
    fig.suptitle(f"{field_name} — mapas del cuartel", fontsize=14, fontweight="bold")
    footer = (
        f"Sentinel-2 L2A · {scene_datetime} · nubosidad de escena {cloud_cover:.1f}% · "
        f"{vigor_name} promedio {vigor_mean:.3f} · NDMI promedio {ndmi_mean:.3f}\n"
        f"Fondo: satélite natural. El recuadro incluye un margen alrededor del gráfico. "
        f"Extensión: {lat_min:.5f}°, {lon_min:.5f}° a {lat_max:.5f}°, {lon_max:.5f}° · Norte hacia arriba."
    )
    fig.text(0.5, -0.02, footer, ha="center", va="top", fontsize=8, color="#333333")

    buffer = io.BytesIO()
    fig.savefig(buffer, format="pdf", bbox_inches="tight", pad_inches=0.35, facecolor="white")
    plt.close(fig)
    return buffer.getvalue()

def render_zones_overlay(
    cluster_map: np.ndarray,
    num_clusters: int = 3,
    opacity: float = 0.85
) -> str:
    """
    Convierte la matriz de zonas discretas K-Means a una imagen PNG Data URI coloreada.
    
    Paleta de colores agronómica:
      - Zona 0: 🔴 Rojo (#d7191c) - Vigor Bajo
      - Zona 1: 🟡 Amarillo (#fee08b o #fdae61) - Vigor Medio
      - Zona 2: 🟢 Verde (#1a9641) - Vigor Alto
      - Zonas adicionales: Azul y Púrpura
    """
    # Colores RGB (0-255) por zona
    palette_rgb = [
        [215, 25, 28],    # 0: Rojo
        [253, 174, 97],   # 1: Amarillo/Naranja
        [26, 150, 65],    # 2: Verde
        [43, 131, 186],   # 3: Azul
        [117, 107, 177],  # 4: Púrpura
    ]

    h, w = cluster_map.shape
    rgba_uint8 = np.zeros((h, w, 4), dtype=np.uint8)
    valid_mask = ~np.isnan(cluster_map)

    alpha_val = int(opacity * 255)

    for zone_id in range(num_clusters):
        color = palette_rgb[zone_id % len(palette_rgb)]
        zone_mask = (cluster_map == zone_id) & valid_mask
        rgba_uint8[zone_mask, 0] = color[0]
        rgba_uint8[zone_mask, 1] = color[1]
        rgba_uint8[zone_mask, 2] = color[2]
        rgba_uint8[zone_mask, 3] = alpha_val

    return array_to_png_data_uri(rgba_uint8)
