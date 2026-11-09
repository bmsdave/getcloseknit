"""Named queries (§7.8): metric:, custom:, lens:, school: expand to query parameters; the others override."""
import unittest

from area_api import data_saved
from area_api.data_envelope import DataError


class SavedTests(unittest.TestCase):
    def test_metric_ranks_by_one_metric(self):
        self.assertEqual(data_saved.expand({"saved": "metric:crime"}),
                         {"kind": "area", "sort": {"metric": "crime"}, "fields": ["crime"]})

    def test_custom_sorts_by_the_preset(self):
        expanded = data_saved.expand({"saved": "custom:gyms"})
        self.assertEqual(expanded["sort"], {"metric": "custom:gyms"})

    def test_lens_reads_msoas_by_default(self):
        self.assertEqual(data_saved.expand({"saved": "lens:gyms"})["level"], "msoa")
        self.assertEqual(data_saved.expand({"saved": "lens:gyms", "level": "lad"})["level"], "lad")

    def test_school_axis_is_a_school_query(self):
        expanded = data_saved.expand({"saved": "school:attainment-8"})
        self.assertEqual(expanded, {"kind": "school", "saved": "school:attainment-8"})

    def test_the_call_overrides_the_saved_parts(self):
        expanded = data_saved.expand({"saved": "metric:crime", "scope": "london", "sort": {"metric": "crime",
                                                                                           "dir": "desc"}})
        self.assertEqual((expanded["scope"], expanded["sort"]["dir"]), ("london", "desc"))

    def test_an_unknown_name_lists_the_kinds(self):
        with self.assertRaises(DataError) as caught:
            data_saved.expand({"saved": "lens:gymz"})
        payload = caught.exception.body
        self.assertEqual(payload["error"], "unknown-field")
        self.assertIn("lens:gyms", payload["didYouMean"])

    def test_listing_for_describe_data(self):
        listing = data_saved.list_saved()
        self.assertEqual([entry["name"] for entry in listing][:2], ["metric:<id>", "custom:<preset>"])
        self.assertTrue(all("expandsTo" in entry for entry in listing))


if __name__ == "__main__":
    unittest.main()
