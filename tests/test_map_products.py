import tempfile
import unittest
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

from src.processing.indices import calculate_ndmi, compute_vegetation_index, summarize_index
from src.data.stac_loader import (
    _crop_tiff_url,
    _read_band_onto_grid,
    _spawn_reader,
    _target_grid,
    load_sentinel2_bands,
    visual_array_to_rgb,
)
from src.net_env import proxy_url
from src.processing.visualization import (
    build_field_maps_pdf,
    compose_map_panel,
    expand_map_bounds,
    index_to_rgba,
    true_color_to_rgba,
)


class NdmiTest(unittest.TestCase):
    def test_known_ratio_and_nan(self):
        nir = np.array([[0.6, np.nan]], dtype=np.float32)
        swir = np.array([[0.2, 0.2]], dtype=np.float32)
        ndmi = calculate_ndmi(nir, swir)
        self.assertAlmostEqual(float(ndmi[0, 0]), 0.5, places=5)
        self.assertTrue(np.isnan(ndmi[0, 1]))

    def test_low_values_mean_drier_canopy(self):
        moist = calculate_ndmi(
            np.array([[0.7]], dtype=np.float32),
            np.array([[0.15]], dtype=np.float32),
        )
        dry = calculate_ndmi(
            np.array([[0.25]], dtype=np.float32),
            np.array([[0.22]], dtype=np.float32),
        )
        self.assertGreater(float(moist[0, 0]), float(dry[0, 0]))

    def test_compute_from_sentinel_bands(self):
        bands = {
            "B08": np.array([[0.5, 0.4]], dtype=np.float32),
            "B11": np.array([[0.2, 0.3]], dtype=np.float32),
        }
        ndmi = compute_vegetation_index(bands, index_name="NDMI")
        self.assertEqual(ndmi.shape, (1, 2))
        self.assertAlmostEqual(float(ndmi[0, 0]), (0.5 - 0.2) / (0.5 + 0.2), places=5)

    def test_missing_swir_band(self):
        with self.assertRaises(ValueError):
            compute_vegetation_index({"B08": np.ones((2, 2))}, index_name="NDMI")


class SummarizeIndexTest(unittest.TestCase):
    def test_ignores_nan(self):
        values = np.array([[0.2, np.nan], [0.4, 0.6]], dtype=np.float32)
        stats = summarize_index(values)
        self.assertAlmostEqual(stats["mean"], 0.4, places=5)
        self.assertAlmostEqual(stats["min"], 0.2, places=5)
        self.assertAlmostEqual(stats["max"], 0.6, places=5)

    def test_empty_array(self):
        stats = summarize_index(np.array([[np.nan]], dtype=np.float32))
        self.assertTrue(np.isnan(stats["mean"]))


class MapRenderTest(unittest.TestCase):
    def test_ndvi_ramp_goes_from_red_to_green(self):
        arr = np.array([[0.15, 0.85]], dtype=np.float32)
        rgba = index_to_rgba(arr, vmin=0.15, vmax=0.85, colormap_name="RdYlGn", opacity=1)
        self.assertEqual(rgba.shape, (1, 2, 4))
        self.assertGreater(int(rgba[0, 0, 0]), int(rgba[0, 1, 0]))
        self.assertGreater(int(rgba[0, 1, 1]), int(rgba[0, 0, 1]))
        self.assertEqual(int(rgba[0, 0, 3]), 255)

    def test_nan_pixels_are_transparent(self):
        arr = np.array([[np.nan, 0.4]], dtype=np.float32)
        rgba = index_to_rgba(arr, vmin=0.1, vmax=0.8, colormap_name="RdYlGn", opacity=1)
        self.assertEqual(int(rgba[0, 0, 3]), 0)
        self.assertEqual(int(rgba[0, 1, 3]), 255)

    def test_true_color_uses_red_green_blue_order(self):
        red = np.full((4, 4), 8000, dtype=np.float32)
        green = np.full((4, 4), 1000, dtype=np.float32)
        blue = np.full((4, 4), 1000, dtype=np.float32)
        red[0, 0] = np.nan
        green[0, 0] = np.nan
        blue[0, 0] = np.nan
        rgba = true_color_to_rgba(red, green, blue)
        self.assertEqual(rgba.shape, (4, 4, 4))
        self.assertEqual(int(rgba[0, 0, 3]), 0)
        self.assertEqual(int(rgba[1, 1, 3]), 255)
        self.assertGreater(int(rgba[1, 1, 0]), int(rgba[1, 1, 1]))
        self.assertGreater(int(rgba[1, 1, 0]), int(rgba[1, 1, 2]))

    def test_true_color_stays_a_photo_not_a_heatmap(self):
        red = np.full((6, 6), 600, dtype=np.float32)
        green = np.full((6, 6), 1400, dtype=np.float32)
        blue = np.full((6, 6), 500, dtype=np.float32)
        rgba = true_color_to_rgba(red, green, blue)
        pixel = [int(v) for v in rgba[3, 3]]
        self.assertGreater(pixel[1], pixel[0])
        self.assertGreater(pixel[1], pixel[2])
        self.assertLess(pixel[0], 190)
        self.assertEqual(pixel[3], 255)


class VisualPhotoTest(unittest.TestCase):
    def test_official_photo_is_not_recolored(self):
        photo = np.zeros((5, 6, 3), dtype=np.uint8)
        photo[..., 1] = 40
        photo[..., 2] = 20
        out = visual_array_to_rgb(photo)
        self.assertEqual(out.dtype, np.uint8)
        self.assertTrue(np.array_equal(out, photo))

    def test_band_first_layout_becomes_rgb(self):
        bands = np.zeros((3, 4, 5), dtype=np.uint8)
        bands[0] = 10
        bands[1] = 20
        bands[2] = 30
        out = visual_array_to_rgb(bands)
        self.assertEqual(out.shape, (4, 5, 3))
        self.assertEqual(int(out[0, 0, 0]), 10)
        self.assertEqual(int(out[0, 0, 1]), 20)
        self.assertEqual(int(out[0, 0, 2]), 30)


class SatelliteFrameTest(unittest.TestCase):
    def test_frame_is_larger_than_the_graphic(self):
        graphic = [[-33.92, -70.62], [-33.90, -70.60]]
        frame = expand_map_bounds(graphic, pad_fraction=0.45, min_pad_deg=0)
        self.assertLess(frame[0][0], graphic[0][0])
        self.assertLess(frame[0][1], graphic[0][1])
        self.assertGreater(frame[1][0], graphic[1][0])
        self.assertGreater(frame[1][1], graphic[1][1])

    def test_overlay_keeps_satellite_around_the_graphic(self):
        satellite = np.zeros((180, 180, 3), dtype=np.uint8)
        satellite[:] = (20, 90, 30)
        frame = [[-34.0, -71.0], [-33.8, -70.8]]
        graphic = [[-33.93, -70.93], [-33.87, -70.87]]
        overlay = np.zeros((12, 12, 4), dtype=np.uint8)
        overlay[:] = (230, 20, 20, 255)
        panel = compose_map_panel(satellite, frame, overlay, graphic)
        self.assertEqual(tuple(int(v) for v in panel[4, 4]), (20, 90, 30))
        self.assertEqual(tuple(int(v) for v in panel[-4, -4]), (20, 90, 30))
        self.assertGreater(int(panel[..., 0].max()), 200)


class FieldMapsPdfTest(unittest.TestCase):
    def test_pdf_uses_satellite_background(self):
        vigor = index_to_rgba(
            np.linspace(0.1, 0.8, 16, dtype=np.float32).reshape(4, 4),
            vmin=0.15,
            vmax=0.85,
            colormap_name="RdYlGn",
            opacity=1,
        )
        ndmi = index_to_rgba(
            np.linspace(-0.05, 0.45, 16, dtype=np.float32).reshape(4, 4),
            vmin=-0.1,
            vmax=0.5,
            colormap_name="RdYlBu",
            opacity=1,
        )
        satellite = np.full((90, 140, 3), 48, dtype=np.uint8)
        ring = [(-33.925, -70.615), (-33.925, -70.605), (-33.915, -70.605), (-33.915, -70.615)]
        common = dict(
            ndmi_rgba=ndmi,
            field_name="Cuartel Norte",
            scene_datetime="2024-02-12 14:30",
            cloud_cover=4.2,
            bounds=[[-33.93, -70.62], [-33.91, -70.60]],
            ndmi_mean=0.18,
            polygon_ring=ring,
            satellite_rgb=satellite,
        )
        photo = np.full((24, 36, 3), 80, dtype=np.uint8)
        ndvi_pdf = build_field_maps_pdf(
            vigor, vigor_name="NDVI", vigor_mean=0.42, scene_photo=photo, **common
        )
        ndre_pdf = build_field_maps_pdf(vigor, vigor_name="NDRE", vigor_mean=0.22, **common)
        self.assertTrue(ndvi_pdf.startswith(b"%PDF"))
        self.assertTrue(ndre_pdf.startswith(b"%PDF"))
        self.assertGreater(len(ndvi_pdf), 2000)
        self.assertNotEqual(ndvi_pdf, ndre_pdf)


class BandLoadGuardTest(unittest.TestCase):
    def test_small_field_grid_is_about_ten_meters(self):
        _transform, height, width, bounds = _target_grid(-70.61, -33.92, -70.59, -33.91, 0.0001)
        self.assertEqual(height, 100)
        self.assertEqual(width, 200)
        self.assertAlmostEqual(bounds[0][0], -33.92, places=6)
        self.assertAlmostEqual(bounds[1][1], -70.59, places=6)

    def test_huge_area_is_rejected_before_download(self):
        geom = {
            "type": "Polygon",
            "coordinates": [[
                [-71.0, -35.0],
                [-71.0, -33.0],
                [-69.0, -33.0],
                [-69.0, -35.0],
                [-71.0, -35.0],
            ]],
        }
        with self.assertRaises(ValueError) as raised:
            load_sentinel2_bands(object(), geom, ["B04"])
        self.assertIn("demasiado grande", str(raised.exception))

    def test_read_copies_the_pixel_that_covers_the_field(self):
        data = np.full((4, 4), 42, dtype=np.uint16)
        data[0, 0] = 7
        transform = from_origin(-70.61, -33.91, 0.0001, 0.0001)
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "banda.tif")
            with rasterio.open(
                path,
                "w",
                driver="GTiff",
                height=4,
                width=4,
                count=1,
                dtype="uint16",
                crs="EPSG:4326",
                transform=transform,
                nodata=0,
            ) as dst:
                dst.write(data, 1)
            dst_transform, height, width, bounds = _target_grid(
                -70.61, -33.9104, -70.6096, -33.91, 0.0001
            )
            south, west = bounds[0]
            north, east = bounds[1]
            arr = _read_band_onto_grid(
                path, west, south, east, north, dst_transform, width, height
            )
        self.assertEqual(arr.shape, (height, width))
        self.assertEqual(int(arr[0, 0]), 7)
        self.assertEqual(int(arr[1, 1]), 42)

    def test_crop_url_asks_for_each_band(self):
        url = _crop_tiff_url(
            "sentinel-2-l2a", "ESCENA", ["B04", "SCL"], -70.61, -33.92, -70.60, -33.91, 100, 80
        )
        self.assertIn("/bbox/-70.6100000,-33.9200000,-70.6000000,-33.9100000/100x80.tif?", url)
        self.assertIn("assets=B04", url)
        self.assertIn("assets=SCL", url)
        self.assertIn("return_mask=false", url)

    def test_proxy_prefers_https(self):
        self.assertEqual(proxy_url({"https": "http://proxy:8080", "http": "http://otro:9"}), "http://proxy:8080")
        self.assertEqual(proxy_url({}), "")

    def test_failed_download_stays_in_this_process(self):
        class Scene:
            def to_dict(self):
                return {"id": "escena-rota"}

        with self.assertRaises(RuntimeError) as raised:
            _spawn_reader({"op": "bands", "item": Scene().to_dict(), "polygon": {}, "bands": []})
        self.assertIn("No se pudo descargar", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
