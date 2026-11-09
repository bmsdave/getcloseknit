"""Migration 148 on the seeded PostGIS fixture: rebuild_crime_types and rebuild_gross_yield write each level's own
rows (LSOA, MSOA, LAD, region, England) and the references, and query at level lad reads a LAD's own row.

Each test runs in a transaction it rolls back, so the fixture stays as seeded.
"""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

from area_api import data_query, scope

from tests.data_fakes import context

TEST_DATABASE_URL = os.environ.get("CLOSE_KNIT_TEST_DATABASE_URL")
CAMDEN, EPPING = "uk:lad:E09000007", "uk:lad:E07000072"

# Camden 10,000 residents with 700 offences (70.0), Epping Forest 5,000 with 150 (30.0); each LSOA's offences are
# its seeded rate x 6, so it has 6,000 residents (Camden 001A, E01000900: 360 offences, 4 of them shoplifting).
SEED_LEVELS = """
UPDATE metric_value SET sample_count = round(value * 6)::int
WHERE metric_id = 'crime' AND period = '2026-06-01' AND geography_id LIKE 'uk:lsoa:%';
INSERT INTO metric_value (geography_id, metric_id, period, value, sample_count, quality, source_release_id) VALUES
    ('uk:lad:E09000007', 'crime', '2026-06-01', 70.0, 700, 'observed', 'fixture-police-2026-06'),
    ('uk:lad:E07000072', 'crime', '2026-06-01', 30.0, 150, 'observed', 'fixture-police-2026-06');
INSERT INTO metric_value_breakdown (geography_id, metric_id, period, category, offence_count, source_release_id) VALUES
    ('uk:lad:E09000007', 'crime', '2026-06-01', 'Theft from the person', 100, 'fixture-police-2026-06'),
    ('uk:lad:E09000007', 'crime', '2026-06-01', 'anti-social-behaviour', 50, 'fixture-police-2026-06'),
    ('uk:lad:E07000072', 'crime', '2026-06-01', 'Theft from the person', 5, 'fixture-police-2026-06');
"""
SEED_YIELD = """
INSERT INTO source_release (id, source_url, retrieved_at, release_date, sha256, licence, attribution,
                            transformation_version, geography_vintage, validation_status, caveats)
VALUES ('fixture-pipr-2026-06', 'https://www.ons.gov.uk/', '2026-07-01', '2026-06-30', repeat('9', 64), 'OGL-3.0',
        'ONS', 'rents-v1', 'lsoa-2021', 'passed', ARRAY[]::text[]);
INSERT INTO product_release_member (release_id, source_release_id) VALUES ('fixture-2026-06', 'fixture-pipr-2026-06');
INSERT INTO borough_rent (area_code, period, bedrooms, monthly_rent, source_release_id) VALUES
    ('E09000007', '2026-06-01', 'all', 2500, 'fixture-pipr-2026-06'),
    ('E09000007', '2026-06-01', 'flat or maisonette', 2000, 'fixture-pipr-2026-06'),
    ('E07000072', '2026-06-01', 'all', 1500, 'fixture-pipr-2026-06');
INSERT INTO area_type_price (geography_id, property_type, years_back, window_months, window_end, sales, median_price,
                             ppm_sales, source_release_id) VALUES
    ('uk:lad:E09000007', '*', 0, 12, '2026-06-01', 900, 750000, 800, 'fixture-hmlr-2026-06'),
    ('uk:lad:E09000007', 'F', 0, 12, '2026-06-01', 10, 600000, 10, 'fixture-hmlr-2026-06'),
    ('uk:lad:E07000072', '*', 0, 12, '2026-06-01', 400, 450000, 300, 'fixture-hmlr-2026-06');
"""


@unittest.skipUnless(TEST_DATABASE_URL, "set CLOSE_KNIT_TEST_DATABASE_URL to the seeded PostGIS fixture")
class MetricLevelsPostgisTests(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg.rows import dict_row

        self.connection = psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row)
        self.addCleanup(self.connection.close)
        self.addCleanup(self.connection.rollback)
        if not self.connection.execute("SELECT 1 FROM active_product_release "
                                       "WHERE release_id = 'fixture-2026-06'").fetchone():
            raise unittest.SkipTest("not the seeded fixture (deploy/tests/postgis-fixture.sh)")

    def value(self, area_id, metric_id):
        row = self.connection.execute("SELECT value, sample_count, quality::text AS quality FROM metric_value "
                                      "WHERE geography_id = %s AND metric_id = %s AND period = '2026-06-01'",
                                      (area_id, metric_id)).fetchone()
        return row and (row["value"], row["sample_count"], row["quality"])

    def definition(self, metric_id):
        return self.connection.execute("SELECT definition FROM metric_definition WHERE id = %s",
                                       (metric_id,)).fetchone()["definition"]

    def test_crime_types_have_own_rows_at_every_level_and_england_sums_lads(self):
        self.connection.execute(SEED_LEVELS)
        self.assertGreater(self.connection.execute("SELECT rebuild_crime_types() AS n").fetchone()["n"], 0)
        self.assertEqual(self.value(CAMDEN, "crime-theft-from-the-person"), (10.0, 100, "observed"))
        self.assertEqual(self.value(EPPING, "crime-theft-from-the-person"), (1.0, 5, "observed"))
        self.assertEqual(self.value("uk:lsoa:E01000900", "crime-shoplifting"), (0.67, 4, "observed"))  # 4 / 6,000
        # England: 105 thefts over 15,000 residents, never the median of LSOAs; crime itself 850 / 15,000.
        self.assertEqual(self.value("uk:nation:E92000001", "crime-theft-from-the-person")[0], 7.0)
        self.assertEqual(self.value("uk:nation:E92000001", "crime")[0], 56.7)
        self.assertEqual(self.value("uk:region:E12000007", "crime-theft-from-the-person")[0], 10.0)
        self.assertEqual(self.value(CAMDEN, "crime-anti-social-behaviour")[0], 5.0)
        theft = self.definition("crime-theft-from-the-person")
        self.assertEqual(theft["references"]["England"], 7.0)
        self.assertEqual(theft["references"]["regions"]["E12000006"], 1.0)
        self.assertEqual(theft["storedLevels"], ["lsoa", "msoa", "lad", "region", "nation"])
        self.assertTrue(any("British Transport Police publishes on police.uk" in c for c in theft["caveats"]))
        self.assertIn("never part of Recorded crime", self.definition("crime-anti-social-behaviour")["description"])
        self.assertEqual(self.definition("crime")["references"]["England"], 56.7)
        legend = [stop["value"] for stop in theft["legend"]]
        self.assertTrue(all(a < b for a, b in zip(legend, legend[1:])), legend)

    def test_a_fallback_lsoa_reads_its_msoas_rate_of_each_type(self):
        # A fallback LSOA's crime is its MSOA's rate (2 offences of its own here): its types must be the MSOA's
        # (30 shoplifting over 6,000 residents = 5.0), not its own 2 offences over the 40 residents 2 x 1,000 / 50
        # would imply (50.0).
        self.connection.execute(SEED_LEVELS + """
UPDATE metric_value SET value = 50.0, sample_count = 2, quality = 'fallback'
WHERE metric_id = 'crime' AND period = '2026-06-01' AND geography_id = 'uk:lsoa:E01000901';
INSERT INTO metric_value (geography_id, metric_id, period, value, sample_count, quality, source_release_id) VALUES
    ('uk:msoa:E02000166', 'crime', '2026-06-01', 50.0, 300, 'observed', 'fixture-police-2026-06');
INSERT INTO metric_value_breakdown (geography_id, metric_id, period, category, offence_count, source_release_id) VALUES
    ('uk:msoa:E02000166', 'crime', '2026-06-01', 'Shoplifting', 30, 'fixture-police-2026-06'),
    ('uk:lsoa:E01000901', 'crime', '2026-06-01', 'Shoplifting', 2, 'fixture-police-2026-06');
""")
        self.connection.execute("SELECT rebuild_crime_types()")
        self.assertEqual(self.value("uk:msoa:E02000166", "crime-shoplifting"), (5.0, 30, "observed"))
        self.assertEqual(self.value("uk:lsoa:E01000901", "crime-shoplifting")[0], 5.0)
        self.assertEqual(self.value("uk:lsoa:E01000901", "crime-shoplifting")[2], "fallback")

    def test_england_says_which_local_authorities_it_leaves_out(self):
        # A force that did not publish every month leaves its LADs without a figure: England sums the rest, and
        # its reference says so instead of passing for every LAD's.
        self.connection.execute(SEED_LEVELS + """
UPDATE metric_value SET value = NULL, sample_count = NULL, quality = 'suppressed'
WHERE metric_id = 'crime' AND period = '2026-06-01' AND geography_id = 'uk:lad:E07000072';
""")
        self.connection.execute("SELECT rebuild_crime_types()")
        for metric_id in ("crime", "crime-theft-from-the-person"):
            refs = self.definition(metric_id)["references"]
            self.assertIn("1 of 2 local authorities have no figure", refs.get("gaps") or "", metric_id)
        self.assertEqual(self.definition("crime")["references"]["England"], 70.0)  # Camden alone

    def test_the_loaders_skip_the_rebuilds_on_a_database_without_them(self):
        # etl_crime_release and etl_rents run on databases the migration has not reached: the guard must not
        # name an absent function where Postgres resolves it before the guard runs.
        sys.path.append(str(Path(__file__).resolve().parents[2] / "deploy" / "tools"))
        import etl_crime_release

        absent = etl_crime_release.CRIME_TYPES_SQL.replace("rebuild_crime_types", "rebuild_crime_types_absent")
        self.connection.execute(absent)  # raises UndefinedFunction when the guard is a plain SELECT CASE

    def test_query_at_lad_reads_the_lads_own_rate(self):
        self.connection.execute(SEED_LEVELS)
        self.connection.execute("SELECT rebuild_crime_types()")
        catalogue = {"productReleaseId": "fixture-2026-06", "metrics": [
            {"id": "crime", "label": "Recorded crime", "carrier": "lsoa", "unit": "per 1,000",
             "direction": "higher-is-more", "periods": ["2026-05", "2026-06"], "defaultPeriod": "2026-06",
             "provenance": {"sourceName": "data.police.uk", "release": "fixture-police-2026-06"},
             "storedLevels": self.definition("crime")["storedLevels"],
             "references": self.definition("crime")["references"]}]}
        connection = self.connection

        class Shared:  # the test's open transaction, as the reader's connection
            def __enter__(self):
                return connection

            def __exit__(self, *exc):
                return False

        ctx = context(None, catalogue=catalogue)
        ctx.reader._connect = lambda: Shared()
        data_query.clear_cache()
        with mock.patch.object(scope, "current", return_value=scope.ENGLAND):
            answer = data_query.query(ctx, data_query.QueryInput.model_validate(
                {"level": "lad", "scope": "england", "fields": ["crime"], "sort": {"metric": "crime", "dir": "desc"}}))
        rows = {item["id"]: item["f"]["crime"][0] for item in answer["value"]["items"]}
        self.assertEqual(rows, {CAMDEN: 70, EPPING: 30})  # the seed's LSOA medians would read 74.5 and 25
        self.assertEqual(answer["defs"]["crime"]["refs"]["England"], 56.7)

    def test_gross_yield_is_rent_over_price_at_the_lad_with_enough_sales(self):
        self.connection.execute(SEED_YIELD)
        self.assertEqual(self.connection.execute("SELECT rebuild_gross_yield('fixture-pipr-2026-06') AS n")
                         .fetchone()["n"], 3)
        self.assertEqual(self.value(CAMDEN, "gross-yield")[:2], (4.0, 900))      # 2,500 x 12 / 750,000
        self.assertEqual(self.value(EPPING, "gross-yield")[:2], (4.0, 400))      # 1,500 x 12 / 450,000
        self.assertEqual(self.value(CAMDEN, "gross-yield-flat"), (None, 10, "suppressed"))  # 10 sales: too few
        definition = self.definition("gross-yield")
        self.assertEqual(definition["storedLevels"], ["lad"])
        self.assertEqual(definition["references"]["England"], 4.0)
        self.assertIn("never a home's return", definition["description"])


if __name__ == "__main__":
    unittest.main()
