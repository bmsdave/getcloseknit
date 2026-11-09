"""Door-to-door minutes from the routing release: places near a hub are routed through it
(hub minutes + a walk), feed the match as observed evidence, and show per mode for an area."""
import datetime
import os
import unittest
from unittest import mock

from tests.test_production_evidence import OLD_RELEASE, seed_production_fixture

try:
    from fastapi.testclient import TestClient

    import area_api.app as app_module
    from area_api import commute, home_search, personal_places
    from area_api.evidence import EvidenceReader
except ImportError:  # pragma: no cover - dependency-free environments
    TestClient = None

NETWORK = {"id": "net-test", "timetable_source_release_id": "src-tfl-timetables-test"}
KINGS_CROSS = {"id": "kings-cross", "name": "King's Cross St Pancras", "station_id": "osm:n1",
               "latitude": 51.5306, "longitude": -0.1239}
OFFICE = {"id": "office", "label": "Office", "target": {"kind": "point", "latitude": 51.5353, "longitude": -0.1246},
          "mode": "transit", "targetMinutes": 30, "weight": 5, "must": True}
DAY = datetime.date(2026, 10, 29)  # live_tfl.journey_date of a Tuesday
FARAWAY = {**OFFICE, "id": "far", "label": "Far", "target": {"kind": "point", "latitude": 51.40, "longitude": 0.10}}


def _connection():
    connection = seed_production_fixture()
    connection.network = NETWORK
    connection.commute_hubs = [KINGS_CROSS]
    connection.hub_minutes = {("uk:lsoa:E01000004", "kings-cross", "transit"): (21, 17, 26),
                              ("uk:lsoa:E01000004", "kings-cross", "cycle"): (24, 24, 24),
                              ("uk:lsoa:E01000004", "kings-cross", "car"): (30, 19, 30),
                              ("uk:lsoa:E01000005", "kings-cross", "transit"): (35, 30, 41)}
    msoa = connection.geographies["uk:lsoa:E01000004"]["parent_id"]
    connection.itineraries = {(msoa, "kings-cross"): [
        {"option": 1, "total_minutes": 20, "transfers": 0, "walking_minutes": 6,
         "legs": [{"mode": "subway", "line": "Victoria", "from": "Walthamstow Central", "to": "King's Cross St. Pancras",
                   "minutes": 14, "waitMinutes": 2}]}]}
    connection.street_routes = {(msoa, "kings-cross"): [
        {"mode": "cycle", "km": 9.4, "coordinates": [[-0.02, 51.58], [-0.1239, 51.5306]]}]}
    return connection


@unittest.skipIf(TestClient is None, "dependencies are not installed")
class CommuteTests(unittest.TestCase):
    def setUp(self):
        commute.clear_cache()
        personal_places.clear_cache()

    def test_places_snap_to_a_hub_within_reach(self):
        hub, km = commute.nearest_hub([KINGS_CROSS], 51.5353, -0.1246)
        self.assertEqual(hub["id"], "kings-cross")
        self.assertLess(km, 1)
        self.assertIsNone(commute.nearest_hub([KINGS_CROSS], 51.40, 0.10))

    def test_area_commute_by_mode_through_the_hub(self):
        connection = _connection()
        out = commute.area_commute(connection, NETWORK, "uk:lsoa:E01000004", [OFFICE, FARAWAY])
        office, far = out
        walk = round(commute.last_leg_minutes(commute.nearest_hub([KINGS_CROSS], 51.5353, -0.1246)[1]))
        self.assertEqual(office["hub"], {"id": "kings-cross", "name": "King's Cross St Pancras", "walkFromHubMinutes": walk,
                                         "location": [KINGS_CROSS["longitude"], KINGS_CROSS["latitude"]]})
        self.assertEqual(office["modes"]["transit"]["minutes"], 21 + walk)
        ride = commute.last_leg_minutes(commute.nearest_hub([KINGS_CROSS], 51.5353, -0.1246)[1], "cycle")
        self.assertLess(ride, walk)  # riders and drivers go on to the door instead of walking from the station
        self.assertEqual(office["modes"]["cycle"]["minutes"], round(24 + ride))
        self.assertEqual(office["modes"]["car"]["range"], [round(19 + ride), round(30 + ride)])
        self.assertNotIn("walk", office["modes"])
        self.assertEqual(office["routes"][0]["legs"][0]["line"], "Victoria")
        self.assertEqual(far["routes"], [])
        self.assertEqual(office["paths"]["cycle"]["coordinates"][-1], [-0.1239, 51.5306])
        self.assertEqual(office["hub"]["location"], [KINGS_CROSS["longitude"], KINGS_CROSS["latitude"]])
        self.assertEqual(far["paths"], {})
        self.assertEqual((far["hub"], far["modes"]), (None, {}))

    def test_a_place_with_no_hub_says_the_minutes_my_match_scores(self):
        # v4.5 (round 2 #44): the area page said "No time yet" while the My match row said 12′ for the same place.
        connection = _connection()
        far = commute.area_commute(connection, NETWORK, "uk:lsoa:E01000004", [FARAWAY], OLD_RELEASE)[0]
        scored = {row["geography_id"]: row for row in personal_places.place_rows(connection, OLD_RELEASE, [FARAWAY])}
        match = scored["uk:lsoa:E01000004"]
        self.assertEqual(match["quality"], "fallback")
        self.assertIsNone(far["hub"])
        self.assertTrue(far["estimate"])
        # The list shows Math.round of the match's tenths: the page says the same whole minutes.
        self.assertEqual(far["modes"]["transit"]["minutes"], int(match["raw_value"] + 0.5))
        self.assertEqual(set(far["modes"]), {"transit", "walk", "cycle", "car"})
        self.assertEqual((commute.whole_minutes(12.5), round(12.5)), (13, 12))  # half up, as Math.round; not Python's
        reader = EvidenceReader(connect=lambda: connection)
        payload = reader.get_commute("uk:lsoa:E01000004", [OFFICE, FARAWAY])
        self.assertEqual([place.get("estimate", False) for place in payload["places"]], [False, True])

    def test_routed_places_are_observed_evidence_for_the_match(self):
        connection = _connection()
        connection.execute("-- evidence:active-release\nSELECT 1")
        rows = personal_places.place_rows(connection, OLD_RELEASE, [OFFICE])
        routed = {row["geography_id"]: row for row in rows}
        self.assertEqual(routed["uk:lsoa:E01000004"]["quality"], "observed")
        self.assertEqual(routed["uk:lsoa:E01000004"]["source_release_id"], "src-tfl-timetables-test")
        self.assertGreater(routed["uk:lsoa:E01000005"]["raw_value"], routed["uk:lsoa:E01000004"]["raw_value"])

    def test_areas_the_hub_does_not_reach_are_out_rather_than_unknown(self):
        # England: King's Cross's matrix holds London's areas only. A Manchester area got no row and ranked on
        # its other criteria; over two hours (matrix-capped or physically too far) is now out, whatever the target.
        from area_api import match_model
        connection = _connection()
        connection.execute("-- evidence:active-release\nSELECT 1")
        connection.hub_minutes[("uk:lsoa:E01000005", "kings-cross", "transit")] = (None, None, None)
        connection.area_points = [
            {"geography_id": "uk:lsoa:E01000004", "name": "Routed", "lon": -0.02, "lat": 51.58, "station_walk": None},
            {"geography_id": "uk:lsoa:E01000005", "name": "Capped", "lon": 0.3, "lat": 51.7, "station_walk": None},
            {"geography_id": "uk:lsoa:E01005000", "name": "Manchester", "lon": -2.24, "lat": 53.48, "station_walk": None},
            {"geography_id": "uk:lsoa:E01016000", "name": "Reading", "lon": -0.97, "lat": 51.45, "station_walk": None}]
        place = {**OFFICE, "must": False, "softMinutes": 60}
        rows = {row["geography_id"]: row for row in personal_places.place_rows(connection, OLD_RELEASE, [place])}
        self.assertTrue(rows["uk:lsoa:E01000005"]["capped"])
        self.assertTrue(rows["uk:lsoa:E01005000"]["lowerBound"])
        profile = {"schemaVersion": "preference-profile.v2", "market": "buy", "criteria": [
            {"kind": "place", **{key: place[key] for key in ("id", "label", "target", "mode", "targetMinutes", "softMinutes", "must")}}]}
        fits = {result["geographyId"]: next((c["fit"] for c in result["components"]), None)
                for result in match_model.score_pack(profile, rows.values())["values"]}
        self.assertEqual(fits["uk:lsoa:E01000004"], 1.0)
        self.assertEqual(fits["uk:lsoa:E01000005"], 0.0)  # over the 120-minute cap: out, not unknown
        self.assertEqual(fits["uk:lsoa:E01005000"], 0.0)  # 260 km: no train makes it within the soft edge
        self.assertIsNone(fits["uk:lsoa:E01016000"])  # 60 km: a train might, so unknown until routed

    def test_reader_and_http_route(self):
        connection = _connection()
        reader = EvidenceReader(connect=lambda: connection)
        payload = reader.get_commute("uk:lsoa:E01000004", [OFFICE])
        self.assertEqual(payload["schemaVersion"], "area-commute.v1")
        self.assertEqual(payload["places"][0]["modes"]["transit"]["range"][0] < payload["places"][0]["modes"]["transit"]["range"][1], True)

        previous = app_module._reader
        app_module._reader = reader
        try:
            client = TestClient(app_module.app)
            ok = client.post("/api/v1/commute", json={"areaId": "uk:lsoa:E01000004", "places": [OFFICE]})
            self.assertEqual(ok.status_code, 200, ok.text)
            self.assertIn("no-store", ok.headers["cache-control"])
            bad = client.post("/api/v1/commute", json={"areaId": "uk:lsoa:E01000004", "places": [{**OFFICE, "mode": "fly"}]})
            self.assertEqual(bad.status_code, 400)
        finally:
            app_module._reader = previous

    def test_find_areas_says_where_place_minutes_come_from(self):
        routed = home_search._place_caveats([{"factorId": "place:office", "quality": "observed"}])
        self.assertIn("TfL Open Data", routed[0])
        both = home_search._place_caveats([{"factorId": "place:office", "quality": "observed"},
                                           {"factorId": "place:gym", "quality": "fallback"},
                                           {"factorId": "crime", "quality": "fallback"}])
        self.assertEqual(len(both), 2)
        self.assertEqual(home_search._place_caveats([{"factorId": "crime", "quality": "observed"}]), [])

    def test_kinds_of_place_name_the_nearest_and_what_is_close_instead(self):
        connection = seed_production_fixture()
        connection.area_amenities = [
            {"name": "Corner Grocer", "brand": None, "sport": None, "metres": 300.0},
            {"name": "Tesco Express", "brand": "Tesco Express", "sport": None, "metres": 650.0},
            {"name": "M&S Simply Food", "brand": "M&S Simply Food", "sport": None, "metres": 1600.0},
        ]
        place = {"id": "ms", "label": "An M&S", "target": {"kind": "category", "category": "supermarket", "brand": "M&S"},
                 "mode": "walk", "targetMinutes": 10, "weight": 3, "must": False}
        [entry] = commute.local_places(connection, "rel", "uk:lsoa:E01000004", [place])
        self.assertEqual(entry["nearest"], {"name": "M&S Simply Food", "metres": 1600})
        self.assertEqual(entry["modes"]["walk"]["minutes"], round(personal_places.estimate_minutes(1.6, "walk")))
        self.assertEqual([alt["label"] for alt in entry["alternatives"]], ["Any supermarket", "Tesco"])

        observation = lambda value: [{"measure": "Grade 5+ in English and maths (%)", "value": value, "cohortSize": 120,
                                      "suppressed": False, "academicYear": "2024/25"}]
        connection.school_observations = [{"urn": "1", "observations": observation(91)}, {"urn": "2", "observations": observation(60)},
                                          {"urn": "3", "observations": observation(88)}]
        connection.area_school_rows = [{"urn": "2", "name": "Middling", "metres": 200.0}, {"urn": "3", "name": "Second", "metres": 900.0},
                                       {"urn": "1", "name": "Best", "metres": 1500.0}]
        school = {**place, "id": "school", "label": "Top-2 secondary", "target": {"kind": "school", "phase": "secondary", "top": 2}}
        [entry] = commute.local_places(connection, "rel", "uk:lsoa:E01000004", [school])
        self.assertEqual(entry["nearest"], {"name": "Second", "metres": 900, "rank": 2})
        self.assertEqual(entry["alternatives"], [{"label": "#1 Best", "metres": 1500}])

    def test_a_park_names_the_nearest_park_for_local_places(self):
        connection = seed_production_fixture()
        connection.area_parks = [{"name": "Highbury Fields", "metres": 420.4}]
        connection.area_green_spaces = [{"name": "Holly Grove Shrubbery", "metres": 90.0}]
        park = {"id": "park", "label": "Park", "target": {"kind": "category", "category": "park"},
                "mode": "walk", "targetMinutes": 10, "weight": 2, "must": False}
        [entry] = commute.local_places(connection, "rel", "uk:lsoa:E01000004", [park])
        self.assertEqual((entry["placeId"], entry["nearest"], entry["alternatives"]),
                         ("park", {"name": "Highbury Fields", "metres": 420}, []))
        self.assertEqual(entry["nearestGreenSpace"], {"name": "Holly Grove Shrubbery", "metres": 90})
        [(sql, params)] = [s for s in connection.statements if s[0].startswith("-- evidence:commute-area-park")]
        self.assertEqual(params[1:], (["park", "common", "nature-reserve"], 2.0))  # m6/m7: a real park, 2 ha+
        self.assertEqual(entry["modes"]["walk"]["minutes"], round(personal_places.estimate_minutes(0.4204, "walk")))
        connection.area_parks = []
        self.assertEqual(commute.local_places(connection, "rel", "uk:lsoa:E01000004", [park]), [])

    def test_no_routing_release_means_no_times_not_an_error(self):
        connection = seed_production_fixture()
        payload = EvidenceReader(connect=lambda: connection).get_commute("uk:lsoa:E01000004", [OFFICE])
        self.assertEqual((payload["network"], payload["places"]), (None, []))

    def test_national_rail_only_area_is_flagged_with_a_named_caveat(self):
        # #210: the timetable router models TfL services only; an area whose stations
        # within ~15 min walk are National Rail only must not report high confidence.
        connection = _connection()
        connection.nr_stations = [{"geography_id": "uk:lsoa:E01000004", "name": "East Croydon",
                                   "modes": ["national-rail"]}]
        payload = EvidenceReader(connect=lambda: connection).get_commute("uk:lsoa:E01000004", [OFFICE])
        self.assertTrue(payload["nationalRailNotModelled"])
        self.assertTrue(payload["places"][0]["nationalRailNotModelled"])
        self.assertTrue(any("East Croydon" in caveat and "National Rail" in caveat
                            for caveat in payload["caveats"]))

    def test_national_rail_only_commute_confidence_is_low(self):
        self.assertEqual(home_search.commute_confidence({"network": NETWORK, "nationalRailNotModelled": True}), "low")
        self.assertEqual(home_search.commute_confidence({"network": NETWORK}), "high")
        self.assertEqual(home_search.commute_confidence({"network": None}), "none")

    def test_transit_slower_than_cycle_flags_a_far_hub(self):
        # Sanity flag (#210): a hub over 10 km from the area whose transit minutes read
        # slower than cycling is implausible (the timetable misses the fast service).
        connection = _connection()
        connection.area_points = [{"geography_id": "uk:lsoa:E01000004", "name": "n", "lon": -0.30, "lat": 51.60,
                                   "station_walk": None}]
        [entry] = commute.area_commute(connection, NETWORK, "uk:lsoa:E01000004", [OFFICE])
        self.assertGreater(entry["modes"]["transit"]["minutes"], entry["modes"]["cycle"]["minutes"])
        self.assertTrue(entry["transitSlowerThanCycle"])

    def test_national_rail_only_area_is_judged_on_its_rail_estimate_under_a_must_place(self):
        # B1 (persona run 2026-10-30): an NR-only area under a must was "unknown" and kept at 84 minutes for a 35
        # limit. Now the quicker of its TfL minutes and the rail estimate is scored: kept with verified false when
        # the estimate fits, out when it does not.
        from area_api import match_model

        connection = _connection()
        connection.nr_stations = [{"geography_id": "uk:lsoa:E01000004", "name": "East Croydon",
                                   "modes": ["national-rail"]}]
        connection.area_points = [{"geography_id": "uk:lsoa:E01000004", "name": "n", "lon": -0.1246,
                                   "lat": 51.5353 - 10 / 111.19493, "station_walk": 6.0},
                                  {"geography_id": "uk:lsoa:E01000005", "name": "m", "lon": -0.12, "lat": 51.53,
                                   "station_walk": 6.0}]
        connection.hub_minutes[("uk:lsoa:E01000004", "kings-cross", "transit")] = (84, 70, 95)
        connection.hub_minutes[("uk:lsoa:E01000004", "kings-cross", "cycle")] = (50, 45, 55)
        connection.execute("-- evidence:active-release\nSELECT 1")
        rows = {row["geography_id"]: row for row in personal_places.place_rows(connection, OLD_RELEASE, [OFFICE])}
        flagged = rows["uk:lsoa:E01000004"]
        rail = personal_places.rail_estimate_minutes(10.0, 6.0)  # 6 walk + 5 wait + 10 km x 1.25 at 40 km/h
        self.assertAlmostEqual(rail, 29.75)
        self.assertAlmostEqual(flagged["raw_value"], rail, delta=0.1)
        self.assertEqual((flagged["quality"], flagged["basis"], flagged["nationalRailEstimate"],
                          flagged["nationalRailNotModelled"]), ("fallback", "rail-estimate", True, True))
        self.assertEqual(rows["uk:lsoa:E01000005"]["quality"], "observed")

        def result(limit):
            profile = {"schemaVersion": "preference-profile.v2", "market": "buy", "targetBudget": 500_000,
                       "maximumBudget": 650_000, "bedrooms": 2,
                       "criteria": [{"kind": "place", "id": "office", "label": "Office", "target": OFFICE["target"],
                                     "mode": "transit", "targetMinutes": limit, "weight": 5, "must": True}]}
            pack = match_model.score_pack(profile, list(rows.values()))
            return next(item for item in pack["values"] if item["geographyId"] == "uk:lsoa:E01000004")

        kept = result(35)
        component = next(item for item in kept["components"] if item["factorId"] == "place:office")
        self.assertFalse(kept["excluded"])
        self.assertEqual((component["verified"], component["nationalRailEstimate"], component["basis"]),
                         (False, True, "rail-estimate"))
        self.assertEqual(result(25)["unmetLimits"], ["place:office:outside"])

        # get_commute shows the same estimate as its own rail mode.
        [entry] = commute.area_commute(connection, NETWORK, "uk:lsoa:E01000004", [OFFICE], OLD_RELEASE)
        rail = entry["modes"]["rail"]
        self.assertEqual((rail["minutes"], rail["range"][1], rail["estimate"]), (30, 30, True))
        self.assertLess(rail["range"][0], 30)  # round 2: a fast train is the quick end, never one exact figure
        self.assertAlmostEqual(sum(value for key, value in rail["breakdown"].items() if key != "changes"), 30, delta=0.5)
        self.assertIsNone(rail["breakdown"]["changes"])  # round 3 row 3: an estimate cannot know the changes
        self.assertEqual(entry["modes"]["transit"]["minutes"], 84 + entry["hub"]["walkFromHubMinutes"])

        # A cycle (or walk, car) place is routed as it is: the train is not one of its minutes.
        cycle = {**OFFICE, "mode": "cycle"}
        [cycled] = [row for row in personal_places.place_rows(connection, OLD_RELEASE, [cycle])
                    if row["geography_id"] == "uk:lsoa:E01000004"]
        self.assertEqual(cycled["quality"], "observed")
        self.assertNotIn("basis", cycled)
        self.assertGreater(cycled["raw_value"], 50)

    def test_find_areas_carries_the_national_rail_caveat(self):
        caveats = home_search._place_caveats([{"factorId": "place:office", "quality": "observed",
                                               "nationalRailNotModelled": True}])
        self.assertTrue(any("National Rail" in caveat for caveat in caveats))
        plain = home_search._place_caveats([{"factorId": "place:office", "quality": "observed"}])
        self.assertFalse(any("National Rail" in caveat for caveat in plain))

    def test_mode_over_the_matrix_cap_is_kept_as_capped_not_dropped(self):
        # #223: R5 stops at 120 minutes; over-cap pairs are stored unreachable (median null). The mode
        # stays, marked capped, routes over the cap are not listed, and the caveat names the cap.
        connection = _connection()
        connection.hub_minutes[("uk:lsoa:E01000004", "kings-cross", "transit")] = (None, None, None)
        connection.hub_minutes[("uk:lsoa:E01000004", "kings-cross", "walk")] = (None, None, None)
        msoa = connection.geographies["uk:lsoa:E01000004"]["parent_id"]
        connection.itineraries[(msoa, "kings-cross")] = [
            {"option": 1, "total_minutes": 142, "transfers": 3, "walking_minutes": 12, "legs": []},
            {"option": 2, "total_minutes": 120, "transfers": 2, "walking_minutes": 9, "legs": []}]
        payload = EvidenceReader(connect=lambda: connection).get_commute("uk:lsoa:E01000004", [OFFICE])
        [entry] = payload["places"]
        for mode in ("transit", "walk"):
            self.assertEqual({key: value for key, value in entry["modes"][mode].items() if key != "confidence"},
                             {"minutes": None, "range": None, "capped": True, "capMinutes": 120})
        self.assertIn("cycle", entry["modes"])
        walk = entry["hub"]["walkFromHubMinutes"]  # round 3 row 17: the route walks on from the hub
        self.assertEqual([route["totalMinutes"] for route in entry["routes"]], [120 + walk])
        self.assertTrue(any("120 minutes" in caveat for caveat in payload["caveats"]))
        self.assertTrue(payload["capped"])
        self.assertEqual(home_search.commute_confidence(payload), "low")

    def test_place_outside_the_routing_gets_estimates_in_every_mode(self):
        # M5 (persona run 2026-10-30): a pin outside the London routing got null in every mode, car and walk too.
        # Now each mode is the straight-line estimate, marked estimate with the reason outside-routing.
        connection = _connection()
        edinburgh = {**OFFICE, "id": "edi", "label": "Edinburgh",
                     "target": {"kind": "point", "latitude": 55.95, "longitude": -3.19}}
        null_island = {**OFFICE, "id": "null", "label": "Null island",
                       "target": {"kind": "point", "latitude": 0, "longitude": 0}}
        reader = EvidenceReader(connect=lambda: connection)
        payload = reader.get_commute("uk:lsoa:E01000004", [edinburgh, null_island])
        for entry in payload["places"]:
            self.assertEqual((entry["reason"], entry["estimate"]), ("outside-routing", True))
            self.assertTrue(all(value["minutes"] > 0 for value in entry["modes"].values()))
            self.assertEqual(set(entry["modes"]), {"transit", "walk", "cycle", "car"})
            for mode in ("walk", "cycle"):  # r4b F1: a straight-line walk or ride is a range, never one figure
                value = entry["modes"][mode]
                self.assertTrue(value["estimate"])
                self.assertLess(value["range"][0], value["minutes"])
                self.assertGreater(value["range"][1], value["minutes"])
        self.assertTrue(any("Edinburgh" in caveat and "outside Greater London" in caveat for caveat in payload["caveats"]))
        self.assertEqual(payload["outsideLondon"], "all")
        self.assertEqual(home_search.commute_confidence(payload), "low")  # estimates, not nothing
        mixed = reader.get_commute("uk:lsoa:E01000004", [OFFICE, edinburgh])
        self.assertEqual(mixed["outsideLondon"], "some")
        self.assertEqual(home_search.commute_confidence(mixed), "low")
        self.assertEqual(mixed["places"][0]["modes"]["transit"]["minutes"], 21 + mixed["places"][0]["hub"]["walkFromHubMinutes"])

    def test_estimated_minutes_inside_london_carry_the_screening_caveat(self):
        # #224: a London pin with no hub near it is still a straight-line estimate, and the response says so.
        connection = _connection()
        connection.execute("-- evidence:active-release\nSELECT 1")
        payload = EvidenceReader(connect=lambda: connection).get_commute("uk:lsoa:E01000004", [FARAWAY])
        [entry] = payload["places"]
        self.assertTrue(entry["estimate"])
        self.assertTrue(any("straight-line" in caveat for caveat in payload["caveats"]))

    def test_kind_of_place_with_nothing_within_the_radius_says_so(self):
        # #246: amenities are searched within 4 km; an empty result names the radius instead of a bare null.
        connection = _connection()
        connection.area_amenities = []
        gym = {"id": "gym", "label": "Gym", "target": {"kind": "category", "category": "gym"},
               "mode": "walk", "targetMinutes": 15, "weight": 3, "must": False}
        payload = EvidenceReader(connect=lambda: connection).get_commute("uk:lsoa:E01000004", [gym])
        [entry] = payload["places"]
        self.assertIsNone(entry["nearest"])
        self.assertEqual(entry["searchedRadiusM"], 4000)
        self.assertEqual(entry["modes"], {})
        self.assertTrue(any("No Gym within 4 km" in caveat for caveat in payload["caveats"]))

    def test_example_route_waits_add_up_to_its_total(self):
        # M2 (persona run 2026-10-30): legs summed to 23 minutes (all waitMinutes 0) against a total of 38.
        row = {"total_minutes": 38, "transfers": 0, "walking_minutes": 7, "origin_geography_id": "uk:msoa:E02000001",
               "legs": [{"mode": "walk", "minutes": 3}, {"mode": "rail", "line": "Weaver", "minutes": 16, "waitMinutes": 0},
                        {"mode": "walk", "minutes": 4}]}
        route = commute.example_route(row, 36, "uk:lsoa:E01000004")
        self.assertEqual((route["waitMinutes"], route["representative"], route["exampleTotalMinutes"]), (15, True, 38))
        self.assertEqual(route["origin"], {"kind": "msoa-centre", "geographyId": "uk:msoa:E02000001"})
        self.assertEqual(route["legs"][1]["waitMinutes"], 15)  # on the first transit leg
        self.assertEqual(sum(leg["minutes"] + leg.get("waitMinutes", 0) for leg in route["legs"]), 38)
        far = commute.example_route(row, 23, "uk:lsoa:E01000004")  # 15 minutes from the headline
        self.assertFalse(far["representative"])
        self.assertEqual(far["legs"], [])  # the key stays: the web reads route.legs
        self.assertEqual(far["lines"], ["Weaver"])
        self.assertTrue(commute.example_route(row, None, "x")["representative"])

    def test_area_commute_routes_carry_their_origin_and_waits(self):
        connection = _connection()
        payload = EvidenceReader(connect=lambda: connection).get_commute("uk:lsoa:E01000004", [OFFICE])
        [route] = payload["places"][0]["routes"]
        self.assertEqual(route["origin"]["kind"], "msoa-centre")
        self.assertEqual((route["waitMinutes"], route["representative"]), (6, True))  # 20 total, 14 on the train

    def test_long_trips_run_at_a_main_line_speed(self):
        # M5: Eastbourne and Worthing to Clapham Junction read 200+ minutes by transit; London trips are unchanged.
        clapham = (51.4643, -0.1704)
        eastbourne = personal_places.haversine_km(50.7693, 0.2811, *clapham)
        worthing = personal_places.haversine_km(50.8180, -0.3760, *clapham)
        self.assertLessEqual(personal_places.estimate_minutes(eastbourne, "transit", 5.0), 110)
        self.assertGreaterEqual(personal_places.estimate_minutes(eastbourne, "transit", 5.0), 70)
        self.assertLessEqual(personal_places.estimate_minutes(worthing, "transit", 5.0), 100)
        for km in (2.0, 6.0, 11.0):
            old = min(6 + 5 + km * 1.25 / 30 * 60, km * 1.3 / 4.8 * 60)
            self.assertAlmostEqual(personal_places.estimate_minutes(km, "transit", 6.0), old, delta=1)
            self.assertAlmostEqual(personal_places.estimate_minutes(km, "car"), km * 1.3 / 20 * 60, delta=1)
        self.assertLess(personal_places.estimate_minutes(eastbourne, "car"), 150)

    def test_an_area_outside_the_routing_gets_estimates_to_a_london_place(self):
        # M5: an Eastbourne area to Clapham Junction had null minutes in every mode.
        connection = _connection()
        connection.area_points = [{"geography_id": "uk:lsoa:E01000004", "name": "Eastbourne", "lon": 0.2811,
                                   "lat": 50.7693, "station_walk": 5.0}]
        clapham = {**OFFICE, "id": "clj", "label": "Clapham Junction",
                   "target": {"kind": "point", "latitude": 51.4643, "longitude": -0.1704}}
        [entry] = commute.area_commute(connection, NETWORK, "uk:lsoa:E01000004", [clapham], OLD_RELEASE)
        self.assertEqual((entry["reason"], entry["estimate"]), ("outside-routing", True))
        self.assertTrue(70 <= entry["modes"]["transit"]["minutes"] <= 110)
        self.assertIsNotNone(entry["modes"]["car"]["minutes"])

    def test_an_estimate_row_carries_a_range_and_a_breakdown_not_an_exact_claim(self):
        # Round 2 M5: Eastbourne to Clapham Junction read one exact straight-line figure. Now the row says estimate,
        # confidence low, a range from a fast train (walk to the nearest National Rail station, 5 min, the line at
        # 80 km/h) up to the estimate, and what the estimate is made of. The estimate's minutes stay as they were.
        connection = _connection()
        connection.area_points = [{"geography_id": "uk:lsoa:E01000004", "name": "Eastbourne", "lon": 0.2811,
                                   "lat": 50.7693, "station_walk": 5.0}]
        base = connection.execute

        def execute(sql, params=()):
            if sql.startswith("-- commute:nearest-rail-station"):
                return [{"name": "Eastbourne", "metres": 400.0}]
            return base(sql, params)
        connection.execute = execute
        clapham = {**OFFICE, "id": "clj", "label": "Clapham Junction",
                   "target": {"kind": "point", "latitude": 51.4643, "longitude": -0.1704}}
        payload = EvidenceReader(connect=lambda: connection).get_commute("uk:lsoa:E01000004", [clapham])
        [entry] = payload["places"]
        self.assertEqual((entry["estimate"], entry["confidence"]), (True, "low"))
        transit = entry["modes"]["transit"]
        km = personal_places.haversine_km(50.7693, 0.2811, 51.4643, -0.1704)
        self.assertEqual(transit["minutes"], commute.whole_minutes(
            round(personal_places.estimate_minutes(km, "transit", 5.0), 1)))  # formula unchanged
        low, high = transit["range"]
        self.assertEqual(low, commute.whole_minutes(400 / 80 + 5 + km * 1.2 / 80 * 60))
        self.assertLess(low, transit["minutes"])
        self.assertGreaterEqual(high, transit["minutes"])
        self.assertTrue(low <= 105 and high >= 85, (low, high))  # the real train is 85-105 door to door
        breakdown = transit["breakdown"]
        self.assertEqual(set(breakdown), {"walkToStation", "wait", "onBoard", "change", "changes"})
        self.assertEqual((breakdown["walkToStation"], breakdown["wait"], breakdown["change"], breakdown["changes"]),
                         (5.0, 5.0, 10.0, None))
        self.assertAlmostEqual(sum(value for key, value in breakdown.items() if key != "changes"),
                               personal_places.estimate_minutes(km, "transit", 5.0), delta=0.2)
        self.assertTrue(transit["estimate"])
        self.assertTrue(any("range" in caveat and "estimate" in caveat for caveat in payload["caveats"]))

    def test_a_london_estimate_without_a_rail_station_still_has_a_range(self):
        # No National Rail station answer (an older database): the low end walks to the area's own station.
        connection = _connection()
        connection.execute("-- evidence:active-release\nSELECT 1")
        [entry] = EvidenceReader(connect=lambda: connection).get_commute("uk:lsoa:E01000004", [FARAWAY])["places"]
        transit = entry["modes"]["transit"]
        self.assertEqual(entry["confidence"], "low")
        self.assertTrue(transit["range"][0] <= transit["minutes"] <= transit["range"][1])
        self.assertIn("breakdown", transit)

    def test_a_station_mixing_tfl_and_national_rail_is_flagged_but_scored_as_before(self):
        # Round 2: Peckham Rye runs Overground and Thameslink; the router has the Overground only, so its minutes
        # miss the train too. The flag and caveat say so; the match model (national_rail_only) is unchanged.
        connection = _connection()
        connection.nr_stations = [{"geography_id": "uk:lsoa:E01000004", "name": "Peckham Rye",
                                   "modes": ["overground", "national-rail"]},
                                  {"geography_id": "uk:lsoa:E01000005", "name": "Highbury & Islington",
                                   "modes": ["tube", "overground"]}]
        payload = EvidenceReader(connect=lambda: connection).get_commute("uk:lsoa:E01000004", [OFFICE])
        self.assertTrue(payload["nationalRailNotModelled"])
        self.assertTrue(payload["places"][0]["nationalRailNotModelled"])
        self.assertNotIn("rail", payload["places"][0]["modes"])
        self.assertTrue(any("Peckham Rye" in caveat and "National Rail" in caveat for caveat in payload["caveats"]))
        self.assertEqual(commute.national_rail_only(connection, network_id=NETWORK["id"]), {})
        commute.clear_cache()
        other = EvidenceReader(connect=lambda: connection).get_commute("uk:lsoa:E01000005", [OFFICE])
        self.assertFalse(other["nationalRailNotModelled"])

    def test_a_closed_venue_is_not_matched_and_facilities_are_unverified(self):
        # Round 2: Crystal Palace NSC's 50 m pool (closed since 2020, no closed tag in OSM) was offered as a working
        # pool. A venue OSM marks disused, abandoned or opening_hours=closed is dropped; every other pool or club says
        # its status and pool length are unknown unless OSM gives a length.
        connection = seed_production_fixture()
        connection.area_amenities = [
            {"name": "Old Baths", "brand": None, "sport": "swimming", "kind": "pool", "metres": 200.0, "closed": True,
             "length": None},
            {"name": "NSC 50m pool", "brand": None, "sport": "swimming", "kind": "pool", "metres": 700.0,
             "closed": False, "length": None},
            {"name": "Lido", "brand": None, "sport": "swimming", "kind": "pool", "metres": 900.0, "closed": False,
             "length": "50 m"}]
        pool = {"id": "pool", "label": "Pool", "mode": "walk", "targetMinutes": 15, "weight": 3, "must": False,
                "target": {"kind": "category", "category": "pool"}}
        [entry] = commute.local_places(connection, "rel", "uk:lsoa:E01000004", [pool])
        self.assertEqual(entry["nearest"]["name"], "NSC 50m pool")
        self.assertFalse(entry["facilitiesVerified"])
        self.assertNotIn("Old Baths", [alt.get("name") for alt in entry["alternatives"]])
        connection.area_amenities = connection.area_amenities[2:]
        [entry] = commute.local_places(connection, "rel", "uk:lsoa:E01000004", [pool])
        self.assertEqual((entry["facilitiesVerified"], entry["poolLengthM"]), (True, 50))
        connection = _connection()
        connection.area_amenities = [{"name": "NSC 50m pool", "brand": None, "sport": "swimming", "kind": "pool",
                                      "metres": 700.0, "closed": False, "length": None}]
        payload = EvidenceReader(connect=lambda: connection).get_commute("uk:lsoa:E01000004", [pool])
        self.assertTrue(any("status and pool length unknown, check with the operator" in caveat
                            for caveat in payload["caveats"]))
        self.assertIn("place_poi", commute.AREA_AMENITIES_SQL)

    def test_local_places_match_either_brand_and_pools_for_swimming(self):
        connection = seed_production_fixture()
        connection.area_amenities = [
            {"name": "Tesco Express", "brand": "Tesco Express", "sport": None, "kind": "supermarket", "metres": 300.0},
            {"name": "Waitrose", "brand": "Waitrose", "sport": None, "kind": "supermarket", "metres": 900.0},
            {"name": "M&S Simply Food", "brand": "M&S Simply Food", "sport": None, "kind": "supermarket", "metres": 1600.0}]
        either = {"id": "shop", "label": "Waitrose or M&S", "mode": "walk", "targetMinutes": 15, "weight": 3,
                  "must": False, "target": {"kind": "category", "category": "supermarket", "brand": "M&S or Waitrose"}}
        [entry] = commute.local_places(connection, "rel", "uk:lsoa:E01000004", [either])
        self.assertEqual(entry["nearest"], {"name": "Waitrose", "metres": 900})
        self.assertNotIn("M&S", [alt["label"] for alt in entry["alternatives"]])
        connection.area_amenities = [
            {"name": "Leisure Centre Pool", "brand": None, "sport": None, "kind": "pool", "metres": 700.0},
            {"name": "Tennis Club", "brand": None, "sport": "tennis", "kind": "sports-club", "metres": 200.0}]
        swim = {**either, "id": "swim", "label": "Swimming club",
                "target": {"kind": "category", "category": "sports_club", "sport": "swimming"}}
        [entry] = commute.local_places(connection, "rel", "uk:lsoa:E01000004", [swim])
        self.assertEqual(entry["nearest"], {"name": "Leisure Centre Pool", "metres": 700})
        [(sql, params)] = [s for s in connection.statements if s[0].startswith("-- evidence:commute-area-amenities")][-1:]
        self.assertIn("pool", params[1])

    def test_local_places_gym_brand_from_unified_table_and_no_clinic_as_gp(self):
        # Round 3 (WS1 1d): get_commute gave "Bognor Podiatry Clinic" as E01031453's GP and PureGym 3.3 km from
        # Seven Sisters; the unified place table has PureGym London Seven Sisters from Overture.
        from area_api import places
        self.assertIn(personal_places.wrong_kind_sql("a"), commute.AREA_AMENITIES_SQL)
        self.assertIn(personal_places.wrong_kind_sql("a"), places.AMENITIES_SQL)  # the overview's Local places too
        connection = seed_production_fixture()
        connection.area_amenities = [
            {"name": "PureGym Wood Green", "brand": "PureGym", "sport": None, "kind": "gym", "metres": 3300.0}]
        unified = [{"name": "PureGym London Seven Sisters", "brand": "PureGym", "sport": None, "kind": "gym",
                    "metres": 100.0, "closed": False, "length": None}]
        execute = connection.execute

        def answer(sql, params=()):
            marker = sql.split("\n", 1)[0]
            if marker == "-- evidence:place-unified-table":
                return [{"t": True}]
            if marker == "-- evidence:commute-area-unified-brands":
                connection.statements.append((sql, params))
                return unified
            return execute(sql, params)
        connection.execute = answer
        gym = {"id": "gym", "label": "PureGym", "mode": "walk", "targetMinutes": 10, "weight": 3, "must": False,
               "target": {"kind": "category", "category": "gym", "brand": "Pure Gym"}}
        [entry] = commute.local_places(connection, "rel", "uk:lsoa:E01000004", [gym])
        self.assertEqual(entry["nearest"], {"name": "PureGym London Seven Sisters", "metres": 100})
        [(_, params)] = [s for s in connection.statements if s[0].startswith("-- evidence:commute-area-unified-brands")]
        self.assertEqual(params, ("uk:lsoa:E01000004", "gym", commute.AMENITY_RADIUS_M, "fitness_centre"))

    def test_find_areas_and_get_commute_same_fact(self):
        # Row 4: Lea Bridge read ~19 in find_areas and 49 in get_commute; Blackheath 18 / 23 / 46 / 32 in one chat.
        # One function gives the answer both tools show: routed minutes are modelled with a range up to the route
        # type's margin, a National Rail-only area's quicker rail estimate is an estimate, a pin with no hub too.
        connection = _connection()
        connection.nr_stations = [{"geography_id": "uk:lsoa:E01000004", "name": "East Croydon",
                                   "modes": ["national-rail"]},
                                  {"geography_id": "uk:lsoa:E01000005", "name": "Angel", "modes": ["tube"]}]
        connection.area_points = [{"geography_id": "uk:lsoa:E01000004", "name": "n", "lon": -0.1246,
                                   "lat": 51.5353 - 10 / 111.19493, "station_walk": 6.0},
                                  {"geography_id": "uk:lsoa:E01000005", "name": "m", "lon": -0.12, "lat": 51.53,
                                   "station_walk": 6.0}]
        connection.hub_minutes[("uk:lsoa:E01000004", "kings-cross", "transit")] = (84, 70, 95)
        connection.execute("-- evidence:active-release\nSELECT 1")
        for place in (OFFICE, FARAWAY):
            rows = {row["geography_id"]: row for row in personal_places.place_rows(connection, OLD_RELEASE, [place])}
            for area_id in ("uk:lsoa:E01000004", "uk:lsoa:E01000005"):
                with self.subTest(place=place["id"], area=area_id):
                    [entry] = commute.area_commute(connection, NETWORK, area_id, [place], OLD_RELEASE)
                    fact = entry["fact"]
                    self.assertEqual(rows[area_id]["fact"], fact)
                    self.assertEqual(commute.commute_fact(connection, NETWORK, OLD_RELEASE, area_id, place), fact)
                    self.assertEqual(fact["value"], commute.whole_minutes(rows[area_id]["raw_value"]))
                    self.assertTrue(fact["range"][0] <= fact["value"] <= fact["range"][1])
                    self.assertTrue(fact["verifyUrl"].startswith("https://api.tfl.gov.uk/Journey/JourneyResults/"))
                    self.assertTrue(fact["planUrl"].startswith("https://tfl.gov.uk/plan-a-journey/"))
        office = {row["geography_id"]: row["fact"] for row in personal_places.place_rows(connection, OLD_RELEASE, [OFFICE])}
        routed = office["uk:lsoa:E01000005"]
        self.assertEqual((routed["quality"], routed["basis"], routed["routeType"]), ("modelled", "routed", "tube"))
        self.assertEqual(routed["range"], [routed["value"], routed["value"] + commute.COMMUTE_MARGIN["tube"]])
        rail = office["uk:lsoa:E01000004"]
        self.assertEqual((rail["quality"], rail["basis"], rail["value"]), ("estimate", "rail-estimate", 30))
        self.assertLess(rail["range"][0], 30)
        far = commute.commute_fact(connection, NETWORK, OLD_RELEASE, "uk:lsoa:E01000005", FARAWAY)
        self.assertEqual((far["quality"], far["basis"]), ("estimate", "straight-line"))

    def test_nr_only_transit_labelled(self):
        # Round 4 3d: Lea Bridge (National Rail only) to the Aquatics Centre read 19 (the rail estimate, the fact) and
        # 49 (bus/tube transit) in one answer. The fact stays the one headline; the transit mode says what it leaves out.
        connection = _connection()
        connection.nr_stations = [{"geography_id": "uk:lsoa:E01000004", "name": "Lea Bridge", "modes": ["national-rail"]}]
        connection.area_points = [{"geography_id": "uk:lsoa:E01000004", "name": "n", "lon": -0.1246,
                                   "lat": 51.5353 - 10 / 111.19493, "station_walk": 6.0}]
        connection.hub_minutes[("uk:lsoa:E01000004", "kings-cross", "transit")] = (49, 40, 55)
        connection.execute("-- evidence:active-release\nSELECT 1")
        [entry] = commute.area_commute(connection, NETWORK, "uk:lsoa:E01000004", [OFFICE], OLD_RELEASE)
        self.assertEqual(entry["modes"]["transit"]["label"], "bus/tube only; National Rail not modelled")
        self.assertEqual((entry["fact"]["basis"], entry["fact"]["value"]), ("rail-estimate", 30))
        self.assertIn("estimate", entry["fact"]["label"])
        self.assertEqual(entry["modes"]["rail"]["minutes"], entry["fact"]["value"])
        commute.clear_cache()
        connection.nr_stations = [{"geography_id": "uk:lsoa:E01000004", "name": "Angel", "modes": ["tube"]}]
        [plain] = commute.area_commute(connection, NETWORK, "uk:lsoa:E01000004", [OFFICE], OLD_RELEASE)
        self.assertNotIn("label", plain["modes"]["transit"])

    def test_frequency_line_lower_edge(self):
        # Round 4 3e: the router approximates the Overground, Elizabeth line, DLR and tram by frequency and misses the
        # train at a mixed station, so their routed minutes can read slower than TfL (Highams Park East 47 vs 41 to
        # Liverpool Street): the range runs FREQ_LOW_MARGIN below too. A tube-only area keeps [m, m + margin].
        area = {"lat": 51.6099, "lon": -0.0020, "station_walk": 6.0}
        hub = {"latitude": 51.5178, "longitude": -0.0814}
        cases = {"overground": ([{"modes": ["overground"]}], [37, 57]),
                 "nr-mixed tube": ([{"modes": ["tube"]}, {"modes": ["national-rail"]}], [37, 58]),
                 "tube": ([{"modes": ["tube"]}], [47, 58])}
        for name, (stations, expected) in cases.items():
            with self.subTest(name=name):
                fact = commute.area_fact(area, OFFICE, hub, 46.6, False, stations, DAY)
                self.assertEqual((fact["value"], fact["range"]), (47, expected))
        self.assertEqual(commute.FREQ_LOW_MARGIN, 10)
        cycled = commute.area_fact(area, {**OFFICE, "mode": "cycle"}, hub, 46.6, False, [{"modes": ["overground"]}], DAY)
        self.assertEqual(cycled["range"], [47, 47])
        # The six round-4 golden pairs (agents/golden_facts.json): TfL lies inside the two-sided range, as the
        # golden-range check reads it (+- GOLDEN_SLACK); without the lower edge four of them miss.
        import json
        from pathlib import Path

        pairs = [pair for pair in json.loads((Path(__file__).parents[2] / "agents" / "golden_facts.json").read_text())
                 ["pairs"] if "modelRouteType" in pair]
        self.assertEqual(len(pairs), 6)
        missed = 0
        for pair in pairs:
            with self.subTest(pair=pair["title"]):
                low, high = commute.routed_range(pair["modelledMinutes"], pair["modelRouteType"],
                                                 pair["nationalRailMixed"])
                self.assertTrue(low - 2 <= pair["jpMinutes"] <= high + 2)
                missed += pair["jpMinutes"] < pair["modelledMinutes"] - 2
        self.assertEqual(missed, 4)

    def test_modelled_headline_has_range(self):
        # Round 4 3e: get_commute's headline says the range and "estimate" whenever the minutes are not measured.
        area = {"lat": 51.6099, "lon": -0.0020, "station_walk": 6.0}
        hub = {"latitude": 51.5178, "longitude": -0.0814}
        routed = commute.area_fact(area, OFFICE, hub, 46.6, False, [{"modes": ["overground"]}], DAY)
        self.assertEqual(routed["label"], "37-57 min, estimate (route model on TfL timetables)")
        rail = commute.area_fact(area, OFFICE, hub, 80, True, [{"modes": ["national-rail"]}], DAY)
        self.assertRegex(rail["label"], r"^\d+-\d+ min, estimate \(rail estimate; National Rail not modelled\)$")
        far = commute.area_fact(area, OFFICE, None, None, False, [], DAY)
        self.assertRegex(far["label"], r"^\d+-\d+ min, estimate \(straight line\)$")
        walk = commute.area_fact(area, {**OFFICE, "mode": "walk"}, hub, 90, False, [], DAY)
        self.assertEqual(walk["label"], "90 min, estimate (route model on streets)")

    def test_a_walk_to_a_named_venue_is_a_ranged_estimate(self):
        # Round 4 (tech-dev, m11): get_commute read PureGym Seven Sisters 12 min "modelled" from Tottenham Green West
        # (729 m in a straight line; TfL walking ~10), and Oval's PureGym 54 min via a hub for ~1.1 km. A straight-line
        # walk is an estimate with the streets' range, and a walk via a hub reaches down to walking straight there.
        connection = _connection()
        connection.area_amenities = [{"name": "PureGym London Seven Sisters", "brand": "PureGym", "sport": None,
                                      "kind": "gym", "metres": 729.0}]
        gym = {"id": "gym", "label": "PureGym", "target": {"kind": "category", "category": "gym", "brand": "PureGym"},
               "mode": "walk", "targetMinutes": 10, "weight": 3, "must": False}
        [entry] = commute.local_places(connection, "rel", "uk:lsoa:E01000004", [gym])
        walk = entry["modes"]["walk"]
        self.assertEqual((walk["minutes"], walk["range"], walk["estimate"]), (12, [10, 15], True))
        self.assertTrue(all(value["estimate"] for value in entry["modes"].values()))
        home_search._commute_facts(entry, None, gym, "src-tfl")
        fact = walk["fact"]
        self.assertEqual((fact["quality"], fact["range"], fact["source"]),
                         ("estimate", [10, 15], "Close Knit straight-line estimate"))

        near = {"lat": 51.5353 - 0.729 / 111.19493, "lon": -0.1246, "station_walk": 6.0}
        straight = commute.area_fact(near, {**OFFICE, "mode": "walk"}, None, None, False, [], DAY)
        self.assertEqual((straight["quality"], straight["value"], straight["range"]), ("estimate", 12, [10, 15]))
        self.assertEqual(straight["label"], "10-15 min, estimate (straight line)")
        self.assertTrue(straight["verifyUrl"].endswith("&mode=walking"))  # TfL's walk, not its tube

        oval = {"lat": 51.5353 - 1.1 / 111.19493, "lon": -0.1246, "station_walk": 6.0}
        routed = commute.area_fact(oval, {**OFFICE, "mode": "walk"}, KINGS_CROSS, 54, False, [], DAY)
        self.assertEqual((routed["quality"], routed["value"], routed["range"]), ("modelled", 54, [15, 54]))
        self.assertEqual(routed["label"], "15-54 min, estimate (route model on streets)")
        transit = commute.area_fact(oval, OFFICE, KINGS_CROSS, 54, False, [{"modes": ["tube"]}], DAY)
        self.assertEqual(transit["range"], [54, 54 + commute.COMMUTE_MARGIN["tube"]])  # transit as before
        # A walk is checked on foot to the place itself (the hub only joins the routing to the streets); transit
        # to the hub TfL is asked about, with TfL's default modes.
        self.assertIn("/to/51.53530,-0.12460?", routed["verifyUrl"])
        self.assertTrue(routed["verifyUrl"].endswith("&mode=walking"))
        self.assertIn("/to/51.53060,-0.12390?", transit["verifyUrl"])
        self.assertNotIn("mode=", transit["verifyUrl"])

        connection.area_points = [{"geography_id": "uk:lsoa:E01000004", "name": "n", **oval}]
        connection.hub_minutes[("uk:lsoa:E01000004", "kings-cross", "walk")] = (50, 48, 52)
        [entry] = commute.area_commute(connection, NETWORK, "uk:lsoa:E01000004", [{**OFFICE, "mode": "walk"}],
                                       OLD_RELEASE)
        self.assertEqual(entry["modes"]["walk"]["range"][0], 15)
        self.assertEqual(entry["fact"]["range"][0], 15)

    def test_representative_counts_last_leg(self):
        # Row 17 (#22b): a route read 28 minutes against a 40-minute headline: its total stopped at the hub, the
        # headline walks on to the place. The example route now walks the last leg too, so legs and waits add up to
        # the minutes shown, and representative compares those door-to-door minutes.
        connection = _connection()
        pin = {**OFFICE, "target": {"kind": "point", "latitude": 51.5306 + 0.9 / 111.19493, "longitude": -0.1239}}
        connection.hub_minutes[("uk:lsoa:E01000004", "kings-cross", "transit")] = (20, 17, 26)
        [entry] = commute.area_commute(connection, NETWORK, "uk:lsoa:E01000004", [pin])
        [route] = entry["routes"]
        walk = commute.whole_minutes(commute.last_leg_minutes(0.9))
        self.assertGreater(walk, 10)
        self.assertEqual(route["totalMinutes"], 20 + walk)
        self.assertEqual(route["totalMinutes"], entry["modes"]["transit"]["minutes"])
        self.assertEqual(route["legs"][-1], {"mode": "walk", "to": pin["label"], "minutes": walk})
        self.assertEqual(sum(leg["minutes"] + leg.get("waitMinutes", 0) for leg in route["legs"]), route["totalMinutes"])
        self.assertTrue(route["representative"])
        # A route 20 minutes to the hub is not the journey of a 20 + walk headline whose hub leg is 34.
        connection.hub_minutes[("uk:lsoa:E01000004", "kings-cross", "transit")] = (34, 30, 40)
        commute.clear_cache()
        [route] = commute.area_commute(connection, NETWORK, "uk:lsoa:E01000004", [pin])[0]["routes"]
        self.assertFalse(route["representative"])
        self.assertEqual(route["totalMinutes"], 20 + walk)

    def test_commute_margin_covers_the_tfl_gaps(self):
        # Row 1: KX <= 25 read "met" by Old Street 17, Hoxton 19, Belsize Park 22 and Stockwell 24 while TfL at 08:30
        # gave 26 / 29 / 33 / 31. The margin per route type is the 80th percentile of TfL minus modelled (never under
        # the start margins), so none of these is met on its modelled range and TfL lies inside it (+-2).
        fitted = commute.fit_margins(commute.R2_JP_PAIRS)
        for route, margin in fitted.items():
            self.assertEqual(commute.COMMUTE_MARGIN[route], max(commute.START_MARGIN[route], margin))
        self.assertEqual(commute.fit_margins([("tube", 10, 12), ("tube", 10, 20), ("tube", 10, 13), ("tube", 10, 11),
                                              ("tube", 10, 14)]), {"tube": 4})
        for route, modelled, jp in commute.R2_JP_PAIRS:
            with self.subTest(route=route, modelled=modelled):
                high = modelled + commute.COMMUTE_MARGIN[route]
                self.assertGreater(high, 25)  # a must of 25 is never met on the modelled range
                self.assertTrue(modelled - 2 <= jp <= high + 2)

    def test_minutes_always_lie_inside_the_range(self):
        # #248: one rounding helper for minutes and both range ends, over the fixture's matrix rows and
        # the half-minute cases where Python's round and the page's half-up rounding used to disagree.
        cells = list(_connection().hub_minutes.values()) + [(50, 29, 50), (36.46, 18.5, 36.46), (24.5, 24.5, 24.5),
                                                            (12, None, None), (35.96, 35.5, 36.04)]
        extras = [0, 0.04, 0.47, 0.5, 0.96, 1.46, 2.5, 7.55]
        for median, p10, p90 in cells:
            for extra in extras:
                with self.subTest(cell=(median, p10, p90), extra=extra):
                    entry = commute.mode_entry(median, p10, p90, extra)
                    low, high = entry["range"]
                    self.assertLessEqual(low, entry["minutes"])
                    self.assertLessEqual(entry["minutes"], high)
                    self.assertEqual(entry["minutes"], commute.whole_minutes(median + extra))
        self.assertEqual(commute.mode_entry(50, 29, 50, 0.47), {"minutes": 51, "range": [30, 51]})
        # Through area_commute: a pin a few hundred metres from the hub (extra 0.47 for car) with median = p90.
        connection = _connection()
        connection.hub_minutes[("uk:lsoa:E01000004", "kings-cross", "car")] = (50, 29, 50)
        near = {**OFFICE, "target": {"kind": "point", "latitude": 51.5314, "longitude": -0.1239}}
        [entry] = commute.area_commute(connection, NETWORK, "uk:lsoa:E01000004", [near])
        for mode, value in entry["modes"].items():
            with self.subTest(mode=mode):
                self.assertTrue(value["range"][0] <= value["minutes"] <= value["range"][1])

    def test_each_place_links_google_from_the_area_routing_point_in_its_own_mode(self):
        # Board "Google route": an exact route to check, Google's time leaving now; never stored or ranked by.
        connection = _connection()
        cycle = {**OFFICE, "id": "gym", "label": "Gym", "mode": "cycle"}
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_GOOGLE_ROUTE_EMBED": "0", "CLOSE_KNIT_GOOGLE_EMBED_KEY": "k"}):
            payload = EvidenceReader(connect=lambda: connection).get_commute("uk:lsoa:E01000004", [OFFICE, cycle, FARAWAY])
        office, gym, far = payload["places"]
        self.assertEqual(office["googleMapsUrl"], "https://www.google.com/maps/dir/?api=1&origin=51.530000,-0.120000"
                                                  "&destination=51.535300,-0.124600&travelmode=transit")
        self.assertTrue(gym["googleMapsUrl"].endswith("&travelmode=bicycling"))
        self.assertIn("destination=51.400000,0.100000", far["googleMapsUrl"])  # no hub near: still a link
        # Flag off: the key is kept, the value null, whatever key is set.
        self.assertEqual([place["googleEmbedUrl"] for place in payload["places"]], [None, None, None])

    def test_the_google_frame_needs_the_flag_and_a_key(self):
        point = {"lat": 51.53, "lon": -0.12}
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_GOOGLE_ROUTE_EMBED": "1", "CLOSE_KNIT_GOOGLE_EMBED_KEY": "test-key"}):
            links = commute.google_links(point, 51.5353, -0.1246, "car")
        self.assertEqual(links["googleEmbedUrl"], "https://www.google.com/maps/embed/v1/directions?key=test-key"
                                                  "&origin=51.530000,-0.120000&destination=51.535300,-0.124600&mode=driving")
        self.assertTrue(links["googleMapsUrl"].endswith("&travelmode=driving"))
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_GOOGLE_ROUTE_EMBED": "1", "CLOSE_KNIT_GOOGLE_EMBED_KEY": ""}):
            self.assertIsNone(commute.google_links(point, 51.5353, -0.1246, "walk")["googleEmbedUrl"])
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_GOOGLE_EMBED_KEY": "test-key"}):
            os.environ.pop("CLOSE_KNIT_GOOGLE_ROUTE_EMBED", None)
            os.environ.pop("CLOSE_KNIT_ACCESS", None)
            self.assertIsNone(commute.google_links(point, 51.5353, -0.1246, "walk")["googleEmbedUrl"])  # default off
        self.assertEqual(commute.google_links(None, 51.5, -0.1, "walk"), {"googleMapsUrl": None, "googleEmbedUrl": None})

    def test_each_mode_says_how_far_to_trust_its_minutes(self):
        connection = _connection()
        payload = EvidenceReader(connect=lambda: connection).get_commute("uk:lsoa:E01000004", [OFFICE, FARAWAY])
        office, far = payload["places"]
        self.assertEqual({mode: value["confidence"] for mode, value in office["modes"].items()},
                         {"transit": "timetable", "cycle": "routed", "car": "routed"})
        self.assertEqual({value["confidence"] for value in far["modes"].values()}, {"approximate"})  # straight line
        # Only an estimate (or a nearest-of-a-kind walk) is approximate.
        self.assertEqual(commute.mode_confidence({"estimate": True}, "transit"), "approximate")
        self.assertEqual(commute.mode_confidence({"nearest": None}, "walk"), "approximate")
        self.assertEqual(commute.mode_confidence({}, "walk"), "routed")


if __name__ == "__main__":
    unittest.main()
