"""Building age (migration 139, deploy/tools/etl_build_age.py): VOA CTSOP4.1 build periods read as published,
summed into six eras per LSOA, every level a sum of LSOAs, and the era with the most homes as a map metric."""
import io
import sys
import unittest
import zipfile
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEPLOY / "tools"))
import etl_build_age  # noqa: E402

MIGRATION = (DEPLOY / "migrations" / "139-build-age.sql").read_text()
SAMPLE = (DEPLOY / "tests" / "fixtures" / "ctsop4_1_sample.csv").read_text(encoding="utf-8")


class EraTests(unittest.TestCase):
    def test_bins_fall_into_eras_by_their_first_year(self):
        self.assertEqual(etl_build_age.era_of("bp_pre_1900"), 0)
        self.assertEqual(etl_build_age.era_of("bp_1900_1918"), 1)
        self.assertEqual(etl_build_age.era_of("bp_1919_1929"), 2)
        self.assertEqual(etl_build_age.era_of("BP_1930_1939"), 2)
        self.assertEqual(etl_build_age.era_of("bp_1945_1954"), 3)
        self.assertEqual(etl_build_age.era_of("bp_1965_1972"), 3)
        self.assertEqual(etl_build_age.era_of("bp_1973_1982"), 4)
        self.assertEqual(etl_build_age.era_of("bp_1993_1999"), 4)
        self.assertEqual(etl_build_age.era_of("bp_2000_2008"), 5)
        self.assertEqual(etl_build_age.era_of("bp_2022_2024"), 5)
        self.assertIsNone(etl_build_age.era_of("bp_unkw"))

    def test_a_header_without_build_periods_is_refused(self):
        with self.assertRaises(SystemExit):
            etl_build_age.period_columns(["geography", "ecode", "band_a", "band_b"])


class ParseTests(unittest.TestCase):
    def test_lsoa_all_bands_rows_summed_into_eras(self):
        rows = etl_build_age.parse(io.StringIO(SAMPLE))
        self.assertEqual(sorted(rows), ["E01000001", "E01002704", "E01011949", "E01033583"])
        # The all-bands row, never the band A row; "-" (fewer than five) counts as none.
        self.assertEqual(rows["E01002704"], (620, 60, 10, 140, 30, 90, 20))
        self.assertEqual(rows["E01033583"], (0, 0, 0, 70, 270, 600, 10))
        self.assertEqual(rows["E01000001"], (0, 0, 0, 20, 0, 10, 0))

    def test_bands_are_summed_when_there_is_no_all_row(self):
        header, *lines = SAMPLE.splitlines()
        banded = "\n".join([header] + [line.replace('"All"', '"B"') for line in lines if "E01002704" in line])
        self.assertEqual(etl_build_age.parse(io.StringIO(banded))["E01002704"], (630, 60, 10, 180, 30, 90, 20))

    def test_reads_the_csv_inside_the_zip(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("CTSOP4.1/CTSOP4_1_CSV_table_notes.xlsx", b"not a csv")
            archive.writestr("CTSOP4.1/CTSOP4_1_2025_03_31.csv", ("﻿" + SAMPLE).encode("utf-8"))
        buffer.seek(0)
        rows, period = etl_build_age.read_zip(buffer)
        self.assertEqual(period, "2025-03-01")
        self.assertIn("E01002704", rows)

    def test_covered_rows_keep_known_lsoas_with_a_total(self):
        rows = etl_build_age.parse(io.StringIO(SAMPLE))
        known = {"uk:lsoa:E01002704", "uk:lsoa:E01011949"}
        london = etl_build_age.covered_rows(rows, known, "2025-03-01", etl_build_age.coverage.LONDON)
        england = etl_build_age.covered_rows(rows, known, "2025-03-01", etl_build_age.coverage.ENGLAND)
        self.assertEqual(london, [["uk:lsoa:E01002704", 620, 60, 10, 140, 30, 90, 20, 970, "2025-03-01"]])
        self.assertEqual([row[0] for row in england], sorted(known))


class MigrationTests(unittest.TestCase):
    def test_metric_is_categorical_and_suppressed_under_50_dated_homes(self):
        self.assertIn("'build-age', 'lsoa', 'era', 'neutral'", MIGRATION)
        self.assertIn("WHEN k.dated >= 50", MIGRATION)
        # No percentile: an era has no rank.
        self.assertIn("NULL, k.dated", MIGRATION)

    def test_levels_are_sums_of_lsoas_and_rows_keep_their_release(self):
        self.assertIn("roll_up_area_home('area_build_period'", MIGRATION)
        self.assertIn("k.source_release_id", MIGRATION)
        self.assertEqual(MIGRATION.count('"value": '), 6)


if __name__ == "__main__":
    unittest.main()
