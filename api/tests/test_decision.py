"""The MCP decision layer (round 3): a must's tier from the quality of its fact, one sort key for the shortlist
(tier, budget band, standing, id) and the words that go with them. The map's match model is unchanged."""
import unittest
from unittest import mock

from tests.test_home_search import (CRIME, _crime_rows, _level36, _lsoa, _ManyAreasReader, _market_row, _row)

try:
    from area_api import decision, facts, home_search, tools
except ImportError:  # pragma: no cover - dependency-free environments
    tools = None

OFFICE = {"label": "Office", "latitude": 51.53, "longitude": -0.12}


def _place_rows(factor_id, minutes, **extra):
    """A place row per area: routed minutes (quality observed, our R5 model) unless extra says otherwise."""
    return [{**_row(area_id, factor_id, value, None, "src-r5"), "unit": "minutes", **extra}
            for area_id, value in minutes.items()]


@unittest.skipIf(tools is None, "pydantic is not installed")
class DecisionTests(unittest.TestCase):
    def find(self, areas, rows, **arguments):
        context = tools.ToolContext(reader=_ManyAreasReader(areas), load_match_rows=rows,
                                    load_zone_lsoas=lambda zones: None)
        arguments = {"max_budget": 450_000, "bedrooms": 2, **arguments}
        return tools.call_tool("find_areas", context, arguments)

    def office_must(self, minutes, max_minutes=25, **row_extra):
        areas = {area_id: f"Borough {index}" for index, area_id in enumerate(minutes)}
        rows = _crime_rows({area_id: 10 for area_id in areas},
                           extra={"rows": _place_rows("place:office", minutes, **row_extra)})
        return self.find(areas, rows, priorities=[{"factor": "crime", "importance": 4}],
                         places=[{**OFFICE, "max_minutes": max_minutes, "must": True}])

    @staticmethod
    def by_id(out):
        return {area["geographyId"]: area for area in out["value"]["areas"]}

    @staticmethod
    def factor(area, factor_id):
        return next(factor for factor in area["factors"] if factor["factorId"] == factor_id)

    def test_modelled_must_inside_margin_is_unverified(self):
        near, edge = _lsoa(0), _lsoa(1)
        out = self.office_must({near: 12, edge: 19})
        areas = self.by_id(out)
        self.assertEqual((areas[near]["tier"], areas[edge]["tier"]), ("met", "unverified"))
        office = self.factor(areas[edge], "place:office")
        self.assertIs(office["verified"], False)
        self.assertEqual(office["mustStatus"], "unknown")
        self.assertIn("modelled-inside-margin", office["reasons"])
        self.assertEqual(areas[edge]["tierReasons"], ["modelled-inside-margin"])
        self.assertEqual(office["fact"]["quality"], "modelled")
        self.assertEqual(office["fact"]["range"][0], 19)
        self.assertGreater(office["fact"]["range"][1], 25)
        self.assertTrue(office["fact"]["verifyUrl"].startswith("https://api.tfl.gov.uk/Journey/JourneyResults/"))
        self.assertIs(self.factor(areas[near], "place:office")["verified"], True)
        self.assertEqual([area["geographyId"] for area in out["value"]["areas"]], [near, edge])
        self.assertEqual(out["value"]["unverifiedMust"], 1)
        self.assertTrue(any("verifyUrl" in caveat for caveat in out["caveats"]))

    def test_margin_follows_the_route_type(self):
        component = {"factorId": "place:office", "must": True, "fit": 1.0, "quality": "observed", "rawValue": 19,
                     "targetMinutes": 25, "mode": "transit"}
        with mock.patch("area_api.commute.COMMUTE_MARGIN", decision.DEFAULT_COMMUTE_MARGIN, create=True):
            self.assertEqual(decision.place_status({**component, "routeType": "tube"}), ("met", []))  # 19 + 5
            self.assertEqual(decision.place_status(component)[0], "unverified")  # unknown route type: widest, 10
        # WS-B's margins: an unknown route takes the widest transit one, never an estimate's.
        margins = {"tube": 11, "overground": 10, "bus": 10, "rail-estimate": 15, "straight-line": 15, "walk": 0}
        with mock.patch("area_api.commute.COMMUTE_MARGIN", margins, create=True):
            self.assertEqual(decision.commute_margin(None), 11)
            self.assertEqual(decision.commute_margin("overground"), 10)
        self.assertEqual(decision.place_status({**component, "quality": "measured"}), ("met", []))
        self.assertEqual(decision.place_status({**component, "mode": "walk"}), ("met", []))

    def test_nr_mixed_must_unverified(self):
        mixed, plain = _lsoa(0), _lsoa(1)
        areas = {mixed: "Haringey", plain: "Islington"}
        rows = _place_rows("place:office", {mixed: 8}, nationalRailMixed=True) + \
            _place_rows("place:office", {plain: 8})
        out = self.find(areas, _crime_rows({area_id: 10 for area_id in areas}, extra={"rows": rows}),
                        priorities=[{"factor": "crime", "importance": 4}],
                        places=[{**OFFICE, "max_minutes": 25, "must": True}])
        listed = self.by_id(out)
        self.assertEqual(listed[mixed]["tier"], "unverified")
        office = self.factor(listed[mixed], "place:office")
        self.assertIs(office["verified"], False)
        self.assertIn("national-rail-mixed", office["reasons"])
        self.assertIs(office["nationalRailMixed"], True)
        self.assertEqual(listed[plain]["tier"], "met")
        self.assertIs(self.factor(listed[plain], "place:office")["verified"], True)

    def test_nr_only_routed_must_unverified(self):
        # A National Rail-only area kept on its routed minutes (quicker than the rail estimate): get_commute says
        # nationalRailNotModelled, so the must is not met on the model alone.
        component = {"factorId": "place:office", "must": True, "fit": 1.0, "quality": "observed", "rawValue": 8,
                     "targetMinutes": 25, "mode": "transit", "nationalRailNotModelled": True}
        self.assertEqual(decision.place_status(component), ("unverified", ["national-rail-not-modelled"]))
        self.assertEqual(decision.place_status({**component, "quality": "measured"}), ("met", []))

    def typed(self, areas, market, levels, extra_rows=(), **arguments):
        context = tools.ToolContext(reader=_ManyAreasReader(areas), load_match_rows=_crime_rows(
            {area_id: crime for area_id, crime in arguments.pop("crime").items()}, extra={"rows": list(extra_rows)}),
            load_zone_lsoas=lambda zones: None)
        with mock.patch("area_api.home_search._with_connection",
                        side_effect=lambda ctx, read: read(mock.MagicMock())), \
                mock.patch("area_api.repository.type_price_rows",
                           side_effect=lambda connection, kind, served=None: levels if kind == "house" else {}), \
                mock.patch("area_api.repository.type_market",
                           side_effect=lambda connection, ids: {i: market.get(i, []) for i in ids}):
            return tools.call_tool("find_areas", context, {"bedrooms": 3, "property_type": "house", **arguments})

    def test_stretch_after_within(self):
        stretch, within = _lsoa(0), _lsoa(1)
        areas = {stretch: "Waltham Forest", within: "Redbridge"}
        market = {stretch: [_market_row(stretch, 0, "T", 14, 847_750)],
                  within: [_market_row(within, 0, "T", 14, 700_000)]}
        levels = {area_id: _level36(area_id, None, 0) for area_id in areas}
        out = self.typed(areas, market, levels, max_budget=750_000, crime={stretch: 2, within: 40},
                         priorities=[{"factor": "crime", "importance": 5}])
        listed = out["value"]["areas"]
        self.assertEqual([area["geographyId"] for area in listed], [within, stretch])
        self.assertGreater(listed[1]["standing"], listed[0]["standing"])  # the safer one, but over budget
        self.assertEqual([area["budgetBand"] for area in listed], ["within", "stretch"])
        self.assertEqual(listed[1]["budgetLabel"], "typical house, all sizes ~£847,750 (14 sales, 12 months), 13% over")
        self.assertEqual(listed[0]["budgetLabel"], "within budget: typical house, all sizes ~£700,000 (14 sales, 12 months)")
        self.assertEqual(listed[0]["priceFact"]["quality"], "measured")
        self.assertEqual(listed[0]["priceFact"]["sample"], {"n": 14, "windowMonths": 12})

    def test_typed_within_before_met_stretch(self):
        # 2d: a typed search lists every within-budget area before any stretch one, whatever the must tier.
        stretch, within = _lsoa(0), _lsoa(1)
        areas = {stretch: "Waltham Forest", within: "Redbridge"}
        market = {stretch: [_market_row(stretch, 0, "T", 14, 800_000)],
                  within: [_market_row(within, 0, "T", 14, 700_000)]}
        levels = {area_id: _level36(area_id, None, 0) for area_id in areas}
        office = _place_rows("place:office", {stretch: 12, within: 19})  # met; 19 + the margin is over 25
        out = self.typed(areas, market, levels, extra_rows=office, max_budget=750_000,
                         crime={stretch: 2, within: 40}, priorities=[{"factor": "crime", "importance": 5}],
                         places=[{**OFFICE, "max_minutes": 25, "must": True}])
        listed = out["value"]["areas"]
        self.assertEqual([(area["geographyId"], area["tier"], area["budgetBand"]) for area in listed],
                         [(within, "unverified", "within"), (stretch, "met", "stretch")])
        self.assertTrue(out["value"]["orderedBy"].startswith("budget band"))
        self.assertLess(decision.sort_key("unverified", "within", 0.0, "b", typed=True),
                        decision.sort_key("met", "stretch", 99.0, "a", typed=True))
        self.assertLess(decision.sort_key("met", "stretch", 0.0, "a"), decision.sort_key("unverified", "within", 9.0, "b"))

    def test_estimate_low_over_target_fails(self):
        # 2e: an estimate whose quick end is over the target cannot meet it.
        component = {"factorId": "place:office", "must": True, "fit": 0.0, "quality": "fallback", "rawValue": 40,
                     "targetMinutes": 25, "mode": "transit", "rowFact": {"quality": "estimate", "range": [31, 55]}}
        self.assertEqual(decision.place_status(component), ("failed", []))
        self.assertEqual(decision.place_status({**component, "rowFact": {"quality": "estimate", "range": [22, 55]}}),
                         ("unverified", ["estimate"]))

    def test_crow_fly_over_target_fails(self):
        walk = {"factorId": "place:gp", "must": True, "fit": 0.0, "quality": "fallback", "basis": "straight-line",
                "rawValue": 21, "targetMinutes": 15, "mode": "walk"}
        self.assertEqual(decision.place_status(walk), ("failed", []))
        self.assertEqual(decision.place_status({**walk, "rawValue": 20}), ("unverified", ["estimate"]))  # target + 5
        # A pinned point's walk fact (commute.area_fact) is one figure, range [v, v]: still a straight line.
        pinned = {**walk, "rawValue": 20, "rowFact": {"quality": "estimate", "range": [20, 20]}}
        self.assertEqual(decision.place_status(pinned), ("unverified", ["estimate"]))
        self.assertEqual(decision.place_status({**pinned, "rawValue": 21, "rowFact": {"quality": "estimate",
                                                                                     "range": [21, 21]}}),
                         ("failed", []))

    def test_margin_band_unverified(self):
        # No area meets the walk must: only the one within target + 5 comes back, unverified.
        edge, far = _lsoa(0), _lsoa(1)
        areas = {edge: "Borough A", far: "Borough B"}
        gym = _place_rows("place:gym", {edge: 18, far: 30}, quality="fallback", basis="straight-line")
        out = self.find(areas, _crime_rows({edge: 10, far: 2}, extra={"rows": gym}),
                        priorities=[{"factor": "crime", "importance": 4}],
                        places=[{"label": "Gym", "category": "gym", "max_minutes": 15, "must": True}])
        listed = self.by_id(out)
        self.assertEqual(list(listed), [edge])
        self.assertEqual((listed[edge]["tier"], listed[edge]["tierReasons"]), ("unverified", ["estimate"]))

    def pool_must(self, pools):
        areas = {area_id: f"Borough {index}" for index, area_id in enumerate(pools)}
        pool = _place_rows("place:pool", pools, quality="fallback", basis="straight-line")
        rows = _crime_rows({area_id: 10 + index for index, area_id in enumerate(pools)}, extra={"rows": pool})
        return self.find(areas, rows, priorities=[{"factor": "crime", "importance": 5}],
                         places=[{"label": "Pool", "category": "pool", "max_minutes": 15, "must": True}])

    def test_gap_must_stays_out(self):
        far, near, other = _lsoa(0), _lsoa(1), _lsoa(2)
        kept = self.by_id(self.pool_must({far: 125, near: 10, other: 20}))
        self.assertNotIn(far, kept)  # a gap leaves a must unmet: out, and named in a caveat
        self.assertEqual(kept[near]["tierReasons"], ["estimate"])  # a kind's walk is a straight-line estimate
        self.assertNotIn(other, kept)  # 20 min against 15: a real miss
        self.assertFalse(any(factor.get("coverageGap") for area in kept.values() for factor in area["factors"]
                             if factor["must"]))

    def test_gap_left_out_named(self):
        gaps = {_lsoa(index): 60 + index for index in range(7)}
        out = self.pool_must({**gaps, _lsoa(9): 10})
        self.assertEqual([area["geographyId"] for area in out["value"]["areas"]], [_lsoa(9)])
        left = out["value"]["gapLeftOut"]["place:pool"]
        self.assertEqual(left["count"], 7)
        self.assertEqual(left["names"], ["Area 000", "Area 001", "Area 002", "Area 003", "Area 004"])
        caveat = next(caveat for caveat in out["caveats"] if "7 areas left out" in caveat)
        self.assertIn("search_places", caveat)
        self.assertIn("Pool", caveat)
        self.assertIn("Area 000", caveat)

    def test_a_typed_search_without_a_type_figure_is_band_unknown(self):
        self.assertEqual(decision.budget_band({"budgetFit": "within", "priceBasis": "ballpark-ppm"}, typed=True),
                         "unknown")
        self.assertEqual(decision.budget_band({"budgetFit": "within", "priceBasis": "typical-12m",
                                               "plausibility": "low"}, typed=True), "unknown")
        self.assertEqual(decision.budget_band({"budgetFit": "stretch"}, typed=False), "stretch")

    def test_order_monotonic_in_rank_basis(self):
        # Scores and standing disagree: a few very safe areas a little far from the gym beat on standing.
        areas = {_lsoa(i): f"Borough {i}" for i in range(8)}
        crime = {area_id: 2 + 7 * index for index, area_id in enumerate(areas)}
        gym = {area_id: 25 - 2 * index for index, area_id in enumerate(areas)}
        rows = _crime_rows(crime, extra={"rows": _place_rows("place:gym", gym, quality="fallback",
                                                             basis="straight-line")})
        out = self.find(areas, rows, priorities=[{"factor": "crime", "importance": 5}],
                        places=[{"label": "Gym", "category": "gym", "max_minutes": 10, "importance": 2}])
        value = out["value"]
        self.assertEqual(value["rankBasis"], "standing")
        self.assertIn("standing", value["orderedBy"])
        listed = value["areas"]
        keys = [(decision.TIERS[area["tier"]], decision.BUDGET_BANDS[area["budgetBand"]]) for area in listed]
        self.assertEqual(keys, sorted(keys))
        for (tier, band), area, after in zip(keys, listed, listed[1:]):
            if (decision.TIERS[after["tier"]], decision.BUDGET_BANDS[after["budgetBand"]]) == (tier, band):
                self.assertGreaterEqual(area["standing"], after["standing"])
        self.assertTrue(all(area["mapScore"] == area["score"] for area in listed))
        self.assertFalse(any("score is a fit and often ties" in caveat for caveat in out["caveats"]))
        self.assertTrue(any("mapScore" in caveat for caveat in out["caveats"]))

    def test_one_zero_fit_loses_own_weight(self):
        best, middle, worst = _lsoa(0), _lsoa(1), _lsoa(2)
        areas = {best: "Borough A", middle: "Borough B", worst: "Borough C"}
        gym = _place_rows("place:gym", {best: 60, middle: 8, worst: 5}, quality="fallback", basis="straight-line")
        out = self.find(areas, _crime_rows({best: 2, middle: 30, worst: 40}, extra={"rows": gym}),
                        priorities=[{"factor": "crime", "importance": 5}],
                        places=[{"label": "Gym", "category": "gym", "max_minutes": 10, "importance": 1, "mode": "cycle"}])
        listed = out["value"]["areas"]
        self.assertEqual(listed[0]["geographyId"], best)
        self.assertEqual(listed[0]["mapScore"], 0)  # the geometric mean zeroes it on the map
        self.assertGreater(listed[0]["standing"], listed[1]["standing"])

    def test_long_category_walk_is_gap(self):
        far, near, other = _lsoa(0), _lsoa(1), _lsoa(2)
        areas = {far: "Hertfordshire", near: "Borough B", other: "Borough C"}
        pool = _place_rows("place:pool", {far: 125, near: 10, other: 20}, quality="fallback", basis="straight-line")
        rows = _crime_rows({far: 2, near: 30, other: 40}, extra={"rows": pool})
        out = self.find(areas, rows, priorities=[{"factor": "crime", "importance": 5}],
                        places=[{"label": "Pool", "category": "pool", "max_minutes": 15, "importance": 4}])
        listed = self.by_id(out)
        gap = self.factor(listed[far], "place:pool")
        self.assertIs(gap["coverageGap"], True)
        self.assertEqual(gap["fact"]["quality"], "unknown")
        self.assertEqual(gap["quality"], "unknown")  # B2-coverage-gap reads the factor's own quality
        self.assertNotIn("coverageGap", self.factor(listed[near], "place:pool"))
        # A gap counts as missing in standing: nobody beats it, so the worst real pool trip beats nobody.
        self.assertEqual(listed[other]["standing"], 0.0)
        self.assertTrue(any("coverageGap" in caveat for caveat in out["caveats"]))

    def test_a_row_fact_sets_the_tier(self):
        # WS-B's rows keep quality observed and carry the one commute fact: its quality and range decide.
        modelled, measured = _lsoa(0), _lsoa(1)
        rows = _place_rows("place:office", {modelled: 15}, fact={"quality": "modelled", "range": [15, 27]}) + \
            _place_rows("place:office", {measured: 15}, fact={"quality": "measured", "value": 24})
        areas = {modelled: "Camden", measured: "Islington"}
        out = self.find(areas, _crime_rows({area_id: 10 for area_id in areas}, extra={"rows": rows}),
                        priorities=[{"factor": "crime", "importance": 4}],
                        places=[{**OFFICE, "max_minutes": 25, "must": True}])
        listed = self.by_id(out)
        self.assertEqual((listed[modelled]["tier"], listed[modelled]["tierReasons"]),
                         ("unverified", ["modelled-inside-margin"]))  # 27 > 25, though 15 + 10 would pass
        self.assertEqual(listed[measured]["tier"], "met")
        self.assertEqual(self.factor(listed[modelled], "place:office")["fact"]["range"], [15, 27])

    def live_find(self, verify, on=True, run=None):
        import sys
        import types
        try:  # WS-B's adapter when it is merged (the package attribute wins over sys.modules), else a stub module
            from area_api import live_tfl
            stub = mock.patch.object(live_tfl, "verify", verify)
        except ImportError:
            live = types.ModuleType("area_api.live_tfl")
            live.verify = verify
            stub = mock.patch.dict(sys.modules, {"area_api.live_tfl": live})
        reader_connect = mock.patch.object(_ManyAreasReader, "_connect", create=True)

        def with_connection(context, read):  # as home_search._with_connection: a failure reads as None
            if read.__name__ != "read":
                return None
            try:
                return read(mock.MagicMock())
            except Exception:  # noqa: BLE001
                return None
        with stub, reader_connect, mock.patch("area_api.feature_flags.live_tfl", return_value=on), \
                mock.patch("area_api.commute.active_network", return_value={"id": "net"}), \
                mock.patch("area_api.home_search._with_connection", side_effect=with_connection):
            return run() if run else self.office_must({_lsoa(0): 19, _lsoa(1): 20})

    def test_a_live_check_decides_the_must_and_failures_fall_back(self):
        late, edge = _lsoa(0), _lsoa(1)  # both unverified on the model: 19 and 20 min against 25
        calls = []

        def verify(connection, network, release_id, area_ids, places, n, **kwargs):
            calls.append((network, area_ids, [place["id"] for place in places], n))
            return {late: {"office": {"quality": "measured", "value": 31}},
                    edge: {"place:office": {"quality": "measured", "value": 22, "source": "TfL Journey Planner"}}}

        out = self.live_find(verify)
        self.assertEqual(calls, [({"id": "net"}, [late, edge], ["office"], 8)])  # until top_n (8) pass
        listed = out["value"]["areas"]
        self.assertEqual([area["geographyId"] for area in listed], [edge])  # 31 measured > 25: out
        self.assertEqual((listed[0]["tier"], listed[0]["rank"]), ("met", 1))
        office = self.factor(listed[0], "place:office")
        self.assertIs(office["verified"], True)
        self.assertEqual((office["fact"]["quality"], office["fact"]["value"]), ("measured", 22))

        off = self.live_find(lambda *args, **kwargs: {}, on=False)  # the flag off: nothing changes, nothing is said
        self.assertEqual([area["tier"] for area in off["value"]["areas"]], ["unverified", "unverified"])
        self.assertFalse(any(caveat.startswith(home_search.LIVE_UNAVAILABLE[:-1]) for caveat in off["caveats"]))

        def broken(*args):
            raise TimeoutError
        failed = self.live_find(broken)
        self.assertEqual([area["tier"] for area in failed["value"]["areas"]], ["unverified", "unverified"])
        self.assertTrue(any(caveat.startswith(home_search.LIVE_UNAVAILABLE[:-1]) for caveat in failed["caveats"]))


    @staticmethod
    def measured(minutes):
        from area_api import live_tfl
        return {"quality": "measured", "value": minutes, "unit": "minutes", "range": [minutes, minutes],
                "basis": "tfl-journey-planner", "source": live_tfl.SOURCE, "departs": "2026-11-03T08:30"}

    def test_every_row_is_judged_and_scored_on_tfl(self):
        # r5 L-live-musts and M2-one-commute (tech-dev: 22-25 min areas at a KX 25 must; one pair, two minutes):
        # each row's must is TfL's journey, the minutes it shows and is ranked on are that journey's, and an area
        # TfL puts over the limit leaves before it is shown.
        first, over, last = _lsoa(0), _lsoa(1), _lsoa(2)  # 15, 16 and 17 modelled: met on the model
        asked = []

        def verify(connection, network, release_id, area_ids, places, n, **kwargs):
            asked.append((area_ids, n, kwargs.get("max_areas")))
            return {first: {"office": self.measured(24)}, over: {"office": self.measured(27)},
                    last: {"office": self.measured(22)}}
        out = self.live_find(verify, run=lambda: self.office_must({first: 15, over: 16, last: 17}))
        self.assertEqual(asked, [([first, over, last], 8, 3)])
        listed = out["value"]["areas"]
        self.assertEqual([area["geographyId"] for area in listed], [first, last])
        for area, minutes in zip(listed, (24, 22)):
            office = self.factor(area, "place:office")
            self.assertEqual((office["rawValue"], office["fact"]["value"], office["quality"]), (minutes, minutes,
                                                                                               "measured"))
            self.assertEqual((office["mustStatus"], area["tier"]), ("met", "met"))
            self.assertTrue(office["label"].startswith(f"{minutes} min, TfL Journey Planner"))
        self.assertTrue(any("Geomni" in caveat for caveat in out["caveats"]))  # TfL's terms: once, in compact

    def test_within_range_low_is_asked_with_the_met_areas(self):
        # One TfL answer settles a must whose quick end meets the limit, so it is not asked last.
        pair = ({"geographyId": "x"}, {"budgetBand": "within"})
        for reasons, group in ((["within-range-low"], 0), (["live-near-miss"], 1), (["other"], 2)):
            with mock.patch.object(decision, "area_tier", return_value=("unverified", reasons)):
                self.assertEqual(home_search._live_order(pair, {}, typed=False, budget_must=False)[0], group)

    def test_tfl_is_asked_in_standing_order_not_the_models_margin(self):
        # The live check settles a modelled-inside-margin must, so the margin never decides who TfL is asked about:
        # the safer area (unverified on the model only) is asked first and leads once both are measured within.
        margin, sure = _lsoa(0), _lsoa(1)
        rows = _crime_rows({margin: 5, sure: 20}, extra={"rows": _place_rows("place:office", {margin: 20, sure: 12})})
        asked = []

        def verify(connection, network, release_id, area_ids, places, n, **kwargs):
            asked.extend(area_ids)
            return {margin: {"office": self.measured(21)}, sure: {"office": self.measured(14)}}

        def search():
            return self.find({margin: "Camden", sure: "Islington"}, rows,
                             priorities=[{"factor": "crime", "importance": 4}],
                             places=[{**OFFICE, "max_minutes": 25, "must": True}])
        self.assertEqual([area["geographyId"] for area in search()["value"]["areas"]], [sure, margin])  # model tiers
        listed = self.live_find(verify, run=search)["value"]["areas"]
        self.assertEqual(asked, [margin, sure])
        self.assertEqual([(area["geographyId"], area["tier"]) for area in listed], [(margin, "met"), (sure, "met")])

    def test_a_near_miss_is_asked_after_the_areas_the_model_puts_within(self):
        # r5 KX 25: near misses led on standing and TfL put 9 in 10 over, so the likely passes went unasked.
        near, within = _lsoa(0), _lsoa(1)
        rows = _crime_rows({near: 5, within: 20}, extra={"rows": _place_rows("place:office", {near: 30, within: 20})})
        asked = []

        def verify(connection, network, release_id, area_ids, places, n, **kwargs):
            asked.extend(area_ids)
            return {}
        self.live_find(verify, run=lambda: self.find({near: "Camden", within: "Islington"}, rows,
                                                     priorities=[{"factor": "crime", "importance": 4}],
                                                     places=[{**OFFICE, "max_minutes": 25, "must": True}]))
        self.assertEqual(asked, [within, near])

    def test_a_ranked_place_measured_slow_is_demoted(self):
        # r5 relocator: Sidcup East and Welling led on a 35-min rail estimate while TfL measured 65 (Canary Wharf
        # 40, ranked). The measured minutes are the ones standing reads.
        quick, steady = _lsoa(0), _lsoa(1)
        rows = _crime_rows({quick: 10, steady: 10}, extra={"rows": _place_rows("place:office", {quick: 35,
                                                                                               steady: 38})})

        def search():
            return self.find({quick: "Bexley", steady: "Newham"}, rows,
                             priorities=[{"factor": "crime", "importance": 3}],
                             places=[{**OFFICE, "mode": "transit", "max_minutes": 40}])
        before = [area["geographyId"] for area in search()["value"]["areas"]]
        self.assertEqual(before, [quick, steady])
        out = self.live_find(lambda *args, **kwargs: {quick: {"office": self.measured(65)},
                                                      steady: {"office": self.measured(38)}}, run=search)
        listed = out["value"]["areas"]
        self.assertEqual([area["geographyId"] for area in listed], [steady, quick])
        slow = self.factor(listed[1], "place:office")
        self.assertEqual((slow["rawValue"], slow["fitKind"], slow["quality"]), (65, "out", "measured"))
        self.assertIs(slow["verified"], False)
        # The score shown is the model's on the same minutes: an "out" place zeroes it, as match_model scores it.
        self.assertEqual((listed[1]["score"], listed[1]["mapScore"]), (0, 0))
        self.assertGreater(listed[0]["score"], 0)

    def test_a_near_miss_on_the_model_is_left_to_tfl(self):
        # r5 B3-house-intent: Highams Park is 47 min to Liverpool Street on the route model and 40 by TfL, so the
        # 40 must left it out unasked. Near the limit (30 against 25), TfL decides; far over (40), it stays out.
        within, near, far = _lsoa(0), _lsoa(1), _lsoa(2)
        asked = []

        def verify(connection, network, release_id, area_ids, places, n, **kwargs):
            asked.extend(area_ids)
            return {within: {"office": self.measured(22)}, near: {"office": self.measured(24)}}

        def run():
            return self.office_must({within: 20, near: 30, far: 40})
        listed = self.live_find(verify, run=run)["value"]["areas"]
        self.assertEqual(asked, [within, near])
        self.assertEqual([(area["geographyId"], area["tier"]) for area in listed], [(within, "met"), (near, "met")])
        # TfL silent on the near miss: the model's over-the-limit minutes never list it.
        silent = self.live_find(lambda *args, **kwargs: {within: {"office": self.measured(22)}}, run=run)
        self.assertEqual([area["geographyId"] for area in silent["value"]["areas"]], [within])
        off = self.live_find(verify, on=False, run=run)  # the flag off: the 25 must keeps the model's verdict
        self.assertEqual([area["geographyId"] for area in off["value"]["areas"]], [within])

    def test_a_ranked_place_measured_beyond_its_soft_edge_lists_after_every_row_in_range(self):
        # r5 L-live-soft: Bexley areas TfL measured at 60-65 min stayed in the top 5 against a ranked 40 (Canary
        # Wharf) on their low crime. Beyond the soft edge (1.5x, 60) the place has no fit at all: such a row lists
        # after every row TfL keeps in range, whatever its other criteria.
        safest, middle, nearest = _lsoa(0), _lsoa(1), _lsoa(2)
        rows = _crime_rows({safest: 5, middle: 30, nearest: 60},
                           extra={"rows": _place_rows("place:office", {safest: 30, middle: 30, nearest: 30})})

        def search():
            return self.find({safest: "Bexley", middle: "Lewisham", nearest: "Newham"}, rows,
                             priorities=[{"factor": "crime", "importance": 5}],
                             places=[{**OFFICE, "mode": "transit", "max_minutes": 40, "importance": 2}])
        out = self.live_find(lambda *args, **kwargs: {safest: {"office": self.measured(65)},
                                                      middle: {"office": self.measured(45)},
                                                      nearest: {"office": self.measured(38)}}, run=search)
        listed = [area["geographyId"] for area in out["value"]["areas"]]
        self.assertEqual(listed[-1], safest)
        self.assertEqual(set(listed[:2]), {middle, nearest})

    def test_near_misses_are_asked_once_the_candidates_leave_the_list_short(self):
        # r5 B3-house-intent: TfL was asked about the best 60 candidates, 11 passed, and the near misses (Highams
        # Park: 47 modelled, 40 by TfL) were never asked. A short list asks them next, a row's worth at most.
        met = [_lsoa(index) for index in range(3)]  # 15-17 modelled against 25: met on the model
        near, far = _lsoa(3), _lsoa(4)
        rows = _crime_rows({**{area_id: 10 for area_id in met}, near: 40, far: 50},
                           extra={"rows": _place_rows("place:office", {met[0]: 15, met[1]: 16, met[2]: 17,
                                                                       near: 30, far: 40})})
        asked = []

        def verify(connection, network, release_id, area_ids, places, n, **kwargs):
            asked.extend(area_ids)
            return {**{area_id: {"office": self.measured(27)} for area_id in met}, near: {"office": self.measured(24)}}

        def search():
            return self.find({area_id: f"Borough {index}" for index, area_id in enumerate(met + [near, far])}, rows,
                             top_n=1, priorities=[{"factor": "crime", "importance": 4}],
                             places=[{**OFFICE, "max_minutes": 25, "must": True}])
        out = self.live_find(verify, run=search)
        self.assertEqual(asked, met + [near])  # the far one (40 against 25) is no near miss
        self.assertEqual([(area["geographyId"], area["tier"]) for area in out["value"]["areas"]], [(near, "met")])


class FactTests(unittest.TestCase):
    def test_fact_carries_every_key(self):
        out = facts.fact(33, "minutes", "measured", level="postcode", source="TfL Journey Planner",
                         as_of="2026-10-30", basis="weekday 08:30", verify_url="https://tfl.gov.uk/x",
                         value_range=[30, 36], sample={"n": 3})
        self.assertEqual(set(out), {"value", "unit", "quality", "level", "source", "asOf", "basis", "verifyUrl",
                                    "range", "sample"})
        with self.assertRaises(ValueError):
            facts.fact(1, "minutes", "observed", level="lsoa", source="x")

    def test_tfl_check_is_a_midweek_morning_two_days_ahead(self):
        import datetime
        day = facts.check_day(datetime.date(2026, 10, 30))  # a Friday
        self.assertEqual(day, datetime.date(2026, 11, 3))  # the next Tuesday
        self.assertEqual(facts.check_day(datetime.date(2026, 11, 2)), datetime.date(2026, 11, 4))  # Mon -> Wed
        url = facts.tfl_verify_url((51.5, -0.1), (51.53, -0.12), datetime.date(2026, 10, 30))
        self.assertIn("date=20261103", url)
        self.assertIn("time=0830", url)
        # Round 4 3a: the keyless JourneyResults JSON an assistant's fetch tool opens, not the JavaScript planner.
        from area_api import live_tfl
        self.assertEqual(url, live_tfl.verify_url((51.5, -0.1), (51.53, -0.12), datetime.date(2026, 11, 3)))
        self.assertTrue(url.startswith("https://api.tfl.gov.uk/Journey/JourneyResults/51.50000,-0.10000/to/"))


if __name__ == "__main__":
    unittest.main()
