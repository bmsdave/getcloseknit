"""The England reach matrix (docs/reach-map.md section 12): tiles, the sparse rows file, a tile's pack from R5 batches,
the street modes' tile rows, and every blocking check of load-england. Each check has one failing case."""
import array
import io
import json
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEPLOY / "tools"))
sys.path.insert(0, str(DEPLOY / "routing"))
sys.path.insert(0, str(DEPLOY / "routing" / "r5"))
import etl_reach as er  # noqa: E402
import reach_pack as rp  # noqa: E402
import reach_rows as rr  # noqa: E402
import reach_street as rs  # noqa: E402
import reach_tiles as rt  # noqa: E402

# Five LSOAs: two in tile a, two in tile b, one far away that no tile computes.
ORDER = ["uk:lsoa:E01000001", "uk:lsoa:E01000002", "uk:lsoa:E01005001", "uk:lsoa:E01005002", "uk:lsoa:E01009999"]
POINTS = [
    {"id": ORDER[0], "lat": 53.48, "lon": -2.24, "lad": "uk:lad:E08000003", "region": "uk:region:E12000002"},
    {"id": ORDER[1], "lat": 53.41, "lon": -2.16, "lad": "uk:lad:E08000007", "region": "uk:region:E12000002"},
    {"id": ORDER[2], "lat": 53.80, "lon": -1.55, "lad": "uk:lad:E08000035", "region": "uk:region:E12000003"},
    {"id": ORDER[3], "lat": 53.75, "lon": -1.60, "lad": "uk:lad:E08000035", "region": "uk:region:E12000003"},
    {"id": ORDER[4], "lat": 50.37, "lon": -4.14, "lad": "uk:lad:E06000026", "region": "uk:region:E12000009"},
]


def rows_file(rows: list[tuple[int, list[int], list[int], list[int], list[int]]], order=ORDER) -> bytes:
    out = io.BytesIO()
    rr.write_header(out, order)
    for destination, origins, p10, p50, p90 in rows:
        rr.write_row(out, destination, origins, bytes(p10), bytes(p50), bytes(p90))
    return out.getvalue()


def tile_folder(root: Path, name: str, origins: list[str], rows: bytes, mode="transit-all", band="weekday-am") -> Path:
    folder = root / name
    (folder / "packed" / mode).mkdir(parents=True, exist_ok=True)
    (folder / "tile.json").write_text(json.dumps({"name": name}))
    (folder / "origins.csv").write_text("id,lat,lon\n" + "".join(f"{id_},0,0\n" for id_ in origins))
    (folder / "packed" / mode / f"{band}.rows").write_bytes(rows)
    return folder


# Tile a: origins 0 and 1; tile b: origins 2 and 3. Destination 1 is reached from both tiles.
TILE_A = [(0, [0, 1], [0, 20], [0, 22], [0, 30]), (1, [0, 1], [18, 0], [21, 0], [255, 0]),
          (2, [0], [70], [75], [90])]
TILE_B = [(1, [2], [60], [65], [70]), (2, [2, 3], [0, 9], [0, 10], [0, 12]), (3, [2, 3], [9, 0], [11, 0], [13, 0])]


class TilesTests(unittest.TestCase):
    def test_origins_are_the_lads_and_destinations_the_crop(self):
        tile = rt.plan(POINTS, "gm", 50, lads=["E08000003", "E08000007"])
        self.assertEqual(tile["origins"], 2)
        # Leeds is about 45 km east of the box: inside a 50 km buffer of the box's edge, Plymouth is not
        self.assertEqual({point["id"] for point in tile["_destinations"]}, set(ORDER[:4]))
        self.assertEqual(tile["osmiumBbox"].count(","), 3)

    def test_no_origins_fails(self):
        with self.assertRaisesRegex(ValueError, "no LSOAs"):
            rt.plan(POINTS, "none", 40, lads=["E09000001"])


class RowsFileTests(unittest.TestCase):
    def test_round_trip(self):
        source = io.BytesIO(rows_file(TILE_A))
        self.assertEqual(rr.read_header(source), (rr.order_hash(ORDER), len(ORDER)))
        rows = list(rr.read_rows(source))
        self.assertEqual([(row.destination, list(row.origins), list(row.p50)) for row in rows],
                         [(0, [0, 1], [0, 22]), (1, [0, 1], [21, 0]), (2, [0], [75])])

    def test_wrong_magic_fails(self):
        with self.assertRaisesRegex(ValueError, "magic"):
            rr.read_header(io.BytesIO(b"XXXX" + bytes(16)))

    def test_truncated_record_fails(self):
        source = io.BytesIO(rows_file(TILE_A)[:-1])
        rr.read_header(source)
        with self.assertRaisesRegex(ValueError, "truncated"):
            list(rr.read_rows(source))


class PackTileTests(unittest.TestCase):
    ORIGINS, DESTINATIONS = ORDER[:2], ORDER[:3]

    def batch(self, skip=(), extra=()):
        pairs = [(o, d) for o in self.ORIGINS for d in self.DESTINATIONS if (o, d) not in skip] + list(extra)
        minutes = {(ORDER[0], ORDER[2]): (70, 75, 90), (ORDER[1], ORDER[2]): (None, None, None)}
        values = [minutes.get(pair, (0, 0, 0) if pair[0] == pair[1] else (20, 22, None)) for pair in pairs]
        return [[[o for o, _ in pairs], [d for _, d in pairs], *[list(column) for column in zip(*values)]]]

    def pack(self, batches):
        out = io.BytesIO()
        summary = rp.pack_tile(ORDER, self.ORIGINS, self.DESTINATIONS, batches, out)
        out.seek(0)
        rr.read_header(out)
        return summary, list(rr.read_rows(out))

    def test_lists_only_pairs_under_the_cap(self):
        summary, rows = self.pack(self.batch())
        self.assertEqual(summary["pairsListed"], 5)  # 1 -> 2 has no trip
        self.assertEqual([(row.destination, list(row.origins)) for row in rows], [(0, [0, 1]), (1, [0, 1]), (2, [0])])
        self.assertEqual(list(rows[0].p90), [0, 255])

    def test_missing_pair_fails(self):
        with self.assertRaisesRegex(ValueError, "1 of 6 pairs missing"):
            self.pack(self.batch(skip={(ORDER[1], ORDER[2])}))

    def test_duplicate_pair_fails(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.pack(self.batch(extra=[(ORDER[0], ORDER[1])]))

    def test_stray_pair_fails(self):
        with self.assertRaisesRegex(ValueError, "outside the tile"):
            self.pack(self.batch(extra=[(ORDER[0], ORDER[4])]))


class StreetTileTests(unittest.TestCase):
    def test_rows_hold_one_time_and_drop_the_far(self):
        def fetch(profile, sources, destinations):
            seconds = {ORDER[0]: 600.0, ORDER[1]: 9000.0, ORDER[2]: 300.0}
            return ([[seconds[d] for d in destinations] for _ in sources],
                    [[1000.0 for _ in destinations] for _ in sources])
        out = io.BytesIO()
        summary = rs.tile_rows("cycle", ORDER, ORDER[:2], ORDER[:3], {}, rs.Speeds({}, 1.0), fetch, out)
        out.seek(0)
        rr.read_header(out)
        rows = list(rr.read_rows(out))
        # 9000 s cycling is 109.5 min after the 1.37 ratio: listed; self-pairs read 0
        self.assertEqual([(row.destination, list(row.origins), list(row.p50)) for row in rows],
                         [(0, [0, 1], [0, 7]), (1, [0, 1], [109, 0]), (2, [0, 1], [4, 4])])
        self.assertEqual(rows[0].p10, rows[0].p50)
        self.assertEqual(summary["pairsListed"], 6)


class LoadEnglandChecks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def tiles(self, a=TILE_A, b=TILE_B, b_origins=ORDER[2:4]):
        return [er.read_tile(tile_folder(self.root, "a", ORDER[:2], rows_file(a))),
                er.read_tile(tile_folder(self.root, "b", list(b_origins), rows_file(b)))]

    def test_tiles_merge_by_destination(self):
        rows = list(er.merged_rows(ORDER, self.tiles(), "transit-all", "weekday-am"))
        self.assertEqual([(row.destination, list(row.origins), list(row.p50)) for row in rows],
                         [(0, [0, 1], [0, 22]), (1, [0, 1, 2], [21, 0, 65]), (2, [0, 2, 3], [75, 0, 10]),
                          (3, [2, 3], [11, 0])])
        summary = er.check_england(ORDER, self.tiles(), "transit-all", "weekday-am")
        self.assertEqual((summary["originsComputed"], summary["destinations"], summary["pairsListed"]), (4, 4, 10))

    def test_overlapping_tiles_fail(self):
        with self.assertRaisesRegex(ValueError, "already in another tile"):
            er.computed_bits(ORDER, self.tiles(b_origins=ORDER[1:4]))

    def test_computed_bits_are_msb_first(self):
        bits, computed = er.computed_bits(ORDER, self.tiles())
        self.assertEqual((bytes(bits), computed), (bytes([0b11110000]), {0, 1, 2, 3}))

    def test_other_order_fails(self):
        tiles = self.tiles()
        with self.assertRaisesRegex(ValueError, "order"):
            list(er.merged_rows(ORDER[:4], tiles, "transit-all", "weekday-am"))

    def check(self, a):
        er.check_england(ORDER, self.tiles(a=a), "transit-all", "weekday-am")

    def test_unsorted_origins_fail(self):
        with self.assertRaisesRegex(ValueError, "strictly ascending"):
            self.check([(0, [1, 0], [20, 0], [22, 0], [30, 0]), *TILE_A[1:]])

    def test_origin_outside_tiles_fails(self):
        with self.assertRaisesRegex(ValueError, "outside the tiles"):
            self.check([(0, [0, 1, 4], [0, 20, 5], [0, 22, 5], [0, 30, 5]), *TILE_A[1:]])

    def test_invalid_minutes_fail(self):
        with self.assertRaisesRegex(ValueError, "invalid minutes"):
            self.check([(0, [0, 1], [0, 20], [0, 130], [0, 130]), *TILE_A[1:]])

    def test_listed_without_p10_fails(self):
        with self.assertRaisesRegex(ValueError, "no p10"):
            self.check([*TILE_A[:2], (2, [0], [255], [255], [255])])

    def test_monotonic_fails(self):
        with self.assertRaisesRegex(ValueError, "p10 <= p50 <= p90"):
            self.check([(0, [0, 1], [0, 25], [0, 22], [0, 30]), *TILE_A[1:]])

    def test_self_pair_fails(self):
        with self.assertRaisesRegex(ValueError, "self-pair"):
            self.check([(0, [1], [20], [22], [30]), *TILE_A[1:]])

    def test_destinations_out_of_order_fail(self):
        with self.assertRaisesRegex(ValueError, "not ascending"):
            self.check([TILE_A[1], TILE_A[0], TILE_A[2]])

    def test_sanity_gate(self):
        gate = {("transit-all", "weekday-am"): [(ORDER[1], ORDER[0], 25, 40)]}
        with unittest.mock.patch.dict(er.ENGLAND_SANITY, gate, clear=True):
            with self.assertRaisesRegex(ValueError, "sanity: .* is 22 min"):
                er.check_england(ORDER, self.tiles(), "transit-all", "weekday-am")


if __name__ == "__main__":
    unittest.main()
