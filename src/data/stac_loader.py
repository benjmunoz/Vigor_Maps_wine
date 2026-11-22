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
from urllib.parse import urlencode

import requests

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
from rasterio.io import MemoryFile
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
DATA_API_BBOX = "https://planetarycomputer.microsoft.com/api/data/v1/item/bbox"
_READER_EXIT = {
    3221226505: (
        "Windows cerró la descarga del satélite (código 3221226505) "
        "antes de escribir el motivo."
    ),
}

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
            tail = detail[-1500:] if detail else _READER_EXIT.get(
                proc.returncode, f"el lector terminó con código {proc.returncode}"
            )
            raise RuntimeError("No se pudo descargar el satélite. " + tail)
        meta = json.loads(Path(meta_path).read_text(encoding="utf-8"))
        with np.load(out) as data:
            arrays = {key: np.array(data[key]) for key in data.files if key != "_empty"}
        return arrays, meta


def _collection_id(stac_item: Any) -> str:
    return getattr(stac_item, "collection_id", None) or "sentinel-2-l2a"


def _assets_present(stac_item: Any, bands: List[str]) -> List[str]:
    assets = getattr(stac_item, "assets", {}) or {}
    if not assets:
        return list(bands)
    return [band for band in bands if band in assets]


def _crop_tiff_url(
    collection: str,
    item_id: str,
    assets: List[str],
    west: float,
    south: float,
    east: float,
    north: float,
    width: int,
    height: int,
) -> str:
    """Arma la dirección del recorte. La baja requests, no GDAL."""
    box = f"{west:.7f},{south:.7f},{east:.7f},{north:.7f}"
    params = [("collection", collection), ("item", item_id)]
    params.extend(("assets", name) for name in assets)
    params.extend([("nodata", "0"), ("resampling", "nearest"), ("return_mask", "false")])
    return f"{DATA_API_BBOX}/{box}/{int(width)}x{int(height)}.tif?{urlencode(params)}"


def _download_crop(
    collection: str,
    item_id: str,
    assets: List[str],
    west: float,
    south: float,
    east: float,
    north: float,
    width: int,
    height: int,
) -> Tuple[np.ndarray, Any, List[List[float]]]:
    """Baja el recorte con la red de Windows y lo abre como archivo local."""
    if not assets:
        raise ValueError("La escena no incluye las bandas pedidas.")
    url = _crop_tiff_url(collection, item_id, assets, west, south, east, north, width, height)
    verify = os.environ.get("REQUESTS_CA_BUNDLE") or True
    try:
        response = requests.get(url, timeout=(20, 120), verify=verify)
    except requests.RequestException as err:
        raise ValueError(
            "No se pudo conectar con el servicio de imágenes. Revisa la red de la empresa."
        ) from err
    if response.status_code != 200 or not response.content.startswith((b"II", b"MM")):
        raise ValueError(f"El servicio de imágenes respondió {response.status_code}.")
    with MemoryFile(response.content) as mem:
        with mem.open() as src:
            data = src.read()
            transform = src.transform
            bounds = [
                [float(src.bounds.bottom), float(src.bounds.left)],
                [float(src.bounds.top), float(src.bounds.right)],
            ]
    return data, transform, bounds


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
    present = _assets_present(stac_item, bands)
    data, dst_transform, bounds = _download_crop(
        _collection_id(stac_item),
        stac_item.id,
        present,
        west,
        south,
        east,
        north,
        cols,
        rows,
    )
    if data.shape[0] < len(present):
        raise ValueError("La escena no trajo todas las bandas pedidas.")
    rows, cols = data.shape[1], data.shape[2]
    band_arrays = {
        name: data[index].astype(np.float32) for index, name in enumerate(present)
    }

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
    width = min(800, max(1, int(math.ceil((east - west) / 0.0001 - 1e-9))))
    height = min(800, max(1, int(math.ceil((north - south) / 0.0001 - 1e-9))))
    data, _transform, bounds = _download_crop(
        _collection_id(stac_item),
        stac_item.id,
        ["visual"],
        west,
        south,
        east,
        north,
        width,
        height,
    )
    if data.shape[0] < 3:
        raise ValueError("La vista satelital de la fecha no trae los tres colores.")
    rgb = np.moveaxis(data[:3], 0, -1)
    if rgb.dtype != np.uint8:
        rgb = visual_array_to_rgb(rgb)
    return np.ascontiguousarray(rgb), bounds
