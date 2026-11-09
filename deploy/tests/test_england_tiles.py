"""England's reach tiles (deploy/routing/r5/england_tiles.py, docs/reach-map.md section 15): whole LADs, every LSOA
once, no tile over the limit unless one LAD alone is, and a region never shares a tile."""
import csv
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "routing" / "r5"))
import england_tiles  # noqa: E402

# (region, lad, LSOA count, lat, lon): a long north-south region and a small one.
LADS = [("E12000001", f"E0600{n:04d}", 300, 54.0 + n * 0.2, -1.5) for n in range(8)] + \
       [("E12000002", "E06009999", 2500, 53.0, -2.5), ("E12000002", "E06008888", 100, 53.1, -2.4)]


class Tiles(unittest.TestCase):
    def test_whole_lads_every_lsoa_once_and_within_the_limit(self):
        with tempfile.TemporaryDirectory() as root:
            points = Path(root) / "points.csv"
            with open(points, "w", newline="") as sink:
                writer = csv.writer(sink)
                writer.writerow(["id", "lat", "lon", "lad", "region"])
                for region, lad, count, lat, lon in LADS:
                    for at in range(count):
                        writer.writerow([f"uk:lsoa:{lad}{at}", lat, lon, f"uk:lad:{lad}", f"uk:region:{region}"])
            tiles = england_tiles.plan(points, most=1000)
        counts = {lad: count for _, lad, count, _, _ in LADS}
        listed = [lad for _, lads in tiles for lad in lads]
        self.assertEqual(sorted(listed), sorted(counts))
        for name, lads in tiles:
            regions = {region for region, lad, *_ in LADS if lad in lads}
            self.assertEqual(len(regions), 1, name)
            size = sum(counts[lad] for lad in lads)
            self.assertTrue(size <= 1000 or len(lads) == 1, (name, size))
        north = [lads for name, lads in tiles if name.startswith("e12000001")]
        self.assertEqual([len(lads) for lads in north], [2, 2, 2, 2])  # 2,400 split in halves until under 1,000
        self.assertIn(["E06009999"], [lads for _, lads in tiles])  # one LAD over the limit stays whole


if __name__ == "__main__":
    unittest.main()
