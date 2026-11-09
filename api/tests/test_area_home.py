"""Home theme (area-home.v1): can I extend, broadband and settledness, ranked against London."""
import unittest

from area_api import home

RESTRICTION = {"geography_id": "uk:lsoa:E01000842", "area_m2": 100_000.0, "conservation_m2": 60_000.0,
               "article4_m2": 30_000.0, "restricted_m2": 70_000.0, "share": 0.7, "listed_grade_i": 1,
               "listed_grade_ii_star": 0, "listed_grade_ii": 1203, "region_percentile": 91, "london_share": 0.2266,
               "article4_release_id": "src-a4", "listed_release_id": "src-he", "conservation_release_id": "src-gla"}
BROADBAND = {"geography_id": "uk:lsoa:E01000842", "premises": 795, "gigabit_premises": 794, "share": 0.9987,
             "region_percentile": 88, "london_share": 0.9121, "source_release_id": "src-ofcom"}
SETTLED = {"geography_id": "uk:lsoa:E01000842", "residents": 1409, "same_address": 1154, "share": 0.819,
           "region_percentile": 19, "london_share": 0.868, "source_release_id": "src-ts019"}
BOROUGH = {"id": "uk:lad:E09000007", "name": "Camden", "article4_areas": 21, "coverage_release_id": "src-a4",
           "full_fibre_share": 0.8596, "fibre_release_id": "src-ofcom"}


class Loaded:
    def __init__(self, **rows):
        self.rows = {"restriction": RESTRICTION, "broadband": BROADBAND, "settled": SETTLED, "borough": BOROUGH,
                     "article4-other": [], **rows}

    def execute(self, sql, params=()):
        part = sql.split("\n", 1)[0].removeprefix("-- evidence:area-home-")
        row = self.rows[part]
        if isinstance(row, list):
            return row
        return [row] if row else []


class HomeValueTests(unittest.TestCase):
    def test_all_three_layers_with_london_context(self):
        value = home.home_value(Loaded(), "uk:lsoa:E01000842")
        self.assertEqual(value["extend"]["restrictedShare"], 0.7)
        self.assertEqual(value["extend"]["listed"], {"gradeI": 1, "gradeIIStar": 0, "gradeII": 1203, "total": 1204})
        self.assertEqual(value["extend"]["article4Data"], "published")
        self.assertEqual(value["broadband"]["boroughFullFibreShare"], 0.8596)
        self.assertEqual(value["settled"]["regionPercentile"], 19)
        self.assertEqual(value["sourceVersions"], ["src-a4", "src-gla", "src-he", "src-ofcom", "src-ts019"])
        self.assertEqual(value["notes"], [
            "70% of the land is in a conservation area or under Article 4: most extensions need planning permission there",
            "1,204 listed buildings (1 grade I or II*)",
            "Gigabit broadband available to 100% of homes (London 91%)",
            "82% of residents lived at the same address a year earlier (London 87%)",
        ])

    def test_unpublished_article4_is_said_never_read_as_none(self):
        borough = {**BOROUGH, "name": "Islington", "article4_areas": 0}
        value = home.home_value(Loaded(borough=borough, restriction={**RESTRICTION, "restricted_m2": 0.0, "share": 0.0,
                                                                     "listed_grade_i": 0, "listed_grade_ii": 0}),
                                "uk:lsoa:E01002718")
        self.assertEqual(value["extend"]["article4Data"], "not-published")
        self.assertIn("No conservation area or householder Article 4 direction mapped here", value["notes"])
        self.assertIn("Islington has not published Article 4 data: check the council's map", value["notes"])

    def test_other_article4_directions_are_said_never_read_as_none(self):
        """r5 listing-check: E17 4PP read "no Article 4 direction recorded"; planning.data has three directions
        (A4D768-770, change of use) over the whole of Lloyd Park's LSOA, none of them on householder works."""
        restriction = {**RESTRICTION, "conservation_m2": 13_570.0, "article4_m2": 0.0, "restricted_m2": 13_570.0,
                       "share": 0.1357}
        other = [{"id": "pd:7010006756", "reference": "A4D768", "share": 1.0},
                 {"id": "pd:7010006757", "reference": "A4D769", "share": 1.0},
                 {"id": "pd:7010006758", "reference": "A4D770", "share": 0.9999},
                 {"id": "pd:7010006477", "reference": "A4D481", "share": 0.0012}]  # an edge sliver: not counted
        value = home.home_value(Loaded(restriction=restriction, **{"article4-other": other}), "uk:lsoa:E01004460")
        extend = value["extend"]
        self.assertEqual(extend["article4Share"], 0.0)
        self.assertEqual(extend["otherArticle4"]["count"], 3)
        self.assertEqual(extend["otherArticle4"]["share"], 1.0)
        self.assertEqual(extend["otherArticle4"]["directions"][0],
                         {"reference": "A4D768", "share": 1.0,
                          "verifyUrl": "https://www.planning.data.gov.uk/entity/7010006756"})
        self.assertIn("3 other Article 4 directions (not on householder works) cover 100% of the land: "
                      "check what each restricts at its planning.data page", value["notes"])
        # Two directions on 40% and 30%: the share is the largest one's, so the note says "at least" (their union
        # may be larger), never a figure the directions together could exceed.
        partly = [{"id": "pd:1", "reference": "A", "share": 0.4}, {"id": "pd:2", "reference": "B", "share": 0.3}]
        notes = home.home_value(Loaded(restriction=restriction, **{"article4-other": partly}), "uk:lsoa:E01004460")
        self.assertIn("2 other Article 4 directions (not on householder works) cover at least 40% of the land: "
                      "check what each restricts at its planning.data page", notes["notes"])
        self.assertEqual(home.home_value(Loaded(), "uk:lsoa:E01000842")["extend"]["otherArticle4"],
                         {"share": 0.0, "count": 0, "directions": []})

    def test_gets_home_headline_keeps_every_article4_fact(self):
        from area_api import data_sections, data_select
        other = [{"id": "pd:7010006756", "reference": "A4D768", "share": 1.0}]
        value = home.home_value(Loaded(**{"article4-other": other}), "uk:lsoa:E01004460")
        facts = data_select.headline({"available": True, **value}, data_sections.REGISTRY["home"].headline)
        self.assertEqual(facts["extend.article4Data"], "published")
        self.assertEqual(facts["extend.otherArticle4.count"], 1)
        self.assertEqual(facts["extend.otherArticle4.directions"][0]["verifyUrl"],
                         "https://www.planning.data.gov.uk/entity/7010006756")

    def test_outside_london_compares_with_the_region_and_unpublished_conservation_is_unknown(self):
        restriction = {**RESTRICTION, "region_code": "E12000002", "conservation_release_id": None,
                       "conservation_m2": 0.0}
        value = home.home_value(Loaded(restriction=restriction, broadband={**BROADBAND, "region_code": "E12000002"}),
                                "uk:lsoa:E01005000")
        self.assertEqual(value["rankScope"], {"code": "E12000002", "name": "North West"})
        self.assertIsNone(value["extend"]["conservationShare"])
        self.assertIn("Gigabit broadband available to 100% of homes (North West 91%)", value["notes"])
        self.assertEqual(value["sourceVersions"], ["src-a4", "src-he", "src-ofcom", "src-ts019"])
        for sql in (home.RESTRICTION_SQL, home.BROADBAND_SQL):
            self.assertIn("JOIN area_region rg ON rg.area_id = g.id", sql)

    def test_layers_load_independently(self):
        value = home.home_value(Loaded(restriction=None, broadband=None), "uk:lsoa:E01000842")
        self.assertIsNone(value["extend"])
        self.assertIsNone(value["broadband"])
        self.assertEqual(value["notes"], ["82% of residents lived at the same address a year earlier (London 87%)"])

    def test_nothing_loaded_is_none(self):
        self.assertIsNone(home.home_value(Loaded(restriction=None, broadband=None, settled=None), "uk:lsoa:E01000842"))

        class Missing:
            def execute(self, sql, params=()):
                raise RuntimeError("relation area_restriction does not exist")

        self.assertIsNone(home.home_value(Missing(), "uk:lsoa:E01000842"))


if __name__ == "__main__":
    unittest.main()
