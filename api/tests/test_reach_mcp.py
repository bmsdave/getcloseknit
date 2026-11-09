"""A London pin from the reach matrix (docs/reach-map.md section 6): first the persona's acceptance through the tools,
then every row of "Which pins change" and the fixture's expected answers 8-12."""
import copy
import datetime
import json
import os
import unittest
from unittest import mock

from tests.test_production_evidence import OLD_CRIME, OLD_RELEASE, _geography
from tests.test_reach import ALL_FLAGS, EVERY_FLAG, FIXTURE, NETWORK, matrix_rows, reach_connection

try:
    from area_api import (answer_cache, commute, home_search, live_tfl, personal_places, reach,
                          repository, tools)
    from area_api.evidence import EvidenceReader
    from area_api.tools import TOOLS
except ImportError:  # pragma: no cover - dependency-free environments
    tools = None

CITY, WALTHAMSTOW, LEA_BRIDGE, ST_JAMES = FIXTURE["order"]
# No hub within 1.5 km of this pin, and it sits inside CITY's box.
PIN = (51.5190, -0.0950)
KINGS_CROSS = {"id": "kings-cross", "name": "King's Cross St Pancras", "station_id": "osm:n1",
               "latitude": 51.5306, "longitude": -0.1239}
NEAR_PIN = {**KINGS_CROSS, "id": "near", "name": "Near the pin", "latitude": 51.5195, "longitude": -0.0950}
DAY = datetime.date(2026, 11, 7)
OFF = {"CLOSE_KNIT_REACH_MAP": "", "CLOSE_KNIT_REACH_WEAK_BANDS": ""}


def place(pin=PIN, mode="transit", **extra):
    return {"id": "office", "label": "Office", "target": {"kind": "point", "latitude": pin[0], "longitude": pin[1]},
            "mode": mode, "targetMinutes": 45, "weight": 5, "must": True, **extra}


def box(lon, lat, half=0.004):
    return {"type": "Polygon", "coordinates": [[[lon - half, lat - half], [lon + half, lat - half],
                                                [lon + half, lat + half], [lon - half, lat + half],
                                                [lon - half, lat - half]]]}


def connection_of():
    connection = reach_connection()
    connection.nr_stations = []
    connection.commute_hubs = [KINGS_CROSS]
    connection.hub_minutes = {(WALTHAMSTOW, "kings-cross", "transit"): (40, 35, 46)}
    connection.geometries["lsoa"] = [{"geography_id": area_id, "geometry": box(lon, lat)}
                                     for area_id, (lon, lat) in zip(FIXTURE["order"], FIXTURE["points"])]
    for index, (area_id, (lon, lat)) in enumerate(zip(FIXTURE["order"], FIXTURE["points"])):
        msoa = f"uk:msoa:E0200010{index}"  # one area per neighbourhood reaches the list
        connection.geographies[msoa] = _geography(msoa, "msoa", msoa.rsplit(":", 1)[1], msoa, "uk:lad:E09000007",
                                                  lon, lat)
        connection.geographies[area_id] = _geography(area_id, "lsoa", area_id.rsplit(":", 1)[1], area_id, msoa,
                                                     lon, lat)
    connection.execute("-- evidence:active-release\nSELECT 1")
    return connection


def context_of(connection):
    def rows(profile, served=None):
        crime = [{"geography_id": area_id, "name": area_id, "factor_id": "crime", "raw_value": 56, "utility": 70,
                  "unit": "per 1,000", "carrier_geography_id": area_id, "quality": "observed",
                  "source_release_id": OLD_CRIME} for area_id in FIXTURE["order"]]
        return crime + personal_places.place_rows(connection, OLD_RELEASE, repository.match_sources(profile)["places"])

    return tools.ToolContext(reader=EvidenceReader(connect=lambda: connection), load_match_rows=rows,
                             load_zone_lsoas=lambda zones: None)


def renter(**pin):
    """The renter's search: a workplace pin far from any hub, within 45 minutes, a must."""
    return {"market": "rent", "max_budget": 2500, "bedrooms": 1, "regions": ["london"],
            "priorities": [{"factor": "crime", "importance": 3}],
            "places": [{"label": "Office", "latitude": PIN[0], "longitude": PIN[1], "mode": "transit",
                        "max_minutes": 45, "must": True, **pin}]}


def trip(**pin):
    return {"area_id": WALTHAMSTOW, "places": [{"label": "Office", "latitude": PIN[0], "longitude": PIN[1], **pin}]}


class Base(unittest.TestCase):
    env = ALL_FLAGS

    def setUp(self):
        commute.clear_cache()
        personal_places.clear_cache()
        tools.clear_catalogue_cache()
        patcher = mock.patch.dict(os.environ, self.env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.connection = connection_of()
        self.context = context_of(self.connection)

    def rows(self, one):
        return {row["geography_id"]: row for row in personal_places.place_rows(self.connection, OLD_RELEASE, [one])}

    def factor(self, answer, area_id):
        row = next(item for item in answer["value"]["areas"] if item["geographyId"] == area_id)
        return next(item for item in row["factors"] if item["factorId"].startswith("place:"))


@unittest.skipIf(tools is None, "dependencies are not installed")
class RenterAcceptance(Base):
    """Persona: a renter pins a workplace with no hub near it and accepts 45 minutes."""

    def test_any_london_pin_answers_from_the_matrix(self):
        # Expected answers 8 and 9. Today's code answers basis straight-line here.
        fact = commute.commute_fact(self.connection, NETWORK, OLD_RELEASE, WALTHAMSTOW, place(), DAY)
        self.assertEqual(fact["basis"], "area-matrix")
        self.assertEqual((fact["value"], fact["spread"], fact["range"]), (31, [28, 36], [18, 46]))
        self.assertEqual((fact["quality"], fact["routeType"], fact["band"]), ("modelled", "area-matrix", "weekday-am"))
        self.assertEqual(fact["label"], "18-46 min, estimate (route model between areas on TfL timetables)")
        self.assertEqual(fact["source"], commute.ROUTED_SOURCE)
        wide = commute.commute_fact(self.connection, NETWORK, OLD_RELEASE, ST_JAMES,
                                    place((51.5822, -0.0360)), DAY)
        self.assertEqual((wide["value"], wide["spread"], wide["range"]), (118, [90, None], [80, 120]))

    def test_find_areas_gives_routed_minutes_not_a_straight_line(self):
        answer = tools.call_tool("find_areas", self.context, renter())
        factor = self.factor(answer, WALTHAMSTOW)
        self.assertEqual(factor["rawValue"], 31)
        self.assertEqual(factor["fact"]["basis"], "area-matrix")
        self.assertEqual(factor["fact"]["range"], [18, 46])
        self.assertIn(reach.CAVEAT_MODEL, answer["caveats"])
        self.assertIn("route model between areas", factor["label"])

    def test_get_commute_says_the_same_minutes(self):
        answer = tools.call_tool("get_commute", self.context, trip())
        [entry] = answer["value"]
        self.assertEqual(entry["fact"]["value"], 31)
        self.assertEqual(entry["basis"], "area-matrix")
        self.assertEqual(entry["modes"]["transit"]["minutes"], 31)
        self.assertEqual(entry["modes"]["transit"]["range"], [18, 46])
        self.assertEqual(entry["reach"], {"pinLsoaId": CITY, "band": "weekday-am", "km": entry["reach"]["km"], "weak": False,
                                          "matrix": "transit", "matrixVersion": FIXTURE["version"]["weekday-am"]})
        self.assertNotIn("estimate", entry)
        self.assertTrue(entry["modes"]["walk"]["estimate"])
        self.assertTrue(entry["modes"]["car"]["estimate"])
        self.assertIn("between area centres", entry["modes"]["transit"]["fact"]["basis"])
        self.assertIn("weekday", entry["modes"]["transit"]["fact"]["basis"].lower())
        self.assertIn(reach.CAVEAT_MODEL, answer["caveats"])
        self.assertEqual(answer["confidence"], "high")
        self.assertFalse(any("Weekday departures" in caveat for caveat in answer["caveats"]))

    def test_saturday_gives_other_minutes(self):
        answer = tools.call_tool("find_areas", self.context, renter(time_band="saturday"))
        factor = self.factor(answer, WALTHAMSTOW)
        self.assertEqual((factor["rawValue"], factor["fact"]["band"]), (41, "saturday"))
        self.assertTrue(any("under-reports" in caveat for caveat in answer["caveats"]))
        [entry] = tools.call_tool("get_commute", self.context, trip(time_band="saturday"))["value"]
        self.assertEqual((entry["fact"]["value"], entry["reach"]["band"]), (41, "saturday"))
        self.assertIn("saturday", entry["modes"]["transit"]["fact"]["basis"].lower())
        self.assertEqual(tools.call_tool("get_commute", self.context, trip(time_band="saturday"))["confidence"], "low")

    def test_the_flag_off_gives_exactly_todays_answers(self):
        calls = (("find_areas", renter()), ("get_commute", trip()))
        with mock.patch.dict(os.environ, OFF):
            with_rows = [tools.call_tool(name, self.context, args) for name, args in calls]
            self.assertFalse([sql for sql, _ in self.connection.statements if sql.startswith("-- reach:")])
            bare = connection_of()
            bare.reach_rows = None
            today = [tools.call_tool(name, context_of(bare), args) for name, args in calls]
        self.assertEqual(json.dumps(with_rows, sort_keys=True, default=str),
                         json.dumps(today, sort_keys=True, default=str))
        self.assertEqual(with_rows[1]["value"][0]["fact"]["basis"], "straight-line")

    def test_the_flag_off_ignores_a_band_and_says_so(self):
        with mock.patch.dict(os.environ, OFF):
            plain = tools.call_tool("get_commute", self.context, trip())
            banded = tools.call_tool("get_commute", self.context, trip(time_band="saturday"))
            found = tools.call_tool("find_areas", self.context, renter(time_band="saturday"))
        self.assertEqual(banded["value"], plain["value"])
        self.assertEqual(banded["caveats"], plain["caveats"] + [reach.CAVEAT_WITHHELD])
        self.assertIn(reach.CAVEAT_WITHHELD, found["caveats"])

    def test_a_pin_outside_london_gives_todays_answers(self):
        args = {"area_id": WALTHAMSTOW, "places": [{"label": "Bognor", "latitude": 50.78, "longitude": -0.67}]}
        on = tools.call_tool("get_commute", self.context, args)
        with mock.patch.dict(os.environ, OFF):
            off = tools.call_tool("get_commute", self.context, args)
        self.assertEqual(json.dumps(on, sort_keys=True, default=str), json.dumps(off, sort_keys=True, default=str))
        self.assertNotEqual(on["value"][0].get("basis"), "area-matrix")

    def test_a_pin_in_a_london_gap_of_the_matrix_gives_todays_answer(self):
        # Expected answer 12: the point lies in an LSOA the matrix does not hold.
        other = FIXTURE["outsideLondon"]
        self.connection.geometries["lsoa"] = [{"geography_id": other, "geometry": box(PIN[1], PIN[0])}]
        fact = commute.commute_fact(self.connection, NETWORK, OLD_RELEASE, WALTHAMSTOW, place(), DAY)
        self.assertEqual(fact["basis"], "straight-line")

    def test_a_national_rail_only_area_keeps_its_low_confidence(self):
        self.connection.nr_stations = [{"geography_id": LEA_BRIDGE, "name": "Lea Bridge", "modes": ["national-rail"]}]
        args = {**trip(), "area_id": LEA_BRIDGE}
        answer = tools.call_tool("get_commute", self.context, args)
        [entry] = answer["value"]
        self.assertTrue(entry["nationalRailNotModelled"])
        self.assertEqual(answer["confidence"], "low")
        self.assertTrue(any("Lea Bridge is National Rail only" in caveat for caveat in answer["caveats"]))
        self.assertEqual(entry["modes"]["transit"]["label"], commute.NR_ONLY_TRANSIT_LABEL)
        self.assertIn("rail", entry["modes"])
        self.assertEqual(entry["fact"]["basis"], "rail-estimate")  # 13 km of line is quicker than the 48 by bus
        row = self.rows(place())[LEA_BRIDGE]
        self.assertTrue(row["nationalRailNotModelled"])
        self.assertEqual((row["quality"], row.get("basis")), ("fallback", "rail-estimate"))


@unittest.skipIf(tools is None, "dependencies are not installed")
class WhichPinsChange(Base):
    def test_a_hub_pin_keeps_its_morning_answer(self):
        self.connection.commute_hubs = [NEAR_PIN]
        self.connection.hub_minutes = {(WALTHAMSTOW, "near", "transit"): (40, 35, 46)}
        for one in (place(), place(timeBand="weekday-am")):
            commute.clear_cache()
            fact = commute.commute_fact(self.connection, NETWORK, OLD_RELEASE, WALTHAMSTOW, one, DAY)
            self.assertEqual(fact["basis"], "routed")

    def test_a_hub_pin_at_another_band_answers_from_the_matrix(self):
        self.connection.commute_hubs = [NEAR_PIN]
        self.connection.hub_minutes = {(WALTHAMSTOW, "near", "transit"): (40, 35, 46)}
        fact = commute.commute_fact(self.connection, NETWORK, OLD_RELEASE, WALTHAMSTOW, place(timeBand="saturday"), DAY)
        self.assertEqual((fact["basis"], fact["value"], fact["band"]), ("area-matrix", 41, "saturday"))

    def test_walk_cycle_and_car_stay_as_they_are(self):
        for mode in ("walk", "cycle", "car"):
            self.assertIsNone(reach.place_via(self.connection, NETWORK, place(mode=mode)))

    def test_any_of_and_a_flight_stay_as_they_are(self):
        one = place()
        airport = {**one, "target": {**one["target"], "_airport": True}}
        self.assertIsNone(reach.place_via(self.connection, NETWORK, airport))
        either = {**one, "target": {"kind": "any-of", "points": [list(PIN), list(PIN)]}}
        rows = self.rows(either)
        self.assertEqual(rows[WALTHAMSTOW]["fact"]["basis"], "straight-line")
        [entry] = commute.area_commute(self.connection, NETWORK, WALTHAMSTOW, [either], OLD_RELEASE)
        self.assertNotIn("reach", entry)

    def test_an_origin_outside_the_matrix_stays_a_lower_bound(self):
        outside = FIXTURE["outsideLondon"]
        self.connection.area_points.append({"geography_id": outside, "name": outside, "lon": -0.67, "lat": 50.78,
                                            "station_walk": 6.0})
        row = self.rows(place())[outside]
        self.assertTrue(row["lowerBound"])
        self.assertEqual(row["quality"], "fallback")

    def test_the_matrix_not_loaded_gives_todays_answer(self):
        self.connection.reach_rows = None
        self.assertIsNone(reach.place_via(self.connection, NETWORK, place()))
        fact = commute.commute_fact(self.connection, NETWORK, OLD_RELEASE, WALTHAMSTOW, place(), DAY)
        self.assertEqual(fact["basis"], "straight-line")

    def test_a_normal_bands_gap_is_capped_out_of_reach(self):
        # Expected answer 10.
        row = self.rows(place((51.5771, -0.0197)))[LEA_BRIDGE]
        self.assertEqual((row.get("capped"), row["raw_value"]), (True, commute.MATRIX_CAP_MINUTES))
        self.assertIsNone(row["fact"])

    def test_a_weak_bands_gap_is_a_lower_bound_never_capped(self):
        # Expected answer 11.
        one = place((51.5771, -0.0197), timeBand="saturday")
        row = self.rows(one)[LEA_BRIDGE]
        self.assertTrue(row["lowerBound"])
        self.assertNotIn("capped", row)
        notes = reach.caveats(self.connection, NETWORK, [one])
        self.assertTrue(any("under-reports" in note and "no trip here may still have one" in note for note in notes))

    def test_a_weak_bands_gap_in_get_commute_is_the_straight_line(self):
        one = place((51.5771, -0.0197), timeBand="saturday")
        [entry] = commute.area_commute(self.connection, NETWORK, LEA_BRIDGE, [one], OLD_RELEASE)
        self.assertTrue(entry["estimate"])
        self.assertEqual(entry["fact"]["basis"], "straight-line")
        self.assertFalse(entry["modes"]["transit"].get("capped"))

    def test_a_normal_bands_gap_in_get_commute_is_capped(self):
        [entry] = commute.area_commute(self.connection, NETWORK, LEA_BRIDGE, [place((51.5771, -0.0197))], OLD_RELEASE)
        self.assertEqual({key: value for key, value in entry["modes"]["transit"].items()},
                         {"minutes": None, "range": None, "capped": True, "capMinutes": 120})
        self.assertIsNone(entry["fact"])
        self.assertEqual(entry["basis"], "area-matrix")

    def test_the_weak_flag_off_ignores_a_weak_band(self):
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_REACH_WEAK_BANDS": "0"}):
            one = place(timeBand="saturday")
            fact = commute.commute_fact(self.connection, NETWORK, OLD_RELEASE, WALTHAMSTOW, one, DAY)
            self.assertEqual((fact["band"], fact["value"]), ("weekday-am", 31))
            self.assertIn(reach.CAVEAT_WITHHELD, reach.caveats(self.connection, NETWORK, [one]))

    def test_a_band_not_loaded_falls_back_and_says_so(self):
        one = place(timeBand="weekday-pm")
        fact = commute.commute_fact(self.connection, NETWORK, OLD_RELEASE, WALTHAMSTOW, one, DAY)
        self.assertEqual((fact["band"], fact["value"]), ("weekday-am", 31))
        self.assertIn(reach.CAVEAT_NOT_LOADED, reach.caveats(self.connection, NETWORK, [one]))

    def test_a_far_pin_is_named(self):
        # A pin inside the area's box, over 1 km from its point.
        self.connection.geometries["lsoa"] = [{"geography_id": CITY, "geometry": box(-0.0964, 51.5181, 0.03)}]
        one = place((51.5340, -0.0964))
        via = reach.place_via(self.connection, NETWORK, one)
        self.assertGreater(via["km"], 1)
        self.assertEqual(via["lastLegMinutes"], 0)
        self.assertTrue(any(f"{via['km']} km" in note for note in reach.caveats(self.connection, NETWORK, [one])))

    def test_no_walk_is_added_to_the_pin(self):
        via = reach.place_via(self.connection, NETWORK, place())
        self.assertEqual((via["kind"], via["id"], via["band"], via["weak"]), ("area-matrix", CITY, "weekday-am", False))
        self.assertEqual(via["cells"][WALTHAMSTOW], (28, 31, 36))
        minutes, _ = commute.routed_minutes(self.connection, NETWORK, place())
        self.assertEqual(minutes[WALTHAMSTOW], 31)

    def test_the_check_goes_to_the_pins_area_at_the_bands_time_on_a_matching_day(self):
        tuesday = live_tfl.journey_date(DAY)
        fact = commute.commute_fact(self.connection, NETWORK, OLD_RELEASE, WALTHAMSTOW, place(), DAY)
        self.assertIn("/to/51.51810,-0.09640?", fact["verifyUrl"])
        self.assertIn(f"date={tuesday:%Y%m%d}&time=0830", fact["verifyUrl"])
        self.assertNotIn(f"{PIN[0]:.5f}", fact["verifyUrl"] + fact["planUrl"])
        saturday = commute.commute_fact(self.connection, NETWORK, OLD_RELEASE, WALTHAMSTOW,
                                        place(timeBand="saturday"), DAY)
        self.assertIn("date=20261114&time=1130", saturday["verifyUrl"])
        self.assertIn("Date=20261114&Time=1130", saturday["planUrl"])

    def test_no_live_check_for_another_band(self):
        self.assertIsNone(commute.live_pair(self.connection, NETWORK, OLD_RELEASE, WALTHAMSTOW,
                                            place(timeBand="saturday"), DAY))
        self.assertIsNone(commute.live_pair(self.connection, NETWORK, OLD_RELEASE, WALTHAMSTOW, place(), DAY))

    def test_a_limit_is_judged_on_the_range(self):
        answer = tools.call_tool("find_areas", self.context, renter())
        factor = self.factor(answer, WALTHAMSTOW)
        self.assertEqual(factor["mustStatus"], "unknown")  # the slow end, 46, is past the 45-minute limit
        tight = tools.call_tool("find_areas", self.context, renter(max_minutes=50))
        self.assertEqual(self.factor(tight, WALTHAMSTOW)["mustStatus"], "met")


@unittest.skipIf(tools is None, "dependencies are not installed")
class AllTransport(Base):
    """CLOSE_KNIT_REACH_ALL_TRANSPORT and CLOSE_KNIT_REACH_STREET_MODES, loaded (docs/reach-map.md section 11)."""

    env = EVERY_FLAG

    def setUp(self):
        super().setUp()
        self.connection.reach_rows = {**self.connection.reach_rows,
                                      **matrix_rows("transit-all", "weekday-am", "all-am", 3),
                                      **matrix_rows("transit-all", "saturday", "all-sat", 2),
                                      **matrix_rows("walk", "any", "walk-1", 0)}

    def test_transit_reads_the_all_transport_matrix(self):
        fact = commute.commute_fact(self.connection, NETWORK, OLD_RELEASE, WALTHAMSTOW, place(), DAY)
        self.assertEqual(fact["value"], 28)
        self.assertIn("published timetables", fact["label"])
        self.assertIn("National Rail", fact["source"])

    def test_a_hub_pin_answers_from_the_matrix_too(self):
        self.connection.commute_hubs = [NEAR_PIN]
        self.connection.hub_minutes = {(WALTHAMSTOW, "near", "transit"): (40, 35, 46)}
        fact = commute.commute_fact(self.connection, NETWORK, OLD_RELEASE, WALTHAMSTOW, place(), DAY)
        self.assertEqual((fact["basis"], fact["value"]), ("area-matrix", 28))

    def test_a_national_rail_only_area_is_routed_not_estimated(self):
        self.connection.nr_stations = [{"geography_id": LEA_BRIDGE, "name": "Lea Bridge", "modes": ["national-rail"]}]
        fact = commute.commute_fact(self.connection, NETWORK, OLD_RELEASE, LEA_BRIDGE, place(), DAY)
        self.assertEqual((fact["basis"], fact["value"]), ("area-matrix", 45))
        row = self.rows(place())[LEA_BRIDGE]
        self.assertNotIn("nationalRailNotModelled", row)
        answer = tools.call_tool("get_commute", self.context, {**trip(), "area_id": LEA_BRIDGE})
        self.assertNotIn("rail", answer["value"][0]["modes"])
        self.assertIn(reach.CAVEAT_MODEL_ALL, answer["caveats"])
        self.assertNotIn(reach.CAVEAT_MODEL, answer["caveats"])

    def test_saturday_is_not_weak_on_all_transport(self):
        via = reach.place_via(self.connection, NETWORK, place(timeBand="saturday"))
        self.assertEqual((via["matrix"], via["weak"]), ("transit-all", False))

    def test_late_evening_stays_weak_with_its_own_reason(self):
        self.assertTrue(reach.is_weak("late-evening", reach.TRANSIT_ALL))
        self.assertIn("after midnight", reach.caveat_weak("late-evening", reach.TRANSIT_ALL))

    def test_a_walk_with_no_hub_reads_the_matrix(self):
        fact = commute.commute_fact(self.connection, NETWORK, OLD_RELEASE, WALTHAMSTOW, place(mode="walk"), DAY)
        self.assertEqual((fact["basis"], fact["value"], fact["routeType"]), ("area-matrix", 31, "walk"))
        self.assertNotIn("spread", fact)
        self.assertIn("on streets", fact["label"])
        answer = tools.call_tool("get_commute", self.context, trip(mode="walk"))
        self.assertEqual(answer["value"][0]["modes"]["walk"]["minutes"], 31)
        self.assertNotIn("estimate", answer["value"][0]["modes"]["walk"])
        self.assertIn(reach.CAVEAT_STREET["walk"], answer["caveats"])

    def test_find_areas_names_the_matrix_it_read(self):
        # Real-stack run of 2026-11-07: find_areas said "on TfL timetables" for all-transport and street minutes.
        factor = self.factor(tools.call_tool("find_areas", self.context, renter()), WALTHAMSTOW)
        self.assertIn("between areas on published timetables", factor["label"])
        answer = tools.call_tool("find_areas", self.context, renter(mode="walk"))
        factor = self.factor(answer, WALTHAMSTOW)
        self.assertEqual(factor["rawValue"], 31)
        self.assertIn("between areas on streets", factor["label"])
        self.assertFalse([line for line in answer["caveats"] if "straight-line estimates" in line])

    def test_get_commute_says_rail_is_in_and_names_the_matrix(self):
        # Real-stack run of 2026-11-07: get_commute still said National Rail was missing and "on TfL timetables".
        self.connection.nr_stations = [{"geography_id": LEA_BRIDGE, "name": "Lea Bridge", "modes": ["national-rail"]}]
        answer = tools.call_tool("get_commute", self.context, {**trip(), "area_id": LEA_BRIDGE})
        entry = answer["value"][0]
        self.assertIn("National Rail", entry["modes"]["transit"]["fact"]["source"])
        self.assertNotIn("nationalRailNotModelled", entry)
        self.assertFalse([line for line in answer["caveats"] if "National Rail is not" in line
                          or "not in the timetable data" in line])
        walk = tools.call_tool("get_commute", self.context, trip(mode="walk"))["value"][0]["modes"]["walk"]["fact"]
        self.assertIn("OpenStreetMap", walk["source"])

    def test_a_street_mode_not_loaded_stays_as_it_is(self):
        self.assertIsNone(reach.place_via(self.connection, NETWORK, place(mode="cycle")))

    def test_a_walk_near_a_hub_keeps_the_hub(self):
        self.connection.commute_hubs = [NEAR_PIN]
        self.assertIsNone(reach.place_via(self.connection, NETWORK, place(mode="walk")))

    def test_the_flags_off_serve_todays_matrix_and_no_walk(self):
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_REACH_ALL_TRANSPORT": "0", "CLOSE_KNIT_REACH_STREET_MODES": "0"}):
            commute.clear_cache()
            via = reach.place_via(self.connection, NETWORK, place())
            self.assertEqual((via["matrix"], via["matrixVersion"]), ("transit", FIXTURE["version"]["weekday-am"]))
            self.assertIsNone(reach.place_via(self.connection, NETWORK, place(mode="walk")))


@unittest.skipIf(tools is None, "dependencies are not installed")
class Input(Base):
    def test_a_place_carries_its_band_only_when_set(self):
        unset = home_search._place(home_search.PlaceInput(label="Office", latitude=51.5, longitude=-0.1), set())
        self.assertNotIn("timeBand", unset)
        banded = home_search._place(home_search.PlaceInput(label="Office", latitude=51.5, longitude=-0.1,
                                                           time_band="saturday"), set())
        self.assertEqual(banded["timeBand"], "saturday")

    def test_tools_list_leaves_the_band_out_while_the_flag_is_off(self):
        on = TOOLS["find_areas"].input_model.model_json_schema()
        self.assertIn("time_band", on["$defs"]["PlaceInput"]["properties"])
        with mock.patch.dict(os.environ, OFF):
            off = TOOLS["find_areas"].input_model.model_json_schema()
            commute_off = TOOLS["get_commute"].input_model.model_json_schema()
        self.assertNotIn("time_band", off["$defs"]["PlaceInput"]["properties"])
        self.assertNotIn("time_band", commute_off["$defs"]["PlaceInput"]["properties"])
        stripped = copy.deepcopy(on)
        del stripped["$defs"]["PlaceInput"]["properties"]["time_band"]
        self.assertEqual(stripped, off)

    def test_the_band_stays_out_on_a_public_call_in_the_preview(self):
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_ACCESS": "private", "CLOSE_KNIT_REACH_MAP": "1"}):
            schema = TOOLS["find_areas"].input_model.model_json_schema()
        self.assertNotIn("time_band", schema["$defs"]["PlaceInput"]["properties"])

    def test_a_wrong_band_is_refused(self):
        with self.assertRaises(tools.InvalidToolArguments):
            tools.call_tool("get_commute", self.context, trip(time_band="sunday"))

    def test_the_same_call_with_another_band_gets_another_key(self):
        model = TOOLS["find_areas"].input_model
        keys = {answer_cache.call_key("find_areas", model.model_validate(renter(**band)), "rel")
                for band in ({}, {"time_band": "saturday"}, {"time_band": "weekday-pm"})}
        self.assertEqual(len(keys), 3)

    def test_rest_commute_takes_no_band(self):
        from fastapi.testclient import TestClient
        import area_api.app as app_module
        previous = app_module._reader
        app_module._reader = EvidenceReader(connect=lambda: self.connection)
        self.addCleanup(setattr, app_module, "_reader", previous)
        client = TestClient(app_module.app)
        body = {"areaId": WALTHAMSTOW, "places": [place()]}
        plain = client.post("/api/v1/commute", json=body).json()
        band = client.post("/api/v1/commute", json={**body, "places": [place(timeBand="saturday")]}).json()
        self.assertEqual(band, plain)

    def test_a_flag_change_is_part_of_the_card(self):
        from area_api import discovery
        with mock.patch.dict(os.environ, OFF):
            off = discovery._card_flags()
        self.assertNotEqual(off, discovery._card_flags())


@unittest.skipIf(tools is None, "dependencies are not installed")
class Words(Base):
    def test_the_time_band_hint_reads_places_as_the_server_passes_them(self):
        """An MCP call hands also_available PlaceInput models, not dicts."""
        from area_api import also_available
        from area_api.home_search import PlaceInput
        pin = PlaceInput(label="Office", latitude=51.5, longitude=-0.2, mode="transit", max_minutes=45)
        with_band = PlaceInput(label="Office", latitude=51.5, longitude=-0.2, mode="transit", max_minutes=45,
                               time_band="weekday-day")
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_REACH_MAP": "1"}):
            self.assertTrue(any("time_band" in fact for fact in also_available.facts("find_areas", {"places": [pin]})))
            self.assertFalse(any("time_band" in fact for fact in also_available.facts("find_areas", {"places": [with_band]})))

    def test_the_words_change_only_with_the_flag_on(self):
        from area_api import also_available, guidance, scope
        on = guidance.instructions(True, scope.LONDON)
        on_facts = also_available.facts("find_areas", renter())
        with mock.patch.dict(os.environ, OFF):
            off = guidance.instructions(True, scope.LONDON)
            off_facts = also_available.facts("find_areas", renter())
        self.assertIn("time_band", on)
        self.assertNotIn("time_band", off)
        self.assertTrue(any("time_band" in fact for fact in on_facts))
        self.assertFalse(any("time_band" in fact for fact in off_facts))
