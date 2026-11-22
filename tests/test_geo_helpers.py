import unittest
from unittest.mock import patch

import requests

from src.utils.geo_helpers import (
    GeocodeError,
    geocode_place,
    normalize_polygon,
    parse_coordinates,
    polygon_latlon_ring,
    search_places,
)


class _Response:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


class ParseCoordinatesTest(unittest.TestCase):
    def test_decimal_pair_with_comma(self):
        self.assertEqual(parse_coordinates("-33.92, -70.61"), (-33.92, -70.61))

    def test_decimal_pair_with_space(self):
        self.assertEqual(parse_coordinates("-33.92 -70.61"), (-33.92, -70.61))

    def test_spanish_decimal_comma(self):
        self.assertEqual(parse_coordinates("-33,92; -70,61"), (-33.92, -70.61))

    def test_hemisphere_letters(self):
        lat, lon = parse_coordinates("33.45S, 70.66O")
        self.assertAlmostEqual(lat, -33.45)
        self.assertAlmostEqual(lon, -70.66)

    def test_labeled_pair(self):
        self.assertEqual(
            parse_coordinates("lat -33.92 lon -70.61"),
            (-33.92, -70.61),
        )

    def test_dms_pair(self):
        lat, lon = parse_coordinates("33°26'56.0\"S 70°40'09.4\"W")
        self.assertAlmostEqual(lat, -(33 + 26 / 60 + 56 / 3600), places=5)
        self.assertAlmostEqual(lon, -(70 + 40 / 60 + 9.4 / 3600), places=5)

    def test_swaps_only_when_latitude_is_out_of_range(self):
        self.assertEqual(parse_coordinates("-120, 40"), (40.0, -120.0))

    def test_rejects_place_names_and_invalid_ranges(self):
        self.assertIsNone(parse_coordinates("Curicó"))
        self.assertIsNone(parse_coordinates("200, 200"))
        self.assertIsNone(parse_coordinates(""))


class SearchPlacesTest(unittest.TestCase):
    def test_coordinates_do_not_call_the_network(self):
        with patch("src.utils.geo_helpers.requests.get") as get:
            found = search_places("-34.5, -71.2")
        get.assert_not_called()
        self.assertEqual(found, [{"lat": -34.5, "lon": -71.2, "name": "-34.500000, -71.200000"}])

    def test_uses_open_meteo_when_nominatim_fails(self):
        def fake_get(url, **kwargs):
            if "nominatim" in url:
                raise requests.ConnectionError("nominatim down")
            if "open-meteo" in url:
                return _Response(
                    200,
                    {
                        "results": [
                            {
                                "name": "Curicó",
                                "latitude": -34.98,
                                "longitude": -71.24,
                                "admin1": "Maule",
                                "country": "Chile",
                                "feature_code": "PPLA2",
                                "population": 100000,
                            }
                        ]
                    },
                )
            raise AssertionError(url)

        with patch("src.utils.geo_helpers.requests.get", side_effect=fake_get):
            found = geocode_place("Curicó")

        self.assertEqual(found[0], -34.98)
        self.assertEqual(found[1], -71.24)
        self.assertIn("Curicó", found[2])

    def test_prefers_the_city_over_the_province(self):
        def fake_get(url, **kwargs):
            if "nominatim" in url:
                return _Response(
                    200,
                    [
                        {
                            "lat": "-34.60",
                            "lon": "-68.73",
                            "display_name": "Mendoza, Argentina",
                            "addresstype": "state",
                        }
                    ],
                )
            if "open-meteo" in url:
                return _Response(
                    200,
                    {
                        "results": [
                            {
                                "name": "Mendoza",
                                "latitude": -32.89,
                                "longitude": -68.85,
                                "admin1": "Mendoza",
                                "country": "Argentina",
                                "feature_code": "PPLA",
                                "population": 114893,
                            }
                        ]
                    },
                )
            raise AssertionError(url)

        with patch("src.utils.geo_helpers.requests.get", side_effect=fake_get):
            found = search_places("Mendoza")

        self.assertAlmostEqual(found[0]["lat"], -32.89)
        self.assertAlmostEqual(found[0]["lon"], -68.85)

    def test_falls_back_to_photon_and_reports_total_outage(self):
        def fake_get(url, **kwargs):
            if "photon" in url:
                return _Response(
                    200,
                    {
                        "features": [
                            {
                                "geometry": {"coordinates": [-71.24, -34.98]},
                                "properties": {"name": "Curicó", "state": "Maule", "country": "Chile"},
                            }
                        ]
                    },
                )
            raise requests.ConnectionError(url)

        with patch("src.utils.geo_helpers.requests.get", side_effect=fake_get):
            found = search_places("Curicó")
        self.assertEqual(found[0]["name"], "Curicó, Maule, Chile")

        with patch(
            "src.utils.geo_helpers.requests.get",
            side_effect=requests.ConnectionError("offline"),
        ):
            with self.assertRaises(GeocodeError):
                search_places("Curicó")


class NormalizePolygonTest(unittest.TestCase):
    def test_rounds_feature_geometry_and_swaps_to_lat_lon(self):
        feature = {
            "type": "Feature",
            "geometry": {
                "type": "Polygon",
                "coordinates": [[
                    [-70.6120004, -33.9210004],
                    [-70.612, -33.918],
                    [-70.608, -33.918],
                    [-70.608, -33.921],
                    [-70.6120004, -33.9210004],
                ]],
            },
        }
        polygon = normalize_polygon(feature)
        self.assertEqual(polygon["coordinates"][0][0], [-70.612, -33.921])
        self.assertEqual(polygon_latlon_ring(polygon)[0], (-33.921, -70.612))

    def test_rejects_non_polygons(self):
        self.assertIsNone(normalize_polygon({"type": "Point", "coordinates": [0, 0]}))
        self.assertIsNone(polygon_latlon_ring(None))


if __name__ == "__main__":
    unittest.main()
