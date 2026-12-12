import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

import numpy as np

from routes.satellite_water_collector import (
    _spectral_statistics,
    build_season_windows,
    build_site_geometry,
    select_seasonal_items,
)


class SatelliteWaterCollectorTests(unittest.TestCase):
    def test_builds_monsoon_and_non_monsoon_windows_including_partial_current_season(self):
        windows = build_season_windows(
            start_year=2026,
            now=datetime(2026, 12, 10, tzinfo=timezone.utc),
        )

        self.assertEqual([window["season"] for window in windows], ["Zaid", "Kharif", "Rabi"])
        self.assertEqual(windows[1]["label"], "Kharif 2026")
        self.assertEqual(windows[1]["start"], "2026-06-01")
        self.assertEqual(windows[1]["end"], "2026-10-01")
        self.assertTrue(windows[2]["in_progress"])
        self.assertEqual(windows[2]["end"], "2026-12-11")

    def test_season_selection_chooses_nearest_scene_to_target(self):
        items = [
            SimpleNamespace(
                datetime=datetime(2026, 7, 25, tzinfo=timezone.utc),
                properties={"eo:cloud_cover": 25},
                id="earlier",
            ),
            SimpleNamespace(
                datetime=datetime(2026, 8, 3, tzinfo=timezone.utc),
                properties={"eo:cloud_cover": 5},
                id="near-target",
            ),
        ]
        windows = [{
            "season": "Kharif",
            "season_year": 2026,
            "label": "Kharif 2026",
            "start": "2026-06-01",
            "end": "2026-10-01",
            "target": "2026-08-01",
            "in_progress": False,
        }]

        selected = select_seasonal_items(items, windows)

        self.assertEqual(selected[0][1].id, "near-target")

    def test_site_aoi_is_a_closed_geojson_polygon(self):
        site = {"latitude": 25.4, "longitude": 85.9}

        geometry = build_site_geometry(site)
        ring = geometry["coordinates"][0]

        self.assertEqual(geometry["type"], "Polygon")
        self.assertEqual(ring[0], ring[-1])
        self.assertAlmostEqual(ring[1][0] - ring[0][0], 0.045)
        self.assertAlmostEqual(ring[2][1] - ring[1][1], 0.035)

    def test_spectral_metrics_separate_water_extent_from_land_greenness(self):
        green = np.array([[1000, 1000, 800, 600, 0, 700]], dtype=np.uint16)
        red = np.array([[200, 200, 300, 400, 0, 100]], dtype=np.uint16)
        nir = np.array([[100, 800, 500, 700, 0, 200]], dtype=np.uint16)
        scene_class = np.array([[6, 4, 5, 5, 0, 7]], dtype=np.uint8)
        inside = np.ones((1, 6), dtype=bool)

        statistics = _spectral_statistics(
            green,
            red,
            nir,
            scene_class,
            inside,
            pixel_area_sqm=100,
        )

        self.assertEqual(statistics["water_area_ndwi_km2"], 0.0003)
        self.assertEqual(statistics["water_area_scl_km2"], 0.0001)
        self.assertEqual(statistics["water_pct_of_valid_pixels"], 75.0)
        self.assertEqual(statistics["ndvi_valid_pixels"], 3)
        self.assertEqual(statistics["coverage_pct"], 66.7)
        self.assertEqual(statistics["quality"], "partial")

    def test_spectral_metrics_reject_scenes_with_too_few_valid_pixels(self):
        values = np.ones((1, 3), dtype=np.uint16)

        with self.assertRaisesRegex(ValueError, "Fewer than four"):
            _spectral_statistics(
                values,
                values,
                values,
                np.zeros((1, 3), dtype=np.uint8),
                np.ones((1, 3), dtype=bool),
                pixel_area_sqm=100,
            )


if __name__ == "__main__":
    unittest.main()
