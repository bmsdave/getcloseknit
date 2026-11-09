"""Home works and refusals (migration 140, deploy/tools/etl_planning_trends.py): MHCLG PS2 householder decisions per
LAD and year, the datahub's decisions reduced to year, outcome and centroid, and the two map metrics."""
import datetime
import io
import os
import sys
import unittest
from unittest import mock
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEPLOY / "tools"))
import etl_planning_trends as etl  # noqa: E402

MIGRATION = (DEPLOY / "migrations" / "140-planning-trends.sql").read_text()
RENOVATION = (DEPLOY / "migrations" / "143-planning-renovation.sql").read_text()
SAMPLE = (DEPLOY / "tests" / "fixtures" / "ps2_sample.csv").read_text(encoding="utf-8")


class Ps2Tests(unittest.TestCase):
    def setUp(self):
        self.rows = etl.parse_ps2(io.StringIO(SAMPLE))

    def test_quarters_summed_by_lad_and_calendar_year(self):
        # "1,020" reads as a number; four quarters of 2025, one of 2026.
        self.assertEqual(self.rows[("E09000007", 2025)], [1320, 151, 4])
        self.assertEqual(self.rows[("E09000007", 2026)], [95, 10, 1])

    def test_old_codes_read_as_the_current_lad_and_gaps_skipped(self):
        # Barnsley's pre-2023 code and its new one are one council; the ".." quarter is not a quarter.
        self.assertEqual(self.rows[("E08000038", 2025)], [150, 15, 2])
        self.assertNotIn(("E08000016", 2025), self.rows)

    def test_national_parks_and_impossible_rows_left_out(self):
        self.assertNotIn(("E26000001", 2025), self.rows)
        # Epping Forest's second quarter refuses more than it decided: dropped, the first quarter kept.
        self.assertEqual(self.rows[("E07000072", 2025)], [150, 30, 1])

    def test_a_header_without_householder_columns_is_refused(self):
        with self.assertRaises(SystemExit):
            etl.parse_ps2(io.StringIO("Region,LPANM,LPACD,Quarter,Total decisions; grand total (all)\n"))

    def test_last_full_year_is_the_one_most_councils_completed(self):
        self.assertEqual(etl.last_full_year({("A", 2024): [1, 0, 4], ("B", 2024): [1, 0, 4], ("A", 2025): [1, 0, 4],
                                             ("B", 2025): [1, 0, 4], ("A", 2026): [1, 0, 2]}), 2025)

    def test_table_keeps_covered_lads_known_to_the_database(self):
        known = {"uk:lad:E09000007", "uk:lad:E07000072"}
        london = etl.ps2_table(self.rows, known, etl.coverage.LONDON)
        self.assertEqual(london, [("uk:lad:E09000007", 2025, 1320, 151, 4), ("uk:lad:E09000007", 2026, 95, 10, 1)])
        england = etl.ps2_table(self.rows, known, etl.coverage.ENGLAND)
        self.assertEqual({row[0] for row in england}, known)


class DatahubTests(unittest.TestCase):
    def test_outcomes_as_boroughs_write_them(self):
        for text in ("Approved", "COND", "Split Decision", "approve"):
            self.assertIs(etl.outcome(text), False, text)
        for text in ("Refused", "REFUSED", "REF", "MINREF"):
            self.assertIs(etl.outcome(text), True, text)
        for text in ("Withdrawn", "WDN", "Declined to Determine", "Closed", "", None):
            self.assertIsNone(etl.outcome(text), text)

    def test_a_record_keeps_year_outcome_and_centroid_only(self):
        source = {"decision": "Refused", "decision_date": "05/10/2025", "centroid": {"lat": 51.4214531, "lon": -0.131483},
                  "description": "Rear dormer", "street_name": "Pathfield Road", "site_number": "117"}
        self.assertEqual(etl.pld_record(source), {"year": 2025, "refused": True, "lat": 51.421453, "lon": -0.131483,
                                                  "kinds": ["loft"]})

    def test_undecided_dateless_or_misplaced_records_are_dropped(self):
        base = {"decision": "Approved", "decision_date": "05/10/2025", "centroid": {"lat": 51.5, "lon": -0.1}}
        self.assertIsNotNone(etl.pld_record(base))
        self.assertIsNone(etl.pld_record({**base, "decision": "Withdrawn"}))
        self.assertIsNone(etl.pld_record({**base, "decision_date": None}))
        self.assertIsNone(etl.pld_record({**base, "centroid": {"lat": 0, "lon": 0}}))
        self.assertIsNone(etl.pld_record({**base, "centroid": None}))

    def test_query_asks_for_householder_decisions_and_four_fields(self):
        query = etl.pld_query(datetime.date(2025, 1, 1), datetime.date(2025, 1, 8))
        self.assertEqual(query["_source"], ["decision", "decision_date", "centroid", "description"])
        filters = query["query"]["bool"]["filter"]
        self.assertEqual(filters[0], {"prefix": {"application_type_full.raw": "Householder"}})
        self.assertEqual(filters[1]["range"]["decision_date"]["gte"], "01/01/2025")
        self.assertEqual(filters[1]["range"]["decision_date"]["lt"], "08/01/2025")

    def test_weeks_cover_the_range_once(self):
        slices = list(etl.weeks(datetime.date(2025, 1, 1), datetime.date(2025, 1, 20)))
        self.assertEqual(slices[0], (datetime.date(2025, 1, 1), datetime.date(2025, 1, 8)))
        self.assertEqual(slices[-1], (datetime.date(2025, 1, 15), datetime.date(2025, 1, 21)))


class WorksKindTests(unittest.TestCase):
    def test_descriptions_as_boroughs_write_them(self):
        cases = {
            "Erection of a roof extension for the use of the loft as ancillary residential floorspace.": ["loft"],
            "Demolition of existing conservatory and erection of a single storey rear extension.": ["rear"],
            "Erection of a single-storey ground floor rear/side infill extension.": ["rear", "side"],
            "Proposed first floor extension to rear 2 storey outrigger": ["rear"],
            "Single storey wrap a round extension": ["rear", "side"],
            "Hip to gable roof extension with rear dormer and juliet balcony": ["loft"],
            "Excavation of a basement under the house with front lightwell": ["basement"],
            "Erection of outbuilding to rear garden.": ["outbuilding"],
            "Single storey summer house": ["outbuilding"],
            "Infill porch to front entrance": ["front"],
            "Single storey front extension": ["front"],
            "Replacement of current windows (wood) with timber double glazing.": ["windows"],
            "Installation of 10 solar panels to the roof": [],
            "Vehicle crossover": [],
            None: [],
        }
        for text, kinds in cases.items():
            self.assertEqual(etl.works_kinds(text), kinds, text)

    def test_windows_alone_only(self):
        # New windows come with most extensions: they are a kind only when nothing larger is named.
        self.assertEqual(etl.works_kinds("Single storey rear extension and replacement windows"), ["rear"])

    def test_a_front_roof_is_a_loft_not_a_front_extension(self):
        self.assertEqual(etl.works_kinds("Loft conversion and erection of front/rear mansard roof extension"), ["loft"])


PS2_HTML = """
<a href="https://assets.publishing.service.gov.uk/media/6ab2813aa9c3d267bcccecfc/PS2_data_-_open_data_table__202606_.csv">PS2</a>
<a href="/csv-preview/6ab2813aa9c3d267bcccecfc/PS2_data_-_open_data_table__202606_.csv">preview</a>
<a href="https://assets.publishing.service.gov.uk/media/6ab280b6a9c3d267bcccecfb/PS2_data_-_last_four_quarters_open_data_table__202606_.csv">4q</a>
<a href="https://assets.publishing.service.gov.uk/media/6ab28113997a4b2950cced26/CPS2_data_-_open_data_table__202606_.csv">CPS2</a>
<a href="https://assets.publishing.service.gov.uk/media/5aa000000000000000000001/PS2_data_-_open_data_table__202603_.csv">old</a>
"""


class Ps2LinkTests(unittest.TestCase):
    def test_the_newest_full_table_is_found_on_the_page(self):
        self.assertEqual(etl.ps2_csv_url(PS2_HTML), "https://assets.publishing.service.gov.uk/media/"
                                                    "6ab2813aa9c3d267bcccecfc/PS2_data_-_open_data_table__202606_.csv")
        self.assertIsNone(etl.ps2_csv_url("<p>moved</p>"))

    def test_download_reads_the_page_unless_overridden(self):
        pages = []
        fetch = lambda url: pages.append(url) or PS2_HTML  # noqa: E731
        with mock.patch.dict(os.environ, {"AE_PS2_URL": ""}):
            self.assertTrue(etl.ps2_url(fetch).endswith("__202606_.csv"))
        self.assertEqual(pages, [etl.PS2_PAGE])
        with mock.patch.dict(os.environ, {"AE_PS2_URL": "https://example.org/ps2.csv"}):
            self.assertEqual(etl.ps2_url(fetch), "https://example.org/ps2.csv")
        self.assertEqual(len(pages), 1)

    def test_a_page_without_the_link_stops_with_the_override_named(self):
        with mock.patch.dict(os.environ, {"AE_PS2_URL": ""}), self.assertRaises(SystemExit) as stop:
            etl.ps2_url(lambda url: "<p>moved</p>")
        self.assertIn("AE_PS2_URL", str(stop.exception))


class MigrationTests(unittest.TestCase):
    def test_no_application_outlives_the_load(self):
        self.assertIn("TRUNCATE planning_trend_stage", MIGRATION)
        stage = MIGRATION.split("CREATE UNLOGGED TABLE IF NOT EXISTS planning_trend_stage (")[1].split(");")[0]
        self.assertNotIn("id", stage.replace("UNLOGGED", ""))
        for column in ("address", "description", "applicant", "agent", "reference"):
            self.assertNotIn(f"    {column} ", MIGRATION)

    def test_kinds_keep_no_description(self):
        # Migration 143: the stage gains the kinds the ETL read, never the description they were read from.
        self.assertIn("ADD COLUMN IF NOT EXISTS kinds text[]", RENOVATION)
        self.assertNotIn("description text", RENOVATION)
        kinds = RENOVATION.split("kind text NOT NULL CHECK (kind IN (")[1].split(")")[0]
        self.assertEqual(kinds.replace("'", "").split(", "), [kind for kind, _ in etl.WORKS_KINDS])
        # Kinds are counted before rebuild_planning_trends empties the stage.
        load = Path(etl.__file__).read_text()
        self.assertLess(load.index("SELECT rebuild_planning_kinds"), load.index("SELECT rebuild_planning_trends"))
        self.assertLess(load.index("SELECT rebuild_planning_trends"), load.index("SELECT rebuild_planning_renovation"))

    def test_thresholds_and_fallbacks(self):
        self.assertIn("('planning-home-works', 10), ('planning-refusal-rate', 30)", MIGRATION)
        self.assertIn("p.datahub_share >= 0.7", MIGRATION)
        self.assertIn("HAVING count(*) >= 2", MIGRATION)
        self.assertIn("CASE WHEN c.rank = 1 THEN 'observed' ELSE 'fallback' END", MIGRATION)

    def test_both_metrics_have_a_five_step_legend(self):
        self.assertEqual(MIGRATION.count("jsonb_build_object('value', q.c"), 5)
        self.assertIn("'methodologyPath', '/guide/people-and-homes'", MIGRATION)


if __name__ == "__main__":
    unittest.main()
