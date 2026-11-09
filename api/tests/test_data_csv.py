"""data_csv: the download link's query text and the CSV rows with the licence notice (§7.7)."""
import unittest

from area_api import data_csv


class CsvTests(unittest.TestCase):
    def test_the_query_text_round_trips_and_drops_the_page(self):
        query = {"sort": {"metric": "crime"}, "kind": "area", "page": 4, "page_size": 20, "release": "rel-1"}
        encoded = data_csv.encode(query)
        self.assertNotIn("=", encoded)
        self.assertEqual(data_csv.decode(encoded), {"kind": "area", "sort": {"metric": "crime"}})
        self.assertTrue(data_csv.download_url(query).endswith(f"/api/v2/query.csv?q={encoded}"))

    def test_a_long_query_has_no_link(self):
        self.assertIsNone(data_csv.download_url({"filters": [{"in": [f"uk:lsoa:E0100{n:04d}" for n in range(200)]}]}))

    def test_rows_carry_the_notice_header_and_facts(self):
        answer = {"value": {"items": [{"id": "uk:lsoa:E01000001", "name": "Somers Town · NW1", "rank": 1,
                                       "f": {"crime": [12, 10]}, "fit": "3/4"}]},
                  "sources": [{"name": "police.uk", "release": "src-police-2026-06"}]}
        lines = data_csv.csv_text(answer, today="2026-10-31").splitlines()
        self.assertTrue(lines[0].startswith("# Close Knit query export"))
        self.assertIn("# Sources: police.uk (src-police-2026-06)", lines)
        header = next(line for line in lines if not line.startswith("#"))
        self.assertEqual(header, "rank,id,name,fit,crime,crime_rating")
        self.assertEqual(lines[-1], "1,uk:lsoa:E01000001,Somers Town · NW1,3/4,12,10")


if __name__ == "__main__":
    unittest.main()
