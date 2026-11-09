"""England's sparse reach matrix behind CLOSE_KNIT_REACH_ENGLAND (docs/reach-map.md section 12): off, London alone and
no England SQL; on, a pin outside London's order answers from England's rows, a London pin keeps London's dense row,
and a pin just outside London reads London origins and London neighbours from England's rows."""
import base64
import os
import struct
import unittest
from unittest import mock

from tests.test_reach import EVERY_FLAG, FIXTURE, NETWORK
from tests.test_reach_mcp import DAY, PIN, box, connection_of, place

try:
    from fastapi.testclient import TestClient

    import area_api.app as app_module
    from area_api import commute, personal_places, reach
    from area_api.evidence import EvidenceReader
    from tests.test_production_evidence import OLD_RELEASE
except ImportError:  # pragma: no cover - dependency-free environments
    TestClient = None

CITY, WALTHAMSTOW, LEA_BRIDGE, ST_JAMES = FIXTURE["order"]
# Outside London's order: Altrincham (its tile not routed yet), a boundary area east of the City, Piccadilly, Stockport.
ALTRINCHAM, BOUNDARY = "uk:lsoa:E01006000", "uk:lsoa:E01030500"
PICCADILLY, STOCKPORT = "uk:lsoa:E01033661", "uk:lsoa:E01033947"
ORDER = [CITY, WALTHAMSTOW, LEA_BRIDGE, ST_JAMES, ALTRINCHAM, BOUNDARY, PICCADILLY, STOCKPORT]
POINTS = {**dict(zip(FIXTURE["order"], FIXTURE["points"])), ALTRINCHAM: [-2.3500, 53.3870],
          BOUNDARY: [-0.0700, 51.5000], PICCADILLY: [-2.2310, 53.4770], STOCKPORT: [-2.1580, 53.4100]}
COMPUTED = bytes([0b11110111])  # every origin but Altrincham (index 4)
GM_PIN = (53.4772, -2.2312)  # inside Piccadilly's box, no hub near
EDGE_PIN = (51.5008, -0.0712)  # inside the boundary area's box
ENGLAND_ON = {**EVERY_FLAG, "CLOSE_KNIT_REACH_ENGLAND": "1"}
ENGLAND_OFF = {**EVERY_FLAG, "CLOSE_KNIT_REACH_ENGLAND": ""}
# Destination -> {origin: (p10, p50, p90)} in England's transit-all weekday morning: only origins within the cap.
TRANSIT = {
    PICCADILLY: {PICCADILLY: (0, 0, 0), STOCKPORT: (33, 38, 44)},
    STOCKPORT: {PICCADILLY: (31, 36, 41), STOCKPORT: (0, 0, 0)},
    BOUNDARY: {CITY: (17, 20, 26), WALTHAMSTOW: (30, 35, 41), BOUNDARY: (0, 0, 0)},
    CITY: {CITY: (0, 0, 0), WALTHAMSTOW: (28, 31, 36), BOUNDARY: (19, 22, 27)},
    WALTHAMSTOW: {CITY: (25, 29, 34), WALTHAMSTOW: (0, 0, 0), BOUNDARY: (33, 37, 44)},
    LEA_BRIDGE: {CITY: (24, 27, 33), LEA_BRIDGE: (0, 0, 0), BOUNDARY: (30, 34, 40)},
    ST_JAMES: {CITY: (27, 30, 36), ST_JAMES: (0, 0, 0), BOUNDARY: (33, 36, 43)},
}
CAR = {PICCADILLY: {PICCADILLY: 0, STOCKPORT: 25}}


def sparse(cells: dict, street: bool = False) -> dict:
    """One reach_sparse row: u16 origin indices, ascending, and a byte per listed origin."""
    listed = sorted(cells, key=ORDER.index)
    row = {"origins": struct.pack(f"<{len(listed)}H", *[ORDER.index(area) for area in listed])}
    if street:
        return {**row, "p10": None, "p50": bytes(cells[area] for area in listed), "p90": None}
    return {**row, **{key: bytes(cells[area][at] for area in listed) for at, key in enumerate(("p10", "p50", "p90"))}}


def england_connection():
    connection = connection_of()
    connection.reach_england = {
        "order": ORDER,
        "bands": {("transit-all", "weekday-am"): {"matrix_version": "eng-am-1", "computed": COMPUTED},
                  ("car", "any"): {"matrix_version": "eng-car-1", "computed": COMPUTED}},
        "rows": {**{("transit-all", "weekday-am", area): sparse(cells) for area, cells in TRANSIT.items()},
                 **{("car", "any", area): sparse(cells, street=True) for area, cells in CAR.items()}}}
    connection.area_points = [{"geography_id": area, "name": area, "lon": lon, "lat": lat, "station_walk": 6.0}
                              for area, (lon, lat) in POINTS.items()]
    connection.geometries["lsoa"] += [{"geography_id": area, "geometry": box(*POINTS[area])}
                                      for area in (ALTRINCHAM, BOUNDARY, PICCADILLY, STOCKPORT)]
    return connection


def england_sql(connection) -> list[str]:
    return [sql for sql, _ in connection.statements if sql.startswith("-- reach:england")]


@unittest.skipIf(TestClient is None, "dependencies are not installed")
class Base(unittest.TestCase):
    env = ENGLAND_ON

    def setUp(self):
        commute.clear_cache()
        personal_places.clear_cache()
        patcher = mock.patch.dict(os.environ, self.env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.connection = england_connection()


class FlagOff(Base):
    env = ENGLAND_OFF

    def test_a_pin_outside_london_keeps_todays_answer_and_reads_no_england_sql(self):
        self.assertIsNone(reach.place_via(self.connection, NETWORK, place(GM_PIN)))
        fact = commute.commute_fact(self.connection, NETWORK, OLD_RELEASE, STOCKPORT, place(GM_PIN), DAY)
        self.assertNotEqual(fact["basis"], "area-matrix")
        self.assertEqual(england_sql(self.connection), [])

    def test_a_london_pin_is_as_before(self):
        via = reach.place_via(self.connection, NETWORK, place(PIN))
        self.assertNotIn("coverage", via)
        self.assertEqual(via["cells"][WALTHAMSTOW], tuple(FIXTURE["rows"]["weekday-am"][CITY][key][1]
                                                          for key in ("p10", "p50", "p90")))
        self.assertEqual(england_sql(self.connection), [])

    def test_the_flag_needs_all_transport(self):
        with mock.patch.dict(os.environ, {**ENGLAND_ON, "CLOSE_KNIT_REACH_ALL_TRANSPORT": ""}):
            self.assertIsNone(reach.place_via(self.connection, NETWORK, place(GM_PIN)))
            self.assertEqual(england_sql(self.connection), [])


class PilotRegion(Base):
    def test_a_manchester_pin_answers_from_englands_rows(self):
        via = reach.place_via(self.connection, NETWORK, place(GM_PIN))
        self.assertEqual((via["coverage"], via["id"], via["matrix"], via["band"]),
                         ("england", PICCADILLY, "transit-all", "weekday-am"))
        self.assertEqual(via["cells"][STOCKPORT], (33, 38, 44))
        self.assertEqual(via["cells"][CITY], (255, 255, 255))  # routed, not within the cap
        self.assertNotIn(ALTRINCHAM, via["cells"])  # not routed yet: no answer, not "over 120"
        fact = commute.commute_fact(self.connection, NETWORK, OLD_RELEASE, STOCKPORT, place(GM_PIN), DAY)
        self.assertEqual((fact["basis"], fact["value"]), ("area-matrix", 38))
        self.assertEqual(fact["source"], commute.ALL_TRANSPORT_SOURCE)
        self.assertEqual(reach.minutes(via), {PICCADILLY: 0, STOCKPORT: 38, CITY: None, WALTHAMSTOW: None,
                                              LEA_BRIDGE: None, ST_JAMES: None, BOUNDARY: None})

    def test_get_commutes_transit_headline_is_the_matrix_fact(self):
        # Review finding on the real stack: Piccadilly pin, fact 19 from the matrix but transit 35 "outside-routing".
        entry = commute.area_commute(self.connection, NETWORK, STOCKPORT, [place(GM_PIN)], OLD_RELEASE, today=DAY)[0]
        self.assertEqual((entry["basis"], entry["modes"]["transit"]["minutes"], entry["fact"]["value"]),
                         ("area-matrix", 38, 38))
        self.assertNotEqual(entry.get("reason"), "outside-routing")

    def test_an_origin_not_routed_falls_back_to_the_estimate(self):
        fact = commute.commute_fact(self.connection, NETWORK, OLD_RELEASE, ALTRINCHAM, place(GM_PIN), DAY)
        self.assertNotEqual(fact["basis"], "area-matrix")

    def test_driving_reads_p50_and_says_englands_street_caveat(self):
        car = place(GM_PIN, mode="car")
        via = reach.place_via(self.connection, NETWORK, car)
        self.assertEqual((via["matrix"], via["band"], via["cells"][STOCKPORT]), ("car", "any", (25, 25, 25)))
        notes = reach.caveats(self.connection, NETWORK, [car], STOCKPORT)
        self.assertIn(reach.CAVEAT_STREET_ENGLAND["car"], notes)
        self.assertNotIn(reach.CAVEAT_STREET["car"], notes)

    def test_transit_says_the_all_transport_caveat(self):
        notes = reach.caveats(self.connection, NETWORK, [place(GM_PIN)], STOCKPORT)
        self.assertIn(reach.CAVEAT_MODEL_ALL, notes)
        self.assertNotIn(reach.CAVEAT_MODEL, notes)


class FromTtm(Base):
    """docs/reach-map.md section 14: England's rows loaded as the one tile `ttm2023` (deploy/routing/ttm_reach.py).
    Persona: a relocator pins Manchester Piccadilly; the map and get_commute must say the minutes are TTM 2023's,
    with its 07:00-10:00 window and attribution, and the walk is TTM's."""

    def setUp(self):
        super().setUp()
        bands = self.connection._england()["bands"]
        for key in bands:
            if key[0] == "transit-all":  # England's car stays our own OSRM tiles (section 15.1)
                bands[key]["tiles"] = [reach.TTM_TILE]

    def test_meta_names_ttm_its_window_and_attribution(self):
        body = reach.meta(self.connection, OLD_RELEASE, reach.ENGLAND)
        bands = {band["id"]: band for band in body["bands"]}
        self.assertEqual(bands["weekday-am"]["departure"], "Weekday 07:00-10:00")
        self.assertEqual(bands["weekday-am"]["status"], "ready")
        self.assertEqual(bands["weekday-pm"]["status"], "not-loaded")
        self.assertEqual(bands["saturday"]["status"], "ready")  # London's own, on the one map (section 15)
        self.assertEqual((body["attribution"], body["caveats"]), (reach.ATTRIBUTION_TTM, [reach.CAVEAT_MODEL_TTM]))
        self.assertEqual(body["transitSource"], "all")

    def test_get_commute_says_the_minutes_are_ttms(self):
        via = reach.place_via(self.connection, NETWORK, place(GM_PIN))
        self.assertEqual(via["source"], reach.TTM_TILE)
        notes = reach.caveats(self.connection, NETWORK, [place(GM_PIN)], STOCKPORT)
        self.assertIn(reach.CAVEAT_MODEL_TTM, notes)
        self.assertNotIn(reach.CAVEAT_MODEL_ALL, notes)
        self.assertIn("07:00-10:00", reach.fact_basis("weekday-am", source=reach.TTM_TILE))
        self.assertIn("TTM 2023", reach.fact_basis("weekday-am", source=reach.TTM_TILE))

    def test_our_own_street_mode_never_reads_as_ttm(self):
        car = {**place(GM_PIN), "mode": "car"}
        via = reach.place_via(self.connection, NETWORK, car)
        self.assertNotIn("source", via)
        notes = reach.caveats(self.connection, NETWORK, [car], STOCKPORT)
        self.assertIn(reach.CAVEAT_STREET_ENGLAND["car"], notes)
        self.assertNotIn(reach.CAVEAT_MODEL_TTM, notes)
        body = reach.meta(self.connection, OLD_RELEASE, reach.ENGLAND)
        walk = {mode["id"]: mode for mode in body["modes"]}["walk"]
        self.assertNotEqual(walk["caveat"], reach.CAVEAT_WALK_TTM)  # no TTM walk loaded here

    def test_london_meta_is_untouched(self):
        body = reach.meta(self.connection, OLD_RELEASE)
        self.assertNotEqual(body["attribution"], reach.ATTRIBUTION_TTM)


class CrossBoundary(Base):
    def test_a_london_pin_keeps_londons_dense_row(self):
        via = reach.place_via(self.connection, NETWORK, place(PIN))
        self.assertNotIn("coverage", via)
        self.assertEqual(via["matrix"], "transit")
        self.assertEqual(set(via["cells"]), set(FIXTURE["order"]))

    def test_a_pin_just_outside_london_reads_london_origins_from_englands_rows(self):
        via = reach.place_via(self.connection, NETWORK, place(EDGE_PIN))
        self.assertEqual((via["coverage"], via["id"]), ("england", BOUNDARY))
        self.assertEqual(via["cells"][CITY], (17, 20, 26))
        self.assertEqual(via["cells"][WALTHAMSTOW], (30, 35, 41))
        self.assertEqual(via["cells"][LEA_BRIDGE], (255, 255, 255))

    def test_an_exact_pin_blends_neighbours_on_both_sides_of_the_boundary(self):
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_REACH_EXACT_PINS": "1"}):
            via = reach.place_via(self.connection, NETWORK, place(EDGE_PIN))
        self.assertTrue(via["exact"])
        ids = [entry["id"] for entry in via["blend"]]
        self.assertEqual(ids[:2], [BOUNDARY, CITY])  # the pin's own area, then a London neighbour
        self.assertNotIn(ALTRINCHAM, via["cells"])
        # By hand: the weights over the four rows' cells for the City origin, capped by the walk.
        points = [[round(POINTS[area][0], 4), round(POINTS[area][1], 4)] for area in ORDER]
        weights = reach.pin_weights(points, *EDGE_PIN)
        cells = [TRANSIT[ORDER[index]].get(CITY, (255, 255, 255)) for index, _ in weights]
        counted = [(weight, cell) for (_, weight), cell in zip(weights, cells) if cell[1] != 255]
        share = sum(weight for weight, _ in counted)
        p50 = reach._whole(sum(weight * cell[1] for weight, cell in counted) / share)
        walk = reach.walk_minutes([EDGE_PIN[1], EDGE_PIN[0]], points[0])
        self.assertEqual(via["cells"][CITY][1], min(p50, reach._whole(walk)))


class OneMap(Base):
    """docs/reach-map.md section 15: one map for England. England's order everywhere; a London destination's row takes
    London's own minutes for London origins and England's for the rest, and a band only London holds is ready.
    Persona: a relocator pins the City, then Altrincham, on one map that never switches."""

    def lon(self, band: str, area: str, key: str = "p50") -> list[int]:
        return FIXTURE["rows"][band][area][key]

    def test_a_london_row_takes_londons_minutes_inside_and_englands_beyond(self):
        body = reach.row(self.connection, CITY, "weekday-am", coverage=reach.ENGLAND)
        p50, computed = base64.b64decode(body["p50"]), base64.b64decode(body["computed"])
        self.assertEqual((body["available"], body["length"]), (True, len(ORDER)))
        self.assertEqual([p50[ORDER.index(area)] for area in FIXTURE["order"]], self.lon("weekday-am", CITY))
        self.assertEqual(p50[ORDER.index(BOUNDARY)], 22)
        self.assertTrue(all(reach._computed(computed, ORDER.index(area)) for area in FIXTURE["order"] + [BOUNDARY]))
        self.assertFalse(reach._computed(computed, ORDER.index(ALTRINCHAM)))
        self.assertIn(FIXTURE["version"]["weekday-am"], body["matrixVersion"])
        self.assertIn("eng-am-1", body["matrixVersion"])

    def test_a_band_only_london_holds_is_ready_for_london_origins_alone(self):
        meta = reach.meta(self.connection, OLD_RELEASE, reach.ENGLAND)
        self.assertEqual({band["id"]: band["status"] for band in meta["bands"]}["saturday"], "ready")
        body = reach.row(self.connection, CITY, "saturday", coverage=reach.ENGLAND)
        p50, computed = base64.b64decode(body["p50"]), base64.b64decode(body["computed"])
        self.assertEqual([p50[ORDER.index(area)] for area in FIXTURE["order"]], self.lon("saturday", CITY))
        self.assertEqual((p50[ORDER.index(BOUNDARY)], reach._computed(computed, ORDER.index(BOUNDARY))), (255, False))

    def test_outside_london_a_band_england_lacks_is_not_loaded_yet(self):
        body = reach.row(self.connection, PICCADILLY, "saturday", coverage=reach.ENGLAND)
        self.assertEqual((body["available"], body["reason"]), (False, "not-loaded"))
        body = reach.row(self.connection, PICCADILLY, "weekday-am", coverage=reach.ENGLAND)
        self.assertEqual(base64.b64decode(body["p50"])[ORDER.index(STOCKPORT)], 38)

    def test_get_commute_is_unchanged(self):
        via = reach.place_via(self.connection, NETWORK, place(PIN))
        self.assertEqual((via["matrix"], set(via["cells"])), ("transit", set(FIXTURE["order"])))


class Routes(Base):
    def setUp(self):
        super().setUp()
        self.previous = app_module._reader
        app_module._reader = EvidenceReader(connect=lambda: self.connection)
        self.addCleanup(setattr, app_module, "_reader", self.previous)
        self.client = TestClient(app_module.app, raise_server_exceptions=False)

    def test_englands_row_is_dense_in_englands_order(self):
        body = self.client.get(f"/api/v1/reach/rows/{PICCADILLY}", params={"coverage": "england"}).json()
        self.assertEqual((body["available"], body["coverage"], body["length"]), (True, "england", len(ORDER)))
        p50 = base64.b64decode(body["p50"])
        self.assertEqual((p50[ORDER.index(STOCKPORT)], p50[ORDER.index(CITY)]), (38, 255))
        self.assertEqual(base64.b64decode(body["computed"]), COMPUTED)
        meta = self.client.get("/api/v1/reach/meta", params={"coverage": "england"}).json()
        self.assertEqual((meta["coverage"], meta["order"], meta["orderHash"]), ("england", ORDER, body["orderHash"]))
        self.assertEqual((meta["transitSource"], meta["nationalRailOnly"]), ("all", []))

    def test_london_stays_the_default(self):
        self.assertEqual(self.client.get(f"/api/v1/reach/rows/{PICCADILLY}").status_code, 404)
        body = self.client.get(f"/api/v1/reach/rows/{CITY}").json()
        self.assertEqual((body["coverage"], body["computed"], body["length"]), ("london", None, 4))
        self.assertEqual(self.client.get("/api/v1/reach/meta").json()["order"], FIXTURE["order"])

    def test_off_withholds_englands_shape_without_sql(self):
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_REACH_ENGLAND": ""}):
            row = self.client.get(f"/api/v1/reach/rows/{PICCADILLY}", params={"coverage": "england"}).json()
            meta = self.client.get("/api/v1/reach/meta", params={"coverage": "england"}).json()
        self.assertEqual((row["available"], row["withheld"], row["p50"]), (False, ["reachEngland"], None))
        self.assertEqual((meta["available"], meta["withheld"], meta["order"]), (False, ["reachEngland"], None))
        self.assertEqual(england_sql(self.connection), [])

    def test_an_unknown_coverage_is_a_400(self):
        response = self.client.get("/api/v1/reach/meta", params={"coverage": "wales"})
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
