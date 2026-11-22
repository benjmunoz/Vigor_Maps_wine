import unittest

import numpy as np

from src.processing.clustering import classify_index_zones, zonal_areas_from_map


class FixedZoneThresholdsTest(unittest.TestCase):
    def test_ndre_bounds_keep_edges_in_the_middle_class(self):
        index = np.array([[0.24, 0.25], [0.40, 0.41]], dtype=np.float32)
        zones, means, stats = classify_index_zones(index, "NDRE")

        self.assertEqual(zones.tolist(), [[0, 1], [1, 2]])
        self.assertAlmostEqual(means[0], 0.24)
        self.assertAlmostEqual(means[1], 0.325)
        self.assertAlmostEqual(means[2], 0.41)
        self.assertAlmostEqual(stats["min"], 0.24)
        self.assertAlmostEqual(stats["max"], 0.41)

    def test_ndmi_and_ndvi_use_their_own_cuts(self):
        ndmi = np.array([[0.09, 0.10, 0.25, 0.26]], dtype=np.float32)
        ndvi = np.array([[0.44, 0.45, 0.65, 0.66]], dtype=np.float32)

        ndmi_zones, _, _ = classify_index_zones(ndmi, "NDMI")
        ndvi_zones, _, _ = classify_index_zones(ndvi, "NDVI")

        self.assertEqual(ndmi_zones.tolist(), [[0, 1, 1, 2]])
        self.assertEqual(ndvi_zones.tolist(), [[0, 1, 1, 2]])

    def test_empty_class_has_no_mean_and_zero_hectares(self):
        index = np.array([[0.10, np.nan], [0.20, 0.22]], dtype=np.float32)
        zones, means, _ = classify_index_zones(index, "NDRE")
        areas = zonal_areas_from_map(zones, total_hectares=3.0, num_clusters=3)

        self.assertIsNone(means[1])
        self.assertIsNone(means[2])
        self.assertEqual(areas, {0: 3.0, 1: 0.0, 2: 0.0})
        self.assertTrue(np.isnan(zones[0, 1]))
