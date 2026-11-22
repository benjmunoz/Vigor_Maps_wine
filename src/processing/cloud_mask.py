"""
Módulo para el tratamiento de nubes y sombras en Sentinel-2 L2A
usando la banda de clasificación de escena SCL (Scene Classification Layer).
100% Código Abierto.
"""

import numpy as np

# Definición de clases SCL de Sentinel-2 L2A (Sen2Cor)
SCL_NO_DATA = 0
SCL_SATURATED = 1
SCL_DARK_FEATURE = 2
SCL_CLOUD_SHADOW = 3
SCL_VEGETATION = 4
SCL_NOT_VEGETATED = 5
SCL_WATER = 6
SCL_UNCLASSIFIED = 7
SCL_CLOUD_MEDIUM_PROB = 8
SCL_CLOUD_HIGH_PROB = 9
SCL_THIN_CIRRUS = 10
SCL_SNOW = 11

def create_cloud_mask(scl_array: np.ndarray) -> np.ndarray:
    """
    Retorna una máscara booleana donde True indica presencia de nube o sombra.
    """
    # Nubes (8, 9), Cirros (10), Sombras de nubes (3) y Nieve (11)
    mask = np.isin(scl_array, [SCL_CLOUD_SHADOW, SCL_CLOUD_MEDIUM_PROB, SCL_CLOUD_HIGH_PROB, SCL_THIN_CIRRUS, SCL_SNOW])
    return mask

def filter_clear_pixels(data_array: np.ndarray, scl_array: np.ndarray) -> np.ndarray:
    """
    Aplica la máscara de nubes sobre un array de datos, asignando NaN a los píxeles nublados.
    """
    cloudy = create_cloud_mask(scl_array)
    clean_data = data_array.astype(np.float32).copy()
    clean_data[cloudy] = np.nan
    return clean_data
