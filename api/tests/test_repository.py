"""repository: the MCP's bound match rows (strict shares) and the typed price's plausibility guard (round 3 WS-C)."""
import unittest
from unittest import mock

from area_api import custom_criteria, regions, repository
from area_api.toolspec import ToolContext

SMALL, LARGE, MSOA = "uk:lsoa:E01000001", "uk:lsoa:E01000002", "uk:msoa:E02000001"


class Pool:
    def __init__(self, connection):
        self._connection = connection

    def connection(self):
        connection = self._connection

        class Context:
            def __enter__(self):
                return connection

            def __exit__(self, *exc):
                return False
        return Context()


class Connection:
    def execute(self, sql, params=()):
        if sql == "SELECT release_id FROM active_product_release":
            return [{"release_id": "rel-1"}]
        return []


class MatchRowsTests(unittest.TestCase):
    """Row 7: zero cafés never read as fully independent in find_areas; the web map keeps its value."""

    def rows(self, load):
        criterion = custom_criteria.preset_criterion("indie-cafes")
        values = {SMALL: {"value": 1.0, "sample": 1, "counts": {"a": 1, "b": 0}},
                  LARGE: {"value": 0.4, "sample": 20, "counts": {"a": 8, "b": 12}}}
        areas = [{"geography_id": SMALL, "name": "Small", "parent_id": MSOA},
                 {"geography_id": LARGE, "name": "Large", "parent_id": "uk:msoa:E02000002"}]
        sources = {"factors": [], "places": [], "custom": [{"criterion": criterion}], "ranges": [], "budget": False}
        with mock.patch.object(repository, "_pool", return_value=Pool(Connection())), \
                mock.patch.object(repository, "match_sources", return_value=sources), \
                mock.patch.object(custom_criteria, "_evaluate_values", return_value=(values, "place-poi", areas)), \
                mock.patch.object(regions, "area_regions_on", return_value={}):
            return {row["geography_id"]: row["raw_value"] for row in load({"market": "buy"})}

    def test_mcp_match_rows_null_small_share(self):
        mcp = self.rows(ToolContext(reader=None).load_match_rows)
        self.assertNotIn(SMALL, mcp)  # one café in the MSOA: too few places to judge, no row
        self.assertEqual(mcp[LARGE], 0.4)
        web = self.rows(repository.load_match_evidence)  # default params: the map is unchanged
        self.assertEqual(web, {SMALL: 1.0, LARGE: 0.4})


def market(depth, sales, median, geography="uk:lsoa:E01000001", kind="F"):
    return {"depth": depth, "property_type": kind, "sales": sales, "median_price": median, "geography_id": geography,
            "window_end": "2026-06", "source_release_id": "src-hmlr"}


class PlausibilityTests(unittest.TestCase):
    """Row 15: a typical flat of £118,750 on 12 sales is never the area's figure when its MSOA's is far higher."""

    MSOA36 = {"median_price": 310_000, "price_sales": 200, "msoa_id": MSOA, "source_release_id": "src-hmlr"}

    def test_implausible_typical_steps_up(self):
        rows = [market(0, 12, 118_750), market(1, 80, 300_000, MSOA)]
        web = repository.type_figure(rows, self.MSOA36, "flat")
        self.assertEqual((web["value"], web["geographyId"]), (118_750, SMALL))  # default unchanged
        guarded = ToolContext(reader=None).type_figure(rows, self.MSOA36, "flat")
        self.assertEqual((guarded["value"], guarded["geographyId"]), (300_000, MSOA))
        self.assertNotIn("plausibility", guarded)
        # A plausible LSOA figure stays.
        plausible = [market(0, 12, 200_000), market(1, 80, 300_000, MSOA)]
        self.assertEqual(ToolContext(reader=None).type_figure(plausible, self.MSOA36, "flat")["value"], 200_000)

    def test_no_plausible_step_left_reads_low(self):
        # The MSOA has too few sales to be a step, but its median says the LSOA's figure is implausible.
        rows = [market(0, 12, 118_750), market(1, 4, 300_000, MSOA)]
        guarded = repository.type_figure(rows, None, "flat", plausibility_guard=True)
        self.assertEqual((guarded["value"], guarded["plausibility"]), (118_750, "low"))
        self.assertNotIn("plausibility", repository.type_figure(rows, None, "flat"))

    BOROUGH = "uk:borough:E09000026"

    def test_guard_checks_borough_median(self):
        # Round 3 M3: Barkingside West (E01003649) read £118,750, its MSOA's 12-month flat median on 12 sales. The
        # MSOA's 36 months (£180,950, 29 sales) passes the next-level test but the borough's £314,000 says the 12
        # months are odd sales, so the figure steps up to the 36 months.
        rows = [market(1, 12, 118_750, MSOA), market(2, 458, 314_000, self.BOROUGH)]
        msoa36 = {"median_price": 180_950, "price_sales": 29, "msoa_id": MSOA, "source_release_id": "src-hmlr"}
        guarded = repository.type_figure(rows, msoa36, "flat", plausibility_guard=True)
        self.assertEqual((guarded["value"], guarded["priceBasis"]), (181_000, "msoa-type-median-36m"))
        self.assertNotIn("plausibility", guarded)
        # The borough row is never a figure itself: the plain typical price keeps the LSOA and the MSOA.
        self.assertEqual(repository.typical_price(rows, "flat")["value"], 118_750)
        self.assertIsNone(repository.typical_price([market(2, 458, 314_000, self.BOROUGH)], "flat"))
        self.assertIn(" 2 FROM area_geography", repository.TYPE_MARKET_SQL)

    def test_guard_keeps_cheap_area_in_dear_borough(self):
        # A genuinely cheaper area: 0.55x the borough's median is its own price.
        rows = [market(0, 15, 172_700), market(1, 60, 190_000, MSOA), market(2, 458, 314_000, self.BOROUGH)]
        guarded = repository.type_figure(rows, None, "flat", plausibility_guard=True)
        self.assertEqual((guarded["value"], guarded["geographyId"]), (172_700, SMALL))
        self.assertNotIn("plausibility", guarded)

    def test_find_areas_prices_with_the_guard(self):
        """find_areas' figures go through ToolContext.type_figure: a low one is never within budget."""
        from area_api import home_search
        figures = home_search._TypeFigures(ToolContext(reader=None), "flat", {}, [SMALL])
        figures.rows[SMALL] = [market(0, 12, 118_750), market(1, 4, 300_000, MSOA)]
        figure = figures.get(SMALL)
        self.assertEqual(figure["plausibility"], "low")
        estimate = home_search._typed_estimate({"estimatedPrice": 1}, figure, "flat", 450_000)
        self.assertEqual((estimate["budgetFit"], estimate["plausibility"]), ("unknown", "low"))
        self.assertEqual(home_search._typical_entry(figure)["plausibility"], "low")
        plain = home_search._typed_estimate({}, {**figure, "plausibility": None}, "flat", 450_000)
        self.assertEqual(plain["budgetFit"], "within")
        self.assertNotIn("plausibility", plain)


if __name__ == "__main__":
    unittest.main()
