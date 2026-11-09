"""agents/persona_checks.py: the 2026-10-30 prod acceptance harness, without any traffic."""
import contextlib
import datetime
import importlib.util
import io
import json
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

AGENTS = Path(__file__).resolve().parents[2] / "agents"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, AGENTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checks = _load("persona_checks")
golden = _load("golden_commute")


class FakeClient:
    """Answers tools from a dict of name -> structuredContent (or name -> error text); records the calls."""

    def __init__(self, answers=None, instructions="Pass regions; present by rank."):
        self.answers = answers or {}
        self.instructions = instructions
        self.calls = []

    def initialize(self):
        self.calls.append(("initialize", None))

    def call(self, name, arguments):
        self.calls.append((name, arguments))
        answer = self.answers[name]
        answer = answer(arguments) if callable(answer) else answer
        if isinstance(answer, str):
            return None, answer, {"isError": True}
        return answer, None, {"structuredContent": answer, "_meta": answer.get("_meta", {})}

    def tool(self, name, arguments):
        structured, error, _ = self.call(name, arguments)
        checks.expect(error is None, f"{name} failed: {error}")
        return structured


def area(name, borough="Tower Hamlets", **place):
    return {"name": name, "borough": borough, "geographyId": f"uk:lsoa:{name}",
            "factors": [{"factorId": "place:p1", **place}]}


def quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


class HelperTests(unittest.TestCase):
    def test_parse_body_reads_json_and_sse(self):
        self.assertEqual(checks.parse_body(b'{"id": 1, "result": {}}'), {"id": 1, "result": {}})
        sse = b'event: message\ndata: {"id": 2, "result": {"ok": true}}\n\n'
        self.assertEqual(checks.parse_body(sse, "text/event-stream"), {"id": 2, "result": {"ok": True}})
        self.assertIsNone(checks.parse_body(b""))

    def test_find_and_strings_walk_nested_answers(self):
        answer = {"value": {"areas": [{"x": 1}, {"typicalPrice": {"value": 510000}}]}}
        self.assertEqual(checks.number(checks.find(answer, "typicalPrice")), 510000)
        self.assertIsNone(checks.find(answer, "missing"))
        self.assertEqual(sorted(checks.strings({"a": ["x", {"b": "y"}], "c": 3})), ["x", "y"])

    def test_lat_lng_takes_fields_or_center(self):
        self.assertEqual(checks.lat_lng({"latitude": 51.5, "longitude": -0.1}), (51.5, -0.1))
        self.assertEqual(checks.lat_lng({"center": [-0.1, 51.5]}), (51.5, -0.1))
        self.assertIsNone(checks.lat_lng({}))

    def test_must_breaks_flags_out_and_over_limit(self):
        rows = [area("ok", rawValue=30, fitKind="in"), area("out", rawValue=30, fitKind="out"),
                area("slow", rawValue=40, fitKind="near")]
        self.assertEqual([row[0] for row in checks.must_breaks(rows, 35)], ["out", "slow"])


class CheckTests(unittest.TestCase):
    def test_registry_ids_are_unique_and_cold_checks_are_timed(self):
        ids = [item["id"] for item in checks.CHECKS]
        self.assertEqual(len(ids), len(set(ids)))
        cold = {item["id"]: item["limit"] for item in checks.CHECKS if item["cold"]}
        self.assertEqual(cold, {"B2-brand-waitrose-or-ms": 15, "B2-sport-swimming": 15, "B2-pool-no-boroughs": 15,
                                "A4-top-school-cold": 10, "LV-time": 15})
        self.assertEqual({item["ws"] for item in checks.CHECKS},
                         {"WS1", "WS2", "WS3", "R2-WS1", "R2-WS2", "R3-WS-A", "R3-WS-A+B", "R3-WS-B", "R3-WS-C",
                          "R3-WS-A+C", "R3-WS-D", "R4-WS1", "R4-WS2", "R4-WS3", "R4b-F2", "DA-W3", "L1",
                          "R5-PL", "X1-fresh",
                          "ACC-aggregates", "X1-metrics", "R5-verify", "reach-map"})

    def test_freshness_checks_compare_the_tools_with_the_publisher(self):
        # x1: HPI July answered with August out; KS4 2024/25 called the latest with 2025/26 published.
        hpi = {"value": {"items": [{"id": "uk:lad:E09000020", "hpi": {"latest": "2026-07"}}]}}
        ks4 = {"value": {"schools": [{"parts": [{"measure": "ks4-attainment8", "year": "2024/25"}]}]}}
        latest = {"hpi": "2026-08", "ks4": "2025/26"}
        with mock.patch.object(checks, "publisher_latest", latest.__getitem__):
            with self.assertRaisesRegex(checks.Fail, "HPI 2026-07 in the tools, 2026-08 published"):
                checks.f_hpi_latest(FakeClient({"get": hpi}))
            with self.assertRaisesRegex(checks.Fail, "KS4 2024/25 in the tools, 2025/26 published"):
                checks.f_ks4_latest(FakeClient({"rank_schools": ks4}))
            hpi["value"]["items"][0]["hpi"]["latest"] = "2026-08"
            ks4["value"]["schools"].append({"parts": [{"measure": "ks4-attainment8", "year": "2025/26"}]})
            self.assertEqual(checks.f_hpi_latest(FakeClient({"get": hpi})), "HPI 2026-08")
            self.assertEqual(checks.f_ks4_latest(FakeClient({"rank_schools": ks4})), "KS4 2025/26")

    def test_council_crime_reads_its_basis_from_the_group_method_or_the_own_rows_defs(self):
        # merged ACC-aggregates + X1-metrics: crime at level lad is the LAD's own row, not a group with a method
        own = {"value": {"items": [{"id": checks.WESTMINSTER_LAD, "f": {"crime": [346.0]}}]},
               "defs": {"crime": {"level": "lad", "measures": "offences in 12 months per 1,000 residents"}}}
        self.assertIn("residents", checks.ag_council_crime(FakeClient({"query": own})))
        own["defs"]["crime"]["level"] = "lsoa"
        with self.assertRaisesRegex(checks.Fail, "method ''"):
            checks.ag_council_crime(FakeClient({"query": own}))
        group = {"value": {"items": [{"id": checks.WESTMINSTER_LAD, "f": {"crime": [346.0]},
                                      "method": {"crime": "weighted mean of 128 LSOAs by residents"}}]}}
        self.assertIn("residents", checks.ag_council_crime(FakeClient({"query": group})))

    def test_b1_fails_on_a_must_area_out_and_passes_when_kept_on_estimate(self):
        bad = FakeClient({"find_areas": {"value": {"areas": [area("Bexleyheath", "Bexley", rawValue=84, fitKind="out")]}}})
        with self.assertRaisesRegex(checks.Fail, "must broken"):
            checks.b1_priya(bad)
        good = FakeClient({"find_areas": {"value": {"areas": [
            area("Bexleyheath", "Bexley", rawValue=30, fitKind="in", verified=False)]}}})
        self.assertIn("Bexley", checks.b1_priya(good))
        place = good.calls[0][1]["places"][0]
        self.assertEqual((place["mode"], place["max_minutes"], place["must"]), ("transit", 35, True))

    def test_b2_fails_when_the_place_timed_out_or_scored_nowhere(self):
        timed_out = {"value": {"areas": [{**area("A"), "notScored": [{"reason": "timeout"}]}]}}
        with self.assertRaisesRegex(checks.Fail, "timed out"):
            checks.b2_brand(FakeClient({"find_areas": timed_out}))
        with self.assertRaisesRegex(checks.Fail, "scored nowhere"):
            checks.b2_pool(FakeClient({"find_areas": {"value": {"areas": [area("A", rawValue=None)]}}}))
        self.assertIn("1 areas", checks.b2_pool(FakeClient({"find_areas": {"value": {"areas": [area("A", rawValue=9)]}}})))

    def test_m2_route_needs_legs_plus_wait_or_not_representative(self):
        route = {"totalMinutes": 38, "waitMinutes": 15, "origin": {"kind": "msoa-centre"},
                 "legs": [{"minutes": 20}, {"minutes": 3}]}
        far = {"totalMinutes": 60, "representative": False, "origin": {"kind": "msoa-centre"}}
        ok = FakeClient({"get_commute": {"value": [{"routes": [route, far]}]}})
        self.assertIn("1 not representative", checks.m2_route(ok))
        short = FakeClient({"get_commute": {"value": [{"routes": [{**route, "waitMinutes": 0}]}]}})
        with self.assertRaisesRegex(checks.Fail, "legs 23"):
            checks.m2_route(short)

    def test_a3_wants_an_error_naming_top_school(self):
        self.assertIn("top_school", checks.a3_schools_range(FakeClient({"find_areas": "invalid-query: use top_school"})))
        with self.assertRaisesRegex(checks.Fail, "without an error"):
            checks.a3_schools_range(FakeClient({"find_areas": {"value": {"areas": []}}}))

    def test_m3_needs_one_typical_price_across_three_tools(self):
        answers = {"assess_listing": {"value": {"area": {"geographyId": "uk:lsoa:E1"}, "typicalPrice": {"value": 7}}},
                   "get_area_overview": {"value": {"typicalPrice": {"value": 7}}},
                   "get_home_prices": {"value": {"areaPrices": {"typicalPrice": {"value": 8}}}}}
        with self.assertRaisesRegex(checks.Fail, "get_home_prices': 8"):
            checks.m3_typical(FakeClient(answers))

    def test_m6_park_needs_a_big_park_kind_not_a_cricket_club(self):
        def overview(park):
            return FakeClient({"get_area_overview": {"value": {"location": {"nearestPark": park}}}})
        good = {"name": "Beckenham Place Park", "sizeClass": "metropolitan", "walkMinutes": 4}
        self.assertEqual(checks.m6_beckenham(overview(good)), "Beckenham Place Park")
        for park, message in (({**good, "name": "Beckenham Cricket Club"}, "cricket"),
                              ({**good, "sizeClass": "small"}, "sizeClass"),
                              ({**good, "kind": "garden"}, "kind"),
                              ({**good, "name": "Kelsey Park"}, "Kelsey")):
            with self.assertRaisesRegex(checks.Fail, message):
                checks.m6_beckenham(overview(park))


class Round2CheckTests(unittest.TestCase):
    """persona-runs/2026-10-30-r2/PLAN.md WS4: each new check fails on the pre-fix answer and passes on the fixed one."""

    def test_round2_checks_are_registered(self):
        ids = {item["id"] for item in checks.CHECKS}
        self.assertLessEqual({"M4-no-floor-area", "m11-brand-angel", "venue-unverified"}, ids)

    def test_must_tier_takes_must_status_over_fit_kind(self):
        """An estimate brought back by relax() is out of band but unknown, not failed."""
        estimate = dict(must=True, verified=False, mustStatus="unknown")
        self.assertEqual(checks.must_tier(area("Met", rawValue=29.2, fitKind="in", must=True, verified=True,
                                               mustStatus="met")), 0)
        self.assertEqual(checks.must_tier(area("Relaxed", rawValue=52.0, fitKind="out", **estimate)), 1)
        self.assertEqual(checks.must_tier(area("R3", rawValue=19, fitKind="in", must=True, mustStatus="unverified")), 1)
        self.assertEqual(checks.must_tier(area("Far", rawValue=70, fitKind="out", must=True, verified=True)), 2)

    def test_m3_one_typical_price_also_compares_the_typed_price(self):
        untyped = {"value": {"typicalPrice": {"value": 7}}}

        def overview(arguments):
            if arguments.get("property_type") == "flat":
                return {"value": {"typicalPrice": {"value": flat_overview, "propertyType": "flat"}}}
            return untyped

        def listing(arguments):
            if arguments.get("property_type") == "flat":
                return {"value": {"area": {"geographyId": checks.LLOYD_PARK}, "typicalPrice": {"value": 432500}}}
            return {"value": {"area": {"geographyId": "uk:lsoa:E1"}, "typicalPrice": {"value": 7}}}
        answers = {"assess_listing": listing, "get_area_overview": overview,
                   "get_home_prices": {"value": {"areaPrices": {"typicalPrice": {"value": 7}}}},
                   "find_areas": {"value": {"areas": [{"geographyId": checks.LLOYD_PARK, "name": "Lloyd Park",
                                                       "typicalPrice": {"value": 432500}}]}}}
        flat_overview = 510000
        with self.assertRaisesRegex(checks.Fail, "flat.*get_area_overview': 510000"):
            checks.m3_typical(FakeClient(answers))
        flat_overview = 432500
        self.assertIn("flat 432500", checks.m3_typical(FakeClient(answers)))

    def test_m4_no_floor_area_wants_a_small_difference_and_a_basis(self):
        def listing(difference, basis=None):
            price = {"differencePercent": difference, "verdict": "above-local"}
            if basis:
                price["verdictBasis"] = basis
            return FakeClient({"assess_listing": {"value": {"price": price}}})
        with self.assertRaisesRegex(checks.Fail, "21.7"):
            checks.m4_no_floor_area(listing(21.7))
        with self.assertRaisesRegex(checks.Fail, "verdictBasis"):
            checks.m4_no_floor_area(listing(2.1))
        client = listing(2.1, "same-type-median-price")
        self.assertIn("same-type-median-price", checks.m4_no_floor_area(client))
        arguments = client.calls[0][1]
        self.assertNotIn("floor_area_sqm", arguments)
        self.assertEqual((arguments["postcode"], arguments["property_type"]), ("E18 2NS", "terraced"))

    def test_m5_wants_an_estimate_range_reaching_85_105_and_a_breakdown_without_a_change_count(self):
        def commute(transit, rail=None, **place):
            def answer(arguments):
                if arguments["area_id"] == checks.LEA_BRIDGE:
                    return {"value": [{"modes": {"transit": {"minutes": 48, "range": [47, 51]}, **(
                        {"rail": rail} if rail else {})}}]}
                return {"value": [{"estimate": True, "modes": {"car": {"minutes": 115}, "transit": transit}, **place}]}
            return FakeClient({"get_commute": answer})
        with self.assertRaisesRegex(checks.Fail, "range"):
            checks.m5_eastbourne(commute({"minutes": 116, "range": [116, 116]}))
        breakdown = {"walkToStation": 8, "wait": 5, "onBoard": 75, "change": 10, "changes": None}
        with self.assertRaisesRegex(checks.Fail, "breakdown"):
            checks.m5_eastbourne(commute({"minutes": 116, "range": [88, 116]}))
        with self.assertRaisesRegex(checks.Fail, "breakdown"):
            checks.m5_eastbourne(commute({"minutes": 116, "range": [88, 116], "breakdown": {"wait": 5}}))
        # Blackheath "23 min, 0 changes": an estimate knows no change count, so it says null, never 0.
        zero = {"walkToStation": 8.3, "wait": 5.0, "onBoard": 5.8, "change": 0.0}
        with self.assertRaisesRegex(checks.Fail, "changes"):
            checks.m5_eastbourne(commute({"minutes": 116, "range": [88, 116], "breakdown": {**breakdown, "changes": 0}}))
        with self.assertRaisesRegex(checks.Fail, "Lea Bridge rail.*changes"):
            checks.m5_eastbourne(commute({"minutes": 116, "range": [88, 116], "breakdown": breakdown},
                                         rail={"minutes": 19, "estimate": True, "breakdown": zero}))
        fixed = commute({"minutes": 116, "range": [88, 116], "breakdown": breakdown},
                        rail={"minutes": 19, "estimate": True, "breakdown": {**zero, "changes": None}})
        self.assertIn("88-116", checks.m5_eastbourne(fixed))

    def test_venue_unverified_wants_the_flag_or_no_venue(self):
        venue = {"id": "w1364508412", "name": "Crystal Palace National Sports Centre", "kind": "sports-centre"}

        def places(*venues):
            return FakeClient({"search_places": {"value": {"best": None, "venues": list(venues)}}})
        with self.assertRaisesRegex(checks.Fail, "facilitiesVerified"):
            checks.venue_unverified(places(venue))
        self.assertIn("facilitiesVerified false", checks.venue_unverified(places({**venue, "facilitiesVerified": False})))
        self.assertIn("dropped", checks.venue_unverified(places()))

    def test_m9_rate_previous_reads_the_meta(self):
        self.assertEqual(checks.m9_rate(FakeClient({"search_places": {"_meta": {"ratePrevious": "not-stored"}}})),
                         "ratePrevious not-stored")


def ranked(*rows, **value):
    """A find_areas answer: rows are (name, standing, extra fields)."""
    areas = [{"name": name, "geographyId": f"uk:lsoa:{name}", "standing": standing, **extra}
             for name, standing, extra in rows]
    return {"value": {"areas": areas, "rankBasis": "standing", **value}}


GAP_CAVEAT = ("3 areas left out: the nearest pool we know is over a 45-min walk; our place data can miss a venue, "
              "pin one with search_places: Harpenden North, Harpenden East, Redbourn")


class Round3CheckTests(unittest.TestCase):
    """persona-runs/2026-10-30-r3/PLAN.md section 2: every check fails on the answer prod gave on 2026-10-30
    and passes on the fixed one."""

    def test_round3_checks_are_registered_and_replace_the_passing_ones(self):
        ids = {item["id"] for item in checks.CHECKS}
        self.assertLessEqual({"B1-commute-golden", "B1-nr-mixed", "M2-one-commute", "M3-budget-must",
                              "M3-stretch-not-top", "M6-indie-find-areas", "M1-rank-monotonic", "M1-no-zeroing",
                              "B2-coverage-gap", "m4-street-name", "M10-flood-postcode", "m2-rent-basis",
                              "M3-implausible", "B1-england-commute-caveat", "golden-range", "R-burst"}, ids)
        self.assertFalse({"B1-unverified-must-tier", "M3-budget-truth", "M6-indie-cafes", "m4-street-town"} & ids)
        golden = {item["id"] for item in checks.CHECKS if item["golden"]}
        self.assertEqual(golden, {"B1-commute-golden", "golden-range", "R-burst", "B1-golden-no-false-fail", "DA-p95"})

    def test_m11_picks_area_nearest_station(self):
        """The shortlist need not hold one hard-coded LSOA: judge the area closest to Angel station."""
        angel = {**area("Islington 020D", rawValue=8.6), "center": [-0.1060, 51.5320]}
        further = {**area("Islington 021D", rawValue=17.5), "center": [-0.0950, 51.5400]}

        def client(near, unified=8.6):
            return FakeClient({"find_areas": {"value": {"areas": [further, near]}},
                               "evaluate_custom_criterion": lambda arguments: {"value": {"areas": [
                                   {"geographyId": arguments["area_ids"][0], "value": unified}]}}})
        c = client(angel)
        self.assertIn("Islington 020D: M&S 8.6 min", checks.m11_brand_angel(c))
        self.assertEqual(c.calls[-1][1]["area_ids"], ["uk:lsoa:Islington 020D"])
        self.assertEqual(c.calls[-1][1]["criterion"]["formula"], "nearest")
        with self.assertRaisesRegex(checks.Fail, "17.5"):
            checks.m11_brand_angel(client({**angel, "factors": [{"factorId": "place:p1", "rawValue": 17.5}]}))
        with self.assertRaisesRegex(checks.Fail, "place table 3.0"):
            checks.m11_brand_angel(client(angel, unified=3.0))
        with self.assertRaisesRegex(checks.Fail, "center"):
            checks.m11_brand_angel(FakeClient({"find_areas": {"value": {"areas": [area("No centre")]}}}))

    def test_b1_commute_golden_fails_on_a_met_must_tfl_says_is_over(self):
        golden = {"queries": {"kx-25": {"max_budget": 2800}}, "pairs": [
            {"query": "kx-25", "areaId": "uk:lsoa:Hoxton", "targetMinutes": 25, "jpMinutes": 29},
            {"query": "kx-25", "areaId": "uk:lsoa:Angel", "targetMinutes": 25, "jpMinutes": 18}]}

        def client(status):
            rows = [{**area("Hoxton", rawValue=24.1, must=True, mustStatus=status), "mustStatus": status},
                    {**area("Angel", rawValue=18.1, must=True, mustStatus="met"), "mustStatus": "met"}]
            return FakeClient({"find_areas": {"value": {"areas": rows}}})
        with mock.patch.object(checks, "load_golden", return_value=golden):
            with self.assertRaisesRegex(checks.Fail, "Hoxton.*24.1.*29"):
                checks.b1_commute_golden(client("met"))
            self.assertIn("2 pairs judged", checks.b1_commute_golden(client("unverified")))
            with self.assertRaisesRegex(checks.Fail, "no golden pair"):
                checks.b1_commute_golden(FakeClient({"find_areas": {"value": {"areas": [area("Elsewhere")]}}}))

    def test_golden_range_wants_90_percent_of_jp_minutes_inside_the_range(self):
        pairs = [{"query": "q", "areaId": f"uk:lsoa:{n}", "place": {"label": "KX"}, "jpMinutes": 30} for n in range(10)]

        def client(ranges):
            return FakeClient({"get_commute": lambda arguments: {"value": [{"modes": {"transit": {
                "minutes": 24, "range": ranges[int(arguments["area_id"][-1])]}}}]}})
        with mock.patch.object(checks, "load_golden", return_value={"pairs": pairs}):
            with self.assertRaisesRegex(checks.Fail, "8 of 10"):
                checks.golden_range(client([[22, 25]] * 2 + [[24, 29]] * 8))
            self.assertIn("9 of 10", checks.golden_range(client([[22, 25]] + [[24, 32]] * 9)))

    def test_b1_golden_no_false_fail_wants_no_range_over_the_target_tfl_meets(self):
        pairs = [{"query": "q", "areaId": f"uk:lsoa:{n}", "name": f"Area {n}", "place": {"label": "KX"},
                  "targetMinutes": 25, "jpMinutes": jp} for n, jp in enumerate((24, 22, 31))]

        def client(lows, quality="estimate"):
            return FakeClient({"get_commute": lambda arguments: {"value": [{"fact": {
                "value": 26, "range": [lows[int(arguments["area_id"][-1])], 34], "quality": quality}}]}})
        with mock.patch.object(checks, "load_golden", return_value={"pairs": pairs}):
            with self.assertRaisesRegex(checks.Fail, "Area 1 from 27 > 25, TfL 22"):
                checks.b1_golden_no_false_fail(client([20, 27, 30]))
            self.assertIn("2 of 2", checks.b1_golden_no_false_fail(client([20, 25, 30])))  # TfL 31 is not judged
            self.assertIn("0 of 2", checks.b1_golden_no_false_fail(client([27, 27, 27], quality="measured")))

    def test_b1_nr_mixed_fails_on_a_met_area_get_commute_flags(self):
        def client(flag, status="met", **factor):
            row = {**area("Harringay", rawValue=24, must=True, mustStatus=status, **factor), "mustStatus": status}
            return FakeClient({"find_areas": {"value": {"areas": [row]}},
                               "get_commute": {"value": [{"nationalRailNotModelled": flag}]}})
        with self.assertRaisesRegex(checks.Fail, "Harringay.*nationalRailNotModelled"):
            checks.b1_nr_mixed(client(True))
        with self.assertRaisesRegex(checks.Fail, "Harringay.*nationalRailMixed"):
            checks.b1_nr_mixed(client(False, nationalRailMixed=True))
        self.assertIn("1 met", checks.b1_nr_mixed(client(False)))
        self.assertIn("0 met", checks.b1_nr_mixed(client(True, status="unverified")))
        self.assertIn("1 met", checks.b1_nr_mixed(client(True, quality="measured")))

    def test_m2_one_commute_fails_when_find_areas_and_get_commute_disagree(self):
        def client(minutes):
            row = {**area("Lea Bridge", rawValue=19.1), "geographyId": checks.LEA_BRIDGE}
            return FakeClient({"find_areas": {"value": {"areas": [row]}},
                               "get_commute": {"value": [{"modes": {"transit": {"minutes": minutes}}}]}})
        with self.assertRaisesRegex(checks.Fail, "Lea Bridge.*19.1.*48"):
            checks.m2_one_commute(client(48))
        self.assertIn("1 areas agree", checks.m2_one_commute(client(19)))

    def test_m3_budget_must_keeps_only_within(self):
        def client(fit, typical, status="met"):
            return FakeClient({"find_areas": ranked(("Leamouth", 65.9, {"budgetFit": fit, "mustStatus": status,
                                                                        "typicalPrice": {"value": typical}}))})
        with self.assertRaisesRegex(checks.Fail, "Leamouth.*stretch"):
            checks.m3_budget_must(client("stretch", 1076000))
        with self.assertRaisesRegex(checks.Fail, "Leamouth.*1076000"):
            checks.m3_budget_must(client("within", 1076000))
        with self.assertRaisesRegex(checks.Fail, "unknown.*met"):
            checks.m3_budget_must(client("unknown", None))
        self.assertIn("1 areas", checks.m3_budget_must(client("unknown", None, status="unverified")))
        c = client("within", 990000)
        checks.m3_budget_must(c)
        self.assertTrue(c.calls[0][1]["budget_must"])

    def test_m3_stretch_not_top_orders_within_before_stretch(self):
        stretch = ("Whipps Cross", 76.0, {"budgetFit": "stretch", "typicalPrice": {"value": 800000}})
        within = ("Leytonstone SE", 75.2, {"budgetFit": "within", "typicalPrice": {"value": 598250}})
        with self.assertRaisesRegex(checks.Fail, "Whipps Cross.*above.*Leytonstone SE"):
            checks.m3_stretch_not_top(FakeClient({"find_areas": ranked(stretch, within)}))
        over = ("Enfield", 80.0, {"budgetFit": "within", "typicalPrice": {"value": 1682000}})
        with self.assertRaisesRegex(checks.Fail, "within.*Enfield.*1682000"):
            checks.m3_stretch_not_top(FakeClient({"find_areas": ranked(over)}))
        self.assertIn("1 within, 1 stretch", checks.m3_stretch_not_top(FakeClient({"find_areas": ranked(within, stretch)})))

    def test_m6_indie_find_areas_agrees_with_the_strict_table(self):
        def client(share, table):
            row = {"name": "Upminster", "geographyId": "uk:lsoa:E1", "factors": [
                {"factorId": "custom:indie-cafes", "rawValue": share}]}
            return FakeClient({"find_areas": {"value": {"areas": [row]}},
                               "evaluate_custom_criterion": {"value": {"areas": [
                                   {"geographyId": "uk:lsoa:E1", "value": table}]}}})
        with self.assertRaisesRegex(checks.Fail, "Upminster.*1.0.*None"):
            checks.m6_indie_find_areas(client(1.0, None))
        with self.assertRaisesRegex(checks.Fail, "Upminster"):
            checks.m6_indie_find_areas(client(1.0, 0.6))
        self.assertIn("1 areas agree", checks.m6_indie_find_areas(client(None, None)))
        self.assertIn("1 areas agree", checks.m6_indie_find_areas(client(0.6, 0.6)))

    def test_m1_rank_monotonic_follows_tier_band_and_standing(self):
        good = ranked(("Hoxton", 82.4, {}), ("Tottenham", 68.5, {}), orderedBy="tier, budget band, then standing")
        self.assertIn("2 areas", checks.m1_rank_monotonic(FakeClient({"find_areas": good})))
        bad = ranked(("Tottenham", 68.5, {}), ("Hoxton", 82.4, {}), orderedBy="standing")
        with self.assertRaisesRegex(checks.Fail, "Tottenham.*above.*Hoxton"):
            checks.m1_rank_monotonic(FakeClient({"find_areas": bad}))
        with self.assertRaisesRegex(checks.Fail, "orderedBy"):
            checks.m1_rank_monotonic(FakeClient({"find_areas": ranked(("Hoxton", 82.4, {}))}))
        tiers = ranked(("Met", 40.0, {"mustStatus": "met"}), ("Unverified", 90.0, {"mustStatus": "unverified"}),
                       orderedBy="tier first")
        self.assertIn("2 areas", checks.m1_rank_monotonic(FakeClient({"find_areas": tiers})))

    def test_m1_no_zeroing_keeps_a_zeroed_area_in_standing_order(self):
        zeroed = ranked(("Bernards Heath", 28.9, {"score": 77}), ("London Colney", 83.0, {"score": 0}))
        with self.assertRaisesRegex(checks.Fail, "Bernards Heath.*above.*London Colney"):
            checks.m1_no_zeroing(FakeClient({"find_areas": zeroed}))
        fixed = ranked(("London Colney", 83.0, {"mapScore": 0}), ("Bernards Heath", 28.9, {"mapScore": 77}))
        self.assertIn("1 zeroed", checks.m1_no_zeroing(FakeClient({"find_areas": fixed})))

    def test_b2_coverage_gap_wants_a_long_walk_flagged(self):
        def client(**factor):
            return FakeClient({"find_areas": {"value": {"areas": [area("Harpenden North", rawValue=146.9, **factor)]},
                                              "caveats": [GAP_CAVEAT]}})
        with self.assertRaisesRegex(checks.Fail, "Harpenden North.*146.9"):
            checks.b2_coverage_gap(client(fitKind="out"))
        with self.assertRaisesRegex(checks.Fail, "Harpenden North"):
            checks.b2_coverage_gap(client(coverageGap=True, must=True, mustStatus="met"))
        self.assertIn("1 gaps flagged", checks.b2_coverage_gap(client(quality="unknown", coverageGap=True)))
        self.assertIn("0 gaps", checks.b2_coverage_gap(FakeClient({"find_areas": {"value": {"areas": [
            area("Townsend", rawValue=26.5)]}, "caveats": [GAP_CAVEAT]}})))

    def test_m4_street_name_matches_whole_words_and_keeps_the_town(self):
        def client(chester, broadview=None):
            def places(arguments):
                if arguments["q"].startswith("Chester"):
                    return chester
                return broadview or {"confidence": "low", "value": {"best": None}}
            return FakeClient({"search_places": places})
        chichester = {"confidence": "high", "value": {"best": {"kind": "address", "name": "1 Chichester Road, London, E11 3LH"}}}
        with self.assertRaisesRegex(checks.Fail, "Chichester"):
            checks.m4_street_name(client(chichester))
        tn25 = {"confidence": "high", "value": {"best": {"id": "uk:lsoa:E01034989", "name": "Broadview Close"},
                                                "areas": [{"geographyId": "uk:lsoa:E01034989", "street": {"postcodeDistrict": "TN25"}}]}}
        chester = {"value": {"best": {"kind": "street", "name": "Chester Road, E11"}}}
        with self.assertRaisesRegex(checks.Fail, "TN25"):
            checks.m4_street_name(client(chester, tn25))
        self.assertIn("Chester Road, E11", checks.m4_street_name(client(chester)))
        none = {"value": {"best": None, "match": "none", "candidates": [{"name": "Chichester Road"}]}}
        self.assertIn("match none", checks.m4_street_name(client(none)))

    def test_m10_flood_postcode_wants_postcode_level_bands(self):
        area_flood = {"surfaceWater": {"highestBand": "high", "atRiskShare": 0.25}}
        with self.assertRaisesRegex(checks.Fail, "SE15 4QY.*level None"):
            checks.m10_flood_postcode(FakeClient({"assess_listing": {"value": {"flood": area_flood}}}))
        homes = {"level": "postcode", "surfaceWater": {"homes": {"high": 11, "low": 3}}}
        self.assertIn("SE15 4QY, E17 4PP", checks.m10_flood_postcode(FakeClient({"assess_listing": {"value": {
            "flood": {"postcode": homes, **area_flood}}}})))

    def test_m2_rent_basis_never_says_local(self):
        def client(verdict, basis, confidence):
            return FakeClient({"assess_listing": {"confidence": confidence, "value": {"price": {
                "verdict": verdict, "verdictBasis": basis, "differencePercent": 42.9}}}})
        with self.assertRaisesRegex(checks.Fail, "above-local"):
            checks.m2_rent_basis(client("above-local", "borough-average-rent", "medium"))
        with self.assertRaisesRegex(checks.Fail, "confidence medium"):
            checks.m2_rent_basis(client("above-borough-average", "borough-all-tenancies", "medium"))
        self.assertIn("above-borough-average", checks.m2_rent_basis(
            client("above-borough-average", "borough-all-tenancies", "low")))

    def test_m3_implausible_wants_a_low_typical_flagged(self):
        def rows(barkingside):
            others = [(f"A{n}", 90.0 - n, {"typicalPrice": {"value": 240000 + n * 1000}, "budgetFit": "within"})
                      for n in range(5)]
            return FakeClient({"find_areas": ranked(("Barkingside West", 99.6, barkingside), *others)})
        cheap = {"typicalPrice": {"value": 118750}, "budgetFit": "within", "geographyId": checks.BARKINGSIDE_WEST}
        with self.assertRaisesRegex(checks.Fail, "Barkingside West.*118750"):
            checks.m3_implausible(rows(cheap))
        with self.assertRaisesRegex(checks.Fail, "plausibility low.*within"):
            checks.m3_implausible(rows({**cheap, "typicalPrice": {"value": 118750, "plausibility": "low"}}))
        self.assertIn("1 flagged", checks.m3_implausible(rows({**cheap, "budgetFit": "unknown",
                                                              "typicalPrice": {"value": 118750, "plausibility": "low"}})))
        self.assertIn("0 flagged", checks.m3_implausible(rows({**cheap, "typicalPrice": {"value": 310000}})))

    def test_b1_england_commute_caveat_names_the_areas_left_out(self):
        england = "Searched all of England; pass regions to narrow (e.g. regions=['london'])."
        answer = {"caveats": [england], "value": {"areas": [area("Manor Park")]}}
        with self.assertRaisesRegex(checks.Fail, "no routed minutes"):
            checks.b1_england_commute_caveat(FakeClient({"find_areas": answer}))
        fixed = {**answer, "caveats": [england, "1200 areas outside London had no routed minutes and were left out."]}
        self.assertIn("1200 areas outside London", checks.b1_england_commute_caveat(FakeClient({"find_areas": fixed})))

    def test_m2_route_counts_the_last_leg(self):
        def commute(total, shown, walk):
            route = {"totalMinutes": total, "waitMinutes": 0, "origin": {"kind": "msoa-centre"},
                     "legs": [{"minutes": total}]}
            return FakeClient({"get_commute": {"value": [{"hub": {"walkFromHubMinutes": walk},
                                                          "modes": {"transit": {"minutes": shown}}, "routes": [route]}]}})
        self.assertIn("1 routes", checks.m2_route(commute(28, 40, 12)))
        with self.assertRaisesRegex(checks.Fail, "28 \\+ 0 last leg.*40"):
            checks.m2_route(commute(28, 40, 0))
        # WS-B: the walk on from the hub is the route's last leg and inside totalMinutes: never counted twice.
        walked = {"totalMinutes": 40, "waitMinutes": 0, "origin": {"kind": "msoa-centre"},
                  "legs": [{"mode": "rail", "minutes": 28}, {"mode": "walk", "to": "Liverpool St", "minutes": 12}]}
        self.assertIn("1 routes", checks.m2_route(FakeClient({"get_commute": {"value": [{
            "label": "Liverpool St", "hub": {"walkFromHubMinutes": 12}, "modes": {"transit": {"minutes": 40}},
            "routes": [walked]}]}})))

    def test_round3_checks_read_the_shipped_contracts(self):
        """WS-A/B shapes: quality on factor.fact, get_commute's one answer on place.fact, the order on budgetBand."""
        gap = area("Harpenden North", rawValue=146.9, coverageGap=True, fact={"quality": "unknown", "value": None})
        self.assertIn("1 gaps flagged", checks.b2_coverage_gap(FakeClient({"find_areas": {
            "value": {"areas": [gap]}, "caveats": [GAP_CAVEAT]}})))
        lea = {**area("Lea Bridge", rawValue=19.1), "geographyId": checks.LEA_BRIDGE}
        fact = {"value": 19, "range": [15, 34], "quality": "estimate"}
        self.assertIn("1 areas agree", checks.m2_one_commute(FakeClient({
            "find_areas": {"value": {"areas": [lea]}},
            "get_commute": {"value": [{"fact": fact, "modes": {"transit": {
                "minutes": 48, "range": [47, 51], "label": "bus/tube only; National Rail not modelled"}}}]}})))
        pairs = [{"query": "q", "areaId": "uk:lsoa:Lea", "place": {"label": "LAC"}, "jpMinutes": 32}]
        with mock.patch.object(checks, "load_golden", return_value={"pairs": pairs}):
            self.assertIn("1 of 1", checks.golden_range(FakeClient({"get_commute": {"value": [{
                "fact": fact, "modes": {"transit": {"minutes": 48, "range": [47, 51]}}}]}})))
        measured = {**area("Harringay", rawValue=24, must=True, mustStatus="met"), "mustStatus": "met"}
        measured["factors"][0]["fact"] = {"quality": "measured", "value": 24}
        self.assertIn("1 met", checks.b1_nr_mixed(FakeClient({
            "find_areas": {"value": {"areas": [measured]}}, "get_commute": {"value": [{"nationalRailNotModelled": True}]}})))
        # A ballpark-only typed figure keeps budgetFit within but sorts as budgetBand unknown, after a stretch.
        stretch = ("Whipps Cross", 76.0, {"budgetFit": "stretch", "budgetBand": "stretch"})
        ballpark = ("Leyton", 80.0, {"budgetFit": "within", "budgetBand": "unknown"})
        self.assertIn("0 within, 1 stretch", checks.m3_stretch_not_top(FakeClient({"find_areas": ranked(stretch, ballpark)})))
        over = ("Enfield", 70.0, {"budgetBand": "over"})
        self.assertEqual(checks.order_breaks(ranked(over, ballpark)["value"]["areas"], depth=2), [])
        self.assertEqual(checks.order_breaks(ranked(ballpark, over)["value"]["areas"], depth=2), [])

    def test_r_burst_wants_every_429_to_carry_retry_after(self):
        c = FakeClient({"find_areas": {"value": {"areas": [area("A")]}}})
        c.limited, c.no_retry_after = 0, 0
        self.assertIn("10 answered, 0 429s", checks.r_burst(c))
        self.assertEqual(len({json.dumps(arguments, sort_keys=True) for _, arguments in c.calls}), 10)

        def limited_without_header(arguments):
            c.limited += 1
            c.no_retry_after += 1
            return {"value": {"areas": [area("A")]}}
        c.answers["find_areas"] = limited_without_header
        with self.assertRaisesRegex(checks.Fail, "Retry-After"):
            checks.r_burst(c)


class Round4CheckTests(unittest.TestCase):
    """persona-runs/2026-10-30-r4/PLAN.md WS4 step 1: each check fails on the answer prod gave on 2026-10-30 and
    passes on the fixed one."""

    def test_round4_checks_are_registered(self):
        ids = {item["id"] for item in checks.CHECKS}
        self.assertLessEqual({"M3-one-price", "M3-similar-one-price", "m2-rent-fresh", "m16-ofsted-dated",
                              "m11-puregym-seven-sisters", "B3-house-intent", "M3-within-first", "B1-clear-fails-out",
                              "L-live-musts", "V-labels", "m8-borough-names", "V-verify-urls", "M2-highams-park",
                              "B1-golden-no-false-fail"}, ids)

    def test_m3_one_price_wants_one_figure_per_row_and_overview(self):
        def client(budget, label="within budget: typical flat, all sizes ~£481,000 (14 sales, 12 months)"):
            row = {"name": "Walthamstow Market", "geographyId": checks.WALTHAMSTOW, "estimatedPrice": 481000,
                   "priceBasis": "typical-12m", "typicalPrice": {"value": 481000}, "budgetLabel": label,
                   "factors": [{"factorId": "affordability", "rawValue": budget}]}
            return FakeClient({"find_areas": {"value": {"areas": [row]}},
                               "get_area_overview": {"value": {"typicalPrice": {"value": 481000}}}})
        with self.assertRaisesRegex(checks.Fail, "Walthamstow Market.*206000"):
            checks.m3_one_price(client(206000.0))
        with self.assertRaisesRegex(checks.Fail, "2-bed"):
            checks.m3_one_price(client(481000.0, "within budget: typical 2-bed flat ~£481,000"))
        self.assertIn("1 areas", checks.m3_one_price(client(481000.0)))

    def test_m3_similar_one_price_compares_with_the_typed_overview(self):
        def client(estimate):
            return FakeClient({"find_similar_areas": {"value": {"areas": [
                {"name": "Lloyd Park", "geographyId": checks.LLOYD_PARK, "estimatedPrice": estimate}]}},
                "get_area_overview": {"value": {"typicalPrice": {"value": 440000}}}})
        with self.assertRaisesRegex(checks.Fail, "Lloyd Park 390000.*440000"):
            checks.m3_similar_one_price(client(390000))
        c = client(440000)
        self.assertIn("1 areas", checks.m3_similar_one_price(c))
        self.assertEqual(c.calls[0][1]["property_type"], "flat")

    def test_r4b_f2_checks_fail_on_the_round4_answers(self):
        # The landlord's B&D row: a typical house within budget beside fitKind "out" on the ballpark.
        def budget_client(fit_kind, caveats=()):
            row = {"name": "Barking and Dagenham 014B", "budgetBand": "within",
                   "factors": [{"factorId": "affordability", "rawValue": 392000, "fit": 0.0 if fit_kind == "out"
                                else 0.2, "fitKind": fit_kind, "modelRawValue": 418000.0}]}
            return FakeClient({"find_areas": {"value": {"areas": [row]}, "caveats": list(caveats)}})
        with self.assertRaisesRegex(checks.Fail, "014B.*out"):
            checks.m3_budget_fit_typed(budget_client("out"))
        with self.assertRaisesRegex(checks.Fail, "has no fit"):
            checks.m3_budget_fit_typed(budget_client("edge", ["Every listed area scores 0: 'budget' has no fit in 8"]))
        self.assertIn("1 within", checks.m3_budget_fit_typed(budget_client("edge")))

        # The article reader's Walthamstow Central: an MSOA rate whose note said "in the LSOA".
        def crime_client(level, note, top=("Violence and sexual offences",)):
            crime = {"value": 77.5, "level": level, "verifyNote": f"1-mile radius; 12 months in the {note}",
                     "topTypes": [{"category": category} for category in top]}
            return FakeClient({"get_area_overview": lambda arguments: {"value": {"crime": {
                **crime, "level": level if arguments["area_id"].startswith("uk:msoa:") else "lsoa",
                "verifyNote": crime["verifyNote"] if arguments["area_id"].startswith("uk:msoa:") else
                "12 months in the LSOA"}}}})
        with self.assertRaisesRegex(checks.Fail, "level None"):
            checks.crime_level(crime_client(None, "LSOA"))
        with self.assertRaisesRegex(checks.Fail, "LSOA"):
            checks.crime_level(crime_client("msoa", "LSOA"))
        with self.assertRaisesRegex(checks.Fail, "anti-social"):
            checks.crime_level(crime_client("msoa", "MSOA", ("anti-social-behaviour", "Other theft")))
        self.assertIn("msoa", checks.crime_level(crime_client("msoa", "MSOA")))

        # An old ONS month is said wherever a rent is quoted.
        stale = "ONS publishes monthly; a newer month may be out."

        def rent_client(said):
            caveats = [stale] if said else []
            return FakeClient({
                "get_rent_levels": {"value": [{"month": "2026-08"}], "caveats": caveats},
                "get_area_overview": {"value": {"rent": {"month": "2026-08"}}, "caveats": caveats},
                "find_areas": {"value": {"areas": [{"name": "A", "priceFact": {"note": stale} if said else {}}]},
                               "caveats": caveats}})
        with self.assertRaisesRegex(checks.Fail, "get_area_overview"):
            checks.rent_stale_said(rent_client(False))
        self.assertIn("2026-08", checks.rent_stale_said(rent_client(True)))
        fresh = FakeClient({"get_rent_levels": {"value": [{"month": "2026-09"}], "caveats": []}})
        self.assertIn("fresh", checks.rent_stale_said(fresh))
        ids = {item["id"] for item in checks.CHECKS}
        self.assertLessEqual({"M3-budget-fit-typed", "M8-crime-level", "m2-rent-stale-said"}, ids)

    def test_m2_rent_fresh_wants_a_september_edition(self):
        def client(month):
            return FakeClient({"get_rent_levels": {"value": [{"geographyId": checks.WALTHAMSTOW, "month": month}]}})
        with self.assertRaisesRegex(checks.Fail, "2026-08"):
            checks.m2_rent_fresh(client("2026-08"))
        self.assertIn("2026-09", checks.m2_rent_fresh(client("2026-09")))

    def test_m16_ofsted_dated_wants_a_date_link_and_no_stale_grade(self):
        def client(**school):
            return FakeClient({"rank_schools": {"value": {"schools": [{"urn": checks.GREENLEAF_URN,
                                                                       "name": "Greenleaf Primary School", **school}]}}})
        with self.assertRaisesRegex(checks.Fail, "inspectionDate"):
            checks.m16_ofsted_dated(client())
        url = "https://reports.ofsted.gov.uk/provider/21/103054"
        with self.assertRaisesRegex(checks.Fail, "Good"):
            checks.m16_ofsted_dated(client(inspectionDate="2012-05-01", verifyUrl=url, grade="Good"))
        self.assertIn("2012-05-01", checks.m16_ofsted_dated(client(
            inspectionDate="2012-05-01", verifyUrl=url, grade="Good", caveats=["Graded 2012: check the newest report"])))
        self.assertIn("2026-01-20", checks.m16_ofsted_dated(client(inspectionDate="2026-01-20", verifyUrl=url,
                                                                   grade=None, framework="report-card")))
        with self.assertRaisesRegex(checks.Fail, "Good"):  # get_area_overview's shape: the grade one level down
            checks.m16_ofsted_dated(client(inspectionDate="2012-05-01", verifyUrl=url,
                                           standingInspection={"grade": "Good", "framework": "legacy-overall"}))

    def test_m11_puregym_wants_tottenham_green_west_within_ten_minutes(self):
        def client(minutes):
            row = {**area("Haringey 024A", rawValue=minutes), "geographyId": checks.TOTTENHAM_GREEN_WEST,
                   "title": "Tottenham Green West · N15"}
            return FakeClient({"find_areas": {"value": {"areas": [row]}}})
        with self.assertRaisesRegex(checks.Fail, "43.0"):
            checks.m11_puregym(client(43.0))
        self.assertIn("6.5", checks.m11_puregym(client(6.5)))

    def test_m11_venues_also_wants_a_real_gp(self):
        def best(arguments):
            if "Aquatics" in arguments["q"]:
                return {"value": {"best": {"name": "London Aquatics Centre", "latitude": 51.5, "longitude": 0}}}
            if "Crystal" in arguments["q"]:
                return {"value": {"best": {"name": "Crystal Palace National Sports Centre", "latitude": 51.4,
                                           "longitude": 0}}}
            return {"value": {"best": {"kind": "station", "name": "Liverpool Street"}}}

        def client(gp):
            return FakeClient({"search_places": best, "get_commute": {"value": [{"nearest": {"name": gp}}]}})
        with self.assertRaisesRegex(checks.Fail, "Bognor Podiatry Clinic"):
            checks.m11_search_places(client("Bognor Podiatry Clinic"))
        self.assertIn("Judges Close", checks.m11_search_places(client("Judges Close Surgery")))

    def test_b3_house_intent_drops_flat_markets_and_keeps_the_leafy_ones(self):
        def client(family, swim=("Stratford East",)):
            def answer(arguments):
                names = family if arguments.get("max_budget") == 750000 else swim
                return {"value": {"areas": [{"name": n, "title": n, "geographyId": f"uk:lsoa:{n}",
                                             "houseMarketShare": 0.11 if n == "Homerton South" else 0.6}
                                            for n in names]}}
            return FakeClient({"find_areas": answer})
        with self.assertRaisesRegex(checks.Fail, "Homerton South"):
            checks.b3_house_intent(client(("Homerton South", "Highams Park East")))
        with self.assertRaisesRegex(checks.Fail, "none of"):
            checks.b3_house_intent(client(("Leyton East",)))
        with self.assertRaisesRegex(checks.Fail, "Carpenters"):
            checks.b3_house_intent(client(("Woodford Green",), swim=("Carpenters",)))
        self.assertIn("2 areas", checks.b3_house_intent(client(("Leyton East", "Woodford Green"))))

    def test_m3_within_first_wants_no_stretch_above_a_within(self):
        stretch = ("Whipps Cross", 76.0, {"budgetBand": "stretch", "mustStatus": "met"})
        within = ("Leytonstone SE", 75.2, {"budgetBand": "within", "mustStatus": "unverified"})
        with self.assertRaisesRegex(checks.Fail, "Whipps Cross"):
            checks.m3_within_first(FakeClient({"find_areas": ranked(stretch, within)}))
        self.assertIn("1 within", checks.m3_within_first(FakeClient({"find_areas": ranked(within, stretch)})))

    def test_typed_order_puts_within_before_the_must_tier(self):
        stretch = {"name": "Whipps Cross", "standing": 76.0, "budgetBand": "stretch", "mustStatus": "met"}
        within = {"name": "Leytonstone SE", "standing": 75.2, "budgetBand": "within", "mustStatus": "unverified"}
        self.assertEqual(checks.order_breaks([stretch, within]), [])
        self.assertEqual(checks.order_breaks([stretch, within], typed=True), [("Whipps Cross", "Leytonstone SE")])
        self.assertEqual(checks.order_breaks([within, stretch], typed=True), [])
        self.assertTrue(checks.is_typed(checks.LS_40_HOUSE))
        self.assertFalse(checks.is_typed(checks.KX_25))

    def test_b2_coverage_gap_wants_a_gap_must_left_out_and_named(self):
        def client(must_rows, caveats=(GAP_CAVEAT,)):
            def answer(arguments):
                rows = must_rows if arguments["places"][0].get("must") else [area("Townsend", rawValue=26.5)]
                return {"value": {"areas": rows}, "caveats": list(caveats)}
            return FakeClient({"find_areas": answer})
        gap = area("Harpenden North", rawValue=146.9, coverageGap=True, must=True, mustStatus="unverified",
                   quality="unknown")
        with self.assertRaisesRegex(checks.Fail, "Harpenden North"):
            checks.b2_coverage_gap(client([gap]))
        with self.assertRaisesRegex(checks.Fail, "left out"):
            checks.b2_coverage_gap(client([area("Townsend", rawValue=12.0, must=True)], caveats=()))
        self.assertIn("left out", checks.b2_coverage_gap(client([area("Townsend", rawValue=12.0, must=True)])))

    def test_b1_clear_fails_out_wants_no_must_at_one_and_a_half_times_the_target(self):
        def client(name, minutes):
            def answer(arguments):
                place = next(p for p in arguments["places"] if p.get("must"))
                row = {"name": name, "title": name, "geographyId": f"uk:lsoa:{name}",
                       "factors": [{"factorId": "place:" + checks.place_slug(place["label"]), "must": True,
                                    "rawValue": minutes(place)}]}
                return {"value": {"areas": [row]}}
            return FakeClient({"find_areas": answer})
        with self.assertRaisesRegex(checks.Fail, "Hackney Downs.*37.5"):
            checks.b1_clear_fails_out(client("Hackney Downs", lambda place: place["max_minutes"] * 1.5))
        with self.assertRaisesRegex(checks.Fail, "Goudhurst"):
            checks.b1_clear_fails_out(client("Goudhurst", lambda place: 5))
        self.assertIn("3 searches", checks.b1_clear_fails_out(client("Stoke Newington",
                                                                     lambda place: place["max_minutes"])))
        self.assertEqual(checks.place_slug("London Aquatics Centre"), "london-aquatics-ce")

    def test_l_live_musts_skips_while_off_and_wants_measured_musts(self):
        def client(quality, lac=("Hackney Wick",),
                   source="TfL Journey Planner (Powered by TfL Open Data). " + checks.TFL_OS_LINE):
            def answer(arguments):
                names = lac if arguments.get("max_budget") == 1000000 else ("Hoxton North",)
                return {"value": {"areas": [{**area(n, rawValue=24, must=True, quality=quality),
                                             "geographyId": checks.LEA_BRIDGE if n == "Lea Bridge" else f"uk:lsoa:{n}"}
                                            for n in names]}, "sources": [{"sourceName": source}]}
            return FakeClient({"find_areas": answer})
        with self.assertRaises(checks.Skip):
            checks.l_live_musts(client("modelled"))
        c = client("modelled")
        c.live = True
        with self.assertRaisesRegex(checks.Fail, "Hoxton North"):
            checks.l_live_musts(c)
        with self.assertRaisesRegex(checks.Fail, "Lea Bridge"):
            checks.l_live_musts(client("measured", lac=("Lea Bridge",)))
        with self.assertRaisesRegex(checks.Fail, "Geomni"):  # TfL's terms: the OS/Geomni line with live minutes
            checks.l_live_musts(client("measured", source="TfL Journey Planner (Powered by TfL Open Data)"))
        self.assertIn("1 measured", checks.l_live_musts(client("measured")))

    def test_l_live_soft_wants_the_shown_minutes_scored_and_no_far_rows_on_top(self):
        def client(*rows):
            return FakeClient({"find_areas": {"value": {"areas": [
                area(name, quality="measured", rawValue=raw, fact={"quality": "measured", "value": shown})
                for name, raw, shown in rows]}}})
        with self.assertRaises(checks.Skip):
            checks.l_live_soft(FakeClient({"find_areas": {"value": {"areas": [area("Bow", rawValue=30)]}}}))
        with self.assertRaisesRegex(checks.Fail, "Sidcup East rawValue 35.2 fact 65"):  # r5 relocator
            checks.l_live_soft(client(("Sidcup East", 35.2, 65), ("Bow", 30, 30)))
        with self.assertRaisesRegex(checks.Fail, "Welling"):
            checks.l_live_soft(client(("Welling", 38, 38)))
        with self.assertRaisesRegex(checks.Fail, "Abbey Wood 61"):
            checks.l_live_soft(client(("Abbey Wood", 61, 61), ("Bow", 30, 30)))
        self.assertEqual(checks.l_live_soft(client(("Bow", 30, 30), ("Stratford", 44, 44))), "2 of 2 measured")

    def test_v_labels_wants_ranges_sales_counts_and_a_crime_link(self):
        police = "https://data.police.uk/api/crimes-street/all-crime?lat=51.5&lng=0.05&date=2026-08"

        def client(label, budget_label, crime_url=police):
            row = {"name": "Leytonstone SE", "geographyId": "uk:lsoa:x", "estimatedPrice": 497000,
                   "priceBasis": "typical-12m", "budgetLabel": budget_label,
                   "factors": [{"factorId": "range:crime", "rawValue": 98.9, "verifyUrl": crime_url},
                               {"factorId": "place:liverpool-st", "rawValue": 28.2, "must": True, "label": label,
                                "fact": {"quality": "modelled", "value": 28, "range": [28, 38]}}]}
            return FakeClient({"find_areas": {"value": {"areas": [row]}}})
        good = ("28-38 min, estimate (route model on TfL timetables)",
                "within budget: typical house ~£497,000 (10 sales, 12 months)")
        with self.assertRaisesRegex(checks.Fail, "liverpool-st"):
            checks.v_labels(client(None, good[1]))
        with self.assertRaisesRegex(checks.Fail, "budgetLabel"):
            checks.v_labels(client(good[0], "within budget: typical house ~£497,000"))
        with self.assertRaisesRegex(checks.Fail, "crime"):
            checks.v_labels(client(*good, crime_url=None))
        self.assertIn("1 areas", checks.v_labels(client(*good)))

    def test_m8_borough_names_wants_every_area_in_the_borough(self):
        with self.assertRaisesRegex(checks.Fail, "unknown borough"):
            checks.m8_borough_names(FakeClient({"find_areas": "invalid-query: unknown borough 'Waltham Forest'"}))
        rows = [{"name": "Leyton", "borough": "Waltham Forest"}, {"name": "Ilford", "borough": "Redbridge"}]
        with self.assertRaisesRegex(checks.Fail, "Ilford"):
            checks.m8_borough_names(FakeClient({"find_areas": {"value": {"areas": rows}}}))
        self.assertIn("1 areas", checks.m8_borough_names(FakeClient({"find_areas": {"value": {"areas": rows[:1]}}})))

    def test_verify_page_reads_each_primary_source(self):
        pages = {"https://api.tfl.gov.uk/Journey/JourneyResults/a/to/b": json.dumps({"journeys": [{"duration": 24}]}),
                 "https://landregistry.data.gov.uk/data/ppi/transaction-record.json?x": json.dumps(
                     {"result": {"items": [{"pricePaid": 500000}]}}),
                 "https://data.police.uk/api/crimes-street/all-crime?lat=1": "[]",
                 "https://reports.ofsted.gov.uk/provider/21/103054": "<h1>Greenleaf</h1> URN: 103054"}
        with mock.patch.object(checks, "fetch_page", side_effect=lambda url: (200, pages[url])):
            for url in pages:
                self.assertIsNone(checks.verify_page(url, "103054"), url)
            self.assertIn("not a primary", checks.verify_page("https://tfl.gov.uk/plan-a-journey/results?x"))
        with mock.patch.object(checks, "fetch_page", return_value=(200, json.dumps({"journeys": []}))):
            self.assertIn("unreadable", checks.verify_page("https://api.tfl.gov.uk/Journey/JourneyResults/a/to/b"))
        with mock.patch.object(checks, "fetch_page", return_value=(404, "")):
            self.assertIn("404", checks.verify_page("https://data.police.uk/api/crimes-street/all-crime?lat=1"))

    def test_v_verify_urls_wants_every_link_to_open(self):
        tfl = "https://api.tfl.gov.uk/Journey/JourneyResults/51.5,0.05/to/51.51,-0.08?date=20261103&time=0830"
        ppd = "https://landregistry.data.gov.uk/data/ppi/transaction-record.json?propertyAddress.postcode=E11%201AA"
        police = "https://data.police.uk/api/crimes-street/all-crime?lat=51.5&lng=0.05&date=2026-08"
        ofsted = "https://reports.ofsted.gov.uk/provider/21/103054"

        def client(commute_url):
            row = {"name": "Leytonstone SE", "geographyId": "uk:lsoa:x", "priceFact": {"verifyUrl": ppd},
                   "factors": [{"factorId": "range:crime", "verifyUrl": police},
                               {"factorId": "place:liverpool-st", "must": True, "fact": {"verifyUrl": commute_url}}]}
            return FakeClient({"find_areas": {"value": {"areas": [row]}},
                               "get_area_overview": {"value": {"crime": {"verifyUrl": police}, "schools": {
                                   "nearest": [{"urn": "103054", "verifyUrl": ofsted}]}}}})
        with mock.patch.object(checks, "verify_page", return_value=None):
            with self.assertRaisesRegex(checks.Fail, "commute.*plan-a-journey"):
                checks.v_verify_urls(client("https://tfl.gov.uk/plan-a-journey/results?x"))
            self.assertIn("5 links open", checks.v_verify_urls(client(tfl)))
        with mock.patch.object(checks, "verify_page", return_value="HTTP 500"):
            with self.assertRaisesRegex(checks.Fail, "HTTP 500"):
                checks.v_verify_urls(client(tfl))
        with mock.patch.object(checks.urllib.request, "urlopen", side_effect=TimeoutError("timed out")):
            self.assertIn("unreachable", checks.verify_page(police))

    def test_m2_one_commute_wants_one_headline_for_lea_bridge(self):
        lea = {**area("Lea Bridge", rawValue=19.1), "geographyId": checks.LEA_BRIDGE}
        fact = {"value": 19, "range": [15, 34], "quality": "estimate"}

        def client(label=None):
            transit = {"minutes": 48, "range": [47, 51], **({"label": label} if label else {})}
            return FakeClient({"find_areas": {"value": {"areas": [lea]}},
                               "get_commute": {"value": [{"fact": fact, "modes": {"transit": transit}}]}})
        with self.assertRaisesRegex(checks.Fail, "Lea Bridge.*19.*48"):
            checks.m2_one_commute(client())
        self.assertIn("agree", checks.m2_one_commute(client("bus/tube only; National Rail not modelled")))

    def test_guidance_skill_wants_the_round_4_words_and_no_stale_phrase(self):
        self.assertIn("files clean", checks.guidance_skill(None))  # the shipped skill
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "SKILL.md").write_text("Close Knit searches every area. No rental evidence here.")
            with mock.patch.object(checks, "SKILL", Path(tmp)):
                with self.assertRaisesRegex(checks.Fail, "no rental evidence"):
                    checks.guidance_skill(None)
                Path(tmp, "SKILL.md").write_text("Close Knit searches every area.")
                with self.assertRaisesRegex(checks.Fail, "a house with a garden"):
                    checks.guidance_skill(None)

    def test_m2_highams_park_wants_a_two_sided_range_or_a_measured_minute(self):
        def client(fact):
            return FakeClient({"get_commute": {"value": [{"fact": fact}]}})
        with self.assertRaisesRegex(checks.Fail, r"\[28, 38\]"):
            checks.m2_highams_park(client({"value": 28, "range": [28, 38], "quality": "modelled"}))
        self.assertIn("[28, 45]", checks.m2_highams_park(client({"value": 38, "range": [28, 45], "quality": "modelled"})))
        self.assertIn("measured", checks.m2_highams_park(client({"value": 41, "quality": "measured"})))
        with self.assertRaisesRegex(checks.Fail, "30"):
            checks.m2_highams_park(client({"value": 30, "quality": "measured"}))


class PersonaJourneyTests(unittest.TestCase):
    """agents/persona-journeys.json: machine-checkable musts the round 4 judge checks every shortlisted area against
    (docs/mcp-first.md "Persona-run protocol")."""

    KINDS = {"commute": ("to", "mode", "maxMinutes", "at"), "walk": ("to", "maxMinutes"), "home": ("propertyType",),
             "budget": ("market", "max"), "region": ("regions",), "school": ("phase", "top", "maxMinutes"),
             "range": ("layer", "min"), "flood": ("maxBand",), "station": ("servesLondon",)}

    def test_every_search_persona_has_checkable_musts(self):
        personas = json.loads((AGENTS / "persona-journeys.json").read_text())["personas"]
        explorers = [persona for persona in personas if persona.get("explorer")]
        self.assertEqual(len(personas), 14)
        self.assertEqual({persona["id"] for persona in explorers},  # docs/mcp-first.md "The journeys"
                         {"crime-explorer", "school-explorer", "price-analyst", "green-explorer", "london-curious",
                          "city-ranker"})
        for persona in explorers:  # data questions, not a home search: the judge checks facts at their source
            with self.subTest(persona=persona["id"]):
                self.assertIs(persona["search"], False)
                self.assertTrue(persona["facts"] and all(fact["text"] and fact["source"] for fact in persona["facts"]))
        for persona in personas:
            with self.subTest(persona=persona["id"]):
                musts = persona["musts"]
                self.assertEqual(bool(musts), persona.get("search", True))
                for must in musts:
                    self.assertTrue(must["text"] and must["source"], must)
                    self.assertIn(must["kind"], self.KINDS)
                    for field in self.KINDS[must["kind"]]:
                        self.assertIn(field, must)
                    if must["kind"] == "commute":  # a time in the source is the must's own departure time
                        self.assertLessEqual(set(re.findall(r"\d\d:\d\d", must["source"])), {must["at"]}, must)
        tech = next(p for p in personas if p["id"] == "tech-dev")["musts"]
        self.assertIn({"kind": "commute", "to": "King's Cross", "mode": "transit", "maxMinutes": 25, "at": "08:30"},
                      [{k: m[k] for k in ("kind", "to", "mode", "maxMinutes", "at") if k in m} for m in tech])


class GoldenCommuteTests(unittest.TestCase):
    """agents/golden_commute.py: recorded once by hand, never fetched in tests."""

    def test_journey_day_is_the_next_tuesday_to_thursday_two_days_ahead(self):
        self.assertEqual(golden.journey_day(datetime.date(2026, 10, 30)), datetime.date(2026, 11, 3))  # a Friday
        self.assertEqual(golden.journey_day(datetime.date(2026, 11, 2)), datetime.date(2026, 11, 4))   # a Monday
        self.assertEqual(golden.journey_day(datetime.date(2026, 11, 3)), datetime.date(2026, 11, 5))   # a Tuesday

    def test_urls_carry_only_the_two_points_and_the_time(self):
        url = golden.jp_url((51.5, -0.1), (51.53, -0.12), datetime.date(2026, 11, 3))
        self.assertTrue(url.startswith("https://api.tfl.gov.uk/Journey/JourneyResults/51.500000,-0.100000/to/"
                                       "51.530000,-0.120000?"))
        self.assertIn("time=0830", url)
        self.assertIn("date=20261103", url)
        self.assertNotIn("app_key", url)
        self.assertIn("app_key=k", golden.jp_url((51.5, -0.1), (51.53, -0.12), datetime.date(2026, 11, 3), "k"))
        self.assertIn("tfl.gov.uk/plan-a-journey/results", golden.verify_url((51.5, -0.1), (51.53, -0.12),
                                                                              datetime.date(2026, 11, 3)))

    def test_parse_takes_the_fastest_journey_its_lines_and_changes(self):
        walk = {"mode": {"id": "walking"}, "routeOptions": [{"name": ""}]}
        answer = {"journeys": [
            {"duration": 33, "legs": [walk, {"mode": {"id": "bus"}, "routeOptions": [{"name": "205"}]}, walk]},
            {"duration": 29, "legs": [walk, {"mode": {"id": "overground"}, "routeOptions": [{"name": "Mildmay"}]},
                                      {"mode": {"id": "tube"}, "routeOptions": [{"name": "Victoria"}]}, walk]}]}
        self.assertEqual(golden.parse(answer), {"minutes": 29, "lines": ["Mildmay", "Victoria"],
                                                "modes": ["overground", "tube"], "changes": 1})
        with self.assertRaises(ValueError):
            golden.parse({"journeys": []})

    def test_route_type_and_margins(self):
        self.assertEqual(golden.route_type(["tube", "bus"]), "tube")
        self.assertEqual(golden.route_type(["elizabeth-line", "tube"]), "overground-elizabeth")
        self.assertEqual(golden.route_type(["national-rail"]), "national-rail")
        pairs = [{"routeType": "tube", "jpMinutes": jp, "modelledMinutes": 20} for jp in (21, 22, 23, 24, 30)]
        self.assertEqual(golden.margins(pairs), {"tube": {"pairs": 5, "p80": 4}})

    def test_record_reads_prod_then_tfl(self):
        row = {"geographyId": "uk:lsoa:A", "name": "Hoxton", "title": "Hoxton · N1", "center": [-0.08, 51.53],
               "factors": [{"factorId": "place:kings-cross", "rawValue": 24.1, "must": True}]}
        client = FakeClient({"find_areas": {"value": {"areas": [row]}},
                             "get_commute": {"value": [{"modes": {"transit": {"minutes": 24, "range": [22, 25]}}}]}})
        fetched = []

        def fetch(url):
            fetched.append(url)
            return {"journeys": [{"duration": 29, "legs": [{"mode": {"id": "bus"}, "routeOptions": [{"name": "205"}]}]}]}
        queries = {"kx-25": {"max_budget": 2800, "places": [{"label": "KX", "latitude": 51.53, "longitude": -0.12,
                                                            "mode": "transit", "max_minutes": 25, "must": True}]}}
        payload = golden.record(client, {"kx-25": ["uk:lsoa:A"]}, queries, fetch, datetime.date(2026, 10, 30), pause=0)
        [pair] = payload["pairs"]
        self.assertEqual((pair["jpMinutes"], pair["modelledMinutes"], pair["commuteMinutes"], pair["targetMinutes"]),
                         (29, 24.1, 24, 25))
        self.assertEqual(pair["origin"], [51.53, -0.08])
        self.assertIn("51.530000,-0.080000/to/51.530000,-0.120000", fetched[0])
        self.assertEqual(payload["queries"], queries)
        self.assertEqual(payload["departure"], "2026-11-03 08:30")

    def test_the_recorded_set_is_about_twenty_pairs_with_their_queries(self):
        facts = json.loads(checks.GOLDEN.read_text())
        self.assertGreaterEqual(len(facts["pairs"]), 18)
        for pair in facts["pairs"]:
            with self.subTest(area=pair["areaId"]):
                self.assertIn(pair["query"], facts["queries"])
                self.assertIsInstance(pair["jpMinutes"], int)
                self.assertTrue(pair["verifyUrl"].startswith("https://tfl.gov.uk/plan-a-journey/"))
        self.assertIn("Powered by TfL Open Data", facts["attribution"])


class ClientTests(unittest.TestCase):
    def test_rpc_waits_out_a_429_and_sends_again(self):
        import urllib.error
        from unittest import mock

        class Response(io.BytesIO):
            headers = {"content-type": "application/json"}

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False
        limited = urllib.error.HTTPError("http://x/mcp", 429, "Too Many Requests", {"retry-after": "7"}, None)
        replies = [limited, Response(b'{"jsonrpc": "2.0", "id": 1, "result": {"ok": true}}')]

        def urlopen(request, timeout):
            self.assertEqual(request.headers["X-close-knit-team"], "1")
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
        client = checks.Client("http://x")
        with mock.patch.object(checks.urllib.request, "urlopen", urlopen), \
                mock.patch.object(checks.time, "sleep") as sleep:
            self.assertEqual(quiet(client.rpc, "tools/list"), {"ok": True})
        sleep.assert_called_once_with(7.0)
        self.assertEqual(client.waited, 7.0)
        self.assertEqual((checks.retry_after(None), checks.retry_after("600")), (5.0, checks.MAX_WAIT_429))

    def test_run_leaves_429_waits_out_of_a_checks_seconds(self):
        client = FakeClient()
        client.waited = 0.0

        def throttled(c):
            time.sleep(0.03)
            c.waited += 0.03  # as if 0.03 s of it were a Retry-After wait
            return "ok"
        item = {"id": "b2", "ws": "WS1", "line": "", "cold": True, "limit": 0.02, "run": throttled}
        [result] = quiet(checks.run, client, [item], cold=True)
        self.assertEqual(result["status"], "PASS", result)


class RunnerTests(unittest.TestCase):
    def test_run_orders_cold_first_times_and_catches_failures(self):
        def boom(_c):
            raise KeyError("value")

        def fail(_c):
            raise checks.Fail("nope")
        items = [{"id": "warm", "ws": "WS2", "line": "", "cold": False, "limit": None, "run": lambda c: "fine"},
                 {"id": "slow", "ws": "WS1", "line": "", "cold": True, "limit": 0.01,
                  "run": lambda c: time.sleep(0.03) or "ok"},
                 {"id": "boom", "ws": "WS1", "line": "", "cold": False, "limit": None, "run": boom},
                 {"id": "fail", "ws": "WS3", "line": "", "cold": False, "limit": None, "run": fail}]
        results = quiet(checks.run, FakeClient(), items, cold=True)
        self.assertEqual([r["id"] for r in results], ["slow", "warm", "boom", "fail"])
        self.assertEqual([r["status"] for r in results], ["FAIL", "PASS", "FAIL", "FAIL"])
        self.assertIn("limit", results[0]["detail"])
        self.assertIn("KeyError", results[2]["detail"])
        self.assertEqual(checks.report(results, "http://x", True)["failed"], ["slow", "boom", "fail"])

    def test_run_reports_a_skip_apart_from_fails(self):
        def skip(_c):
            raise checks.Skip("flag off")
        results = quiet(checks.run, FakeClient(), [{"id": "live", "ws": "R4-WS2", "line": "", "cold": False,
                                                    "limit": None, "run": skip}])
        self.assertEqual(results[0]["status"], "SKIP")
        payload = checks.report(results, "http://x", False)
        self.assertEqual((payload["failed"], payload["skipped"], payload["passed"]), ([], ["live"], 0))

    def test_dry_run_lists_every_check_without_a_client(self):
        def no_client(_base):
            raise AssertionError("dry run must send nothing")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(checks.main(["--dry-run", "--cold", "--golden", "--base", "http://localhost:8080"], no_client), 0)
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), len(checks.CHECKS) + 1)
        self.assertTrue(lines[0].startswith("WS1 B2-"))
        for item in checks.CHECKS:
            self.assertIn(item["id"], out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            checks.main(["--dry-run"], no_client)
        self.assertNotIn("golden-range", out.getvalue())  # the golden layer runs with --golden only
        self.assertIn("M1-rank-monotonic", out.getvalue())

    def test_main_writes_results_and_exits_non_zero_on_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "nested" / "acceptance.json"
            code = quiet(checks.main, ["--only", "guidance-instructions", "--out", str(out)],
                         lambda base: FakeClient(instructions="no words"))
            self.assertEqual(code, 1)
            payload = json.loads(out.read_text())
            self.assertEqual(payload["client"], "ck-persona-checks")
            self.assertEqual(payload["failed"], ["guidance-instructions"])
            self.assertEqual(quiet(checks.main, ["--only", "guidance-instructions", "--out", str(out)], FakeClient), 0)


class DataApiCheckTests(unittest.TestCase):
    """docs/architecture/mcp-data-api.md §13 W3: the DA-* prod checks judge the answers the contract fixes."""

    def test_da_checks_are_registered_and_timed(self):
        ids = {item["id"]: item for item in checks.CHECKS}
        for name in ("DA-describe", "DA-get-parity", "DA-get-select", "DA-compare", "DA-unknown-path", "DA-coverage",
                     "DA-query-lad", "DA-query-school", "DA-places", "DA-alias", "DA-p95"):
            self.assertIn(name, ids)
            self.assertEqual(ids[name]["limit"], None if name == "DA-p95" else 15, name)
        self.assertTrue(ids["DA-p95"]["golden"])

    def test_errors_must_be_compact_json_that_teach_the_next_call(self):
        answers = {"get": lambda args: json.dumps(
            {"error": "unknown-field", "didYouMean": ["safety.rate"]} if args.get("select") else
            {"error": "bad-id", "hint": "uk:lsoa:E01…"} if args["ids"] == ["nonsense"] else
            {"error": "not-found", "hint": "search_places(q) finds a school by name"})}
        self.assertIn("safety.rate", checks.da_unknown_path(FakeClient(answers)))
        with self.assertRaises(checks.Fail):
            checks.da_unknown_path(FakeClient({"get": "unknown-field: safety.rates"}))  # the old text form

    def test_coverage_and_alias(self):
        self.assertEqual(checks.da_coverage(FakeClient({"query": json.dumps(
            {"error": "coverage", "coverage": "London", "hint": "use scope: 'london'"})})), "London")
        with self.assertRaises(checks.Fail):
            checks.da_coverage(FakeClient({"query": {"value": {"items": []}}}))
        moved = {"value": {"value": 61}, "moved": {"to": {"tool": "get", "args": {}}, "until": "2026-11-30"}}
        self.assertEqual(checks.da_alias(FakeClient({"get_area_metric": moved})), "until 2026-11-30")
        with self.assertRaises(checks.Fail):
            checks.da_alias(FakeClient({"get_area_metric": {"value": {"value": 61}}}))

    def test_describe_wants_the_one_screen_map(self):
        good = {"schemaVersion": "tool-describe-data.v1", "value": {
            "themes": [{"theme": "safety", "n": 3}], "census": "617 in 52 tables", "places": "2.58 m",
            "tools": {"get": "", "query": "", "get_places": ""}}}
        self.assertIn("1 themes", checks.da_describe(FakeClient({"describe_data": good})))
        big = {**good, "value": {**good["value"], "census": "x" * 5000}}
        with self.assertRaises(checks.Fail):
            checks.da_describe(FakeClient({"describe_data": big}))


def levels_answer(standouts=True, near=3, lad="lad", fits=3, extra_defs=0):
    """A find_areas answer with levels (docs/architecture/find-areas-levels.md section 5)."""
    lads = [{"id": f"uk:lad:E0900000{i}", "name": f"Borough {i}", "fits": fits, "total": 9, "f": {"cr": [50, 6]}}
            for i in range(5)]
    msoas = [{"id": f"uk:msoa:E0200000{i}", "name": f"Hood {i}", "outcode": "E4", "fits": 1, "total": 2,
              **({"near": "Highams Park"} if i < near else {}), "f": {"cr": [40, 7]}} for i in range(5)]
    defs = {"cr": {"what": "Street crimes", "ref": 78, "better": "low", "from": "user"},
            **{f"x{i}": {"what": "x" * 200} for i in range(extra_defs)}}
    return {"value": {"factScope": "London", "factOrder": ["cr"], "defs": defs, "levelsBasis": "Groups rank…",
                      "levels": [{"level": lad, "label": "Boroughs", "items": lads},
                                 {"level": "msoa", "label": "Neighbourhoods", "items": msoas},
                                 {"level": "lsoa", "label": "Areas", "in": "areas"}],
                      "standouts": [{"id": "uk:lsoa:E01000009", "name": "Forest Gate North · E7", "lad": "Weak",
                                     "groupRank": [11, 33], "areaRank": 12, "f": {"cr": [30, 9]}}] if standouts else [],
                      "nearby": None, "areas": [{"geographyId": "uk:lsoa:E01000001", "f": {"cr": [20, 10]}}]}}


class LevelsCheckTests(unittest.TestCase):
    def test_lv_levels_london_wants_boroughs_first_short_lists_and_defined_keys(self):
        self.assertIn("lad", checks.lv_levels_london(FakeClient({"find_areas": levels_answer()})))
        with self.assertRaisesRegex(checks.Fail, "levels\\[0\\]"):
            checks.lv_levels_london(FakeClient({"find_areas": levels_answer(lad="region")}))
        with self.assertRaisesRegex(checks.Fail, "fits > total"):
            checks.lv_levels_london(FakeClient({"find_areas": levels_answer(fits=12)}))
        undefined = levels_answer()
        undefined["value"]["levels"][0]["items"][0]["f"]["zz"] = [1, 2]
        with self.assertRaisesRegex(checks.Fail, "not in defs"):
            checks.lv_levels_london(FakeClient({"find_areas": undefined}))
        arguments = FakeClient({"find_areas": levels_answer()})
        checks.lv_levels_london(arguments)
        self.assertEqual(arguments.calls[0][1]["regions"], ["london"])

    def test_lv_standout_wants_one_outside_the_listed_groups(self):
        self.assertIn("Forest Gate North", checks.lv_standout(FakeClient({"find_areas": levels_answer()})))
        with self.assertRaisesRegex(checks.Fail, "no standout"):
            checks.lv_standout(FakeClient({"find_areas": levels_answer(standouts=False)}))
        inside = levels_answer()
        inside["value"]["standouts"][0]["lad"] = "Borough 1"
        with self.assertRaisesRegex(checks.Fail, "inside a listed group"):
            checks.lv_standout(FakeClient({"find_areas": inside}))

    def test_lv_near_names_wants_three_of_five_neighbourhoods_by_station(self):
        self.assertIn("3 of 5", checks.lv_near_names(FakeClient({"find_areas": levels_answer(near=3)})))
        with self.assertRaisesRegex(checks.Fail, "2 of 5"):
            checks.lv_near_names(FakeClient({"find_areas": levels_answer(near=2)}))

    def test_lv_size_holds_the_added_bytes_under_12_kb(self):
        self.assertIn("added", checks.lv_size(FakeClient({"find_areas": levels_answer()})))
        with self.assertRaisesRegex(checks.Fail, "over 12000"):
            checks.lv_size(FakeClient({"find_areas": levels_answer(extra_defs=80)}))


class ReachAnyPinTests(unittest.TestCase):
    """docs/reach-map.md section 6: the relocator's pin far from any hub, on today's answer and on the matrix's."""

    MATRIX = {"value": 33, "range": [20, 46], "spread": [30, 36], "basis": "area-matrix", "band": "weekday-am"}

    def client(self, fact=None, found=33.0, reach=True, area_id=checks.REACH_AREA):
        fact = fact or self.MATRIX
        row = area("x", rawValue=found, fact={"value": found})
        row["geographyId"] = area_id
        client = FakeClient({"get_commute": {"value": [{"fact": fact}]}, "find_areas": {"value": {"areas": [row]}},
                             "get_area_overview": {"value": {"borough": "Hammersmith and Fulham"}}})
        client.reach = reach
        return client

    def test_passes_on_the_matrix_and_names_the_range(self):
        self.assertIn("20-46", checks.reach_any_pin(self.client()))

    def test_fails_on_todays_straight_line_with_the_flag_said_on(self):
        with self.assertRaisesRegex(checks.Fail, "straight-line"):
            checks.reach_any_pin(self.client({"value": 21, "range": [12, 36], "basis": "straight-line"}))

    def test_skips_while_the_flag_is_off(self):
        with self.assertRaises(checks.Skip):
            checks.reach_any_pin(self.client({"value": 21, "basis": "straight-line"}, reach=False))

    def test_tfl_must_sit_inside_the_range(self):
        with self.assertRaisesRegex(checks.Fail, "38"):
            checks.reach_any_pin(self.client({**self.MATRIX, "range": [20, 37]}))

    def test_find_areas_must_keep_the_area_at_the_same_minutes(self):
        with self.assertRaisesRegex(checks.Fail, "find_areas"):
            checks.reach_any_pin(self.client(found=40.0))

    def test_the_top_row_may_be_another_area(self):
        self.assertIn("20-46", checks.reach_any_pin(self.client(area_id="uk:lsoa:E01000001")))


class Round5VerifyCheckTests(unittest.TestCase):
    """persona-runs/2026-10-31-r5 listing-check: each check fails on prod's answer that day, passes on the fix."""

    @staticmethod
    def get_answer(**item):
        return {"value": {"items": [item]}}

    def test_article4_other_wants_the_change_of_use_directions(self):
        before = self.get_answer(home={"extend.article4Share": 0.0, "extend.article4Data": "published"})
        with self.assertRaises(checks.Fail):
            checks.r5_article4_other(FakeClient({"get": before}))
        after = self.get_answer(home={"extend.otherArticle4.count": 3, "extend.otherArticle4.share": 1.0,
                                      "extend.otherArticle4.directions": [
                                          {"reference": "A4D768", "verifyUrl": checks.PLANNING_ENTITY + "7010006756"}]})
        self.assertIn("3 other", checks.r5_article4_other(FakeClient({"get": after})))

    def test_homes_total_wants_the_cut_list_to_say_its_length(self):
        def answers(homes):
            return {"get": lambda args: self.get_answer(homes=homes) if args.get("sections")
                    else self.get_answer(summary={"facts": {"homes": 31}})}
        three = [{"id": f"uk:addr:{n}"} for n in range(3)]
        with self.assertRaises(checks.Fail):
            checks.r5_homes_total(FakeClient(answers({"homes": three})))
        self.assertEqual(checks.r5_homes_total(FakeClient(answers({"homes": three, "homes.total": 31}))),
                         "3 shown of 31")

    def test_ofsted_latest_visit_wants_the_newer_visit_and_the_ofsted_page(self):
        def row(name, visit):
            return {"name": name, "standingInspection.latestVisitDate": visit,
                    "verifyUrl": "https://reports.ofsted.gov.uk/provider/ELS/1"}
        before = {"value": {"items": [{"schools": {"schools": [
            {"name": "The Winns Primary School", "topBadge.reasons": ["Ofsted Good (2012)"]},
            {"name": "The Belham Primary School", "topBadge.reasons": ["Ofsted Good (2018)"]}]}}]}}
        with self.assertRaises(checks.Fail):
            checks.r5_ofsted_latest_visit(FakeClient({"get": before}))
        after = {"value": {"items": [{"schools": {"schools": [row("The Winns Primary School", "2023-01-25")]}},
                                     {"schools": {"schools": [row("The Belham Primary School", "2024-06-11")]}}]}}
        self.assertIn("2024-06-11", checks.r5_ofsted_latest_visit(FakeClient({"get": after})))


if __name__ == "__main__":
    unittest.main()
