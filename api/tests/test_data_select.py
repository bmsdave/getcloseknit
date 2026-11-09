"""Select paths of the data API (docs/architecture/mcp-data-api.md §6): facts, list mapping, layers.<id>, didYouMean."""
import unittest

from area_api import data_select
from area_api.data_envelope import DataError

from data_api_fixture import recorded


class FlattenTest(unittest.TestCase):
    def test_tiles_read_as_one_fact_per_tile(self):
        facts = data_select.flatten(recorded("area-standouts"))
        self.assertEqual(facts["safety"], [60.0, 10])  # standing 100 -> the top decile
        self.assertEqual(facts["price"], [9000])  # neutral: no rating
        self.assertNotIn("schemaVersion", facts)
        self.assertNotIn("caveats", facts)

    def test_layers_and_nested_keys(self):
        self.assertEqual(data_select.flatten(recorded("area-layers"))["crime"], [60.0, 10])
        safety = data_select.flatten(recorded("area-safety"))
        self.assertEqual(safety["rate"], 60.0)
        self.assertEqual(safety["trend.changePercent"], 1.7)
        self.assertNotIn("rankScope.name", safety)

    def test_series_only_with_full_and_lists_capped(self):
        safety = recorded("area-safety")
        self.assertNotIn("trend.points", data_select.flatten(safety, full=False))
        self.assertEqual(len(data_select.flatten(safety, full=True)["trend.points"]), 2)
        schools = recorded("area-schools")
        schools["schools"] = schools["schools"] * 30
        self.assertEqual(len(data_select.flatten(schools, full=False)["schools"]), 3)
        self.assertEqual(len(data_select.flatten(schools, full=True)["schools"]), 20)
        # r5 listing-check: a cut list says how long it is (SE15 4QY read as 3 homes, of 31).
        self.assertEqual(data_select.flatten(schools, full=False)["schools.total"], 60)
        self.assertEqual(data_select.flatten(schools, full=True)["schools.total"], 60)
        self.assertNotIn("schools.total", data_select.flatten(recorded("area-schools"), full=False))
        headline = data_select.headline(schools, ("radiusMetres", "schools"))
        self.assertEqual((len(headline["schools"]), headline["schools.total"]), (3, 60))
        first = data_select.flatten(schools, full=False)["schools"][0]
        self.assertEqual((first["id"], first["name"]), ("school:900001", "Fixture Primary School"))

    def test_withheld_keys_keep_their_null(self):
        payload = {"withheld": ["homeValue"], "value": None, "rate": 3}
        self.assertEqual(data_select.flatten(payload), {"rate": 3})
        self.assertEqual(data_select.flatten(payload, keep_null=True), {"value": None, "rate": 3})

    def test_evidence_envelopes_read_as_their_value(self):
        facts = data_select.headline(recorded("area-pack"))
        self.assertTrue(all(not path.startswith("value.") for path in facts))


class PickTest(unittest.TestCase):
    def test_a_path_a_subtree_and_a_path_through_a_list(self):
        safety = recorded("area-safety")
        self.assertEqual(data_select.pick("safety", safety, "rate"), {"rate": 60.0})
        self.assertEqual(set(data_select.pick("safety", safety, "trend")),
                         {"trend.from", "trend.to", "trend.months", "trend.changePercent", "trend.stable", "trend.points"})
        mapped = data_select.pick("schools", recorded("area-schools"), "schools.phase")["schools.phase"]
        self.assertEqual(mapped[0], {"id": "school:900001", "name": "Fixture Primary School", "phase": "primary"})
        self.assertEqual(data_select.pick("layers", recorded("area-layers"), "crime"), {"crime": [60.0, 10]})

    def test_unknown_path_suggests_and_lists(self):
        with self.assertRaises(DataError) as raised:
            data_select.pick("safety", recorded("area-safety"), "rates")
        body = raised.exception.body
        self.assertEqual(body["error"], "unknown-field")
        self.assertEqual(body["field"], "safety.rates")
        self.assertIn("safety.rate", body["didYouMean"])
        self.assertLessEqual(len(body["didYouMean"]), 3)
        self.assertIn("safety.trend.changePercent", body["valid"])

    def test_no_mini_language(self):
        for path in ("safety.types[0]", "layers.*", "max(safety.rate)", "safety.rate > 3", ""):
            with self.assertRaises(DataError, msg=path):
                data_select.split(path)
        self.assertEqual(data_select.split("Safety.trend.changePercent"), ("safety", "trend.changePercent"))
        self.assertEqual(data_select.split("layers"), ("layers", ""))


if __name__ == "__main__":
    unittest.main()
