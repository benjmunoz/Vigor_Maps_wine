"""
Módulo para búsqueda y lectura de imágenes Sentinel-2 L2A
utilizando catálogos abiertos STAC (Planetary Computer / AWS Earth Search).
100% Código Abierto, sin necesidad de Google Earth Engine ni cuentas privadas.
"""

import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

# GDAL en un solo hilo, y con el proxy y los certificados de Windows,
# antes de que rasterio arranque su propia capa de red.
os.environ.setdefault("GDAL_NUM_THREADS", "1")
os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")

from src.net_env import configure_process_network

configure_process_network()

import pystac_client
import planetary_computer
from shapely.geometry import shape
import rasterio
import rasterio.features
from rasterio.enums import Resampling
from rasterio.errors import RasterioIOError, WindowError
from rasterio.transform import from_origin
from rasterio.warp import reproject, transform_bounds
from rasterio.windows import Window, from_bounds
import numpy as np
from typing import Dict, Any, Tuple, List

# Un cuartel real cabe holgado. Un predio entero tumba el proceso por memoria
# y el navegador solo alcanza a decir que se perdió la conexión.
MAX_LOAD_PIXELS = 2_000_000
_READ_NODATA = -9999.0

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


def _target_grid(
    minx: float,
    miny: float,
    maxx: float,
    maxy: float,
    resolution_deg: float,
) -> Tuple[Any, int, int, List[List[float]]]:
    """Arma la grilla del recorte y rechaza un área que no cabe en memoria."""
    if not all(math.isfinite(v) for v in (minx, miny, maxx, maxy)):
        raise ValueError("El polígono del cuartel no es válido. Vuelve a dibujarlo.")
    if maxx <= minx or maxy <= miny:
        raise ValueError("El cuartel no tiene área. Vuelve a dibujarlo.")
    if resolution_deg <= 0:
        raise ValueError("La resolución del recorte no es válida.")

    width = max(1, int(math.ceil((maxx - minx) / resolution_deg - 1e-9)))
    height = max(1, int(math.ceil((maxy - miny) / resolution_deg - 1e-9)))
    if width * height > MAX_LOAD_PIXELS:
        raise ValueError(
            "El área marcada es demasiado grande para descargarla de una vez. "
            "Marca solo el cuartel, no todo el predio."
        )

    transform = from_origin(minx, maxy, resolution_deg, resolution_deg)
    south = maxy - height * resolution_deg
    east = minx + width * resolution_deg
    bounds = [[float(south), float(minx)], [float(maxy), float(east)]]
    return transform, height, width, bounds


def _read_band_onto_grid(
    href: str,
    west: float,
    south: float,
    east: float,
    north: float,
    dst_transform,
    width: int,
    height: int,
) -> np.ndarray:
    """Lee solo la ventana del cuartel y la deja en la grilla común."""
    with rasterio.open(href) as src:
        if src.crs is None:
            raise ValueError("La banda descargada no trae coordenadas.")
        try:
            left, bottom, right, top = transform_bounds(
                "EPSG:4326", src.crs, west, south, east, north, densify_pts=21
            )
            window = from_bounds(left, bottom, right, top, transform=src.transform)
        except (WindowError, RasterioIOError) as err:
            raise ValueError("Esta escena no cubre el cuartel.") from err

        window = window.round_offsets().round_lengths()
        window = Window(window.col_off - 2, window.row_off - 2, window.width + 4, window.height + 4)
        window = window.intersection(Window(0, 0, src.width, src.height))
        if window.width < 1 or window.height < 1:
            raise ValueError("Esta escena no cubre el cuartel.")

        src_data = src.read(1, window=window)
        src_transform = src.window_transform(window)
        dst = np.full((height, width), _READ_NODATA, dtype=np.float32)
        reproject(
            source=src_data,
            destination=dst,
            src_transform=src_transform,
            src_crs=src.crs,
            src_nodata=src.nodata,
            dst_transform=dst_transform,
            dst_crs="EPSG:4326",
            dst_nodata=_READ_NODATA,
            resampling=Resampling.nearest,
        )

    dst[dst == _READ_NODATA] = np.nan
    return dst


def _gdal_env():
    """Opciones de red para una lectura. No pisa un valor que no exista."""
    options = {
        "GDAL_NUM_THREADS": "1",
        "GDAL_HTTP_TIMEOUT": "45",
        "GDAL_HTTP_MAX_RETRY": "2",
    }
    for name in ("GDAL_HTTP_PROXY", "CURL_CA_BUNDLE"):
        value = os.environ.get(name)
        if value:
            options[name] = value
    return rasterio.Env(**options)


def _project_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _item_payload(stac_item: Any) -> Dict[str, Any]:
    if hasattr(stac_item, "to_dict"):
        return stac_item.to_dict()
    raise ValueError("La escena encontrada no se pudo preparar para la descarga.")


def _spawn_reader(payload: Dict[str, Any]) -> Tuple[Dict[str, np.ndarray], Dict[str, Any]]:
    """Corre la descarga en otro proceso para que un cierre de GDAL no tumbe la página."""
    root = _project_root()
    with tempfile.TemporaryDirectory(prefix="vigor_") as tmp:
        out = str(Path(tmp) / "out.npz")
        meta_path = str(Path(tmp) / "meta.json")
        message = dict(payload)
        message["out"] = out
        message["meta"] = meta_path
        env = os.environ.copy()
        env["VIGOR_IN_READER"] = "1"
        env["PYTHONPATH"] = root + os.pathsep + env.get("PYTHONPATH", "")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.run(
                [sys.executable, "-u", "-m", "src.data.read_worker"],
                input=json.dumps(message, default=str).encode("utf-8"),
                capture_output=True,
                cwd=root,
                env=env,
                timeout=240,
                creationflags=flags,
            )
        except subprocess.TimeoutExpired as err:
            raise RuntimeError(
                "La descarga del satélite tardó demasiado y se detuvo. La página sigue abierta."
            ) from err
        if proc.returncode != 0 or not os.path.exists(meta_path):
            detail = (proc.stderr or proc.stdout or b"").decode("utf-8", errors="replace").strip()
            tail = detail[-1500:] if detail else f"el lector terminó con código {proc.returncode}"
            raise RuntimeError("No se pudo descargar el satélite. " + tail)
        meta = json.loads(Path(meta_path).read_text(encoding="utf-8"))
        with np.load(out) as data:
            arrays = {key: np.array(data[key]) for key in data.files if key != "_empty"}
        return arrays, meta


def load_sentinel2_bands(
    stac_item: Any,
    polygon_geojson: Dict[str, Any],
    bands: List[str],
    resolution_deg: float = 0.0001
) -> Tuple[Dict[str, np.ndarray], List[List[float]], Dict[str, Any]]:
    """
    Descarga mediante streaming (HTTP range requests sobre Cloud-Optimized GeoTIFFs)
    ÚNICAMENTE los píxeles dentro del área de interés para las bandas solicitadas.

    Cada banda se lee en este mismo hilo. Varias descargas en paralelo cierran
    el proceso en Windows y el navegador pierde la conexión con Streamlit.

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
    dst_transform, rows, cols, bounds = _target_grid(minx, miny, maxx, maxy, resolution_deg)
    if os.environ.get("VIGOR_IN_READER") != "1":
        arrays, meta = _spawn_reader(
            {
                "op": "bands",
                "item": _item_payload(stac_item),
                "polygon": polygon_geojson,
                "bands": list(bands),
                "resolution_deg": resolution_deg,
            }
        )
        return arrays, meta["bounds"], {key: value for key, value in meta.items() if key != "bounds"}
    south, west = bounds[0]
    north, east = bounds[1]

    # 1. Una banda por vez. Sin pool de hilos.
    band_arrays: Dict[str, np.ndarray] = {}
    assets = getattr(stac_item, "assets", {})
    with _gdal_env():
        for band in bands:
            asset = assets.get(band) if hasattr(assets, "get") else None
            if asset is None:
                continue
            signed = planetary_computer.sign(asset)
            try:
                band_arrays[band] = _read_band_onto_grid(
                    signed.href, west, south, east, north, dst_transform, cols, rows
                )
            except RasterioIOError as err:
                raise ValueError(
                    f"No se pudo leer la banda {band}. Revisa la conexión e inténtalo de nuevo."
                ) from err

    # 2. Crear máscara vectorial para el polígono dibujado
    polygon_mask = rasterio.features.geometry_mask(
        [geom],
        out_shape=(rows, cols),
        transform=dst_transform,
        invert=True  # True para píxeles dentro del polígono
    )

    # 3. Procesar capa de clasificación de escena (SCL) si está presente
    # Clases de SCL: 3=sombras nubes, 8=nubes med prob, 9=nubes alta prob, 10=cirros, 11=nieve
    cloud_mask = np.zeros((rows, cols), dtype=bool)
    if "SCL" in band_arrays:
        scl_data = band_arrays["SCL"]
        finite = np.isfinite(scl_data)
        cloud_mask[finite] = np.isin(np.rint(scl_data[finite]), [3, 8, 9, 10, 11])

    # Máscara válida final: dentro del polígono Y sin nubes
    valid_mask = polygon_mask & (~cloud_mask)

    # 4. NaN fuera del cuartel o en nubes
    for arr in band_arrays.values():
        arr[~valid_mask] = np.nan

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
    if os.environ.get("VIGOR_IN_READER") != "1":
        arrays, meta = _spawn_reader(
            {
                "op": "visual",
                "item": _item_payload(stac_item),
                "polygon": polygon_geojson,
                "pad_fraction": pad_fraction,
            }
        )
        return arrays["rgb"], meta["bounds"]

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
    with _gdal_env(), rasterio.open(asset.href) as src:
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
