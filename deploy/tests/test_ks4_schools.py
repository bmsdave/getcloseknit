"""KS4 school-level results from explore-education-statistics (etl_ks4_schools.py).

x1 school-explorer called KS4 2024/25 the latest year although DfE published 2025/26 school-level results on
15 October 2026: Compare school performance (the only KS4 loader) stops at 2024/25.
"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import etl_ks4_schools as ks4  # noqa: E402
import etl_school_performance as perf  # noqa: E402
import school_measures  # noqa: E402


def record(urn, group="Converter academies", a8="52.3", em5="51.0", em4="70.2", pupils="180", period="202526",
           topic="Total", breakdown="Total", version="Provisional", la="937"):
    return {"time_period": period, "geographic_level": "School", "school_urn": urn, "school_name": f"School {urn}",
            "old_la_code": la, "establishment_type_group": group, "breakdown_topic": topic, "breakdown": breakdown,
            "version": version, "attainment8_average": a8, "engmath_95_percent": em5, "engmath_94_percent": em4,
            "pupil_count": pupils, "progress8_average": "z"}


class PerformanceRowsTests(unittest.TestCase):
    def test_a_school_total_row_reads_as_a_performance_tables_row(self):
        rows, version = ks4.performance_rows([
            record("100001"), record("100001", topic="Sex", breakdown="Girls", a8="55.0"),
            record("100001", period="202425", a8="49.0", version="Final"),
            record("100002", group="Community special school", a8="c", em5="c", em4="z", pupils="4"),
            record("100003", group="Independent schools", a8="60.0"),
        ], "2025/26")
        self.assertEqual(version, "Provisional")
        self.assertEqual(rows[0], {"URN": "100001", "LEA": "937", "SCHNAME": "School 100001", "NFTYPE": "ACC",
                                   "RECTYPE": "1", "ATT8SCR": "52.3", "PTL2BASICS_95": "51.0",
                                   "PTL2BASICS_94": "70.2", "TPUP": "180"})
        self.assertEqual({k: rows[1][k] for k in ("NFTYPE", "RECTYPE", "ATT8SCR", "PTL2BASICS_94")},
                         {"NFTYPE": "CYS", "RECTYPE": "2", "ATT8SCR": "SUPP", "PTL2BASICS_94": "NE"})
        self.assertEqual(rows[2]["NFTYPE"], "IND")

    def test_a_school_with_no_pupils_at_the_end_of_ks4_publishes_nothing_as_in_the_performance_tables(self):
        # EES marks it z (not applicable); Compare school performance leaves those cells empty. Read as NE, the card
        # would say "Suppressed (too few pupils to publish)" for a new school with no Year 11.
        rows, _ = ks4.performance_rows([
            record("100001", group="Free schools", a8="z", em5="z", em4="z", pupils="0"),
            record("100002", group="Sponsored academies", a8="z", em5="z", em4="z", pupils="z"),
            record("100003", a8="z", em5="z", em4="z", pupils="12"),
        ], "2025/26")
        cells = [{k: row[k] for k in ("ATT8SCR", "PTL2BASICS_95", "PTL2BASICS_94", "TPUP")} for row in rows]
        self.assertEqual(cells[0], {"ATT8SCR": "", "PTL2BASICS_95": "", "PTL2BASICS_94": "", "TPUP": "0"})
        self.assertEqual(cells[1], {"ATT8SCR": "", "PTL2BASICS_95": "", "PTL2BASICS_94": "", "TPUP": ""})
        self.assertEqual(cells[2], {"ATT8SCR": "NE", "PTL2BASICS_95": "NE", "PTL2BASICS_94": "NE", "TPUP": "12"})

    def test_unknown_type_two_versions_or_a_repeated_school_are_errors(self):
        with self.assertRaisesRegex(ValueError, "unknown establishment_type_group"):
            ks4.performance_rows([record("100001", group="Space academies")], "2025/26")
        with self.assertRaisesRegex(ValueError, "versions"):
            ks4.performance_rows([record("100001"), record("100002", version="Revised")], "2025/26")
        with self.assertRaisesRegex(ValueError, "two all-pupils rows"):
            ks4.performance_rows([record("100001"), record("100001")], "2025/26")
        with self.assertRaisesRegex(ValueError, "no school rows"):
            ks4.performance_rows([record("100001", period="202425")], "2025/26")

    def test_release_id_names_the_year_and_version(self):
        self.assertEqual(ks4.release_id("2025/26", "Provisional"), "src-dfe-ks4-schools-2025-26-provisional")
        self.assertEqual(ks4.academic_year("202526"), "2025/26")


class LoadThroughThePerformanceTablesCodeTests(unittest.TestCase):
    def setUp(self):
        self.rows, _ = ks4.performance_rows([
            record("100001", a8="52.3"), record("100002", a8="61.5"),
            record("100003", group="Independent schools", a8="70.0"),
            record("100004", group="Community special school", a8="12.0"),
            record("100005", group="Further education 14-16 colleges", a8="20.0"),
        ], "2025/26")

    def test_observations_are_the_2025_26_measures_this_data_set_has(self):
        with mock.patch.object(perf.common, "coverage_las", lambda: frozenset({937})):
            out, stats = perf.observations(self.rows, "KS4", "2025/26", lambda urn: urn)
        kinds = {(urn, kind): (json.loads(value), cohort) for urn, kind, year, value, cohort in out}
        self.assertEqual({kind for _, kind in kinds}, {"ks4-attainment8", "ks4-em-grade5", "ks4-em-grade4"})
        self.assertEqual(kinds[("100001", "ks4-attainment8")], ({"value": 52.3, "suppressed": False}, 180))
        self.assertNotIn("100003", {urn for urn, _ in kinds})  # independent: never in table `school`
        self.assertEqual({year for _, _, year, _, _ in out}, {"2025/26"})

    def test_the_england_rank_pools_mainstream_state_schools_only(self):
        pool, total = perf.national_ranks(self.rows, "KS4")
        self.assertEqual(total, 2)
        self.assertEqual([(e["urn"], e["rank"]) for e in pool], [("100002", 1), ("100001", 2)])

    def test_the_year_is_one_the_measures_map(self):
        self.assertIn("2025/26", school_measures.KS4_EES_YEARS)
        self.assertNotIn("2025/26", school_measures.KS4_YEARS)  # the closed site has no 2025/26 file to fetch
        by_id = school_measures.BY_ID
        self.assertEqual(by_id["ks4-attainment8"].column("2025/26"), "ATT8SCR")
        self.assertIsNone(by_id["ks4-progress8"].column("2025/26"))
        self.assertIsNone(by_id["ks4-ebacc-aps"].column("2025/26"))
        self.assertIsNone(by_id["ks5-alevel-aps"].column("2025/26"))


class StageTests(unittest.TestCase):
    def test_load_stages_the_new_source_in_place_of_an_earlier_version_of_the_year(self):
        executed, staged = [], {}

        class Copy:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def write_row(self, row):
                executed.append(("row", row))

        class Cursor:
            def execute(self, sql, params=None):
                executed.append((sql, params))
                if "product_release_member" in sql:
                    return iter([{"source_release_id": "src-dfe-ks4-schools-2025-26-provisional-r0"}])
                if "SELECT sha256" in sql:
                    return mock.Mock(fetchone=lambda: {"sha256": "abc"})
                return iter(())

            def executemany(self, sql, rows):
                executed.append((sql, rows))

            def copy(self, sql):
                return Copy()

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        class Conn(Cursor):
            def cursor(self):
                return Cursor()

        fake_stage = type(sys)("stage_release")
        fake_stage.stage = lambda cur, label, new, replace=(): staged.update(label=label, new=new,
                                                                             replace=replace) or "rel-x"
        fake_psycopg = type(sys)("psycopg")
        fake_psycopg.connect = lambda url, row_factory=None: Conn()
        rows_module = type(sys)("psycopg.rows")
        rows_module.dict_row = object()
        source = [record("100001"), record("100002", a8="61.5")]
        with mock.patch.dict(sys.modules, {"stage_release": fake_stage, "psycopg": fake_psycopg,
                                           "psycopg.rows": rows_module}), \
                mock.patch.object(ks4, "downloaded", lambda: ("ks4.csv.gz", {"latestVersion": {
                    "published": "2026-10-28T14:21:55Z"}})), \
                mock.patch.object(ks4, "read_records", lambda path: iter(source)), \
                mock.patch.object(ks4.common, "recorded_sha256", lambda path: "abc"), \
                mock.patch.object(ks4.common, "coverage_las", lambda: frozenset({937})), \
                mock.patch.object(ks4.common, "load_resolver", lambda cur: mock.Mock(resolve=lambda urn: urn)), \
                mock.patch.object(ks4.perf, "LOGS", str(Path(self.id()).name)), \
                mock.patch("builtins.open", mock.mock_open()), mock.patch.object(ks4.os, "makedirs"):
            self.assertEqual(ks4.load("postgresql://x"), "rel-x")
        self.assertEqual(staged, {"label": "ks4-schools", "new": ["src-dfe-ks4-schools-2025-26-provisional"],
                                  "replace": ("src-dfe-ks4-schools-2025-26-provisional-r0",)})
        written = [row for kind, row in executed if kind == "row"]
        self.assertEqual(len(written), 6)  # 2 schools x Attainment 8, grade 5+, grade 4+
        self.assertTrue(all(row[-1] == "src-dfe-ks4-schools-2025-26-provisional" for row in written))


if __name__ == "__main__":
    unittest.main()
