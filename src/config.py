"""
Configuraciones generales de la plataforma de viticultura y frutales.
100% Código Abierto.
"""

import os

# Catálogos STAC públicos y abiertos para imágenes Sentinel-2 L2A
STAC_PLANETARY_COMPUTER = "https://planetarycomputer.microsoft.com/api/stac/v1"
STAC_EARTH_SEARCH_AWS = "https://earth-search.aws.element84.com/v1"

# Colección estándar de Sentinel-2 L2A (Reflectancia de superficie con corrección atmosférica)
SENTINEL2_COLLECTION = "sentinel-2-l2a"

# Resolución por defecto (~10 metros en grados geográficos)
DEFAULT_RESOLUTION_DEG = 0.0001

# Coordenadas por defecto (Chile Central)
DEFAULT_LAT = -33.92
DEFAULT_LNG = -70.61
DEFAULT_ZOOM = 14
