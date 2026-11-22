"""
Módulo para el cálculo de índices de vegetación agronómicos.
Implementación en NumPy puro y código abierto, sin dependencias de Google Earth Engine.
"""

import numpy as np
from typing import Dict

def calculate_ndre(b8a: np.ndarray, b05: np.ndarray) -> np.ndarray:
    """
    Calcula el NDRE (Normalized Difference Red Edge).
    Índice óptimo para viñedos y frutales adultos con canopias densas,
    ya que no se satura a diferencia del NDVI tradicional.
    
    Fórmula: (B8A - B05) / (B8A + B05)
    - B8A: Infrarrojo Cercano Angosto (NIR Narrow, 20m)
    - B05: Borde Rojo 1 (Red Edge 1, 20m)
    """
    denominator = b8a + b05
    # Evitar división por cero
    with np.errstate(divide='ignore', invalid='ignore'):
        ndre = np.where(denominator > 0, (b8a - b05) / denominator, np.nan)
    return np.clip(ndre, -1.0, 1.0)

def calculate_ndvi(b08: np.ndarray, b04: np.ndarray) -> np.ndarray:
    """
    Calcula el NDVI (Normalized Difference Vegetation Index).
    Índice estándar de vigor y biomasa vegetal.
    
    Fórmula: (B08 - B04) / (B08 + B04)
    - B08: Infrarrojo Cercano (NIR, 10m)
    - B04: Rojo Visible (Red, 10m)
    """
    denominator = b08 + b04
    with np.errstate(divide='ignore', invalid='ignore'):
        ndvi = np.where(denominator > 0, (b08 - b04) / denominator, np.nan)
    return np.clip(ndvi, -1.0, 1.0)

def calculate_ndmi(nir: np.ndarray, swir: np.ndarray) -> np.ndarray:
    """
    Calcula el NDMI (Normalized Difference Moisture Index).
    Estima la humedad del dosel: los valores bajos indican estrés hídrico
    y los valores altos, mayor contenido de agua.

    Fórmula: (NIR - SWIR) / (NIR + SWIR)
    - NIR: Infrarrojo cercano, banda B08 de Sentinel-2 (10 m)
    - SWIR: Infrarrojo de onda corta, banda B11 de Sentinel-2 (20 m)
    """
    denominator = nir + swir
    with np.errstate(divide="ignore", invalid="ignore"):
        ndmi = np.where(denominator > 0, (nir - swir) / denominator, np.nan)
    ndmi = np.where(np.isfinite(nir) & np.isfinite(swir), ndmi, np.nan)
    return np.clip(ndmi, -1.0, 1.0)

def summarize_index(index_2d: np.ndarray) -> Dict[str, float]:
    """Resume un índice 2D ignorando NaN. Devuelve mean, stdDev, min, max y cv."""
    valid = index_2d[np.isfinite(index_2d)]
    if valid.size == 0:
        empty = float("nan")
        return {"mean": empty, "stdDev": empty, "min": empty, "max": empty, "cv": empty}
    mean_val = float(np.mean(valid))
    std_val = float(np.std(valid))
    cv_val = (std_val / mean_val * 100.0) if mean_val > 0 else 0.0
    return {
        "mean": mean_val,
        "stdDev": std_val,
        "min": float(np.min(valid)),
        "max": float(np.max(valid)),
        "cv": cv_val,
    }

def calculate_gndvi(b08: np.ndarray, b03: np.ndarray) -> np.ndarray:
    """
    Calcula el GNDVI (Green NDVI).
    Sensible a la concentración de clorofila y útil en viñas.
    
    Fórmula: (B08 - B03) / (B08 + B03)
    - B08: Infrarrojo Cercano (NIR, 10m)
    - B03: Verde Visible (Green, 10m)
    """
    denominator = b08 + b03
    with np.errstate(divide='ignore', invalid='ignore'):
        gndvi = np.where(denominator > 0, (b08 - b03) / denominator, np.nan)
    return np.clip(gndvi, -1.0, 1.0)

def compute_vegetation_index(band_arrays: Dict[str, np.ndarray], index_name: str = "NDRE") -> np.ndarray:
    """
    Calcula el índice solicitado a partir del diccionario de bandas de Sentinel-2.
    
    Args:
        band_arrays: Diccionario con arrays 2D {'B8A', 'B05', 'B08', 'B04', 'B03', ...}
        index_name: 'NDRE', 'NDVI', 'NDMI' o 'GNDVI'.
        
    Returns:
        Array 2D con los valores del índice y NaN en áreas fuera del polígono/nubes.
    """
    name = index_name.upper()
    if name == "NDRE":
        if "B8A" not in band_arrays or "B05" not in band_arrays:
            raise ValueError("Para calcular NDRE se requieren las bandas B8A y B05.")
        return calculate_ndre(band_arrays["B8A"], band_arrays["B05"])
    elif name == "NDVI":
        if "B08" not in band_arrays or "B04" not in band_arrays:
            raise ValueError("Para calcular NDVI se requieren las bandas B08 y B04.")
        return calculate_ndvi(band_arrays["B08"], band_arrays["B04"])
    elif name == "NDMI":
        if "B08" not in band_arrays or "B11" not in band_arrays:
            raise ValueError("Para calcular NDMI se requieren las bandas B08 y B11.")
        return calculate_ndmi(band_arrays["B08"], band_arrays["B11"])
    elif name == "GNDVI":
        if "B08" not in band_arrays or "B03" not in band_arrays:
            raise ValueError("Para calcular GNDVI se requieren las bandas B08 y B03.")
        return calculate_gndvi(band_arrays["B08"], band_arrays["B03"])
    else:
        raise ValueError(
            f"Índice no soportado: {index_name}. Opciones: 'NDRE', 'NDVI', 'NDMI', 'GNDVI'."
        )
