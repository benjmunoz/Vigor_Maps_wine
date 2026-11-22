"""
Módulo para la zonificación de vigor y prescripción agronómica.
Implementación en scikit-learn y SciPy (100% Código Abierto).
Reemplaza la dependencia de Google Earth Engine (Weka K-Means y focalMode).
"""

import numpy as np
from sklearn.cluster import KMeans
from scipy.ndimage import median_filter
from pyproj import Geod
from shapely.geometry import shape
from typing import Dict, Any, Tuple, Optional

def apply_kmeans_clustering(
    index_2d: np.ndarray,
    num_clusters: int = 3,
    smooth: bool = True
) -> Tuple[np.ndarray, Dict[int, float], Dict[str, float]]:
    """
    Aplica K-Means sobre una matriz 2D de índice de vegetación
    y reordena los clusters de menor a mayor vigor:
      - Zona 0: Vigor más bajo (🔴 Rojo)
      - Zona 1: Vigor medio (🟡 Amarillo)
      - Zona 2: Vigor más alto (🟢 Verde)
      
    Args:
        index_2d: Array 2D con los valores del índice (contiene NaN fuera del cuartel).
        num_clusters: Cantidad de zonas deseadas (ej. 3).
        smooth: Si True, aplica un filtro de suavizado espacial para crear zonas agronómicamente continuas.
        
    Returns:
        Tuple:
            - cluster_map: Array 2D con valores enteros [0, num_clusters-1] y NaN fuera del cuartel.
            - cluster_means: Diccionario con el valor promedio del índice en cada zona {0: mean0, ...}.
            - index_stats: Estadísticas globales (mean, stdDev, min, max, cv).
    """
    # 1. Identificar píxeles válidos dentro del polígono
    valid_mask = ~np.isnan(index_2d)
    valid_pixels = index_2d[valid_mask]
    
    if len(valid_pixels) < num_clusters:
        raise ValueError("No hay suficientes píxeles válidos dentro del polígono para realizar la zonificación.")

    # 2. Estadísticas globales del índice
    mean_val = float(np.mean(valid_pixels))
    std_val = float(np.std(valid_pixels))
    min_val = float(np.min(valid_pixels))
    max_val = float(np.max(valid_pixels))
    cv_val = (std_val / mean_val * 100.0) if mean_val > 0 else 0.0

    index_stats = {
        "mean": mean_val,
        "stdDev": std_val,
        "min": min_val,
        "max": max_val,
        "cv": cv_val
    }

    # 3. Ajustar K-Means con scikit-learn
    X = valid_pixels.reshape(-1, 1)
    kmeans = KMeans(n_clusters=num_clusters, random_state=42, n_init='auto')
    raw_labels = kmeans.fit_predict(X)

    # 4. Reordenar los clusters para que 0 sea el más bajo y (num_clusters-1) el más alto
    centers = kmeans.cluster_centers_.flatten()
    sorted_order = np.argsort(centers)  # Índices ordenados de menor a mayor centroide
    
    label_remap = {old_id: new_id for new_id, old_id in enumerate(sorted_order)}
    sorted_labels = np.array([label_remap[lbl] for lbl in raw_labels], dtype=np.int32)

    # 5. Reconstruir la matriz 2D
    cluster_map = np.full(index_2d.shape, np.nan, dtype=np.float32)
    cluster_map[valid_mask] = sorted_labels

    # 6. Suavizado espacial (equivalente al focalMode de GEE) para eliminar píxeles aislados
    if smooth:
        # Rellenar temporalmente los NaNs para no alterar el borde en el filtro
        filled = np.where(valid_mask, cluster_map, -1)
        smoothed = median_filter(filled, size=3)
        cluster_map = np.where(valid_mask, smoothed, np.nan)

    # 7. Calcular promedio final de vigor por zona
    cluster_means = {}
    for zone_id in range(num_clusters):
        zone_pixels = index_2d[cluster_map == zone_id]
        if len(zone_pixels) > 0:
            cluster_means[zone_id] = float(np.mean(zone_pixels))
        else:
            cluster_means[zone_id] = float(centers[sorted_order[zone_id]])

    return cluster_map, cluster_means, index_stats

ZONE_THRESHOLDS = {
    "NDVI": (0.45, 0.65),
    "NDRE": (0.25, 0.40),
    "NDMI": (0.10, 0.25),
}


def classify_index_zones(
    index_2d: np.ndarray,
    index_name: str,
) -> Tuple[np.ndarray, Dict[int, Optional[float]], Dict[str, float]]:
    """
    Parte el índice en tres clases fijas:
      0 bajo / menor humedad, 1 medio, 2 alto / mayor humedad.
    El límite inferior entra en la clase media y el superior también.
    """
    if index_name not in ZONE_THRESHOLDS:
        raise ValueError(f"No hay umbrales definidos para {index_name}.")
    low, high = ZONE_THRESHOLDS[index_name]

    valid_mask = ~np.isnan(index_2d)
    valid_pixels = index_2d[valid_mask]
    if valid_pixels.size == 0:
        raise ValueError("No hay píxeles válidos dentro del polígono para clasificar el índice.")

    mean_val = float(np.mean(valid_pixels))
    std_val = float(np.std(valid_pixels))
    index_stats = {
        "mean": mean_val,
        "stdDev": std_val,
        "min": float(np.min(valid_pixels)),
        "max": float(np.max(valid_pixels)),
        "cv": (std_val / mean_val * 100.0) if mean_val > 0 else 0.0,
    }

    cluster_map = np.full(index_2d.shape, np.nan, dtype=np.float32)
    cluster_map[valid_mask & (index_2d < low)] = 0
    cluster_map[valid_mask & (index_2d >= low) & (index_2d <= high)] = 1
    cluster_map[valid_mask & (index_2d > high)] = 2

    cluster_means: Dict[int, Optional[float]] = {}
    for zone_id in range(3):
        zone_pixels = index_2d[cluster_map == zone_id]
        cluster_means[zone_id] = float(np.mean(zone_pixels)) if zone_pixels.size else None

    return cluster_map, cluster_means, index_stats


def zonal_areas_from_map(
    cluster_map: np.ndarray,
    total_hectares: float,
    num_clusters: int = 3,
) -> Dict[int, float]:
    """Reparte la superficie del polígono según la fracción de píxeles de cada clase."""
    valid_count = int(np.sum(~np.isnan(cluster_map)))
    zonal_areas = {}
    for zone_id in range(num_clusters):
        if valid_count == 0:
            zonal_areas[zone_id] = 0.0
            continue
        count = int(np.sum(cluster_map == zone_id))
        zonal_areas[zone_id] = round(total_hectares * count / valid_count, 2)
    return zonal_areas


def polygon_area_hectares(polygon_geojson: Dict[str, Any]) -> float:
    """Superficie geodésica del polígono en hectáreas (elipsoide WGS84)."""
    geom = shape(polygon_geojson)
    geod = Geod(ellps="WGS84")
    area_m2, _ = geod.geometry_area_perimeter(geom)
    return abs(area_m2) / 10000.0


def calculate_zonal_surface(
    cluster_map: np.ndarray,
    polygon_geojson: Dict[str, Any],
    num_clusters: int = 3
) -> Dict[int, float]:
    """
    Calcula la superficie exacta en hectáreas de cada zona de manejo,
    utilizando el elipsoide geodésico WGS84 para máxima precisión real.
    
    Args:
        cluster_map: Array 2D con los IDs de cada cluster y NaN en el fondo.
        polygon_geojson: Diccionario GeoJSON de la geometría dibujada.
        num_clusters: Cantidad de clusters.
        
    Returns:
        Diccionario {zone_id: hectareas}
    """
    return zonal_areas_from_map(
        cluster_map,
        polygon_area_hectares(polygon_geojson),
        num_clusters=num_clusters,
    )
