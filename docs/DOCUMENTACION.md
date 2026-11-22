# 🍇 Viticultura de Precisión — Documentación Técnica del Proyecto (Open-Source)

## Índice

1. [Descripción General](#1-descripción-general)
2. [Arquitectura del Proyecto](#2-arquitectura-del-proyecto)
3. [Requisitos Previos e Instalación](#3-requisitos-previos-e-instalación)
4. [Guía de Uso para Usuarios Finales](#4-guía-de-uso-para-usuarios-finales)
5. [Documentación de Módulos (Código Fuente)](#5-documentación-de-módulos-código-fuente)
   - [5.1 src/data/stac_loader.py — Consultas y Descarga COG](#51-srcdatastac_loaderpy--consultas-y-descarga-cog)
   - [5.2 src/processing/indices.py — NDRE, GNDVI, NDVI](#52-srcprocessingindicespy--ndre-gndvi-ndvi)
   - [5.3 src/processing/clustering.py — K-Means y Prescripción](#53-srcprocessingclusteringpy--k-means-y-prescripción)
   - [5.4 src/processing/visualization.py — Renderizado Raster](#54-srcprocessingvisualizationpy--renderizado-raster)
   - [5.5 src/storage/field_storage.py — Persistencia de Cuarteles](#55-srcstoragefield_storagepy--persistencia-de-cuarteles)
   - [5.6 src/utils/geo_helpers.py — Geocodificación y Búsqueda](#56-srcutilsgeo_helperspy--geocodificación-y-búsqueda)
   - [5.7 src/app.py — Interfaz Gráfica (Streamlit)](#57-srcapppy--interfaz-gráfica-streamlit)
6. [Glosario Agronómico y Métricas](#6-glosario-agronómico-y-métricas)

---

## 1. Descripción General

Esta plataforma es una **herramienta interactiva de viticultura de precisión** que permite a agrónomos, viticultores y administradores de campo analizar el vigor vegetativo y la variabilidad interna de sus cuarteles utilizando imágenes satelitales **Sentinel-2 L2A**.

A diferencia de las versiones previas basadas en Google Earth Engine, esta implementación opera bajo un estándar **100% Código Abierto (Cloud-Native Geospatial)**:
* **Sin Google Earth Engine**: Cero proyectos de Google Cloud, sin tokens OAuth que expiren ni necesidad de tarjetas de crédito.
* **Acceso Satelital Abierto (STAC)**: Lectura directa de catálogos abiertos de la Agencia Espacial Europea (Copernicus) en Microsoft Planetary Computer y AWS.
* **Descarga Inteligente (COG)**: Solo se transfieren los píxeles del cuartel analizado (pocos kilobytes en segundos), sin descargar escenas completas de 800 MB.
* **Índice NDRE como estándar**: Utiliza las bandas Red Edge de Sentinel-2 para evitar la saturación de follaje en viñedos y frutales adultos.

---

## 2. Arquitectura del Proyecto

```
gee_project/
├── data/
│   ├── saved_fields.json         # Cuarteles guardados por el usuario
│   ├── processed/                # Salidas y reportes
│   └── raw/                      # Entradas vectoriales opcionales
├── docs/
│   ├── arquitectura_de_la_plataforma.md # Especificación SaaS original
│   └── DOCUMENTACION.md          # Esta documentación técnica
├── src/
│   ├── data/
│   │   ├── __init__.py
│   │   └── stac_loader.py        # Búsqueda STAC y lectura COG vía odc-stac
│   ├── processing/
│   │   ├── __init__.py
│   │   ├── indices.py            # NDRE, GNDVI, NDVI en NumPy puro
│   │   ├── clustering.py         # K-Means (scikit-learn) y áreas geodésicas
│   │   ├── cloud_mask.py         # Filtro de nubes por capa SCL
│   │   └── visualization.py      # Generador de capas raster PNG transparentes
│   ├── storage/
│   │   ├── __init__.py
│   │   └── field_storage.py      # Persistencia de cuarteles en JSON
│   ├── utils/
│   │   ├── __init__.py
│   │   └── geo_helpers.py        # Búsqueda de localidades (Nominatim)
│   ├── __init__.py
│   ├── app.py                    # Interfaz web interactiva (Streamlit + Folium)
│   ├── config.py                 # Parámetros y constantes del sistema
│   └── main.py                   # Script de ejecución por consola
├── venv/                         # Entorno virtual de Python
├── iniciar_herramienta.bat       # Lanzador con doble clic para usuarios finales
├── README.md
└── requirements.txt              # Dependencias 100% código abierto
```

---

## 3. Requisitos Previos e Instalación

* **Sistema Operativo:** Windows 10/11, Linux o macOS.
* **Python:** 3.10, 3.11 o 3.12.
* **Conexión a Internet:** Para consultar el catálogo STAC y descargar mapas base.

### Instalación de dependencias:
```bash
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

---

## 4. Guía de Uso para Usuarios Finales

1. Haz doble clic en **`iniciar_herramienta.bat`**.
2. Tu navegador web se abrirá automáticamente en `http://localhost:8501`.
3. **Seleccionar o Dibujar Cuartel**:
   - En el menú lateral puedes elegir un cuartel guardado ("Viña Ejemplo...") o seleccionar "Dibujar nuevo polígono en el mapa".
   - Si no sabes las coordenadas, usa el buscador para escribir el nombre de tu comuna o valle (ej. *Curicó*, *Colchagua*, *Mendoza*).
   - Con la herramienta de polígono **⬟** puedes trazar el límite exacto del cuartel.
4. **Configurar el Análisis**:
   - Índice: **NDRE** (recomendado para viñedos densos).
   - Rango de fechas (ej. últimos 60 días).
   - Cantidad de zonas de manejo (2 a 5).
5. **Calcular**:
   - Haz clic en **"🛰️ Analizar Vigor Satelital"**.
   - En 5 segundos obtendrás estadísticas de variabilidad (CV %), hectáreas por zona de manejo y los dos mapas interactivos georreferenciados.
6. **Guardar Cuartel**:
   - En el panel derecho escribe un nombre (ej. "Cuartel 3 - Malbec") y presiona "Guardar en Mis Cuarteles". Quedará guardado permanentemente para futuras visitas.

---

## 5. Glosario Agronómico y Métricas

* **NDRE (Normalized Difference Red Edge):** `(B8A - B05) / (B8A + B05)`. Mide el contenido de clorofila y actividad fotosintética sin saturarse en canopias densas.
* **Coeficiente de Variación (CV):** Relación entre la desviación estándar y el promedio (`CV = std / mean * 100`).
  - **< 12% (🟢 Homogéneo):** Manejo uniforme recomendado.
  - **12% - 22% (🟡 Moderado):** Evaluar riego diferenciado en zonas bajas.
  - **> 22% (🔴 Alto):** Requiere manejo de precisión diferenciado obligatorio.
* **Zonas K-Means:** División objetiva del cuartel en sectores con requerimientos nutricionales e hídricos similares.
