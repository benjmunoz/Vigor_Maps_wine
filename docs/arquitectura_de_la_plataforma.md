# Plataforma de Análisis de Vegetación para Viñedos y Frutales

Documento de diseño y arquitectura del sistema para la plataforma web interactiva de monitoreo agrícola. El sistema utiliza exclusivamente software de código abierto, enfocado en el cálculo dinámico del índice NDRE utilizando imágenes satelitales de Sentinel-2.

## 1. Stack Tecnológico (100% Código Abierto)

### Frontend (Interfaz y Mapeo)
*   **Framework Core:** React.js o Vue.js (para la construcción de la interfaz de usuario, paneles de control y gráficos).
*   **Motor de Mapas:** MapLibre GL JS o Leaflet (renderizado de mapas base y capas vectoriales/raster).
*   **Herramientas de Edición (Draw):** Mapbox Draw (compatible con MapLibre) o Leaflet-Geoman. Permite al agrónomo dibujar polígonos, líneas y puntos de muestreo directamente sobre el cultivo.
*   **Gráficos:** Chart.js o Recharts (para mostrar la evolución temporal del NDRE y estadísticas de los polígonos).

### Backend (Lógica de Negocio y Ciencia de Datos)
*   **Framework Core:** FastAPI (Python). Excelente rendimiento, soporte asíncrono y fácil integración con herramientas de datos espaciales.
*   **Consultas a la Nube:** `pystac-client` (para buscar imágenes Sentinel-2 disponibles en catálogos STAC públicos).
*   **Procesamiento Espacial:** 
    *   `rasterio` y `xarray`: Manejo de matrices raster.
    *   `geopandas` y `shapely`: Análisis vectorial y manipulación de las geometrías dibujadas por los usuarios.
    *   `rasterstats`: Extracción rápida de métricas zonales (Zonal Statistics).

### Servidor de Teselas (Renderizado al vuelo)
*   **Motor:** TiTiler. Un servidor dinámico de teselas construido sobre FastAPI. 
*   **Función:** Toma las bandas en crudo (COG) de Sentinel-2 desde la nube, calcula el NDRE al instante, aplica una paleta de colores y lo sirve al Frontend como un mapa navegable.

### Base de Datos
*   **Motor:** PostgreSQL.
*   **Extensión Espacial:** PostGIS. 
*   **Función:** Almacena los usuarios, la información de los predios, los polígonos dibujados (en formato geometría) y el historial de estadísticas de cada zona para comparaciones interanuales.

---

## 2. Fuentes de Datos y Variables Agronómicas

*   **Satélite:** Sentinel-2 (Agencia Espacial Europea - Copernicus).
*   **Nivel de Procesamiento:** L2A (Reflectancia de Superficie, con corrección atmosférica).
*   **Índice Principal:** NDRE (Normalized Difference Red Edge). Ideal para cultivos densos y perennes (viñedos y frutales) para evitar la saturación de follaje.
*   **Bandas Utilizadas:**
    *   Banda 8A o Banda 8 (NIR - Infrarrojo Cercano)
    *   Banda 5 o 6 (Red Edge - Borde Rojo)
    *   *Fórmula:* `NDRE = (NIR - Red Edge) / (NIR + Red Edge)`
*   **Resolución Espacial:** 20 metros / píxel (limitante de las bandas Red Edge en Sentinel-2).
*   **Frecuencia de Actualización:** Aproximadamente cada 5 días.

---

## 3. Arquitectura Cloud-Native (Flujo de Datos)

El sistema opera bajo un enfoque *Cloud-Native Geospatial*, evitando la descarga masiva de imágenes. Se leen únicamente los píxeles necesarios directamente desde repositorios públicos en la nube (ej. AWS Open Data o Microsoft Planetary Computer).

1.  **Repositorio STAC (Nube Pública)** --> Contiene metadatos y enlaces a las imágenes COG de Sentinel-2.
2.  **Backend (FastAPI)** --> Consulta el catálogo STAC basado en la ubicación del viñedo y la fecha solicitada.
3.  **Servidor de Teselas (TiTiler)** --> Lee los píxeles desde el COG, renderiza la capa NDRE y la envía al Frontend.
4.  **Base de Datos (PostGIS)** --> Almacena los polígonos dibujados por el usuario.
5.  **Motor de Estadísticas (Backend)** --> Cruza el polígono (PostGIS) con el raster (Nube), calcula el promedio y envía el JSON al Frontend.

---

## 4. Flujo de Trabajo del Usuario (Agrónomo/Productor)

1.  **Selección de Predio y Fecha:** El usuario inicia sesión, visualiza su mapa y selecciona un rango de fechas. El sistema busca (vía STAC) la imagen Sentinel-2 libre de nubes más reciente.
2.  **Visualización del NDRE:** TiTiler procesa las bandas B8A y B5/B6, mostrando un mapa de calor sobre el viñedo (ej. zonas rojas indican estrés, zonas verdes indican alto vigor).
3.  **Interacción y Demarcación:** Al notar una zona anómala (ej. posible falla en el riego), el usuario selecciona la herramienta de dibujo y traza un polígono alrededor del cuartel afectado.
4.  **Cálculo de Estadísticas (On-Demand):** El Frontend envía las coordenadas del polígono al Backend. La API utiliza `rasterstats` para devolver instantáneamente:
    *   NDRE Promedio de la zona.
    *   NDRE Mínimo y Máximo.
    *   Desviación Estándar (heterogeneidad del vigor).
    *   Superficie demarcada (hectáreas).
5.  **Registro y Seguimiento:** El usuario guarda el polígono con un nombre (ej. "Cuartel Sur - Falla Riego"). El sistema almacena la zona y permite generar una gráfica de evolución temporal, consultando el histórico de imágenes Sentinel-2 para ese mismo polígono a lo largo de la temporada.