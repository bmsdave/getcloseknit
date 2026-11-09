"""describe_data (docs/architecture/mcp-data-api.md §4): each level of detail, sizes, counts read from the catalogue."""
import os
import unittest
from unittest import mock

from area_api import data_catalogue, scope
from area_api.data_catalogue import DescribeDataInput, describe_data
from area_api.data_envelope import DataError, size

from data_api_fixture import Reader, context

ANSWERS = {
    "data-catalogue:counts": [{"kind": "school", "n": 2, "estimate": False},
                              {"kind": "sector", "n": 12, "estimate": False},
                              {"kind": "place", "n": 2580000, "estimate": True}],
    "data-catalogue:place-categories": [{"category": "gym", "n": 900}, {"category": "cafe", "n": 4000},
                                        {"category": "fitness_centre", "n": 300}],
    "data-catalogue:place-brands": [{"brand": "PureGym", "category": "gym", "n": 120},
                                    {"brand": "The Gym Group", "category": "gym", "n": 80},
                                    {"brand": "PureGym", "category": "fitness_centre", "n": 5},
                                    {"brand": "Gail's", "category": "cafe", "n": 60}],
}
AREAS = {"uk:lsoa:E01000900": "E12000007", "uk:lsoa:E01000901": "E12000007", "uk:msoa:E02000166": "E12000007",
         "uk:lad:E09000007": "E12000007"}


class ManyCrimeMetrics(Reader):
    def list_metrics(self, cancel=None):
        payload = super().list_metrics(cancel)
        crime = payload["metrics"][0]
        payload["metrics"] += [{**crime, "id": f"crime-{n}"} for n in range(3)]
        return payload


def describe(reader=None, **kwargs):
    with mock.patch("area_api.regions.area_regions_on", return_value=AREAS):
        return describe_data(context(reader or Reader(answers=ANSWERS)), DescribeDataInput(**kwargs))


class SummaryTest(unittest.TestCase):
    def test_summary_is_one_screen_with_counts_from_the_catalogue(self):
        body = describe()
        self.assertEqual(body["schemaVersion"], "tool-describe-data.v1")
        self.assertLessEqual(size(body), 4096)
        value = body["value"]
        self.assertEqual(value["metrics"], {"total": 6, "own": 3, "census": 3})
        self.assertEqual(value["kinds"]["lsoa"], 2)
        self.assertEqual(value["kinds"]["place"], "≈2,580,000")
        self.assertEqual(value["census"].split(":")[0], "3 in 2 tables, descriptive only")
        self.assertIn("5,200 in 3 categories", value["places"])  # summed from the category counts
        themes = {row["theme"]: row for row in value["themes"]}
        self.assertNotIn("census", themes)
        self.assertEqual(themes["crime"]["top"], ["crime"])
        self.assertIn("get", value["tools"])

    def test_counts_are_of_the_served_scope(self):
        """FLAGS.md CLOSE_KNIT_ENGLAND off: schools, sectors and places counted in London only, no whole-table
        estimates; on: every English row, with the estimates."""
        london = "IN ('uk:region:E12000007')"
        for flag, scoped in (("0", True), ("1", False)):
            reader, seen = Reader(answers=ANSWERS), {}
            original = reader.connection.execute
            reader.connection.execute = lambda sql, params=(): seen.update({sql.split("\n", 1)[0]: sql}) or \
                original(sql, params)
            with mock.patch.dict(os.environ, {"CLOSE_KNIT_ENGLAND": flag}):
                describe(reader)
                describe(reader, kind="place", query="gym")
            counts = seen["-- data-catalogue:counts"]
            self.assertEqual("s.region_code IN ('E12000007')" in counts, scoped, flag)
            self.assertEqual(f"s.borough_id IN (SELECT id FROM area_geography WHERE region_id {london}" in counts,
                             scoped, flag)
            self.assertEqual("pg_class" in counts, not scoped, flag)
            for marker in ("-- data-catalogue:place-categories", "-- data-catalogue:place-brands"):
                self.assertEqual(f"p.lsoa_id IN (SELECT id FROM area_geography WHERE region_id {london}" in
                                 seen[marker], scoped, (flag, marker))
                self.assertNotIn("{scope}", seen[marker])

    def test_top_lists_shrink_to_one_over_the_budget(self):
        self.assertEqual(len(describe(ManyCrimeMetrics(answers=ANSWERS))["value"]["themes"][0]["top"]), 3)
        with mock.patch.dict(data_catalogue.BUDGET, {"summary": 900}):
            body = describe(ManyCrimeMetrics(answers=ANSWERS))
        self.assertTrue(body["truncated"])
        self.assertTrue(all(len(row["top"]) == 1 for row in body["value"]["themes"]))


class LevelsTest(unittest.TestCase):
    def test_a_theme_lists_compact_defs(self):
        body = describe(theme="crime")
        self.assertEqual(body["value"]["metrics"], [
            {"id": "crime", "label": "Crime", "unit": "per 1,000", "period": "2026-06", "coverage": "England",
             "better": "low", "measures": data_catalogue.TEXTS["crime"][0], "not": data_catalogue.TEXTS["crime"][1]}])
        self.assertEqual(body["sources"][0]["name"], "data.police.uk")

    def test_census_is_tables_then_a_table_on_query(self):
        tables = describe(theme="census")["value"]["tables"]
        self.assertEqual(tables, [{"table": "Tenure", "n": 2, "ex": ["census-tenure-owned", "census-tenure-social"]},
                                  {"table": "Religion", "n": 1, "ex": ["census-religion-christian"]}])
        metrics = describe(theme="census", query="tenure")["value"]["metrics"]
        self.assertEqual([row["id"] for row in metrics], ["census-tenure-owned", "census-tenure-social"])
        self.assertTrue(all("better" not in row for row in metrics))

    def test_unknown_theme_is_unknown_field(self):
        with self.assertRaises(DataError) as raised:
            describe(theme="crimes")
        self.assertEqual(raised.exception.body["didYouMean"], ["crime"])

    def test_query_gives_full_defs_and_place_categories(self):
        body = describe(query="crime")
        best = body["value"]["metrics"][0]
        self.assertEqual(best["id"], "crime")
        self.assertEqual(best["levels"], ["lsoa", "msoa", "lad", "rgn"])
        self.assertEqual(best["ranksWithin"], "region")
        self.assertEqual(best["read"], ["query: crime", "get: layers.crime"])
        self.assertLessEqual(size(body), 6144)
        self.assertEqual(describe(query="gym")["value"]["places"], [["gym", "gym", 900]])

    def test_coverage_in_words(self):
        self.assertEqual(data_catalogue.coverage_words([{"scopeId": "uk:nation:E92000001", "share": 0.972}]),
                         "England (97%)")
        self.assertEqual(data_catalogue.coverage_words([{"scopeId": "uk:nation:E92000001", "share": 0.2},
                                                        {"scopeId": "uk:region:E12000007", "share": 1.0}]), "London")
        self.assertIsNone(data_catalogue.coverage_words(None))

    def test_better_end_as_the_layers_tiles(self):
        self.assertEqual(data_catalogue.better({"id": "road-collisions", "direction": "higher-is-more"}), "low")
        self.assertEqual(data_catalogue.better({"id": "food-hygiene", "direction": "higher-is-better"}), "high")
        self.assertIsNone(data_catalogue.better({"id": "price-per-square-metre", "direction": "higher-is-more"}))
        self.assertIsNone(data_catalogue.better({"id": "census-x", "direction": "higher-is-better"}))

    def test_a_kind_lists_its_sections_from_the_registry(self):
        body = describe(kind="lsoa")
        sections = {row["section"]: row for row in body["value"]["sections"]}
        self.assertIn("safety", sections)
        self.assertEqual(sections["standouts"]["headline"], ["tiles", "tags"])
        self.assertTrue(sections["people"]["descriptive"])
        self.assertNotIn("card", sections)
        self.assertIn("card", describe(kind="school")["value"]["sections"])
        self.assertLessEqual(size(body), 8192)

    def test_places_categories_and_brands(self):
        body = describe(kind="place", query="gym")
        self.assertEqual(body["value"]["categories"], [["gym", "gym", 900]])
        self.assertEqual(body["value"]["brands"][0], ["PureGym", 120])
        self.assertLessEqual(size(body), 3072)

    def test_brands_match_categories_else_the_brand_name(self):
        rows = [(row["brand"], row["category"], row["n"]) for row in ANSWERS["data-catalogue:place-brands"]]
        self.assertEqual(data_catalogue.brand_counts(rows, ["gym", "fitness_centre"], "gym"),
                         [["PureGym", 125], ["The Gym Group", 80]])
        self.assertEqual(data_catalogue.brand_counts(rows, None, "GAIL"), [["Gail's", 60]])
        self.assertEqual(data_catalogue.brand_counts(rows, None, "%"), [])
        self.assertEqual(data_catalogue.brand_counts(rows, None, None), [])
        many = [(f"b{n:02}", "cafe", n) for n in range(30)]
        self.assertEqual(len(data_catalogue.brand_counts(many, ["cafe"], "cafe")), data_catalogue.BRANDS)

    def test_brands_are_read_once_per_release_and_scope(self):
        reader, keys = Reader(answers=ANSWERS), []
        reader._cached = lambda release_id, key, load: keys.append(key) or load()
        describe(reader, kind="place", query="gail")
        served = scope.current()
        self.assertIn(("data-catalogue", "brands", served.id, served.regions), keys)
        self.assertNotIn("%(", data_catalogue.BRANDS_SQL)

    def test_schools_custom_and_rankings(self):
        schools = describe(kind="school")["value"]
        self.assertGreater(len(schools["measures"]), 10)
        self.assertEqual(schools["phases"], ["primary", "secondary"])
        presets = describe(kind="custom")["value"]["presets"]
        self.assertTrue(all(set(row) == {"id", "label"} for row in presets))
        self.assertIn("metric:<id>", str(describe(kind="ranking")["value"]))


if __name__ == "__main__":
    unittest.main()
