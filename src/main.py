"""
Script de ejecución por consola para zonificación de viñedos y frutales.
Utiliza 100% Código Abierto con Sentinel-2 y catálogos STAC (Sin Google Earth Engine).
"""

import sys
import os
from datetime import datetime, timedelta

# Asegurar codificación UTF-8 en consola de Windows
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

# Asegurar que reconozca los módulos locales
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.data.stac_loader import search_sentinel2_scenes, load_sentinel2_bands
from src.processing.indices import compute_vegetation_index
from src.processing.clustering import apply_kmeans_clustering, calculate_zonal_surface

def procesar_vinedo_consola():
    print("=" * 60)
    print(" Viticultura de Precisión — Procesamiento con Sentinel-2 Open-Source")
    print("=" * 60)

    # 1. Geometría de ejemplo (Chile Central)
    cuartel_geojson = {
        "type": "Polygon",
        "coordinates": [[
            [-70.6120, -33.9210],
            [-70.6120, -33.9180],
            [-70.6080, -33.9180],
            [-70.6080, -33.9210],
            [-70.6120, -33.9210]
        ]]
    }

    # 2. Definir rango de fechas (últimos 60 días de la temporada estival)
    fecha_fin = "2024-02-28"
    fecha_inicio = "2024-01-01"

    print(f"\n1. Buscando escenas Sentinel-2 L2A libres de nubes ({fecha_inicio} a {fecha_fin})...")
    escenas = search_sentinel2_scenes(cuartel_geojson, fecha_inicio, fecha_fin, max_cloud_cover=15, limit=5)
    
    if not escenas:
        print("❌ No se encontraron imágenes con menos de 15% de nubes en este período.")
        return

    escena_elegida = escenas[0]
    print(f"✅ Escena seleccionada: {escena_elegida.id}")
    print(f"   Fecha de captura: {escena_elegida.datetime.strftime('%Y-%m-%d %H:%M')}")
    print(f"   Nubosidad de escena: {escena_elegida.properties.get('eo:cloud_cover', 0):.1f}%")

    # 3. Descarga de bandas requeridas para NDRE (B8A y B05) y SCL
    print("\n2. Descargando píxeles del cuartel mediante streaming COG...")
    band_arrays, bounds, meta = load_sentinel2_bands(
        escena_elegida,
        cuartel_geojson,
        bands=["B8A", "B05", "SCL"]
    )
    print(f"✅ Descarga completada: {meta['valid_pixels']} píxeles dentro del cuartel.")

    # 4. Cálculo del índice NDRE
    print("\n3. Calculando índice NDRE (Normalized Difference Red Edge)...")
    ndre = compute_vegetation_index(band_arrays, index_name="NDRE")

    # 5. Zonificación K-Means (3 zonas)
    num_zonas = 3
    print(f"\n4. Ejecutando algoritmo de Zonificación (K-Means con {num_zonas} zonas)...")
    cluster_map, cluster_means, stats = apply_kmeans_clustering(ndre, num_clusters=num_zonas, smooth=True)
    superficies = calculate_zonal_surface(cluster_map, cuartel_geojson, num_clusters=num_zonas)

    # 6. Mostrar Resultados
    print("\n" + "=" * 50)
    print("               RESULTADOS DEL ANÁLISIS")
    print("=" * 50)
    print(f"Índice analizado: NDRE")
    print(f"Promedio general:     {stats['mean']:.4f}")
    print(f"Desviación Estándar:  {stats['stdDev']:.4f}")
    print(f"Mínimo:               {stats['min']:.4f}")
    print(f"Máximo:               {stats['max']:.4f}")
    print(f"Coef. Variación (CV): {stats['cv']:.1f}%")

    print("\nSuperficie por Zona de Manejo:")
    etiquetas = {0: "🔴 Vigor Bajo ", 1: "🟡 Vigor Medio", 2: "🟢 Vigor Alto "}
    for z in range(num_zonas):
        ha = superficies.get(z, 0.0)
        prom = cluster_means.get(z, 0.0)
        tag = etiquetas.get(z, f"Zona {z}")
        print(f"  {tag} : {ha:5.2f} ha  (NDRE promedio: {prom:.4f})")

    print("\n" + "=" * 50)
    print("¡Procesamiento finalizado con éxito sin Google Earth Engine!")

if __name__ == "__main__":
    procesar_vinedo_consola()
