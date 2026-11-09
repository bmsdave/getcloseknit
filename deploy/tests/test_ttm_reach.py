"""TTM 2023 to England's reach rows (deploy/routing/ttm_reach.py, docs/reach-map.md section 14) on a tiny made-up
matrix: an unchanged area, a split one and a merged one, a percentile TTM left empty, and a time past 120 minutes.
Needs duckdb and pyarrow, which the gate's venv does not have: it skips there and runs where the converter runs."""
import csv
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

ROUTING = Path(__file__).resolve().parents[1] / "routing"
HAVE = all(importlib.util.find_spec(name) for name in ("duckdb", "pyarrow", "numpy"))


@unittest.skipUnless(HAVE, "duckdb, pyarrow and numpy are not installed")
class TtmToRows(unittest.TestCase):
    # 2011 -> 2021: E01000001 unchanged (U); E01000002 split into E01000010 and E01000011 (S);
    # E01000003 and E01000004 merged into E01000012 (M).
    LOOKUP = [("E01000001", "E01000001", "U"), ("E01000002", "E01000010", "S"), ("E01000002", "E01000011", "S"),
              ("E01000003", "E01000012", "M"), ("E01000004", "E01000012", "M")]
    ORDER = ["uk:lsoa:E01000001", "uk:lsoa:E01000010", "uk:lsoa:E01000011", "uk:lsoa:E01000012"]

    def run_converter(self, rows):
        import pyarrow as pa
        import pyarrow.parquet as pq

        sys.path.insert(0, str(ROUTING))
        sys.path.insert(0, str(ROUTING / "r5"))
        import reach_rows
        import ttm_reach

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        ttm = root / "records"
        columns = list(zip(*rows))
        for folder, table in (("ttm_pt", pa.table({"from_id": columns[0], "to_id": columns[1], "travel_time_p25": columns[2],
                                                   "travel_time_p50": columns[3], "travel_time_p75": columns[4],
                                                   "time_of_day": ["am"] * len(rows)})),
                              ("ttm_walk", pa.table({"from_id": columns[0], "to_id": columns[1],
                                                     "travel_time_p50": columns[2]}))):
            (ttm / folder).mkdir(parents=True)
            pq.write_table(table, ttm / folder / "part.parquet")
        lookup = root / "lookup.csv"
        with open(lookup, "w", newline="") as sink:
            writer = csv.writer(sink)
            writer.writerow(["LSOA11CD", "LSOA11NM", "LSOA21CD", "LSOA21NM", "CHGIND", "LAD22CD", "LAD22NM", "LAD22NMW", "ObjectId"])
            writer.writerows([(old, "", new, "", kind, "", "", "", n) for n, (old, new, kind) in enumerate(self.LOOKUP)])
        points = root / "points.csv"
        points.write_text("id,lat,lon\n" + "".join(f"{entry},0,0\n" for entry in self.ORDER))
        ttm_reach.main([str(ttm), str(lookup), str(points), str(root / "tile")])
        out = {}
        with open(root / "tile" / "packed" / "transit-all" / "weekday-am.rows", "rb") as source:
            self.assertEqual(reach_rows.read_header(source)[1], len(self.ORDER))
            for row in reach_rows.read_rows(source):
                for at, origin in enumerate(row.origins):
                    out[(self.ORDER[origin][-4:], self.ORDER[row.destination][-4:])] = (row.p10[at], row.p50[at], row.p90[at])
        return out, root

    def test_split_merged_empty_and_capped(self):
        rows = [("E01000001", "E01000002", 10, 12, 15),   # to the split parent: both parts get it
                ("E01000001", "E01000003", 20, 24, 30),   # to the merged pair: the mean when both sources have it
                ("E01000001", "E01000004", 30, 34, None), # ... TTM's empty p75 makes the merged p75 unreachable
                ("E01000002", "E01000001", 100, 130, 140),  # p50 past 120 reads 255, p25 within keeps the pair
                ("E01000003", "E01000001", 130, 140, 145)]  # p25 past 120: not listed
        out, root = self.run_converter(rows)
        self.assertEqual(out[("0001", "0010")], (10, 12, 15))
        self.assertEqual(out[("0001", "0011")], (10, 12, 15))
        self.assertEqual(out[("0001", "0012")], (25, 29, 255))
        self.assertEqual(out[("0010", "0001")], (100, 255, 255))
        self.assertEqual(out[("0011", "0001")], (100, 255, 255))
        self.assertNotIn(("0012", "0001"), out)
        for area in ("0001", "0010", "0011", "0012"):
            self.assertEqual(out[(area, area)], (0, 0, 0))
        for key, (p10, p50, p90) in out.items():
            self.assertLessEqual(p10, p50, key)
            self.assertLessEqual(p50, p90, key)
        with open(root / "tile" / "origins.csv", newline="") as lines:
            self.assertEqual([row["id"] for row in csv.DictReader(lines)], self.ORDER)


if __name__ == "__main__":
    unittest.main()
