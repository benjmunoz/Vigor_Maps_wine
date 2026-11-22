import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from streamlit.testing.v1 import AppTest

from src.processing.visualization import (
    INDEX_STYLES,
    array_to_png_data_uri,
    index_to_rgba,
)

APP_FILE = Path(__file__).resolve().parents[1] / "src" / "app.py"


class LocationSearchAppTest(unittest.TestCase):
    def test_search_moves_the_map_away_from_the_saved_field(self):
        app = AppTest.from_file(str(APP_FILE), default_timeout=60)
        app.run()

        saved_center = list(app.session_state.map_center)
        app.text_input(key="search_place_query").set_value("-36.500000, -72.500000")
        app.button(key="search_place_submit").click().run()

        center = [round(value, 6) for value in app.session_state.map_center]
        self.assertEqual(center, [-36.5, -72.5])
        self.assertNotEqual(center, [round(value, 6) for value in saved_center])
        self.assertEqual(app.session_state.map_zoom, 16)
        messages = " ".join(item.value for item in app.success)
        self.assertIn("-36.500000, -72.500000", messages)

        app.radio(key="location_search_mode").set_value("Coordenadas").run()
        app.text_input(key="search_lat").set_value("-32.889500")
        app.text_input(key="search_lon").set_value("-68.845800")
        app.button(key="search_coords_submit").click().run()

        center = [round(value, 6) for value in app.session_state.map_center]
        self.assertEqual(center, [-32.8895, -68.8458])
        self.assertEqual(app.session_state.map_zoom, 16)
        self.assertEqual(app.session_state.search_marker["lat"], -32.8895)

    def test_map_opens_without_the_example_square(self):
        app = AppTest.from_file(str(APP_FILE), default_timeout=60)
        app.run()

        self.assertIsNone(app.session_state.current_polygon)
        self.assertEqual(app.session_state.map_height, 760)
        selector = app.selectbox(key="field_selector")
        self.assertEqual(selector.value, "✏️ Dibujar nuevo polígono en el mapa")

        saved = [option for option in selector.options if option != selector.value]
        self.assertTrue(saved)
        app.selectbox(key="field_selector").set_value(saved[0]).run()
        self.assertEqual(app.session_state.polygon_source, "saved")
        self.assertEqual(app.session_state.current_polygon["type"], "Polygon")

        app.selectbox(key="field_selector").set_value(
            "✏️ Dibujar nuevo polígono en el mapa"
        ).run()
        self.assertIsNone(app.session_state.current_polygon)
        self.assertIsNone(app.session_state.polygon_source)

    def test_results_show_three_maps_and_pdf_download(self):
        def bundle(index_name):
            style = INDEX_STYLES[index_name]
            arr = np.linspace(style["vmin"], style["vmax"], 36, dtype=np.float32).reshape(6, 6)
            overlay = index_to_rgba(
                arr,
                vmin=style["vmin"],
                vmax=style["vmax"],
                colormap_name=style["colormap"],
                opacity=0.92,
            )
            pdf_rgba = index_to_rgba(
                arr,
                vmin=style["vmin"],
                vmax=style["vmax"],
                colormap_name=style["colormap"],
                opacity=1,
            )
            zones = np.zeros((6, 6, 4), dtype=np.uint8)
            zones[..., 1] = 160
            zones[..., 3] = 220
            return {
                "stats": {"mean": 0.41, "stdDev": 0.04, "min": 0.18, "max": 0.72, "cv": 9.0},
                "zonal_areas": {0: 1.1, 1: 0.7, 2: 0.5},
                "cluster_means": {0: 0.22, 1: 0.41, 2: 0.63},
                "overlay_uri": array_to_png_data_uri(overlay),
                "zones_uri": array_to_png_data_uri(zones),
                "index_arr": arr,
                "rgba": pdf_rgba,
            }

        ndmi_style = INDEX_STYLES["NDMI"]
        ndmi_arr = np.linspace(-0.05, 0.4, 36, dtype=np.float32).reshape(6, 6)
        ndmi_rgba = index_to_rgba(
            ndmi_arr,
            vmin=ndmi_style["vmin"],
            vmax=ndmi_style["vmax"],
            colormap_name=ndmi_style["colormap"],
            opacity=1,
        )
        app = AppTest.from_file(str(APP_FILE), default_timeout=90)
        app.session_state["results"] = {
            "scene_meta": {
                "id": "S2_TEST",
                "datetime": "2024-02-12 14:30",
                "cloud_cover": 3.5,
                "valid_pixels": 36,
            },
            "bounds": [[-33.93, -70.62], [-33.91, -70.60]],
            "center": [-33.92, -70.61],
            "num_zonas": 3,
            "field_name": "Cuartel Norte",
            "vigor": {"NDVI": bundle("NDVI"), "NDRE": bundle("NDRE")},
            "ndmi": {
                "stats": {"mean": 0.18, "stdDev": 0.05, "min": -0.02, "max": 0.4, "cv": 20.0},
                "overlay_uri": array_to_png_data_uri(ndmi_rgba),
                "rgba": ndmi_rgba,
            },
            "scene_photo": {
                "uri": array_to_png_data_uri(np.full((6, 6, 4), 180, dtype=np.uint8)),
                "rgb": np.full((8, 12, 3), 90, dtype=np.uint8),
                "bounds": [[-33.94, -70.63], [-33.90, -70.59]],
            },
        }
        app.session_state["analysis_token"] = 1
        satellite = np.full((80, 120, 3), 40, dtype=np.uint8)
        with patch(
            "src.processing.visualization.fetch_satellite_mosaic",
            return_value=(satellite, None),
        ):
            app.run()

        self.assertFalse(list(app.exception))
        vigor = app.radio(key="vigor_index_choice")
        self.assertEqual(list(vigor.options), ["NDVI", "NDRE"])
        self.assertEqual(vigor.value, "NDVI")
        self.assertEqual(app.download_button(key="download_maps_pdf").label, "Descargar estos mapas en PDF")
        texts = " ".join(item.value for item in list(app.markdown) + list(app.caption) + list(app.info))
        self.assertIn("Vista satelital", texts)
        self.assertIn("2024-02-12", texts)
        self.assertIn("estrés hídrico", texts)
        pdf = app.session_state["maps_pdf_bytes"]
        self.assertTrue(pdf.startswith(b"%PDF"))

        with patch(
            "src.processing.visualization.fetch_satellite_mosaic",
            return_value=(satellite, None),
        ):
            vigor.set_value("NDRE").run()
        self.assertEqual(app.radio(key="vigor_index_choice").value, "NDRE")
        self.assertIn("NDRE", " ".join(item.value for item in app.markdown))
        self.assertTrue(app.session_state["maps_pdf_bytes"].startswith(b"%PDF"))


if __name__ == "__main__":
    unittest.main()
