"""The query compiler (data_query_sql): every grammar form compiles to parameters only, and runs on the PostGIS fixture.

The unit half checks the statement text: its marker, the CTE chain, that every %(name)s has a parameter and that no
request text (ids with quotes, `;`, `--`) reaches the string. The PostGIS half runs the statements on the seeded
two-LAD fixture (deploy/tests/postgis-fixture.sh; skipped without CLOSE_KNIT_TEST_DATABASE_URL): Camden's 30 LSOAs
have crime 60 + n in 2026-06, Epping Forest's 6 have 20 + 2n.
"""
import os
import re
import unittest
from datetime import date

from area_api.data_envelope import DataError
from area_api.data_query_sql import Change, Col, Places, Plan, begin_read_only, compile_plan, run
from area_api.uk_hpi import change_pct

CRIME = Col("crime", "lsoa", "2026-06", "lower")
PRICE = Col("price-per-square-metre", "lsoa", "2026-06", None)
GIGABIT = Col("broadband-gigabit", "lsoa", "2026-01", "higher")
HPI = Col("hpi-change-5y", "lsoa", "2026-06", None)
NASTY = "x'); DROP TABLE place; --"


def text_of(plan, **kwargs):
    statement, params = compile_plan(plan, **kwargs)
    return statement.as_string(None), params


class CompileTests(unittest.TestCase):
    def assert_parameters_only(self, text, params):
        named = set(re.findall(r"%\((\w+)\)s", text))
        self.assertEqual(named, set(params), "every placeholder has a parameter and every parameter is used")
        self.assertNotIn(NASTY, text)
        self.assertNotIn("DROP TABLE", text)

    def test_rows_with_every_row_filter(self):
        plan = Plan("rel-1", "lsoa", "lsoa", [CRIME, PRICE, Col("custom:gyms", "lsoa", None, "higher",
                                                              values=(("uk:lsoa:E01000001",), (4.0,)))],
                    sort={"kind": "metric", "col": 0, "desc": False},
                    changes=[Change(0, 3, "2023-06", "pct")], places=[Places("gym", NASTY), Places(None, NASTY, 500)],
                    filters=[{"kind": "value", "col": 0, "max": 80}, {"kind": "pct", "col": 1, "pct_min": 10},
                             {"kind": "vs", "col": 1, "vs": "below", "ref": "england", "by": 100},
                             {"kind": "change", "change": 0, "max": 0}, {"kind": "in", "ids": [NASTY]},
                             {"kind": "not_in", "ids": ["uk:lad:E09000007"]}, {"kind": "value", "col": 2, "min": 1},
                             {"kind": "places", "places": 0, "min": 1}, {"kind": "places", "places": 1, "max": 0}],
                    served_regions=("uk:region:E12000007",), pct_source="region", limit=10, offset=20)
        text, params = text_of(plan)

        self.assertTrue(text.startswith("-- data-query:rows\nWITH rel AS"))
        for cte in ("base AS", "vals AS", "ranked AS", "stand AS", "cand AS", "fits AS", "final AS", "pl0 AS"):
            self.assertIn(cte, text)
        self.assertIn("g.region_id = ANY(%(served)s::text[])", text)
        self.assertIn("THEN r.rp0 END AS q0", text)  # the stored percentile: the scope is one region
        self.assertIn("percent_rank() OVER (PARTITION BY r.m2 IS NULL", text)  # custom values have no stored rank
        self.assertIn("100 * (v0.value - c0.value) / nullif(c0.value, 0) AS d0", text)
        self.assertIn("ST_DWithin(p.location::geography", text)
        self.assertIn("rank() OVER (ORDER BY f.m0 ASC)", text)
        self.assertEqual((params["limit"], params["offset"], params["pb0"], params["f4ids"]), (10, 20, NASTY, [NASTY]))
        self.assert_parameters_only(text, params)

    def test_groups_with_stats_having_and_ratings(self):
        plan = Plan("rel-1", "lsoa", "lad", [CRIME, PRICE], sort={"kind": "stat", "stat": "median", "col": 1,
                                                                  "desc": False},
                    filters=[{"kind": "value", "col": 0, "max": 70}],
                    group_filters=[{"stat": "fit_share", "min": 0.5}, {"stat": "best10", "col": 0, "min": 60}],
                    group_stats=[("median", 0), ("count", None)])
        text, params = text_of(plan)

        self.assertTrue(text.startswith("-- data-query:groups"))
        self.assertIn("count(*) OVER (PARTITION BY r.up2) AS grp_n", text)
        self.assertIn("row_number() OVER (PARTITION BY f.up2 ORDER BY f.s0 DESC NULLS LAST, f.id) AS rk0", text)
        self.assertIn("GROUP BY f.up2 HAVING", text)
        self.assertIn("AS gq0", text)
        self.assertEqual(plan.group_stats, [("median", 0), ("count", None), ("median", 1), ("fit_share", None),
                                            ("best10", 0)])
        self.assertIn("rank() OVER (ORDER BY x.g2 ASC)", text)
        self.assert_parameters_only(text, params)

    def test_a_groups_value_is_the_official_figure_or_a_weighted_mean(self):
        # x1 green-explorer: "gigabit by council" was the median of LSOAs (Northumberland 94.8 % against Ofcom's
        # 83.9 % of residential premises); a council's or region's own figure is the publisher's, else a weighted mean.
        plan = Plan("rel-1", "lsoa", "rgn", [GIGABIT, HPI, CRIME], sort={"kind": "stat", "stat": "value", "col": 0,
                                                                          "desc": True},
                    group_stats=[("value", 0), ("value", 1), ("value", 2), ("median", 2)])
        text, params = text_of(plan)

        self.assertIn("v0.sample_count::float8 AS w0", text)  # Ofcom's premises: the share's own denominator
        self.assertIn("dwv.sample_count::float8 AS w1", text)  # else the LSOA's dwellings (VOA)
        # crime is per 1,000 residents and its sample_count is the crimes: weighed by residents (crimes / rate), so
        # the group's figure is its crimes per resident (Westminster 346.1 as its own row, not 460.6 by dwellings)
        self.assertIn("v2.sample_count::float8 * 1000 / nullif(v2.value, 0) AS w2", text)
        self.assertEqual(params["dwm"], "council-tax-band-mean")
        # over the whole area, filters aside: a window on vals, before cand
        self.assertIn("sum(r.m0 * r.w0) OVER (PARTITION BY r.rgn) / nullif(sum(r.w0) FILTER (WHERE r.m0 IS NOT NULL) "
                      "OVER (PARTITION BY r.rgn), 0) AS a0", text)
        self.assertIn("FROM borough_hpi c JOIN borough_hpi p", text)  # the region's own index
        # on the unrounded average prices, as the area card's regionChange (uk_hpi.change_pct)
        self.assertIn("c.average_price::float8 / p.average_price - 1", text)
        self.assertNotIn("c.index / p.index", text)
        self.assertIn("max(coalesce(o1.value, f.a1)) AS g1", text)
        self.assertIn("bool_or(o1.value IS NOT NULL) AS go1", text)
        self.assertIn("max(f.an0) AS gn0", text)
        self.assertNotIn("o0.", text)  # Ofcom publishes no English region figure
        self.assertIn("percentile_cont(0.5) WITHIN GROUP (ORDER BY f.m2) AS g3", text)  # asked for: still there
        self.assertIn("AS gq0", text)
        self.assert_parameters_only(text, params)

    def test_a_lads_official_figure_is_its_own_stored_row(self):
        plan = Plan("rel-1", "lsoa", "lad", [HPI], sort={"kind": "stat", "stat": "value", "col": 0, "desc": True},
                    group_stats=[("value", 0)])
        text, params = text_of(plan)
        self.assertIn("off0 AS (SELECT o.geography_id AS id, o.value FROM metric_value o", text)
        self.assertIn("o.geography_id IN (SELECT b.up2 FROM base b)", text)
        self.assert_parameters_only(text, params)

    def test_an_msoa_carrier_weighs_by_its_lsoas_dwellings_and_other_modes_skip_the_weights(self):
        income = Col("income", "msoa", "2023-03", "higher")
        plan = Plan("rel-1", "msoa", "lad", [income], sort={"kind": "stat", "stat": "value", "col": 0, "desc": True},
                    group_stats=[("value", 0)])
        text, params = text_of(plan)
        self.assertIn("dw AS (SELECT l.parent_id AS id, sum(x.sample_count)::float8 AS n FROM metric_value x "
                      "JOIN area_geography l ON l.id = x.geography_id", text)
        self.assertIn("LEFT JOIN dw ON dw.id = b.id", text)
        self.assert_parameters_only(text, params)
        text, params = text_of(plan, mode="standouts", exclude_groups=("uk:lad:E09000007",))
        self.assertNotIn(" AS w0", text)  # standouts rank rows: no group figures, no weights
        self.assertNotIn("dw AS", text)
        self.assert_parameters_only(text, params)

    def test_a_coarser_metric_joins_on_the_ancestor(self):
        plan = Plan("rel-1", "lsoa", "lsoa", [CRIME, Col("stock-value", "lad", "2026-06", None)],
                    sort={"kind": "standing", "cols": [0, 1], "desc": True}, pct_source="country")
        text, params = text_of(plan)
        self.assertIn("v1.geography_id = b.up2", text)
        self.assertIn("THEN r.cp0 END AS q0", text)
        self.assertIn("percent_rank() OVER (PARTITION BY r.m1 IS NULL", text)  # an ancestor's value: computed
        self.assert_parameters_only(text, params)

    def test_scope_ids_deviation_and_the_other_modes(self):
        plan = Plan("rel-1", "lsoa", "msoa", [CRIME], sort={"kind": "deviation", "col": 0, "desc": False},
                    scope_ids=(NASTY,), places=[Places("gym", None, 300)],
                    filters=[{"kind": "places", "places": 0, "min": 1}])
        for mode, marker in (("page", "groups"), ("count", "count"), ("standouts", "standouts")):
            text, params = text_of(plan, mode=mode, exclude_groups=(NASTY,))
            self.assertTrue(text.startswith(f"-- data-query:{marker}"))
            self.assert_parameters_only(text, params)
        text, _ = text_of(plan, mode="standouts")
        self.assertIn("DISTINCT ON (f.up1)", text)
        self.assertIn("LIMIT 3", text)

    def test_a_custom_value_compares_with_its_scope_only(self):
        plan = Plan("rel-1", "lsoa", "lsoa", [Col("custom:gyms", "lsoa", None, "higher", values=((), ()))],
                    sort={"kind": "metric", "col": 0, "desc": True},
                    filters=[{"kind": "vs", "col": 0, "vs": "above", "ref": "london"}])
        with self.assertRaises(DataError):
            compile_plan(plan)


TEST_DATABASE_URL = os.environ.get("CLOSE_KNIT_TEST_DATABASE_URL")
# A group's own figure needs dwellings and an official index: added inside each test's transaction and rolled back,
# so the shared seed (and the recordings made on it) stay as they are. Camden LSOA n has 600 dwellings, Epping
# Forest n 100 (n + 1). Crime's sample_count is the crimes: Camden's LSOAs have 1,000 residents each, Epping
# Forest n 1,000 (6 - n), so Epping Forest's crimes per 1,000 residents are 490 / 21 = 23.33 (weighted by
# dwellings it would be 560 / 21 = 26.67; its median is 25).
# The UK HPI as rebuild_hpi_layers writes it: the LAD's figure on the LAD, copied to its LSOAs as fallback; the
# regions' own prices (E12) rose 3.96 % in London (its one-decimal index reads 3.9) and 12 % in the East of England.
AGGREGATES_SQL = """
INSERT INTO metric_definition (id, carrier, unit, direction, definition, source_release_id) VALUES
    ('council-tax-band-mean', 'lsoa', 'band', 'neutral', '{"label": "Council tax band"}', 'fixture-hmlr-2026-06'),
    ('hpi-change-5y', 'lsoa', '%', 'neutral', '{"label": "Price change over 5 years"}', 'fixture-hmlr-2026-06');
INSERT INTO metric_value (geography_id, metric_id, period, value, sample_count, quality, source_release_id)
SELECT 'uk:lsoa:E0' || (1000900 + n), 'council-tax-band-mean', '2025-03-01'::date, 5.5, 600,
       'observed'::metric_quality, 'fixture-hmlr-2026-06' FROM generate_series(0, 29) AS n
UNION ALL
SELECT 'uk:lsoa:E0' || (1021700 + n), 'council-tax-band-mean', '2025-03-01'::date, 3.5, 100 * (n + 1),
       'observed'::metric_quality, 'fixture-hmlr-2026-06' FROM generate_series(0, 5) AS n;
INSERT INTO borough_hpi (borough, month, property_type, average_price, index, source_release_id)
SELECT borough, month::date, 'all', price, index, 'fixture-hmlr-2026-06'
FROM (VALUES ('E09000007', '2021-06-01', 800000, 100.0), ('E09000007', '2026-06-01', 832000, 104.0),
             ('E12000007', '2021-06-01', 500000, 100.0), ('E12000007', '2026-06-01', 519800, 103.9),
             ('E12000006', '2021-06-01', 300000, 100.0), ('E12000006', '2026-06-01', 336000, 112.0))
     AS h(borough, month, price, index);
INSERT INTO metric_value (geography_id, metric_id, period, value, quality, source_release_id)
SELECT g.id, 'hpi-change-5y', '2026-06-01'::date,
       CASE WHEN coalesce(m.parent_id, g.id) = 'uk:lad:E09000007' THEN 4.0 ELSE 10.0 END,
       CASE WHEN g.kind = 'lad' THEN 'observed' ELSE 'fallback' END::metric_quality, 'fixture-hmlr-2026-06'
FROM area_geography g LEFT JOIN area_geography m ON m.id = g.parent_id AND g.kind = 'lsoa'
WHERE g.kind IN ('lad', 'lsoa');
UPDATE metric_value SET sample_count = round(value * CASE WHEN geography_id LIKE 'uk:lsoa:E010217%'
    THEN 6 - right(geography_id, 1)::int ELSE 1 END)::int
WHERE metric_id = 'crime' AND geography_id LIKE 'uk:lsoa:%';
"""


@unittest.skipUnless(TEST_DATABASE_URL, "set CLOSE_KNIT_TEST_DATABASE_URL to the seeded PostGIS fixture")
class PostgisQueryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        from psycopg.rows import dict_row

        cls.connect = staticmethod(lambda: psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row))
        with cls.connect() as connection:
            if not connection.execute("SELECT 1 FROM active_product_release "
                                      "WHERE release_id = 'fixture-2026-06'").fetchone():
                raise unittest.SkipTest("not the seeded fixture (deploy/tests/postgis-fixture.sh)")

    def rows(self, plan, **kwargs):
        statement, params = compile_plan(plan, **kwargs)
        with self.connect() as connection:
            begin_read_only(connection)
            return run(connection, statement, params)

    def aggregate_rows(self, plan):
        """The plan's rows with AGGREGATES_SQL seeded in the same transaction, then rolled back."""
        statement, params = compile_plan(plan)
        with self.connect() as connection:
            try:
                connection.execute(AGGREGATES_SQL)
                return run(connection, statement, params)
            finally:
                connection.rollback()

    def test_london_rows_by_crime_read_the_stored_percentile(self):
        plan = Plan("fixture-2026-06", "lsoa", "lsoa", [CRIME], sort={"kind": "metric", "col": 0, "desc": False},
                    scope_regions=("uk:region:E12000007",), pct_source="region", limit=3)
        rows = self.rows(plan)
        self.assertEqual([(row["id"], row["m0"], row["rnk"]) for row in rows],
                         [("uk:lsoa:E01000900", 60.0, 1), ("uk:lsoa:E01000901", 61.0, 2), ("uk:lsoa:E01000902", 62.0, 3)])
        self.assertEqual((rows[0]["total"], rows[0]["q0"], rows[0]["s0"]), (30, 0, 100))

    def test_lads_with_fit_counts_and_medians(self):
        plan = Plan("fixture-2026-06", "lsoa", "lad", [CRIME], sort={"kind": "stat", "stat": "median", "col": 0,
                                                                    "desc": False},
                    filters=[{"kind": "value", "col": 0, "max": 70}], group_stats=[("median", 0), ("best10", 0)])
        rows = self.rows(plan)
        self.assertEqual([(row["id"], row["fit"], row["grp_n"], row["g0"]) for row in rows],
                         [("uk:lad:E07000072", 6, 6, 25.0), ("uk:lad:E09000007", 11, 30, 65.0)])
        self.assertEqual(rows[1]["best"], "uk:lsoa:E01000900")
        self.assertEqual(rows[0]["total"], 2)

    def test_a_lads_crime_is_its_crimes_per_resident_over_all_its_lsoas(self):
        # Westminster's crime was 460.6 weighted by dwellings against its own 346.1 crimes per 1,000 residents
        plan = Plan("fixture-2026-06", "lsoa", "lad", [CRIME], sort={"kind": "stat", "stat": "value", "col": 0,
                                                                    "desc": False},
                    filters=[{"kind": "value", "col": 0, "max": 70}], group_stats=[("value", 0), ("median", 0)])
        rows = {row["id"]: row for row in self.aggregate_rows(plan)}
        epping, camden = rows["uk:lad:E07000072"], rows["uk:lad:E09000007"]
        self.assertAlmostEqual(epping["g0"], 490 / 21, places=6)  # crimes / residents, not by dwellings (26.67)
        self.assertEqual((epping["gn0"], epping["go0"], epping["g1"]), (6, False, 25.0))
        # the filter keeps 11 of Camden's 30 rows: the median is theirs, the council's own figure is all 30's
        self.assertEqual((camden["g0"], camden["gn0"], camden["fit"], camden["g1"]), (74.5, 30, 11, 65.0))

    def test_official_figures_for_a_lad_and_a_region(self):
        plan = Plan("fixture-2026-06", "lsoa", "rgn", [HPI], sort={"kind": "stat", "stat": "value", "col": 0,
                                                                  "desc": True}, group_stats=[("value", 0)])
        rows = {row["id"]: row for row in self.aggregate_rows(plan)}
        # the unrounded prices (519,800 / 500,000 = 4.0), not the one-decimal index (103.9 / 100 = 3.9), so the
        # query's figure is the area card's regionChange for the same region and span
        london = {date(2021, 6, 1): (500000, 100.0, None), date(2026, 6, 1): (519800, 103.9, None)}
        self.assertEqual(change_pct(london, date(2026, 6, 1), 5), 4.0)
        self.assertEqual((rows["uk:region:E12000007"]["g0"], rows["uk:region:E12000007"]["go0"]), (4.0, True))
        self.assertEqual(rows["uk:region:E12000006"]["g0"], 12.0)  # not the median of its LSOAs (10.0)
        plan.level = "lad"
        rows = {row["id"]: row for row in self.aggregate_rows(plan)}
        self.assertEqual((rows["uk:lad:E09000007"]["g0"], rows["uk:lad:E09000007"]["go0"]), (4.0, True))

    def test_standouts_come_from_other_groups(self):
        plan = Plan("fixture-2026-06", "lsoa", "lad", [CRIME], sort={"kind": "stat", "stat": "median", "col": 0,
                                                                    "desc": False}, group_stats=[("median", 0)])
        rows = self.rows(plan, mode="standouts", exclude_groups=("uk:lad:E07000072",))
        self.assertEqual(rows, [{"id": "uk:lsoa:E01000900", "grp": "uk:lad:E09000007"}])

    def test_vs_england_count_and_a_place_filter_with_quotes_in_the_brand(self):
        plan = Plan("fixture-2026-06", "lsoa", "lsoa", [CRIME], sort={"kind": "metric", "col": 0, "desc": False},
                    filters=[{"kind": "vs", "col": 0, "vs": "below", "ref": "england"}])
        self.assertEqual(self.rows(plan, mode="count"), [{"n": 18}])  # 6 Epping Forest + 12 Camden, below 71.5
        plan.places = [Places(None, NASTY, 500)]
        plan.filters = [{"kind": "places", "places": 0, "max": 0}]
        self.assertEqual(self.rows(plan)[0]["total"], 36)


if __name__ == "__main__":
    unittest.main()
