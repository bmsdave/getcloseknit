"""Exact pins and several pins on the reach matrix (docs/reach-map.md section 12), on the shared fixture
(contracts/fixtures/reach.json: exactPin and multiPin, which web/tests/reach.test.ts reads too)."""
import os
import unittest
from unittest import mock

from tests.test_reach import ALL_FLAGS, FIXTURE, NETWORK
from tests.test_reach_mcp import DAY, Base, place, renter

try:
    from area_api import commute, reach, tools
except ImportError:  # pragma: no cover - dependency-free environments
    tools = None
from tests.test_production_evidence import OLD_RELEASE

CITY, WALTHAMSTOW, LEA_BRIDGE, ST_JAMES = FIXTURE["order"]
EXACT = FIXTURE["exactPin"]
MULTI = FIXTURE["multiPin"]
EXACT_FLAGS = {**ALL_FLAGS, "CLOSE_KNIT_REACH_EXACT_PINS": "1"}


def fixture_rows(band, ids):
    return [{key: bytes(FIXTURE["rows"][band][area][key]) for key in ("p10", "p50", "p90")} for area in ids]


class PureRules(unittest.TestCase):
    """The sums both surfaces share."""

    def test_the_weights_pick_the_nearest_centres(self):
        weights = reach.pin_weights(FIXTURE["points"], EXACT["at"][1], EXACT["at"][0])
        self.assertEqual([FIXTURE["order"][index] for index, _ in weights], EXACT["neighbours"])
        self.assertEqual([round(weight, 4) for _, weight in weights], EXACT["weights"])
        self.assertAlmostEqual(sum(weight for _, weight in weights), 1.0)

    def test_the_blend_gives_the_fixtures_minutes(self):
        weights = reach.pin_weights(FIXTURE["points"], EXACT["at"][1], EXACT["at"][0])
        rows = fixture_rows(EXACT["band"], [FIXTURE["order"][index] for index, _ in weights])
        walks = [reach.walk_minutes(EXACT["at"], point) for point in FIXTURE["points"]]
        cells = reach.blend_cells(rows, [weight for _, weight in weights], walks)
        self.assertEqual([list(cell) for cell in cells], EXACT["cells"])

    def test_a_pin_on_a_centre_reads_that_centres_row(self):
        lon, lat = FIXTURE["points"][0]
        weights = reach.pin_weights(FIXTURE["points"], lat, lon)
        rows = fixture_rows("weekday-am", [FIXTURE["order"][index] for index, _ in weights])
        cells = reach.blend_cells(rows, [weight for _, weight in weights])
        self.assertEqual([cell[1] for cell in cells], FIXTURE["rows"]["weekday-am"][CITY]["p50"])

    def test_a_far_pin_is_never_faster_than_its_way_allows(self):
        # Review finding: neighbours 1 km apart, the pin 1.5 km past the last; the blend read 38 min where the walk is 73.
        rows = [{"p10": bytes([10]), "p50": bytes([12]), "p90": bytes([14])}] * 4
        walk = 73.0
        cells = reach.blend_cells(rows, [0.6, 0.22, 0.11, 0.07], [walk], "walk")
        floor = round(walk * reach.EXACT_PIN_WALK_METRES_PER_MINUTE / (1.3 * 100))
        self.assertEqual(cells, [(floor, floor, floor)])
        self.assertGreater(floor, 12)

    def test_a_street_pin_takes_its_neighbours_pace_over_the_origins_line(self):
        # Random routes of 2026-11-08 (docs/reach-map.md 15.4): Wallsend to Hebburn across the Tyne read 44 min, the line
        # capped it where the neighbours said 66-84 and Google 93; a rural pin 3.3 km out had the origin's own centre for a
        # neighbour, the mean read 23 and the floor 33 where Google says 62. `hops`: each neighbour's line from the origin.
        river = [{"p10": bytes([t]), "p50": bytes([t]), "p90": bytes([t])} for t in (80, 100)]
        self.assertEqual(reach.blend_cells(river, [0.5, 0.5], [40.0], "walk", [[40.0], [50.0]]), [(80, 80, 80)])
        self.assertEqual(reach.blend_cells(river, [0.5, 0.5], [40.0], "transit-all", [[40.0], [50.0]]), [(40, 40, 40)])
        own = [{"p10": bytes([t]), "p50": bytes([t]), "p90": bytes([t])} for t in (0, 72, 34)]
        self.assertEqual(reach.blend_cells(own, [0.6, 0.25, 0.15], [54.0], "walk", [[0.0], [60.0], [30.0]]), [(63, 63, 63)])
        # Every neighbour next to the origin: no pace to take, the mean stands; a gap in p90 stays 255.
        near = [{"p10": bytes([3]), "p50": bytes([4]), "p90": bytes([255])}, {"p10": bytes([5]), "p50": bytes([6]), "p90": bytes([7])}]
        self.assertEqual(reach.blend_cells(near, [0.5, 0.5], [3.0], "cycle", [[2.0], [4.0]]), [(4, 5, 255)])

    def test_no_trip_stays_255_and_a_far_walk_does_not_invent_minutes(self):
        # Review finding: a 130 min walk turned 255 into 130, so a weak band's "no trip found" read as a real time.
        rows = [{"p10": bytes([255]), "p50": bytes([255]), "p90": bytes([255])}]
        self.assertEqual(reach.blend_cells(rows, [1.0], [130.0]), [(255, 255, 255)])
        far = [{"p10": bytes([100]), "p50": bytes([110]), "p90": bytes([118])}]
        self.assertEqual(reach.blend_cells(far, [1.0], [700.0], "walk"), [(255, 255, 255)])
        self.assertEqual(reach.blend_cells(far, [1.0], [130.0], "transit"), [(100, 110, 118)])

    def test_several_pins_meet_bind_and_rank_as_the_fixture_says(self):
        minutes = [FIXTURE["rows"][pin["band"]][pin["lsoaId"]]["p50"] for pin in MULTI["pins"]]
        combined = reach.combine_pins(minutes, [pin["maxMinutes"] for pin in MULTI["pins"]])
        self.assertEqual([entry["meetsAll"] for entry in combined], MULTI["meetsAll"])
        self.assertEqual([entry["binding"] for entry in combined], MULTI["binding"])
        self.assertEqual([entry["longest"] for entry in combined], MULTI["longest"])
        self.assertEqual([entry["longestPin"] for entry in combined], MULTI["longestPin"])
        self.assertEqual(reach.fairest(combined), MULTI["fairest"])


@unittest.skipIf(tools is None, "dependencies are not installed")
class ExactPins(Base):
    """Persona: a relocator pins the office door, 0.8 km from its area's centre."""

    def exact_place(self, **extra):
        return place((EXACT["at"][1], EXACT["at"][0]), **extra)

    def test_the_flag_off_snaps_to_the_area(self):
        via = reach.place_via(self.connection, NETWORK, self.exact_place())
        self.assertNotIn("exact", via)
        self.assertEqual([via["cells"][area][1] for area in FIXTURE["order"]],
                         FIXTURE["rows"]["weekday-am"][via["id"]]["p50"])

    def test_the_flag_on_blends_the_nearest_centres(self):
        with mock.patch.dict(os.environ, EXACT_FLAGS):
            via = reach.place_via(self.connection, NETWORK, self.exact_place())
            fact = commute.commute_fact(self.connection, NETWORK, OLD_RELEASE, ST_JAMES, self.exact_place(), DAY)
            caveats = reach.caveats(self.connection, NETWORK, [self.exact_place()])
        self.assertTrue(via["exact"])
        self.assertEqual([entry["id"] for entry in via["blend"]], EXACT["neighbours"])
        self.assertEqual([list(via["cells"][area]) for area in FIXTURE["order"]], EXACT["cells"])
        self.assertEqual(fact["value"], EXACT["cells"][FIXTURE["order"].index(ST_JAMES)][1])
        self.assertIn(reach.CAVEAT_EXACT_PIN, caveats)

    def test_get_commute_says_the_minutes_run_to_the_pin(self):
        args = {"area_id": ST_JAMES, "places": [{"label": "Office", "latitude": EXACT["at"][1],
                                                  "longitude": EXACT["at"][0], "mode": "transit"}]}
        with mock.patch.dict(os.environ, EXACT_FLAGS):
            [entry] = tools.call_tool("get_commute", self.context, args)["value"]
        self.assertTrue(entry["reach"]["exact"])
        self.assertEqual(entry["modes"]["transit"]["minutes"], EXACT["cells"][FIXTURE["order"].index(ST_JAMES)][1])
        self.assertIn("from area centres to the pin", entry["modes"]["transit"]["fact"]["basis"])

    def test_meta_hands_the_browser_the_rule_only_with_the_flag(self):
        connection = self.connection
        body = reach.meta(connection, OLD_RELEASE)
        self.assertIsNone(body["pinBlend"])
        self.assertIn("reachExactPins", body["withheld"])
        with mock.patch.dict(os.environ, EXACT_FLAGS):
            commute.clear_cache()
            body = reach.meta(connection, OLD_RELEASE)
        self.assertEqual(body["pinBlend"], {"neighbours": 4, "power": 2, "floorKm": 0.05, "minShare": 0.5,
                                            "walkMetresPerMinute": 80, "detour": 1.3,
                                            "floorMetresPerMinute": {"walk": 100, "cycle": 500, "car": 1900, "transit": 3300},
                                            "paceMinKm": 0.5, "paceModes": ["walk", "cycle", "car"]})
        self.assertNotIn("reachExactPins", body["withheld"])
        self.assertIsNone(reach.meta_withheld()["pinBlend"])


@unittest.skipIf(tools is None, "dependencies are not installed")
class CoupleAcceptance(Base):
    """Persona: a couple. One commutes to the City on weekday mornings (60 min at most), the other to Walthamstow on
    Saturdays (25 min at most). Both limits are musts. find_areas must keep only the areas that work for both, say
    for each which trip is the tight one, and list the fairest, the same way the map does (fixture multiPin)."""

    def couple(self):
        args = renter()
        points = dict(zip(FIXTURE["order"], FIXTURE["points"]))
        args["places"] = [{"label": f"Pin {number}", "latitude": points[pin["lsoaId"]][1],
                           "longitude": points[pin["lsoaId"]][0], "mode": "transit", "max_minutes": pin["maxMinutes"],
                           "must": True, "time_band": pin["band"]} for number, pin in enumerate(MULTI["pins"], 1)]
        return args

    def test_find_areas_names_the_binding_trip_and_the_fairest(self):
        answer = tools.call_tool("find_areas", self.context, self.couple())
        value = answer["value"]
        listed = {area["geographyId"]: area for area in value["areas"]}
        met = [area for index, area in enumerate(FIXTURE["order"]) if MULTI["meetsAll"][index]]
        self.assertLessEqual(set(met), set(listed))
        for area, row in listed.items():
            index = FIXTURE["order"].index(area)
            trips = row["trips"]
            self.assertEqual(trips["meetsAll"], MULTI["meetsAll"][index], area)
            self.assertEqual(trips["binding"]["placeId"], f"pin-{MULTI['binding'][index] + 1}", area)
            self.assertEqual(trips["longest"]["minutes"], MULTI["longest"][index], area)
            self.assertEqual(trips["longest"]["placeId"], f"pin-{MULTI['longestPin'][index] + 1}", area)
        self.assertEqual([entry["geographyId"] for entry in value["fairest"]],
                         [FIXTURE["order"][index] for index in MULTI["fairest"]])
        self.assertEqual(value["fairest"][0]["longestMinutes"], MULTI["longest"][MULTI["fairest"][0]])

    def test_one_place_adds_nothing(self):
        answer = tools.call_tool("find_areas", self.context, renter())
        self.assertNotIn("fairest", answer["value"])
        self.assertTrue(all("trips" not in area for area in answer["value"]["areas"]))

    def test_the_flag_off_adds_nothing(self):
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_REACH_MAP": "0"}):
            answer = tools.call_tool("find_areas", self.context, self.couple())
        self.assertNotIn("fairest", answer["value"])
        self.assertTrue(all("trips" not in area for area in answer["value"]["areas"]))


if __name__ == "__main__":
    unittest.main()
