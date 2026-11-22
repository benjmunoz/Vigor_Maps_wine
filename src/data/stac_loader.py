"""
Módulo para búsqueda y lectura de imágenes Sentinel-2 L2A
utilizando catálogos abiertos STAC (Planetary Computer / AWS Earth Search).
100% Código Abierto, sin necesidad de Google Earth Engine ni cuentas privadas.
"""

import pystac_client
import planetary_computer
import odc.stac
from shapely.geometry import shape, Polygon, box
import rasterio
import rasterio.features
from rasterio.windows import Window, from_bounds
from rasterio.warp import transform_bounds
import numpy as np
from typing import Dict, Any, Tuple, Optional, List

STAC_API_URL = "https://planetarycomputer.microsoft.com/api/stac/v1"

def get_stac_client() -> pystac_client.Client:
    """Crea y retorna un cliente STAC autenticado con Planetary Computer (acceso público libre)."""
    return pystac_client.Client.open(
        STAC_API_URL,
        modifier=planetary_computer.sign_inplace
    )

def search_sentinel2_scenes(
    polygon_geojson: Dict[str, Any],
    start_date: str,
    end_date: str,
    max_cloud_cover: int = 20,
    limit: int = 10
) -> List[Any]:
    """
    Busca imágenes de Sentinel-2 L2A que intersecten el polígono y cumplan el criterio de nubes.
    
    Args:
        polygon_geojson: Diccionario GeoJSON con la geometría del cuartel.
        start_date: Fecha inicial en formato 'YYYY-MM-DD'.
        end_date: Fecha final en formato 'YYYY-MM-DD'.
        max_cloud_cover: Porcentaje máximo de nubosidad permitido (ej. 20%).
        limit: Cantidad máxima de escenas a retornar.
        
    Returns:
        Lista de items STAC ordenados por fecha más reciente.
    """
    client = get_stac_client()
    geom = shape(polygon_geojson)
    minx, miny, maxx, maxy = geom.bounds

    search = client.search(
        collections=["sentinel-2-l2a"],
        bbox=[minx, miny, maxx, maxy],
        datetime=f"{start_date}/{end_date}",
        query={"eo:cloud_cover": {"lt": max_cloud_cover}},
        max_items=limit
    )
    items = list(search.items())
    # Ordenar de más reciente a más antigua
    items.sort(key=lambda it: it.datetime, reverse=True)
    return items

def load_sentinel2_bands(
    stac_item: Any,
    polygon_geojson: Dict[str, Any],
    bands: List[str],
    resolution_deg: float = 0.0001
) -> Tuple[Dict[str, np.ndarray], List[List[float]], Dict[str, Any]]:
    """
    Descarga mediante streaming (HTTP range requests sobre Cloud-Optimized GeoTIFFs)
    ÚNICAMENTE los píxeles dentro del área de interés para las bandas solicitadas.
    
    Aplica máscara de nubes mediante la capa SCL y enmascara píxeles fuera del polígono.
    
    Args:
        stac_item: Item STAC de la escena Sentinel-2 elegida.
        polygon_geojson: Diccionario GeoJSON del polígono dibujado por el usuario.
        bands: Lista de bandas requeridas (ej: ['B8A', 'B05', 'B08', 'B04', 'B03', 'SCL']).
        resolution_deg: Resolución en grados (0.0001° equivale a ~10 metros).
        
    Returns:
        Tuple:
            - band_arrays: Diccionario con arrays numpy 2D (con NaN fuera del cuartel o en nubes).
            - bounds: Coordenadas [[lat_min, lng_min], [lat_max, lng_max]] para folium ImageOverlay.
            - metadata: Diccionario con metadatos de la imagen (fecha, nubosidad, ID).
    """
    geom = shape(polygon_geojson)
    minx, miny, maxx, maxy = geom.bounds

    # Cargar bandas requeridas en EPSG:4326 usando odc.stac (lee solo el recuadro necesario)
    ds = odc.stac.load(
        [stac_item],
        bands=bands,
        bbox=[minx, miny, maxx, maxy],
        crs="EPSG:4326",
        resolution=resolution_deg,
        chunks={}
    ).compute()

    geobox = ds.odc.geobox
    rows, cols = geobox.shape

    # 1. Crear máscara vectorial para el polígono dibujado
    polygon_mask = rasterio.features.geometry_mask(
        [geom],
        out_shape=(rows, cols),
        transform=geobox.transform,
        invert=True  # True para píxeles dentro del polígono
    )

    # 2. Procesar capa de clasificación de escena (SCL) si está presente
    # Clases de SCL: 3=sombras nubes, 8=nubes med prob, 9=nubes alta prob, 10=cirros, 11=nieve
    cloud_mask = np.zeros((rows, cols), dtype=bool)
    if "SCL" in ds:
        scl_data = ds["SCL"].values[0]
        # Píxeles que son nubes, sombras o nieve
        cloud_mask = np.isin(scl_data, [3, 8, 9, 10, 11])

    # Máscara válida final: dentro del polígono Y sin nubes
    valid_mask = polygon_mask & (~cloud_mask)

    # 3. Extraer cada banda como float32 y aplicar NaN donde no sea válido
    band_arrays: Dict[str, np.ndarray] = {}
    for b in bands:
        if b not in ds:
            continue
        arr = ds[b].values[0].astype(np.float32)
        arr[~valid_mask] = np.nan
        band_arrays[b] = arr

    # 4. Calcular bounds para Folium [[lat_min, lng_min], [lat_max, lng_max]]
    extent = geobox.extent.boundingbox
    bounds = [
        [float(extent.bottom), float(extent.left)],
        [float(extent.top), float(extent.right)]
    ]

    metadata = {
        "id": stac_item.id,
        "datetime": stac_item.datetime.strftime("%Y-%m-%d %H:%M"),
        "cloud_cover": float(stac_item.properties.get("eo:cloud_cover", 0.0)),
        "platform": stac_item.properties.get("platform", "Sentinel-2"),
        "valid_pixels": int(valid_mask.sum()),
        "total_pixels": int(rows * cols)
    }

    return band_arrays, bounds, metadata


def visual_array_to_rgb(values: np.ndarray) -> np.ndarray:
    """
    Deja la vista satelital oficial como una imagen RGB.
    Si ya viene en 0–255, no se recolorea ni se estira.
    """
    arr = np.squeeze(np.asarray(values))
    if arr.ndim != 3:
        raise ValueError("La vista satelital de la fecha no tiene el formato de una imagen a color.")
    if arr.shape[-1] in (3, 4):
        pass
    elif arr.shape[0] in (3, 4):
        arr = np.moveaxis(arr, 0, -1)
    else:
        raise ValueError("La vista satelital de la fecha no trae los tres colores.")
    rgb = arr[..., :3]
    if rgb.dtype == np.uint8:
        return np.ascontiguousarray(rgb)
    rgb = np.nan_to_num(rgb.astype(np.float32), nan=0.0)
    peak = float(np.max(rgb)) if rgb.size else 0.0
    if peak <= 1.5:
        rgb = np.clip(rgb, 0.0, 1.0) * 255.0
    else:
        rgb = np.clip(rgb, 0.0, 255.0)
    return rgb.astype(np.uint8)


def load_sentinel2_visual(
    stac_item: Any,
    polygon_geojson: Dict[str, Any],
    pad_fraction: float = 1.3,
    resolution_deg: float = 0.0001,
) -> Tuple[np.ndarray, List[List[float]]]:
    """
    Lee la foto satelital ya publicada de esa escena (asset visual).

    Es un TIFF de tres colores. No se recalcula ni se pinta con una escala.
    """
    del resolution_deg  # la foto se lee a su resolución original de 10 m
    if "visual" not in getattr(stac_item, "assets", {}):
        raise ValueError("Esta escena no incluye la vista satelital de la fecha.")

    geom = shape(polygon_geojson)
    minx, miny, maxx, maxy = geom.bounds
    # La foto es más ancha que el recuadro visible para tapar el gris.
    # El mapa se abre centrado en el polígono, no en todo este recorte.
    lon_span = max(maxx - minx, 1e-8)
    lat_span = max(maxy - miny, 1e-8)
    lon_pad = max(lon_span * pad_fraction, 0.004)
    lat_pad = max(lat_span * pad_fraction, 0.004)
    west, south, east, north = minx - lon_pad, miny - lat_pad, maxx + lon_pad, maxy + lat_pad

    asset = planetary_computer.sign(stac_item.assets["visual"])
    with rasterio.open(asset.href) as src:
        if src.count < 3:
            raise ValueError("La vista satelital de la fecha no trae los tres colores.")
        left, bottom, right, top = transform_bounds(
            "EPSG:4326", src.crs, west, south, east, north, densify_pts=21
        )
        window = from_bounds(left, bottom, right, top, transform=src.transform)
        window = window.round_offsets().round_lengths()
        window = window.intersection(Window(0, 0, src.width, src.height))
        if window.width < 1 or window.height < 1:
            raise ValueError("La vista satelital de esa fecha no cubre el cuartel.")

        data = src.read(indexes=(1, 2, 3), window=window)
        transform = src.window_transform(window)
        width = int(window.width)
        height = int(window.height)
        x0 = transform.c
        y0 = transform.f
        x1 = transform.c + transform.a * width
        y1 = transform.f + transform.e * height
        lon0, lat0, lon1, lat1 = transform_bounds(
            src.crs,
            "EPSG:4326",
            min(x0, x1),
            min(y0, y1),
            max(x0, x1),
            max(y0, y1),
            densify_pts=21,
        )

    rgb = np.moveaxis(data, 0, -1)
    if rgb.dtype != np.uint8:
        rgb = visual_array_to_rgb(rgb)
    bounds = [[float(lat0), float(lon0)], [float(lat1), float(lon1)]]
    return np.ascontiguousarray(rgb), bounds
