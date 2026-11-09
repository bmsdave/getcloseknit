"""Crime where a police force did not publish (crime_gap, migration 151): query answers the rows with a null value
and the reason, never a coverage error; the safety section says why; an estimate (CLOSE_KNIT_CRIME_PARTIAL_YEAR) or
the last full window with its period (CLOSE_KNIT_CRIME_LAST_KNOWN) stand in only behind their flags."""
import os
import unittest
from datetime import date
from unittest import mock

from area_api import data_query, feature_flags, release_store, safety, scope

from tests.data_fakes import CATALOGUE, ENGLAND_COVERAGE, FakeConnection, context, metric

MANCHESTER = "uk:lsoa:E01005000"
NEWCASTLE = "uk:lsoa:E01008400"
LIVERPOOL = "uk:lsoa:E01006500"
# Crime covers England but the North West under 90%: Greater Manchester Police publishes nothing.
NORTH_WEST_GAP = {**CATALOGUE, "metrics": [metric("crime", label="Crime", coverage=ENGLAND_COVERAGE)]
                  + [m for m in CATALOGUE["metrics"] if m["id"] != "crime"]}
GAP_ROW = {"xr0": "no-force-data", "xf0": "Greater Manchester", "xm0": [date(2025, 9, 1), date(2026, 8, 1)],
           "xn0": 0, "xa0": None, "xb0": None, "xk0": None}
ROWS = [{"id": LIVERPOOL, "m0": 95.0, "q0": 40, "s0": 60, "total": 2, "rnk": 1,
         **{key: None for key in GAP_ROW}},
        {"id": MANCHESTER, "m0": None, "q0": None, "s0": None, "total": 2, "rnk": 2, **GAP_ROW}]
ESTIMATE_ROW = {"id": NEWCASTLE, "m0": None, "xv0": 120.0, "q0": None, "s0": None, "total": 1, "rnk": 1,
                "xr0": "missing-force-month", "xf0": "Northumbria", "xm0": [date(2026, 1, 1)], "xn0": 11,
                "xa0": None, "xb0": None, "xk0": "estimate"}


BOTH = {"CLOSE_KNIT_CRIME_PARTIAL_YEAR": "1", "CLOSE_KNIT_CRIME_LAST_KNOWN": "1"}


def run(args, rows=ROWS, env=None, statement="rows"):
    connection = FakeConnection({"data-query:rows": rows, "data-query:groups": []})
    data_query.clear_cache()
    with mock.patch.dict(os.environ, env or {}), mock.patch.object(scope, "current", return_value=scope.ENGLAND):
        answer = data_query.query(context(connection, catalogue=NORTH_WEST_GAP),
                                  data_query.QueryInput.model_validate(args))
    return answer, connection.ran(f"data-query:{statement}")[0][0]


class QueryTests(unittest.TestCase):
    def test_a_crime_scope_the_metric_covers_in_part_answers_rows_not_a_coverage_error(self):
        answer, _ = run({"scope": "North West", "level": "lsoa", "sort": {"metric": "crime"}})
        items = {item["id"]: item for item in answer["value"]["items"]}
        self.assertEqual(items[LIVERPOOL]["f"]["crime"][0], 95.0)
        self.assertEqual(items[MANCHESTER]["f"]["crime"], [None])
        self.assertEqual(items[MANCHESTER]["why"], {"crime": "force did not publish"})
        self.assertNotIn("why", items[LIVERPOOL])
        self.assertTrue(any("Greater Manchester police" in caveat and "did not publish" in caveat
                            for caveat in answer["caveats"]), answer["caveats"])

    def test_crime_as_a_field_is_answered_too(self):
        answer, _ = run({"scope": "North West", "level": "lsoa", "fields": ["crime"]})
        self.assertEqual(len(answer["value"]["items"]), 2)

    def test_the_rows_keep_areas_without_a_figure_last_and_read_the_reason(self):
        _, text = run({"scope": "North West", "level": "lsoa", "sort": {"metric": "crime"}})
        self.assertIn("LEFT JOIN crime_gap x0", text)
        self.assertIn("IS NOT NULL OR f.xr0 IS NOT NULL", text)
        self.assertIn("NULLS LAST", text)

    def test_flags_off_nothing_stands_in_for_a_missing_figure(self):
        _, text = run({"scope": "North West", "level": "lsoa", "sort": {"metric": "crime"}})
        self.assertIn("v0.value AS m0", text)
        self.assertNotIn("x0.estimate", text.split("AS m0")[0])

    def test_partial_year_flag_reads_the_estimate_and_says_so(self):
        answer, text = run({"scope": "North East", "level": "lsoa", "sort": {"metric": "crime"}},
                           rows=[ESTIMATE_ROW], env={"CLOSE_KNIT_CRIME_PARTIAL_YEAR": "1"})
        self.assertIn("coalesce(x0.estimate) END AS xv0", text)
        self.assertIn("v0.value AS m0", text)
        self.assertNotIn("x0.last_known)", text)
        item = answer["value"]["items"][0]
        self.assertEqual(item["f"]["crime"], [120.0])
        self.assertEqual(item["quality"], {"crime": "estimate"})
        self.assertTrue(any("Northumbria police" in caveat and "January 2026" in caveat and "11 months" in caveat
                            for caveat in answer["caveats"]), answer["caveats"])

    def test_last_known_flag_reads_the_last_window_and_names_its_period(self):
        row = {**ROWS[1], "xv0": 108.0, "xa0": date(2018, 7, 1), "xb0": date(2019, 6, 1), "xk0": "last-known"}
        answer, text = run({"scope": "North West", "level": "lsoa", "sort": {"metric": "crime"}},
                           rows=[row], env={"CLOSE_KNIT_CRIME_LAST_KNOWN": "1"})
        self.assertIn("coalesce(x0.last_known) END AS xv0", text)
        item = answer["value"]["items"][0]
        self.assertEqual(item["f"]["crime"], [108.0])
        self.assertEqual(item["quality"], {"crime": "last-known"})
        self.assertTrue(any("July 2018 to June 2019" in caveat and "not current" in caveat
                            for caveat in answer["caveats"]), answer["caveats"])

    def test_a_stand_in_never_counts_as_an_observed_figure(self):
        # m0 is the observed figure everywhere (filters, percent_rank, the scope median, a group's weighted mean);
        # the stand-in is xv0, read only for the row's own fact and to sort after every observed figure.
        for args, statement in (({"scope": "North West", "level": "lsoa", "sort": {"metric": "crime"}}, "rows"),
                                ({"scope": "North West", "level": "lsoa", "sort": {"deviation": "crime"}}, "rows"),
                                ({"scope": "North West", "level": "lsoa", "fields": ["crime"],
                                  "filters": [{"metric": "crime", "max": 80}]}, "rows")):
            _, text = run(args, env=BOTH, statement=statement)
            self.assertIn("v0.value AS m0", text, args)
            self.assertNotIn("coalesce(v0.value", text, args)
            outside = text.replace("AS xv0", "").replace("f.xv0 ASC NULLS LAST", "")
            self.assertNotIn("xv0", outside, args)

    def test_a_region_group_weighs_observed_figures_only(self):
        _, text = run({"scope": "North West", "level": "rgn", "fields": ["crime"]}, env=BOTH, statement="groups")
        self.assertIn("v0.value AS m0", text)
        self.assertIn("sum(r.m0 * r.w0)", text)
        self.assertNotIn("xv0", text.replace("AS xv0", ""))

    def test_stand_ins_sort_after_every_observed_figure(self):
        _, text = run({"scope": "North West", "level": "lsoa", "sort": {"metric": "crime"}}, env=BOTH)
        self.assertIn("ORDER BY f.m0 ASC NULLS LAST, f.xv0 ASC NULLS LAST", text)

    def test_other_metrics_keep_the_coverage_guard(self):
        from area_api.data_envelope import DataError
        with self.assertRaises(DataError):
            run({"scope": "england", "sort": {"metric": "air-no2"}})

    def test_the_answer_cache_tells_the_flags_apart(self):
        args = data_query.QueryInput.model_validate({"sort": {"metric": "crime"}})
        off = data_query._cache_key(args, "rel", scope.ENGLAND)
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_CRIME_PARTIAL_YEAR": "1"}):
            self.assertNotEqual(off, data_query._cache_key(args, "rel", scope.ENGLAND))


def _safety(area_id, series, gap, env=None):
    routes = {"evidence:active-release": [{"release_id": "rel-1"}], "evidence:area-exists": [{"?column?": 1}],
              "safety:series": series, "safety:gap": [gap] if gap else [], "safety:region": [{"region_code": "E12000001"}],
              "safety:population": [{"population": 1500}], "safety:types": [], "safety:source": [],
              "safety:london-population": [{"residents": 0}]}
    connection = FakeConnection(routes)
    reader = mock.Mock()
    reader._connect.return_value = connection
    with mock.patch.dict(os.environ, env or {}), \
         mock.patch.object(release_store, "cached", side_effect=lambda c, r, k, load, **kw: load()), \
         mock.patch.object(safety.evidence, "_active_release", return_value="rel-1"):
        return safety.area_safety(reader, area_id)


NO_FORCE = {"period": "2026-08", "reason": "no-force-data", "force_name": "Greater Manchester",
            "missing": ["2025-09", "2026-08"], "estimate": None, "estimate_offences": None, "months_present": 0,
            "last_known": 108.0, "last_known_offences": 216, "last_known_from": "2018-07", "last_known_to": "2019-06",
            "source_release_id": "src-crime"}
MISSED_MONTH = {"period": "2026-08", "reason": "missing-force-month", "force_name": "Northumbria",
                "missing": ["2026-01"], "estimate": 120.0, "estimate_offences": 220, "months_present": 11,
                "last_known": None, "last_known_offences": None, "last_known_from": None, "last_known_to": None,
                "source_release_id": "src-crime"}
NEWCASTLE_SERIES = [{"period": "2025-12", "value": 112.1, "region_percentile": 70, "sample_count": 168,
                     "source_release_id": "src-crime"}]


class SafetyTests(unittest.TestCase):
    def test_no_force_data_says_why_and_keeps_the_last_known_figure_back(self):
        answer = _safety(MANCHESTER, [], NO_FORCE)
        self.assertFalse(answer["available"])
        self.assertIsNone(answer["rate"])
        self.assertEqual(answer["gap"]["reason"], "force did not publish")
        self.assertEqual(answer["gap"]["force"], "Greater Manchester")
        self.assertIsNone(answer["lastKnown"])
        self.assertIsNone(answer["estimate"])
        self.assertEqual(answer["withheld"], ["crimeEstimate", "crimeLastKnown"])

    def test_last_known_flag_shows_the_last_window_with_its_period(self):
        answer = _safety(MANCHESTER, [], NO_FORCE, {"CLOSE_KNIT_CRIME_LAST_KNOWN": "1"})
        self.assertTrue(answer["available"])
        self.assertEqual((answer["rate"], answer["period"]), (108.0, "2019-06"))
        self.assertEqual(answer["lastKnown"], {"from": "2018-07", "to": "2019-06"})
        self.assertIsNone(answer["regionPercentile"])
        self.assertTrue(any("not current" in caveat for caveat in answer["caveats"]))
        self.assertEqual(answer["withheld"], ["crimeEstimate"])

    def test_a_missed_month_keeps_todays_answer_and_adds_the_reason(self):
        answer = _safety(NEWCASTLE, NEWCASTLE_SERIES, MISSED_MONTH)
        self.assertEqual((answer["rate"], answer["period"]), (112.1, "2025-12"))
        self.assertEqual(answer["gap"]["missingMonths"], ["2026-01"])
        self.assertIsNone(answer["estimate"])

    def test_partial_year_flag_shows_the_estimate_marked_with_its_months(self):
        answer = _safety(NEWCASTLE, NEWCASTLE_SERIES, MISSED_MONTH, {"CLOSE_KNIT_CRIME_PARTIAL_YEAR": "1"})
        # offences beside a 12-month rate would be 11 months' count: the count sits in estimate with its months.
        self.assertEqual((answer["rate"], answer["period"], answer["offences"]), (120.0, "2026-08", None))
        self.assertEqual(answer["quality"], "estimate")
        self.assertEqual(answer["estimate"], {"offences": 220, "monthsPresent": 11, "missingMonths": ["2026-01"]})
        self.assertIsNone(answer["regionPercentile"])
        self.assertTrue(any("Northumbria police" in c and "January 2026" in c for c in answer["caveats"]))

    def test_an_area_without_a_gap_is_unchanged(self):
        answer = _safety(NEWCASTLE, NEWCASTLE_SERIES, None)
        self.assertEqual((answer["rate"], answer["quality"], answer["gap"]), (112.1, None, None))

    def test_an_area_without_a_gap_withholds_nothing_in_a_public_call(self):
        with feature_flags.public_call():
            answer = _safety(NEWCASTLE, NEWCASTLE_SERIES, None)
            self.assertEqual(answer["withheld"], [])
            self.assertEqual(_safety(MANCHESTER, [], NO_FORCE)["withheld"], ["crimeEstimate", "crimeLastKnown"])

    def test_flags_read_as_off_in_a_public_call_of_the_preview(self):
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_ACCESS": "private"}):
            self.assertTrue(feature_flags.crime_partial_year() and feature_flags.crime_last_known())
            with feature_flags.public_call():
                self.assertFalse(feature_flags.crime_partial_year() or feature_flags.crime_last_known())


if __name__ == "__main__":
    unittest.main()
