"""query(kind: school) translates to a rank_schools request and keeps its order (§7.2 school filters)."""
import unittest
from unittest import mock

from area_api import data_query, data_query_schools, scope
from area_api.data_envelope import DataError
from area_api.toolspec import InvalidToolArguments

from tests.data_fakes import FakeConnection, context

SCHOOLS = [{"urn": "100001", "name": "Alpha School", "score": 91.5, "parts": []},
           {"urn": "100002", "name": "Beta School", "score": 88.0, "parts": []},
           {"urn": "100003", "name": "Gamma School", "score": 70.25, "parts": []}]


def run(args):
    ctx = context(FakeConnection())
    ctx.reader.rank_answer = {**ctx.reader.rank_answer, "schools": SCHOOLS, "rankedCount": 3,
                              "sources": ["src-dfe-2025"], "caveats": ["No place is promised."]}
    with mock.patch.object(scope, "current", return_value=scope.ENGLAND):
        answer = data_query.query(ctx, data_query.QueryInput.model_validate({"kind": "school", **args}))
    return answer, ctx.reader.rank_requests


def run_with(schools, args):
    ctx = context(FakeConnection())
    ctx.reader.rank_answer = {**ctx.reader.rank_answer, "schools": schools, "rankedCount": len(schools)}
    with mock.patch.object(scope, "current", return_value=scope.ENGLAND):
        answer = data_query.query(ctx, data_query.QueryInput.model_validate({"kind": "school", **args}))
    return answer, ctx.reader.rank_requests


class SchoolQueryTests(unittest.TestCase):
    def setUp(self):
        data_query.clear_cache()

    def test_a_council_scope_and_filters_become_one_rank_schools_request(self):
        answer, requests = run({"scope": "uk:lad:E09000007", "filters": [{"phase": "secondary"},
                                                                        {"ofsted": ["out", "good"]},
                                                                        {"measure": "ks4-progress8", "min": 0}],
                                "sort": {"metric": "ks4-attainment8"}})

        self.assertEqual(requests, [{"criteria": [{"measure": "ks4-attainment8", "weight": 5},
                                                  {"measure": "ks4-progress8", "weight": 1, "must_min": 0.0}],
                                     "pool": "council", "council": "Camden", "phase": "secondary",
                                     "filter": "o.out.good", "limit": 10}])
        self.assertEqual(answer["schemaVersion"], "tool-query.v1")
        self.assertEqual([item["id"] for item in answer["value"]["items"]], ["school:100001", "school:100002",
                                                                             "school:100003"])
        self.assertEqual(answer["value"]["items"][0], {"id": "school:100001", "name": "Alpha School", "rank": 1,
                                                       "score": 91.5, "url": answer["value"]["items"][0]["url"]})
        self.assertEqual(answer["as"], {"tool": "rank_schools", "args": requests[0]})

    def test_near_a_bare_lsoa_code_reads_its_stored_id(self):
        _, requests = run({"filters": [{"phase": "primary"}, {"near": "E01000001", "within_m": 800}]})
        self.assertEqual((requests[0]["pool"], requests[0]["area_id"]), ("near", "uk:lsoa:E01000001"))

    def test_near_an_area_is_the_near_pool(self):
        _, requests = run({"filters": [{"phase": "primary"}, {"near": "uk:lsoa:E01000001", "within_m": 800}]})
        request = requests[0]
        self.assertEqual((request["pool"], request["area_id"], request["radius_km"]), ("near", "uk:lsoa:E01000001", 0.8))
        self.assertEqual(request["criteria"], [{"measure": "ks2-rwm-expected", "weight": 5}])

    def test_region_and_england_scopes(self):
        _, requests = run({"scope": "london", "filters": [{"phase": "secondary"}]})
        self.assertEqual((requests[0]["pool"], requests[0]["region"]), ("region", "E12000007"))
        _, requests = run({"scope": "england", "filters": [{"phase": "secondary"}]})
        self.assertEqual(requests[0]["pool"], "england")

    def test_pages_slice_the_ranked_list(self):
        answer, requests = run({"filters": [{"phase": "secondary"}], "page": 2, "page_size": 2})
        self.assertEqual(requests[0]["limit"], 4)
        self.assertEqual([item["rank"] for item in answer["value"]["items"]], [3])
        self.assertEqual(answer["total"], 3)
        self.assertNotIn("next", answer)

    def test_an_unknown_measure_names_the_close_ones(self):
        with self.assertRaises(DataError) as caught:
            run({"filters": [{"phase": "secondary"}], "sort": {"metric": "ks4-attainment9"}})
        self.assertEqual(caught.exception.body["error"], "unknown-field")
        self.assertIn("ks4-attainment8", caught.exception.body["didYouMean"])

    def test_fields_come_back_per_school_beside_the_sort_measure(self):
        schools = [{**SCHOOLS[0], "parts": [{"measure": "ks2-rwm-expected", "value": 81.0}]},
                   {**SCHOOLS[1], "parts": [{"measure": "ks2-rwm-expected", "value": 77.0}]}]
        loaded = {"100001": {"admissions-first-choice-not-offered": {"value": 12.5}},
                  "100002": {"ofsted-report-card-lowest": {"value": 4.0}}}
        with mock.patch("area_api.school_rank.measure_values", return_value=(loaded, [])) as values:
            answer, requests = run_with(schools, {
                "filters": [{"phase": "primary"}], "sort": {"metric": "ks2-rwm-expected", "dir": "desc"},
                "fields": ["ks2-rwm-expected", "ofsted-report-card-lowest", "admissions-first-choice-not-offered"]})
        self.assertEqual(values.call_args.args[1:], (["ofsted-report-card-lowest", "admissions-first-choice-not-offered"],
                                                     ["100001", "100002"]))
        self.assertEqual(requests[0]["criteria"], [{"measure": "ks2-rwm-expected", "weight": 5, "direction": "higher"}])
        items = answer["value"]["items"]
        self.assertEqual(items[0]["f"], {"ks2-rwm-expected": 81.0, "ofsted-report-card-lowest": None,
                                         "admissions-first-choice-not-offered": 12.5})
        self.assertEqual(items[1]["f"], {"ks2-rwm-expected": 77.0, "ofsted-report-card-lowest": 4.0,
                                         "admissions-first-choice-not-offered": None})
        self.assertEqual(answer["defs"]["admissions-first-choice-not-offered"]["unit"], "percent")

    def test_a_withheld_field_keeps_its_key_and_a_group_stat_is_named(self):
        with mock.patch("area_api.school_rank.measure_values", return_value=({}, ["census-fsm6-percent"])):
            answer, _ = run_with(SCHOOLS[:1], {"filters": [{"phase": "primary"}],
                                               "fields": ["census-fsm6-percent", {"stat": "median", "metric": "x"}]})
        self.assertEqual(answer["value"]["items"][0]["f"], {"census-fsm6-percent": None})
        self.assertIn("pupilMixRanked", answer["withheld"])
        self.assertTrue(any("{'stat': 'median', 'metric': 'x'}" in caveat and "not shown" in caveat
                            for caveat in answer["caveats"]))

    def test_an_unknown_field_is_named_and_the_rest_answered(self):
        schools = [{**SCHOOLS[0], "parts": [{"measure": "ks4-attainment8", "value": 52.1}]}]
        answer, _ = run_with(schools, {"filters": [{"phase": "secondary"}], "sort": {"metric": "ks4-attainment8"},
                                       "fields": ["ks4-attainment8", "ofsted", "ks4-attainment9"]})
        self.assertEqual(answer["value"]["items"][0]["f"], {"ks4-attainment8": 52.1})
        caveat = next(caveat for caveat in answer["caveats"] if "'ofsted'" in caveat)
        self.assertIn("not a school measure", caveat)
        self.assertIn("'ks4-attainment9' (did you mean ks4-attainment8", caveat)

    def test_without_a_phase_or_measure_there_is_nothing_to_rank_by(self):
        with self.assertRaises(InvalidToolArguments):
            run({})

    def test_area_filters_are_not_school_filters(self):
        with self.assertRaises(InvalidToolArguments):
            run({"filters": [{"metric": "crime", "max": 5}]})

    def test_a_saved_school_ranking_reads_the_sites_ranking(self):
        ctx = context(FakeConnection())
        calls = []
        ctx.reader.school_ranking = lambda axis, phase="secondary", limit=100, cancel=None: calls.append(
            (axis, phase, limit)) or {"axis": axis, "phase": phase, "productReleaseId": "rel-2026-10",
                                      "rows": [{"urn": "100002", "name": "Beta School", "value": 71.2, "year": "2025"}],
                                      "caveats": ["State-funded schools only."]}
        with mock.patch.object(scope, "current", return_value=scope.ENGLAND):
            answer = data_query.query(ctx, data_query.QueryInput.model_validate({"saved": "school:attainment-8"}))
        self.assertEqual(calls, [("attainment-8", "secondary", 10)])
        self.assertEqual(answer["value"]["items"][0]["id"], "school:100002")
        self.assertEqual(answer["value"]["items"][0]["value"], 71.2)

    def test_the_translation_is_a_valid_rank_request(self):
        request = data_query_schools.rank_request(
            data_query.QueryInput.model_validate({"kind": "school", "filters": [{"phase": "secondary"}]}),
            scope_ref=None, council=None)
        from area_api import school_rank
        with mock.patch.object(scope, "current", return_value=scope.ENGLAND), \
                mock.patch.object(school_rank, "current_scope", return_value=scope.ENGLAND):
            school_rank.validate_rank_request(request)


if __name__ == "__main__":
    unittest.main()
