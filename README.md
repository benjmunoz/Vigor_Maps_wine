# Guía de instalación y uso

Plataforma de análisis de vigor para viñedos y frutales.

Este documento explica cómo instalar el programa en un computador con Windows y cómo usarlo. No hace falta saber programar. El programa se abre en el navegador de ese mismo computador y los cuarteles que se guardan quedan en esa copia.

---

## 1. Qué hace el programa

El programa mira un cuartel desde el satélite Sentinel-2 y muestra, para una fecha, tres cosas a la vez:

- el **vigor** del cultivo (NDVI o NDRE);
- la **foto satelital** de esa fecha;
- la **humedad del dosel** (NDMI), como una lectura de estrés hídrico.

También parte el cuartel en zonas de manejo y calcula cuántas hectáreas tiene cada zona.

Las imágenes son públicas. No hay que crear una cuenta, ni pagar, ni usar Google Earth Engine. El computador necesita internet en el momento del análisis, porque la imagen se descarga entonces. Solo se bajan los píxeles del cuartel dibujado, no la escena completa.

Cada píxel mide unos 10 metros. La foto del cuartel se ve menos nítida que el mapa de fondo, que es otra imagen, más detallada, y solo sirve para ubicarse y dibujar.

---

## 2. Qué se necesita

- Windows 10 u 11, de 64 bits.
- Conexión a internet.
- Unos 2 GB libres en el disco. La primera instalación descarga las librerías del programa.
- Python 3.12, solo la primera vez. Los pasos de abajo indican cómo instalarlo.

El programa corre en el computador donde se instaló. Otro computador necesita su propia copia. Lo que se guarda en uno no aparece en el otro.

---

## 3. Instalación

La instalación se hace una vez. Después, el programa se abre con un doble clic.

### 3.1. Instalar Python

1. Entra a [https://www.python.org/downloads/windows/](https://www.python.org/downloads/windows/).
2. Descarga el instalador **Windows installer (64-bit)** de Python 3.12.
3. Ábrelo. En la primera pantalla marca **Add python.exe to PATH**.
4. Pulsa **Install Now** y espera a que termine.

### 3.2. Instalar el programa

1. Obtén la carpeta del proyecto de una de estas dos formas:
   - Con Git, abre una terminal y ejecuta `git clone https://github.com/benjmunoz/Vigor_Maps_wine.git`. Se crea la carpeta `Vigor_Maps_wine`.
   - Sin Git, abre el repositorio en GitHub, pulsa **Code**, luego **Download ZIP** y descomprime el archivo.
   Puede quedar en el Escritorio o en Documentos. Usa la carpeta completa; no muevas solo algunos archivos sueltos.
2. Abre esa carpeta.
3. Haz clic en la barra de dirección del Explorador de archivos, escribe `cmd` y pulsa Enter. Se abre una ventana negra ya situada en la carpeta.
4. Copia estas dos líneas, una cada vez, y pulsa Enter después de cada una:

```bat
py -3.12 -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt
```

La segunda línea puede tardar varios minutos. Está terminada cuando vuelve a aparecer el cursor y no hay un mensaje de error en rojo.

Si `py -3.12` no es reconocido, cierra la ventana, vuelve a instalar Python con **Add python.exe to PATH** marcado y repite este paso. También puedes probar `python -m venv venv` en lugar de la primera línea.

### 3.3. Abrir el programa

Haz doble clic en **`iniciar_herramienta.bat`**, dentro de la carpeta del proyecto.

Ocurren dos cosas:

1. Se queda abierta una ventana negra. Esa ventana es el programa. Mientras la uses, no la cierres.
2. Se abre el navegador en `http://localhost:8501` con la plataforma.

Si el navegador no se abre solo, escribe esa dirección en Chrome, Edge o Firefox.

### 3.4. Cerrar el programa

Cierra la ventana negra, o haz clic en ella y pulsa `Ctrl + C`. Al cerrarla, la página del navegador deja de responder. Cerrar solo el navegador no detiene el programa.

La próxima vez basta con el doble clic en `iniciar_herramienta.bat`. No hay que volver a instalar.

### 3.5. Si algo falla al abrir

- El mensaje dice que no encuentra `venv\Scripts\python.exe`: la instalación del apartado 3.2 no se hizo, o la carpeta `venv` se borró. Repite esas dos líneas.
- La página no carga: confirma que la ventana negra sigue abierta y que la dirección es `http://localhost:8501`.
- Windows pide permiso de red la primera vez: acéptalo. El programa atiende solo a este computador.

---

## 4. Cómo se usa

La pantalla tiene un panel a la izquierda y el mapa al centro. El orden de trabajo es: encontrar el predio, marcar el cuartel, elegir las fechas y pulsar el botón de análisis.

### 4.1. Encontrar el predio

En el panel izquierdo, en **1. Localización del Predio**:

- **Nombre o localidad.** Escribe una comuna, un valle o una ciudad, por ejemplo `Curicó` o `Colchagua`, y pulsa **Buscar en el mapa**. El mapa se centra ahí. Si hay varios resultados, elige uno en **Otras coincidencias** y pulsa **Centrar esta coincidencia**.
- **Coordenadas.** El orden es latitud y después longitud. Ejemplo: `-34.9828, -71.2394`. También se pueden escribir en las dos casillas separadas. Pulsa **Ir a estas coordenadas**.

Un punto rojo marca el lugar buscado. Ese punto no es el cuartel: solo indica dónde quedó centrado el mapa.

Arriba del mapa puedes cambiar la **altura** y el **ancho** (`Amplio` o `Ancho completo`) para dibujar con más detalle. El botón de capas del mapa cambia entre imagen satelital y mapa de calles.

### 4.2. Marcar el cuartel

En **Cuartel a Analizar** hay dos caminos:

- Elegir un cuartel ya guardado. El programa trae uno de ejemplo, **Viña Ejemplo - Cuartel Principal (Chile Central)**. Al elegirlo, el mapa se centra en ese polígono.
- Dejar **Dibujar nuevo polígono en el mapa** y trazar el límite sobre el mapa.

Para trazar:

1. En la barra de dibujo del mapa usa el polígono o el rectángulo.
2. Haz clic en cada esquina del cuartel. Con el polígono, cierra la figura en el primer punto.
3. El recuadro **Estado del Cuartel**, a la derecha, pasa a decir que el polígono está listo.

La papelera del mapa, o el botón **Quitar polígono del mapa**, borra el polígono activo. El análisis usa solo ese polígono.

Para conservarlo, abre **Guardar este cuartel**, escribe un nombre (por ejemplo `Cuartel 3 - Carmenere`) y pulsa **Guardar en Mis Cuarteles**. Queda en la lista de este computador. **Eliminar cuartel guardado** lo saca de esa lista.

Los cuarteles se escriben en el archivo `data\saved_fields.json`, dentro de la carpeta del programa. Copiar ese archivo guarda una copia de los cuarteles.

### 4.3. Elegir el análisis

En **2. Parámetros del Análisis**:

| Control | Qué hace | Valor inicial |
| --- | --- | --- |
| Fecha Inicio y Fecha Fin | Periodo en el que se busca una imagen. El programa usa la imagen más reciente del periodo que cumpla el límite de nubes. | 1 de enero de 2024 a 1 de marzo de 2024 |
| Nubosidad máxima de escena | Rechaza imágenes cuya nube, en toda la escena, supere este porcentaje. | 15 % |
| Zonas de manejo | En cuántas zonas se divide el vigor del cuartel. Puede ser de 2 a 5. | 3 |

La fecha de inicio tiene que ser anterior a la fecha de fin. Para un predio real, ajusta el periodo a la temporada que quieres ver. Si en esas fechas no hay una imagen suficientemente despejada, alarga el periodo o sube un poco la nubosidad máxima.

Pulsa **Analizar mapas del cuartel**.

Si no hay un polígono, el programa avisa y no continúa. Durante el análisis la página muestra el avance: busca la imagen, descarga el recorte del cuartel y calcula los índices. Hace falta internet en ese momento.

### 4.4. Leer el resultado

Al terminar aparece la fecha de la imagen, la nubosidad de la escena y la cantidad de píxeles usados. Los píxeles con nube o sombra dentro del cuartel no entran en las cifras.

Tres mapas quedan lado a lado:

| Mapa | Lectura |
| --- | --- |
| NDVI o NDRE | Rojo: vigor bajo. Verde: vigor alto. |
| Vista satelital | La foto Sentinel-2 de esa fecha, sin escala de colores. |
| NDMI | Rojo: estrés hídrico. Azul: más humedad en el dosel. |

**NDVI** resume el vigor general. **NDRE** usa el borde rojo y se satura menos cuando el follaje es denso, por eso suele convenir en viñedos y frutales adultos. Cambiar entre NDVI y NDRE no vuelve a descargar la imagen.

Debajo del NDMI, el programa traduce el promedio:

- menor que 0,10: estrés hídrico marcado;
- de 0,10 a 0,25: humedad intermedia;
- mayor que 0,25: humedad adecuada en el dosel.

**Descargar estos mapas en PDF** guarda los tres mapas, con el nombre del cuartel y la fecha de la imagen.

Las **estadísticas** corresponden al índice de vigor elegido:

- **Promedio, mínimo y máximo:** el valor del índice dentro del cuartel.
- **Desviación estándar:** cuánto se alejan los píxeles de ese promedio.
- **Coeficiente de variación (CV):** la desviación estándar partida por el promedio, en porcentaje. Resume qué tan parejo está el cuartel.
  - Menos de 12 %: cuartel homogéneo. Cabe un manejo parejo.
  - De 12 % a 22 %: variabilidad moderada.
  - Más de 22 %: variabilidad alta. Conviene revisar riego o fertilización por zonas.

**Superficie por zona de prescripción** muestra las hectáreas de cada zona y el vigor promedio de esa zona. La zona 0 es la de vigor más bajo y la última es la de vigor más alto. Con tres zonas se leen como vigor bajo, medio y alto. Esas zonas salen de agrupar los píxeles parecidos; no son un diagnóstico de suelo ni de enfermedad por sí solas.

El gráfico de **distribución de frecuencia** muestra cuántos píxeles caen en cada valor del índice. Sirve para ver si el cuartel se concentra en un vigor o si está repartido.

---

## 5. Qué significan los índices

Los tres índices comparan bandas de la misma imagen Sentinel-2 L2A (reflectancia de superficie). El resultado de cada píxel queda entre -1 y 1.

- **NDVI** = (infrarrojo cercano − rojo) / (infrarrojo cercano + rojo). Sube cuando hay más vegetación activa.
- **NDRE** = (infrarrojo cercano angosto − borde rojo) / (infrarrojo cercano angosto + borde rojo). Responde al contenido de clorofila y distingue mejor el vigor cuando la canopia ya es densa.
- **NDMI** = (infrarrojo cercano − infrarrojo de onda corta) / (infrarrojo cercano + infrarrojo de onda corta). Baja cuando el dosel tiene menos agua.

En los mapas de vigor, los colores van del rojo al verde entre 0,15 y 0,85 para el NDVI, y entre 0,05 y 0,55 para el NDRE. En el NDMI, van del rojo al azul entre -0,10 y 0,50. Un valor fuera de ese tramo se pinta con el color del extremo.

---

## 6. Límites que conviene conocer

- Sin internet no se puede buscar el predio ni analizar un cuartel. Los cuarteles ya guardados sí se pueden volver a abrir.
- La imagen elegida es la más reciente del periodo que no supera la nubosidad máxima. No es, por fuerza, la de menos nubes.
- La nubosidad del aviso es la de toda la escena satelital, no solo la del cuartel. Aun así, los píxeles nublados de adentro del cuartel se dejan fuera del cálculo.
- Un cuartel muy chico puede no tener píxeles suficientes para armar las zonas.
- El PDF necesita la misma conexión que el análisis. Si falla, usa **Reintentar el PDF**.
- Cerrar la ventana negra corta el programa, aunque el navegador siga abierto.
