"""The nearest-point grid (B2) finds the same nearest point as measuring every point, across England."""
import random
import unittest

from area_api import nearest_grid
from area_api.personal_places import haversine_km


def planar(lon, lat, point):
    m_lat, m_lon = nearest_grid.metres_per_degree(lat)
    return ((point["lon"] - lon) * m_lon) ** 2 + ((point["lat"] - lat) * m_lat) ** 2


class NearestGridTests(unittest.TestCase):
    def test_same_nearest_as_measuring_every_point(self):
        rng = random.Random(20261030)
        for size in (3, 40, 2000):  # a rare brand, a chain, every café
            points = [{"id": i, "lon": rng.uniform(-5.5, 1.7), "lat": rng.uniform(50.0, 55.8)} for i in range(size)]
            grid = nearest_grid.Grid(points)
            for _ in range(300):
                lon, lat = rng.uniform(-5.5, 1.7), rng.uniform(50.0, 55.8)
                with self.subTest(size=size, lon=lon, lat=lat):
                    found = grid.nearest(lon, lat, max_metres=1e7)
                    expected = min(points, key=lambda point: planar(lon, lat, point))
                    self.assertEqual(found[0]["id"], expected["id"])
                    if found[1] > 60_000:
                        continue
                    # Within the 60 km a place is looked for, the metres are the haversine's to 0.6% (WGS84's
                    # degree lengths against a sphere), and the haversine's nearest is no nearer than that.
                    nearest = min(haversine_km(lat, lon, point["lat"], point["lon"]) for point in points)
                    self.assertAlmostEqual(found[1] / 1000, nearest, delta=nearest * 0.006 + 0.001)

    def test_nothing_within_the_limit_is_none(self):
        grid = nearest_grid.Grid([{"lon": -0.1, "lat": 51.5}])
        self.assertIsNone(grid.nearest_metres(-0.1, 51.8))  # 33 km north, over the 15 km default
        self.assertAlmostEqual(grid.nearest_metres(-0.1, 51.8, 40_000), 33_390, delta=100)
        self.assertIsNone(nearest_grid.Grid([]).nearest(-0.1, 51.5))

    def test_cells_adapt_to_how_many_points_there_are(self):
        rng = random.Random(1)
        sparse = [{"lon": rng.uniform(-5, 1.7), "lat": rng.uniform(50, 55.8)} for _ in range(30)]
        dense = [{"lon": rng.uniform(-5, 1.7), "lat": rng.uniform(50, 55.8)} for _ in range(30_000)]
        self.assertGreater(nearest_grid.Grid(sparse).cell, 50_000)
        self.assertLess(nearest_grid.Grid(dense).cell, 5_000)
        self.assertGreaterEqual(nearest_grid.Grid(dense[:2] * 500).cell, nearest_grid.MIN_CELL)

    def test_nearest_by_area(self):
        areas = [{"geography_id": "a", "lon": -0.1, "lat": 51.5}, {"geography_id": "b", "lon": 1.0, "lat": 53.0}]
        metres = nearest_grid.nearest_by_area(areas, [{"lon": -0.1, "lat": 51.5045}])
        self.assertAlmostEqual(metres["a"], 500, delta=5)
        self.assertIsNone(metres["b"])


if __name__ == "__main__":
    unittest.main()
