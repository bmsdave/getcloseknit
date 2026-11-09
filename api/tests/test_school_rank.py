"""Custom school ranking (issue #197): the shared scorer, validation, the pupil-mix flag and the payload."""
import os
import unittest
from unittest import mock

from area_api import personal_places, school_rank, schools
from area_api.app import PRIVATE_TOOLS
from area_api.ratelimit import TOOL_POLICY
from area_api.tools import TOOLS
from area_api.toolspec import InvalidToolArguments


def criterion(measure, weight=3, direction="", must_min=None, must_max=None, withheld=False):
    return {"measure": school_rank.BY_ID[measure], "weight": weight,
            "direction": direction or school_rank.BY_ID[measure].default_direction,
            "must_min": must_min, "must_max": must_max, "withheld": withheld}


def school(name, values):
    return {"name": name, "values": values}


def value(v, cohort=None, year="2024/25"):
    return {"value": v, "year": year, "cohortSize": cohort, "sourceRelease": "rel-test"}


FLAG_OFF = {"CLOSE_KNIT_SCHOOL_PUPIL_MIX_RANKED": "0", "CLOSE_KNIT_ACCESS": "", "CLOSE_KNIT_ENGLAND": "0"}
FLAG_ON = {**FLAG_OFF, "CLOSE_KNIT_SCHOOL_PUPIL_MIX_RANKED": "1"}


class ScorerTests(unittest.TestCase):
    def test_small_cohort_does_not_win(self):
        # 92 on 12 pupils must not outrank 87 on 90 under the default minimum of 30.
        scored = {"100001": school("Small", {"ks4-attainment8": value(92.0, 12)}),
                  "100002": school("Steady", {"ks4-attainment8": value(87.0, 90)})}
        ranked, excluded, unscored = school_rank.score_schools(scored, [criterion("ks4-attainment8")], 30)
        self.assertEqual([row["urn"] for row in ranked], ["100002"])
        self.assertEqual(ranked[0]["score"], 100.0)
        self.assertEqual(unscored, ["100001"])
        self.assertEqual(excluded, {})

    def test_missing_values_renormalise_never_zero(self):
        scored = {"100001": school("Both", {"ks4-attainment8": value(50.0, 90), "ks4-em-grade5": value(60.0, 90)}),
                  "100002": school("One", {"ks4-attainment8": value(40.0, 90)})}
        ranked, _, _ = school_rank.score_schools(scored, [criterion("ks4-attainment8"), criterion("ks4-em-grade5")], 30)
        one = next(row for row in ranked if row["urn"] == "100002")
        self.assertEqual(one["score"], 50.0)
        self.assertEqual(one["missing"], ["ks4-em-grade5"])
        self.assertEqual(one["coverage"], 0.5)

    def test_under_half_the_weight_is_unscored(self):
        # One top figure out of three criteria must not outrank a school with all three.
        criteria = [criterion("ks4-attainment8"), criterion("ks4-em-grade5"), criterion("ks4-progress8")]
        scored = {"100001": school("All three", {"ks4-attainment8": value(50.0, 90), "ks4-em-grade5": value(50.0, 90),
                                                 "ks4-progress8": value(0.1, 90)}),
                  "100002": school("One", {"ks4-attainment8": value(80.0, 90)})}
        ranked, _, unscored = school_rank.score_schools(scored, criteria, 30)
        self.assertEqual([row["urn"] for row in ranked], ["100001"])
        self.assertEqual(unscored, ["100002"])

    def test_must_ranges_drop_schools_and_those_without_a_value(self):
        scored = {"100001": school("Inside", {"ks4-attainment8": value(50.0, 90)}),
                  "100002": school("Outside", {"ks4-attainment8": value(20.0, 90)}),
                  "100003": school("Unknown", {})}
        ranked, excluded, _ = school_rank.score_schools(scored, [criterion("ks4-attainment8", must_min=40.0)], 30)
        self.assertEqual([row["urn"] for row in ranked], ["100001"])
        self.assertIn("below the minimum 40", excluded["100002"])
        self.assertIn("no published value", excluded["100003"])

    def test_direction_lower_and_weights(self):
        scored = {"100001": school("Calm", {"absence-overall-percent": value(3.0), "ks4-attainment8": value(40.0, 90)}),
                  "100002": school("Absent", {"absence-overall-percent": value(9.0), "ks4-attainment8": value(60.0, 90)})}
        criteria = [criterion("absence-overall-percent", weight=5), criterion("ks4-attainment8", weight=1)]
        ranked, _, _ = school_rank.score_schools(scored, criteria, 30)
        self.assertEqual([row["urn"] for row in ranked], ["100001", "100002"])
        self.assertEqual(ranked[0]["parts"][0]["percentile"], 100.0)
        self.assertEqual(ranked[0]["parts"][0]["year"], "2024/25")

    def test_ties_share_the_best_rank(self):
        scored = {f"10000{i}": school(f"S{i}", {"ks4-attainment8": value(v, 90)}) for i, v in enumerate([50.0, 50.0, 40.0])}
        ranked, _, _ = school_rank.score_schools(scored, [criterion("ks4-attainment8")], 30)
        self.assertEqual([row["rank"] for row in ranked], [1, 1, 3])

    def test_withheld_criterion_scores_nothing_and_ignores_its_must(self):
        scored = {"100001": school("A", {"census-fsm6-percent": value(5.0), "ks4-attainment8": value(40.0, 90)}),
                  "100002": school("B", {"census-fsm6-percent": value(50.0), "ks4-attainment8": value(60.0, 90)})}
        criteria = [criterion("census-fsm6-percent", weight=5, must_max=10.0, withheld=True), criterion("ks4-attainment8")]
        ranked, excluded, _ = school_rank.score_schools(scored, criteria, 30)
        self.assertEqual(excluded, {})
        self.assertEqual([row["urn"] for row in ranked], ["100002", "100001"])
        self.assertEqual({part["measure"] for row in ranked for part in row["parts"]}, {"ks4-attainment8"})

    def test_percentiles_and_trend_slope(self):
        self.assertEqual(school_rank.percentiles({"a": 1.0, "b": 2.0, "c": 2.0, "d": 3.0}, "higher"),
                         {"d": 100.0, "b": 75.0, "c": 75.0, "a": 25.0})
        self.assertEqual(school_rank.percentiles({"a": 1.0, "b": 2.0}, "lower"), {"a": 100.0, "b": 50.0})
        self.assertAlmostEqual(school_rank.trend_slope([40.0, 42.0, 44.0]), 2.0)
        self.assertAlmostEqual(school_rank.trend_slope([50.0, 47.0, 44.0]), -3.0)


class ValidationTests(unittest.TestCase):
    def validate(self, **overrides):
        return school_rank.validate_rank_request({"criteria": [{"measure": "ks4-attainment8"}], **overrides})

    def test_defaults(self):
        with mock.patch.dict(os.environ, FLAG_OFF):
            request = self.validate()
        self.assertEqual((request["pool"], request["region"], request["phase"], request["min_cohort"]),
                         ("region", "E12000007", "all", 30))
        self.assertEqual(request["criteria"][0]["direction"], "higher")

    def test_refusals(self):
        with mock.patch.dict(os.environ, FLAG_OFF):
            for overrides, text in (({"criteria": [{"measure": "nope"}]}, "unknown measure"),
                                    ({"pool": "near"}, "needs lat and lng"),
                                    ({"pool": "near", "lat": 53.48, "lng": -2.24}, "outside London"),
                                    ({"pool": "council"}, "needs council"),
                                    ({"pool": "region", "region": "E12000002"}, "outside London"),
                                    ({"pool": "england"}, "needs England coverage"),
                                    ({"min_cohort": 5}, "min_cohort"),
                                    ({"filter": "zz.q"}, "invalid filter"),
                                    ({"criteria": [{"measure": "ks4-attainment8"}, {"measure": "ks4-attainment8"}]},
                                     "named twice"),
                                    ({"criteria": [{"measure": "ks4-attainment8", "must_min": 5, "must_max": 1}]},
                                     "must_min"),
                                    ({"extra": 1}, "extra")):
                with self.subTest(overrides=overrides), self.assertRaisesRegex(InvalidToolArguments, text):
                    self.validate(**overrides)

    def test_pupil_mix_flag(self):
        with mock.patch.dict(os.environ, FLAG_OFF):
            off = self.validate(criteria=[{"measure": "census-eal-percent"}])
            catalogue = school_rank.list_measures()
        self.assertTrue(off["criteria"][0]["withheld"])
        self.assertEqual(catalogue["withheld"], ["pupilMixRanked"])
        eal = next(m for m in catalogue["measures"] if m["id"] == "census-eal-percent")
        self.assertEqual((eal["pupilMix"], eal["rankable"]), (True, False))
        with mock.patch.dict(os.environ, FLAG_ON):
            on = self.validate(criteria=[{"measure": "census-eal-percent"}])
            self.assertEqual(school_rank.list_measures()["withheld"], [])
        self.assertFalse(on["criteria"][0]["withheld"])

    def test_registered_as_private_expensive_tools(self):
        self.assertIn("rank_schools", TOOLS)
        self.assertIn("list_school_measures", TOOLS)
        self.assertIn("rank_schools", PRIVATE_TOOLS)
        self.assertIn("rank_schools", TOOL_POLICY)


class FakeConnection:
    """Answers the ranking's queries by their leading comment."""

    def __init__(self, observations, standing=()):
        self.observations, self.standing = observations, list(standing)

    def execute(self, sql, params=None):
        tag = sql.split("\n", 1)[0]
        if "evidence:standing-inspections" in tag:
            return [row for row in self.standing if row["urn"] in params[0]]
        if "school-rank:pool-independent" in tag:
            return [{"urn": "900001"}]
        if "school-rank:pool" in tag:
            return [{"urn": urn} for urn in ("100001", "100002", "100003")]
        if "independent-school-table" in tag:
            return [{"t": True}]
        if "school-rank:observation" in tag:
            return [row for row in self.observations if row["urn"] in params["urns"]]
        raise AssertionError(f"unexpected query: {tag}")


POINTS = [
    {"urn": "100001", "name": "Alpha", "phase": "secondary", "kind": "state", "stage": "secondary", "ofsted": "good"},
    {"urn": "100002", "name": "Beta", "phase": "secondary", "kind": "state", "stage": "secondary", "ofsted": "good",
     "selective": True},
    {"urn": "100003", "name": "Gamma", "phase": "primary", "kind": "state", "stage": "primary", "ofsted": "good"},
    {"urn": "100004", "name": "Outside the pool", "phase": "secondary", "kind": "state", "stage": "secondary"},
    {"urn": "900001", "name": "Private", "phase": "secondary", "kind": "independent", "stage": "secondary"},
]


class RecordingConnection(FakeConnection):
    def __init__(self, observations, pool=("100001", "100002", "100003")):
        super().__init__(observations)
        self.pool, self.calls = pool, []

    def execute(self, sql, params=None):
        self.calls.append((sql, params))
        if "school-rank:pool" in sql.split("\n", 1)[0]:
            return [{"urn": urn} for urn in self.pool] if "pool-independent" not in sql else []
        return super().execute(sql, params)


class CouncilPoolTests(unittest.TestCase):
    """GIAS and the ONS name some councils inverted ("Kingston upon Hull, City of"); DfE's tables do not."""

    def test_the_council_key_reads_inverted_and_case_variants_as_one(self):
        for name in ("Kingston upon Hull, City of", "Kingston Upon Hull", " kingston upon  hull "):
            self.assertEqual(school_rank.council_key(name), "kingston upon hull", name)
        self.assertEqual(school_rank.council_key("Bristol, City of"), "bristol")
        self.assertEqual(school_rank.council_key("Herefordshire, County of"), "herefordshire")
        self.assertEqual(school_rank.council_key("City of London"), "city of london")

    def test_the_pool_matches_the_council_by_its_key(self):
        connection = RecordingConnection([])
        with mock.patch.dict(os.environ, FLAG_OFF):
            request = school_rank.validate_rank_request({"criteria": [{"measure": "ks4-attainment8"}],
                                                         "pool": "council", "council": "Bristol, City of"})
            payload = school_rank.rank(connection, request, "rel-1", lambda: POINTS)
        sql, params = next(call for call in connection.calls if call[0].startswith("-- school-rank:pool\n"))
        self.assertIn("regexp_replace(lower(btrim(s.attributes ->> 'localAuthority'))", sql)
        self.assertEqual(params["council"], "bristol")
        self.assertEqual(payload["pool"]["label"], "Bristol, City of")

    def test_an_empty_council_pool_says_the_name_matched_nothing(self):
        with mock.patch.dict(os.environ, FLAG_OFF):
            request = school_rank.validate_rank_request({"criteria": [{"measure": "ks4-attainment8"}],
                                                         "pool": "council", "council": "Nowhere"})
            payload = school_rank.rank(RecordingConnection([], pool=()), request, "rel-1", lambda: POINTS)
        self.assertTrue(any("No school lists its local authority as 'Nowhere'" in warning
                            for warning in payload["warnings"]))


class MeasureValuesTests(unittest.TestCase):
    def test_values_are_read_per_measure_and_pupil_mix_is_withheld_with_the_flag_off(self):
        observations = [{"urn": "100001", "value": 48.0, "cohort_size": 120, "academic_year": "2024/25",
                         "source_release_id": "ks4-2025"}]
        with mock.patch.dict(os.environ, FLAG_OFF):
            values, withheld = school_rank.measure_values(FakeConnection(observations),
                                                          ["ks4-attainment8", "census-fsm6-percent"], ["100001"])
        self.assertEqual(values["100001"]["ks4-attainment8"]["value"], 48.0)
        self.assertEqual(withheld, ["census-fsm6-percent"])


class RankPayloadTests(unittest.TestCase):
    def test_rank_payload(self):
        observations = [{"urn": "100001", "value": 48.0, "cohort_size": 120, "academic_year": "2024/25",
                         "source_release_id": "ks4-2025"},
                        {"urn": "100002", "value": 55.0, "cohort_size": 150, "academic_year": "2024/25",
                         "source_release_id": "ks4-2025"}]
        with mock.patch.dict(os.environ, FLAG_OFF):
            request = school_rank.validate_rank_request(
                {"criteria": [{"measure": "ks4-attainment8", "weight": 5}, {"measure": "census-fsm6-percent"}],
                 "phase": "secondary"})
            payload = school_rank.rank(FakeConnection(observations), request, "rel-1", lambda: POINTS)
        self.assertEqual(payload["schemaVersion"], "school-rank.v1")
        self.assertEqual([(row["name"], row["rank"]) for row in payload["schools"]], [("Beta", 1), ("Alpha", 2)])
        self.assertEqual(payload["pool"]["label"], "London")
        self.assertEqual(payload["pool"]["stateSchools"], 2)
        self.assertEqual([school["name"] for school in payload["independent"]], ["Private"])
        self.assertEqual(payload["withheldCriteria"], ["census-fsm6-percent"])
        self.assertEqual(payload["withheld"], ["pupilMixRanked"])
        self.assertEqual(payload["sources"], ["ks4-2025"])
        self.assertIn("never promises a school place", payload["caveats"][0])
        self.assertEqual([(row["name"], row["selective"]) for row in payload["schools"]],
                         [("Beta", True), ("Alpha", False)])
        self.assertIn("Selective (grammar) schools: Beta. They admit by entrance exam, so their results partly "
                      "reflect who they admit, and living nearby gives no place.", payload["warnings"])
        self.assertNotIn("metres", payload["schools"][0], "no area_id, no distance")

    def test_ofsted_grade_has_date_and_link(self):
        # Round 3 m16: a grade with no date read as current. Each ranked school carries its standing inspection's
        # date, framework and the Ofsted page to check it on.
        observations = [{"urn": urn, "value": value, "cohort_size": 120, "academic_year": "2024/25",
                         "source_release_id": "ks4-2025"} for urn, value in (("100001", 48.0), ("100002", 55.0))]
        standing = [{"urn": "100001", "standing_framework": "eif-2019", "standing_overall": 2,
                     "standing_date": "2022-07-13"}]
        with mock.patch.dict(os.environ, FLAG_OFF):
            request = school_rank.validate_rank_request({"criteria": [{"measure": "ks4-attainment8"}],
                                                        "phase": "secondary"})
            payload = school_rank.rank(FakeConnection(observations, standing), request, "rel-1", lambda: POINTS)
        rows = {row["urn"]: row for row in payload["schools"]}
        # r5 m16 (persona-checks-cold-2): the grade, its date and the Ofsted page sit on the row itself.
        alpha = rows["100001"]
        self.assertEqual((alpha["grade"], alpha["inspectionFramework"], alpha["inspectionDate"], alpha["verifyUrl"]),
                         ("Good", "legacy-overall", "2022-07-13", "https://reports.ofsted.gov.uk/provider/ELS/100001"))
        self.assertEqual(alpha["inspectionNote"], schools.OLD_GRADE_NOTE)  # July 2022 is over three years ago
        self.assertNotIn("standingInspection", alpha)
        beta = rows["100002"]  # no inspection row: no grade claimed, the Ofsted page still given
        self.assertNotIn("grade", beta)
        self.assertEqual(beta["verifyUrl"], "https://reports.ofsted.gov.uk/provider/ELS/100002")
        self.assertEqual(beta["resultsUrl"], "https://www.compare-school-performance.service.gov.uk/school/100002")

    def test_area_id_gives_every_school_metres(self):
        observations = [{"urn": urn, "value": value, "cohort_size": 60, "academic_year": "2024/25",
                         "source_release_id": "ks2-2025"} for urn, value in (("100001", 70.0), ("100003", 80.0))]
        points = [{**point, "latitude": 51.5, "longitude": -0.1 + 0.01 * index} for index, point in enumerate(POINTS)]
        area = {"geography_id": "uk:lsoa:E01000001", "lat": 51.5, "lon": -0.1}
        with mock.patch.dict(os.environ, FLAG_OFF):
            # find_areas' spelling of the measure is accepted.
            request = school_rank.validate_rank_request(
                {"criteria": [{"measure": "ks2RwmExpected"}], "area_id": "uk:lsoa:E01000001"})
            with mock.patch.object(personal_places, "area_point", return_value=area) as lookup:
                payload = school_rank.rank(FakeConnection(observations), request, "rel-1", lambda: points)
        lookup.assert_called_once_with(mock.ANY, "rel-1", "uk:lsoa:E01000001")
        self.assertEqual(request["criteria"][0]["measure"].id, "ks2-rwm-expected")
        self.assertEqual([(row["name"], row["metres"]) for row in payload["schools"]], [("Gamma", 1380), ("Alpha", 0)])
        self.assertEqual(payload["independent"][0]["metres"], 2770)
        self.assertEqual(payload["pool"]["areaId"], "uk:lsoa:E01000001")
        self.assertIn(school_rank.DISTANCE_CAVEAT, payload["caveats"])

    def test_unknown_area_id_is_refused(self):
        with mock.patch.dict(os.environ, FLAG_OFF):
            request = school_rank.validate_rank_request(
                {"criteria": [{"measure": "ks4-attainment8"}], "area_id": "uk:lsoa:E01999999"})
            with mock.patch.object(personal_places, "area_point", return_value=None), \
                    self.assertRaisesRegex(InvalidToolArguments, "unknown area_id"):
                school_rank.rank(FakeConnection([]), request, "rel-1", lambda: POINTS)

    def test_near_pool_centres_on_area_id_inside_the_scope(self):
        with mock.patch.dict(os.environ, FLAG_OFF):
            request = school_rank.validate_rank_request(
                {"criteria": [{"measure": "ks4-attainment8"}], "pool": "near", "area_id": "uk:lsoa:E01000001"})
            inside = {"geography_id": "uk:lsoa:E01000001", "lat": 51.5, "lon": -0.1}
            with mock.patch.object(personal_places, "area_point", return_value=inside):
                payload = school_rank.rank(FakeConnection([]), request, "rel-1", lambda: POINTS)
            self.assertEqual((payload["pool"]["lat"], payload["pool"]["lng"]), (51.5, -0.1))
            # London only (CLOSE_KNIT_ENGLAND off): a Manchester LSOA cannot centre the pool.
            outside = {"geography_id": "uk:lsoa:E01005000", "lat": 53.48, "lon": -2.24}
            with mock.patch.object(personal_places, "area_point", return_value=outside), \
                    self.assertRaisesRegex(InvalidToolArguments, "outside"):
                school_rank.rank(FakeConnection([]), request, "rel-1", lambda: POINTS)


if __name__ == "__main__":
    unittest.main()
