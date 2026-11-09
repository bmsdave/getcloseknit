"""Home works and refusals (area-planning-trends.v1): householder decisions by year, the rate per 1,000 homes and the
refusal share with their fallbacks, the card lines, the envelope, and migration 140's rebuild on the PostGIS fixture."""
import os
import unittest
from contextlib import contextmanager

from area_api import evidence, planning_trends

LSOA, MSOA, LAD = "uk:lsoa:E01000900", "uk:msoa:E02000166", "uk:lad:E09000007"
PS2 = "src-mhclg-ps2-2025-abc"
PLD = "src-pld-householder-decisions-def"


def _row(area, year, decided, refused, source, share=None, quarters=4, name="Camden"):
    return {"geography_id": area, "year": year, "decided": decided, "refused": refused, "quarters": quarters,
            "source": source, "datahub_share": share,
            "source_release_id": PS2 if source == "ps2" else PLD, "name": name}


def ps2_rows(shares=(0.9, 0.9, 0.9, 0.9, 0.9, 0.9, 0.9)):
    return [_row(LAD, 2019 + i, 1000, 100, "ps2", share) for i, share in enumerate(shares)]


def pld_rows(area, decided, refused, name):
    return [_row(area, year, decided, refused, "pld", name=name) for year in range(2019, 2026)]


def kind_rows(area, kind, decided, refused, years=(2023, 2024, 2025)):
    return [{"geography_id": area, "kind": kind, "year": year, "decided": decided, "refused": refused,
             "source_release_id": PLD} for year in years]


RESTRICTION = {"area_m2": 200_000.0, "conservation_m2": 80_000.0, "article4_m2": 10_000.0, "restricted_m2": 82_000.0,
               "listed": 12, "article4_release_id": "src-pd-article4", "listed_release_id": "src-he-listed",
               "conservation_release_id": "src-pd-conservation"}


class Loaded:
    def __init__(self, rows, homes=None, area=None, last="2025", kinds=(), restriction=None, renovation=None):
        self.rows = rows
        self.kinds = list(kinds)
        self.restriction = restriction
        self.renovation = renovation
        self.homes = homes if homes is not None else {LSOA: 600, MSOA: 3000, LAD: 100000}
        self.area = area or {"id": LSOA, "kind": "lsoa", "name": "Camden 001A", "parent_id": MSOA,
                             "parent_kind": "msoa", "grandparent_id": LAD, "region_code": "E12000007",
                             "region_name": "London"}
        self.last = last

    def execute(self, sql, params=()):
        if sql.startswith("-- evidence:planning-trends-area"):
            return [self.area]
        if sql.startswith("-- evidence:planning-trends-window"):
            return [{"last_year": self.last}]
        if sql.startswith("-- evidence:planning-trends-rows"):
            return [row for row in self.rows if row["geography_id"] in params[0]]
        if sql.startswith("-- evidence:planning-trends-homes"):
            return [{"geography_id": key, "total": value} for key, value in self.homes.items() if key in params[0]]
        if sql.startswith("-- evidence:planning-trends-kinds"):
            return [row for row in self.kinds if row["geography_id"] in params[0]]
        if sql.startswith("-- evidence:planning-trends-region-kinds"):
            return [{"kind": "loft", "decided": 1000, "refused": 210}]
        if sql.startswith("-- evidence:planning-trends-restriction"):
            return [self.restriction] if self.restriction else []
        if sql.startswith("-- evidence:planning-trends-renovation"):
            return [self.renovation] if self.renovation else []
        if sql.startswith("-- evidence:planning-trends-region"):
            return [{"decided": 30000, "refused": 5100, "home_years": 4_000_000 * 3}]
        if sql.startswith("-- evidence:planning-trends-sources"):
            return [{"id": rid, "source_url": "https://example.org", "licence": "OGL-3.0", "attribution": rid}
                    for rid in params[0]]
        return [{"exists": 1}]


class ValueTests(unittest.TestCase):
    def test_a_neighbourhood_with_enough_decisions_reads_its_own(self):
        rows = ps2_rows() + pld_rows(LSOA, 6, 1, "Camden 001A") + pld_rows(MSOA, 40, 8, "Camden 001")
        value = planning_trends.planning_trends_value(Loaded(rows), LSOA)
        self.assertEqual(value["window"], {"first": 2023, "last": 2025})
        self.assertEqual(value["source"], "datahub")
        # 18 decisions over three years for 600 homes: 10.0 a year per 1,000; London 30,000 / 12m home-years = 2.5.
        self.assertEqual(value["homeWorks"]["value"], 10.0)
        self.assertEqual(value["homeWorks"]["quality"], "observed")
        self.assertEqual(value["homeWorks"]["line"], "10.0 a year per 1,000 homes · London 2.5")
        # 18 decisions is under 30: the refusal share is the MSOA's, named, beside the council's.
        self.assertEqual(value["refusals"]["carrierId"], MSOA)
        self.assertEqual(value["refusals"]["value"], 20.0)
        self.assertEqual(value["refusals"]["line"], "20% of 120 in Camden 001 · Camden 10%")
        self.assertEqual([bar["decided"] for bar in value["years"]], [6] * 7)

    def test_a_short_borough_year_is_left_out_of_rates_and_bars(self):
        shares = (0.9, 0.9, 0.9, 0.9, 0.9, 0.3, 0.9)  # 2024 short
        rows = ps2_rows(shares) + pld_rows(LSOA, 6, 1, "Camden 001A") + pld_rows(MSOA, 40, 8, "Camden 001")
        value = planning_trends.planning_trends_value(Loaded(rows), LSOA)
        self.assertEqual(value["source"], "datahub")
        # 2023 and 2025 only: 12 decisions in two years.
        self.assertEqual(value["homeWorks"]["value"], 10.0)
        self.assertEqual(value["homeWorks"]["decided"], 12)
        self.assertIsNone(value["years"][5]["decided"])
        self.assertEqual(value["years"][4]["decided"], 6)

    def test_a_borough_short_in_two_window_years_reads_its_council(self):
        shares = (0.9, 0.9, 0.9, 0.9, 0.2, 0.3, 0.9)
        rows = ps2_rows(shares) + pld_rows(LSOA, 6, 1, "Camden 001A") + pld_rows(MSOA, 40, 8, "Camden 001")
        value = planning_trends.planning_trends_value(Loaded(rows), LSOA)
        self.assertEqual(value["source"], "ps2")
        self.assertEqual(value["homeWorks"]["carrierId"], LAD)
        self.assertEqual(value["homeWorks"]["value"], 10.0)  # 3,000 over three years for 100,000 homes
        self.assertEqual(value["homeWorks"]["line"], "10.0 a year per 1,000 homes in Camden · London 2.5")
        self.assertEqual(value["refusals"]["line"], "10% of 3,000 in Camden · London 17%")
        self.assertEqual([bar["decided"] for bar in value["years"]], [1000] * 7)

    def test_a_council_reads_its_ps2_with_the_quarters_it_reported(self):
        rows = ps2_rows()[:-1] + [_row(LAD, 2025, 500, 50, "ps2", quarters=2)]
        area = {"id": LAD, "kind": "lad", "name": "Camden", "parent_id": None, "parent_kind": None,
                "grandparent_id": None, "region_code": "E12000007", "region_name": "London"}
        value = planning_trends.planning_trends_value(Loaded(rows, area=area), LAD)
        # 2,500 decisions over 2.5 years for 100,000 homes.
        self.assertEqual(value["homeWorks"]["value"], 10.0)
        self.assertEqual(value["homeWorks"]["quality"], "observed")
        self.assertEqual(value["refusals"]["compare"], {"label": "London", "value": 17.0})

    def test_too_few_homes_or_decisions_is_null(self):
        rows = ps2_rows() + pld_rows(LSOA, 1, 0, "Camden 001A") + pld_rows(MSOA, 2, 0, "Camden 001")
        value = planning_trends.planning_trends_value(Loaded(rows, homes={LSOA: 600, MSOA: 3000, LAD: 20}), LSOA)
        self.assertIsNone(value["homeWorks"])  # LSOA and MSOA under 10, the council's homes under 50
        self.assertEqual(value["refusals"]["carrierId"], LAD)

    def test_kinds_read_the_first_level_with_enough_decisions(self):
        rows = ps2_rows() + pld_rows(LSOA, 6, 1, "Camden 001A") + pld_rows(MSOA, 40, 8, "Camden 001")
        kinds = (kind_rows(LSOA, "loft", 8, 2) + kind_rows(MSOA, "loft", 30, 6)  # 24 of its own: enough
                 + kind_rows(LSOA, "rear", 3, 0) + kind_rows(MSOA, "rear", 20, 1)  # 9 of its own: the MSOA's
                 + kind_rows(LSOA, "basement", 1, 1) + kind_rows(LAD, "basement", 10, 4)  # the borough's
                 + kind_rows(LAD, "windows", 2, 0))  # 6 in the borough: no figure
        value = planning_trends.planning_trends_value(Loaded(rows, kinds=kinds), LSOA)
        by_kind = {item["kind"]: item for item in value["kinds"]}
        self.assertEqual([item["kind"] for item in value["kinds"]], ["loft", "rear", "basement"])
        self.assertEqual(by_kind["loft"]["approval"], 75.0)
        self.assertEqual(by_kind["loft"]["line"], "75% approved · 24 decided")
        self.assertEqual(by_kind["loft"]["compare"], {"label": "London", "value": 79.0})
        self.assertIsNone(by_kind["rear"]["compare"]["value"])
        self.assertEqual(by_kind["rear"]["carrierId"], MSOA)
        self.assertEqual(by_kind["rear"]["line"], "95% approved · 60 decided in Camden 001")
        self.assertEqual(by_kind["basement"]["quality"], "fallback")
        self.assertEqual(by_kind["basement"]["granted"], 18)

    def test_kinds_use_the_borough_years_the_feed_covers(self):
        shares = (0.9, 0.9, 0.9, 0.9, 0.9, 0.3, 0.9)  # 2024 short
        rows = ps2_rows(shares) + pld_rows(LSOA, 6, 1, "Camden 001A") + pld_rows(MSOA, 40, 8, "Camden 001")
        value = planning_trends.planning_trends_value(Loaded(rows, kinds=kind_rows(LSOA, "loft", 10, 0)), LSOA)
        self.assertEqual(value["kinds"][0]["decided"], 20)  # 2023 and 2025 only

    def test_no_kinds_outside_the_datahub(self):
        shares = (0.9, 0.9, 0.9, 0.9, 0.2, 0.3, 0.9)
        rows = ps2_rows(shares) + pld_rows(LSOA, 6, 1, "Camden 001A")
        value = planning_trends.planning_trends_value(Loaded(rows, kinds=kind_rows(LSOA, "loft", 40, 0)), LSOA)
        self.assertIsNone(value["kinds"])

    def test_renovation_weighs_approval_controls_and_listed_buildings(self):
        rows = ps2_rows() + pld_rows(LSOA, 6, 1, "Camden 001A") + pld_rows(MSOA, 40, 8, "Camden 001")
        loaded = Loaded(rows, restriction=RESTRICTION, renovation={"value": 61, "region_percentile": 23})
        value = planning_trends.planning_trends_value(loaded, LSOA)
        renovation = value["renovation"]
        # 0.6 × 80 (MSOA's 20% refused) + 0.3 × 59 (41% restricted) + 0.1 × 98 (12 listed for 600 homes) = 75.5
        self.assertEqual(renovation["value"], 76)
        self.assertEqual(renovation["regionPercentile"], 23)
        self.assertEqual(renovation["restrictedShare"], 0.41)
        self.assertEqual(renovation["conservationShare"], 0.4)
        self.assertEqual(renovation["quality"], "fallback")
        self.assertEqual(renovation["line"], "76/100 · 80% approved · 41% conservation or Article 4 · 12 listed")
        self.assertIn("src-pd-conservation", value["sourceVersions"])

    def test_renovation_needs_its_parts(self):
        rows = ps2_rows() + pld_rows(LSOA, 6, 1, "Camden 001A") + pld_rows(MSOA, 40, 8, "Camden 001")
        self.assertIsNone(planning_trends.planning_trends_value(Loaded(rows), LSOA)["renovation"])
        few = Loaded(rows, homes={LSOA: 20, MSOA: 3000, LAD: 100000}, restriction=RESTRICTION)
        self.assertIsNone(planning_trends.planning_trends_value(few, LSOA)["renovation"])

    def test_score_is_capped_and_rounded(self):
        self.assertEqual(planning_trends.renovation_score(100, 0, 0), 100)
        self.assertEqual(planning_trends.renovation_score(50, 100, 400), 30)

    def test_nothing_loaded_is_none(self):
        self.assertIsNone(planning_trends.planning_trends_value(Loaded([]), LSOA))

        class Missing:
            def execute(self, sql, params=()):
                raise RuntimeError("relation area_planning_year does not exist")

        self.assertIsNone(planning_trends.planning_trends_value(Missing(), LSOA))


class Reader:
    def __init__(self, connection):
        self.connection = connection

    @contextmanager
    def _connect(self):
        yield self.connection


class EnvelopeTests(unittest.TestCase):
    def setUp(self):
        self._active = evidence._active_release
        evidence._active_release = lambda connection, cancel=None: "rel-test"

    def tearDown(self):
        evidence._active_release = self._active

    def test_envelope_shape(self):
        rows = ps2_rows() + pld_rows(LSOA, 6, 1, "Camden 001A") + pld_rows(MSOA, 40, 8, "Camden 001")
        body = planning_trends.area_planning_trends(Reader(Loaded(rows)), LSOA)
        self.assertEqual(body["schemaVersion"], "area-planning-trends.v1")
        self.assertEqual(body["confidence"], "high")
        self.assertEqual([row["metricId"] for row in body["evidence"]], ["planning-home-works", "planning-refusal-rate"])
        loaded = Loaded(rows, restriction=RESTRICTION)
        body = planning_trends.area_planning_trends(Reader(loaded), LSOA)
        self.assertEqual(body["evidence"][-1]["metricId"], "planning-renovation")
        self.assertEqual(body["evidence"][-1]["sampleCount"], 120)
        self.assertEqual(body["evidence"][1]["carrierGeographyId"], MSOA)
        self.assertEqual([source["release"] for source in body["sources"]][:2], [PS2, PLD])

    def test_unloaded_area_is_an_empty_envelope(self):
        body = planning_trends.area_planning_trends(Reader(Loaded([])), LSOA)
        self.assertIsNone(body["value"])
        self.assertEqual(body["confidence"], "none")

    def test_control_tiles_from_zoom_10(self):
        class Tiles:
            def execute(self, sql, params=()):
                if sql.startswith("-- evidence:planning-control-tiles-ready"):
                    return [{"t": True}]
                return [{"tile": b"mvt"}]

        self.assertEqual(planning_trends.planning_control_tile(Reader(Tiles()), 12, 2046, 1361), b"mvt")
        self.assertEqual(planning_trends.planning_control_tile(Reader(Tiles()), 9, 255, 170), b"")
        with self.assertRaises(evidence.MalformedQuery):
            planning_trends.planning_control_tile(Reader(Tiles()), 12, 5000, 1)

    def test_bad_ids_are_refused(self):
        with self.assertRaises(evidence.MalformedQuery):
            planning_trends.area_planning_trends(Reader(Loaded([])), "E01000900")


TEST_DATABASE_URL = os.environ.get("CLOSE_KNIT_TEST_DATABASE_URL")


@unittest.skipUnless(TEST_DATABASE_URL, "set CLOSE_KNIT_TEST_DATABASE_URL to the PostGIS fixture")
class RebuildTests(unittest.TestCase):
    """rebuild_planning_trends() on the two-LAD seed, in a transaction that is rolled back."""

    def test_rebuild_counts_points_into_london_lsoas_and_falls_back_elsewhere(self):
        import psycopg
        from psycopg.rows import dict_row

        with psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row) as conn:
            try:
                cur = conn.cursor()
                release = cur.execute("SELECT id FROM source_release ORDER BY id LIMIT 1").fetchone()["id"]
                cur.execute("""INSERT INTO area_build_period (geography_id, pre_1900, from_1900, from_1919, from_1945,
                                   from_1973, from_2000, unknown, total, period, source_release_id)
                               SELECT id, 500, 0, 0, 0, 0, 0, 0, 500, '2025-03-01', %s FROM area_geography
                               WHERE kind = 'lsoa' ON CONFLICT (geography_id) DO NOTHING""", (release,))
                cur.execute("SELECT rebuild_build_period(%s)", (release,))
                for lad, decided, refused in (("uk:lad:E09000007", 40, 8), ("uk:lad:E07000072", 30, 3)):
                    for year in (2023, 2024, 2025):
                        cur.execute("""INSERT INTO area_planning_year (geography_id, year, decided, refused, source,
                                           source_release_id) VALUES (%s, %s, %s, %s, 'ps2', %s)""",
                                    (lad, year, decided, refused, release))
                # Camden 001A (the first seed LSOA, -0.17..-0.16, 51.52..51.528): 12 decisions a year, 2 refused.
                for year in (2023, 2024, 2025):
                    for n in range(12):
                        cur.execute("INSERT INTO planning_trend_stage VALUES (%s, %s, 51.524, -0.165)", (year, n < 2))
                    # The rest of the borough's decisions elsewhere in Camden, so the feed is complete.
                    for n in range(28):
                        cur.execute("INSERT INTO planning_trend_stage VALUES (%s, false, 51.55, -0.12)", (year,))
                values = cur.execute("SELECT rebuild_planning_trends(%s, %s, 2023, 2025) AS n",
                                     (release, release)).fetchone()["n"]
                self.assertGreater(values, 0)
                self.assertEqual(cur.execute("SELECT count(*) AS n FROM planning_trend_stage").fetchone()["n"], 0)
                rows = {(row["geography_id"], row["metric_id"]): row for row in cur.execute(
                    "SELECT * FROM metric_value WHERE metric_id LIKE 'planning-%%'")}
                own = rows[("uk:lsoa:E01000900", "planning-home-works")]
                self.assertEqual(own["quality"], "observed")
                self.assertEqual(own["value"], 24.0)  # 36 over three years for 500 homes
                refusals = rows[("uk:lsoa:E01000900", "planning-refusal-rate")]
                self.assertEqual(refusals["value"], 16.7)  # 6 of 36: its own, 30 or more
                epping = rows[("uk:lsoa:E01021700", "planning-home-works")]
                self.assertEqual(epping["quality"], "fallback")
                self.assertEqual(epping["carrier_geography_id"], "uk:lad:E07000072")
                share = cur.execute("""SELECT datahub_share FROM area_planning_year
                                       WHERE geography_id = 'uk:lad:E09000007' AND year = 2024""").fetchone()
                self.assertAlmostEqual(share["datahub_share"], 1.0)
                legend = cur.execute("""SELECT definition->'legend' AS legend FROM metric_definition
                                        WHERE id = 'planning-home-works'""").fetchone()["legend"]
                self.assertEqual(len(legend), 5)
                value = planning_trends.planning_trends_value(conn, "uk:lsoa:E01000900")
                self.assertEqual(value["source"], "datahub")
                self.assertEqual(value["homeWorks"]["value"], 24.0)
            finally:
                conn.rollback()

    def test_kinds_and_renovation_rebuild(self):
        """Migration 143: kinds counted from the stage before it is emptied, then the Renovation score."""
        import psycopg
        from psycopg.rows import dict_row

        with psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row) as conn:
            try:
                cur = conn.cursor()
                release = cur.execute("SELECT id FROM source_release ORDER BY id LIMIT 1").fetchone()["id"]
                cur.execute("""INSERT INTO area_build_period (geography_id, pre_1900, from_1900, from_1919, from_1945,
                                   from_1973, from_2000, unknown, total, period, source_release_id)
                               SELECT id, 500, 0, 0, 0, 0, 0, 0, 500, '2025-03-01', %s FROM area_geography
                               WHERE kind = 'lsoa' ON CONFLICT (geography_id) DO NOTHING""", (release,))
                cur.execute("SELECT rebuild_build_period(%s)", (release,))
                # Half of Camden 001A in a conservation area, 5 listed buildings for its 500 homes.
                cur.execute("""INSERT INTO area_restriction (geography_id, area_m2, conservation_m2, article4_m2,
                                   restricted_m2, listed_grade_i, listed_grade_ii_star, listed_grade_ii)
                               VALUES ('uk:lsoa:E01000900', 1000, 500, 0, 500, 0, 0, 5)
                               ON CONFLICT (geography_id) DO UPDATE SET area_m2 = 1000, restricted_m2 = 500,
                                   listed_grade_i = 0, listed_grade_ii_star = 0, listed_grade_ii = 5""")
                for year in (2023, 2024, 2025):
                    cur.execute("""INSERT INTO area_planning_year (geography_id, year, decided, refused, source,
                                       source_release_id) VALUES ('uk:lad:E09000007', %s, 40, 8, 'ps2', %s)""",
                                (year, release))
                    for n in range(12):
                        cur.execute("INSERT INTO planning_trend_stage (year, refused, lat, lon, kinds) "
                                    "VALUES (%s, %s, 51.524, -0.165, %s)", (year, n < 2, ["loft", "rear"] if n < 7 else []))
                    for n in range(28):
                        cur.execute("INSERT INTO planning_trend_stage VALUES (%s, false, 51.55, -0.12)", (year,))
                kinds = cur.execute("SELECT rebuild_planning_kinds(%s) AS n", (release,)).fetchone()["n"]
                self.assertGreater(kinds, 0)
                own = cur.execute("""SELECT sum(decided) AS decided, sum(refused) AS refused FROM area_planning_kind_year
                                     WHERE geography_id = 'uk:lsoa:E01000900' AND kind = 'loft'""").fetchone()
                self.assertEqual((own["decided"], own["refused"]), (21, 6))
                borough = cur.execute("""SELECT sum(decided) AS n FROM area_planning_kind_year
                                         WHERE geography_id = 'uk:lad:E09000007' AND kind = 'rear'""").fetchone()
                self.assertEqual(borough["n"], 21)
                cur.execute("SELECT rebuild_planning_trends(%s, %s, 2023, 2025)", (release, release))
                values = cur.execute("SELECT rebuild_planning_renovation(%s, 2023, 2025) AS n",
                                     (release,)).fetchone()["n"]
                self.assertGreater(values, 0)
                score = cur.execute("""SELECT value, quality FROM metric_value WHERE metric_id = 'planning-renovation'
                                       AND geography_id = 'uk:lsoa:E01000900'""").fetchone()
                # 6 of 36 refused (83.3% granted), half the land restricted, 1 listed per 100 homes:
                # 0.6 × 83.3 + 0.3 × 50 + 0.1 × 99 = 74.9.
                self.assertEqual(score["value"], 75.0)
                self.assertEqual(score["quality"], "observed")
                value = planning_trends.planning_trends_value(conn, "uk:lsoa:E01000900")
                self.assertEqual(value["renovation"]["value"], 75)
                self.assertIsNotNone(value["renovation"]["regionPercentile"])
                self.assertEqual(value["kinds"][0]["line"], "71% approved · 21 decided")
            finally:
                conn.rollback()


if __name__ == "__main__":
    unittest.main()
