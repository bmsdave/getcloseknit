"""My match's "Flights to" place (area_api.flights, docs/flights-2026-10/plan.md): routes per source and flag,
destination search, minutes to the quickest airport with the route, the door-to-destination line."""
import os
import unittest
from datetime import date
from unittest import mock

from area_api import flights, match_model, matching, personal_places, share_links
from tests.test_personal_places import FakePlaceConnection

AIRPORTS = [
    {"iata": "LGW", "name": "London Gatwick Airport", "municipality": "London", "iso_country": "GB",
     "country_name": "United Kingdom", "latitude": 51.148, "longitude": -0.190},
    {"iata": "STN", "name": "London Stansted Airport", "municipality": "London", "iso_country": "GB",
     "country_name": "United Kingdom", "latitude": 51.885, "longitude": 0.235},
    {"iata": "PMI", "name": "Palma de Mallorca Airport", "municipality": "Palma De Mallorca", "iso_country": "ES",
     "country_name": "Spain", "latitude": 39.5517, "longitude": 2.7388},
    {"iata": "ACE", "name": "César Manrique-Lanzarote Airport", "municipality": "San Bartolomé", "iso_country": "ES",
     "country_name": "Spain", "latitude": 28.946, "longitude": -13.605},
    {"iata": "MAH", "name": "Menorca Airport", "municipality": "Mahón", "iso_country": "ES",
     "country_name": "Spain", "latitude": 39.862, "longitude": 4.218},
]
WINDOW = {"period_start": date(2024, 1, 1), "period_end": date(2024, 12, 1)}
EUROSTAT = [
    {"uk_iata": "LGW", "foreign_iata": "PMI", "months_flown": 4095, "seasonal": False, "maybe_ended": False,
     "pax_12m": 725184, "pax_charter_12m": None, **WINDOW},
    {"uk_iata": "STN", "foreign_iata": "PMI", "months_flown": 4095, "seasonal": False, "maybe_ended": False,
     "pax_12m": 474635, "pax_charter_12m": None, **WINDOW},
    {"uk_iata": "LGW", "foreign_iata": "MAH", "months_flown": 0b001111110000, "seasonal": True, "maybe_ended": False,
     "pax_12m": 233165, "pax_charter_12m": None, **WINDOW},
    {"uk_iata": "STN", "foreign_iata": "ACE", "months_flown": 4095, "seasonal": False, "maybe_ended": False,
     "pax_12m": 100000, "pax_charter_12m": None, **WINDOW},
]
CAA = [{**EUROSTAT[0], "pax_charter_12m": 400000, "period_start": date(2025, 9, 1), "period_end": date(2026, 8, 1)}]


class FlightConnection(FakePlaceConnection):
    def __init__(self, active=(("eurostat", "src-eu"),)):
        super().__init__()
        self.active = active

    def execute(self, sql, params=()):
        marker = sql.split("\n", 1)[0]
        if marker == "-- evidence:flight-releases":
            return [{"source": s, "source_release_id": r} for s, r in self.active]
        if marker == "-- evidence:flight-airports":
            return [dict(row) for row in AIRPORTS]
        if marker == "-- evidence:flight-routes":
            return [dict(row) for row in (CAA if params[0] == "src-caa" else EUROSTAT)]
        return super().execute(sql, params)


FLIGHT = {"id": "palma", "label": "Flights · Palma", "target": {"kind": "flight", "destination": "PMI"},
          "mode": "transit", "targetMinutes": 60, "weight": 3, "must": False}


class FlightMathTests(unittest.TestCase):
    def test_flight_minutes_from_distance(self):
        km = flights.haversine_km(51.148, -0.190, 39.5517, 2.7388)
        self.assertAlmostEqual(km, 1309, delta=5)
        self.assertEqual(round(flights.block_minutes(km)), 138)  # plan section 4: LGW -> PMI

    def test_door_line_adds_two_hours_and_rounds_to_five(self):
        self.assertEqual(flights.door_minutes(80, 138), 340)  # 1 h 20 + 2 h + 2 h 18 = 5 h 40
        self.assertEqual(flights.AIRPORT_MINUTES, 120)

    def test_months_label(self):
        self.assertEqual(flights.months_label(list(range(1, 13))), "all year")
        self.assertEqual(flights.months_label(flights.months(0b001111110000)), "May–Oct")
        self.assertEqual(flights.months_label([11, 12, 1]), "Nov–Jan")
        self.assertEqual(flights.months_label([3, 7, 8]), "Mar, Jul–Aug")

    def test_place_names(self):
        self.assertEqual(flights.place_name(AIRPORTS[2]), "Palma De Mallorca")
        self.assertEqual(flights.place_name(AIRPORTS[3]), "César Manrique-Lanzarote")
        self.assertEqual(flights.place_name({"iata": "LPA", "name": "Gran Canaria Airport",
                                             "municipality": "Gran Canaria Island"}), "Gran Canaria")


class FlightRoutesTests(unittest.TestCase):
    def setUp(self):
        flights.clear_cache()
        personal_places.clear_cache()

    def test_search_by_town_airport_or_code(self):
        connection = FlightConnection()
        self.assertEqual([r["iata"] for r in flights.search(connection, "palma")["results"]], ["PMI"])
        self.assertEqual([r["iata"] for r in flights.search(connection, "lanzarote")["results"]], ["ACE"])
        self.assertEqual([r["iata"] for r in flights.search(connection, "ace")["results"]], ["ACE"])
        found = flights.search(connection, "spain")
        self.assertEqual(found["results"][0], {**found["results"][0], "iata": "PMI", "ukAirports": 2})
        self.assertEqual((found["routeSource"], found["period"]), ("eurostat", {"start": "2024-01", "end": "2024-12"}))
        self.assertIn("EU/EEA", " ".join(found["caveats"]))

    def test_destination_lists_airports_without_passenger_counts(self):
        found = flights.destination(FlightConnection(), "MAH")
        airport = found["airports"][0]
        self.assertEqual((airport["iata"], airport["monthsLabel"], airport["seasonal"]), ("LGW", "May–Oct", True))
        self.assertNotIn("pax", " ".join(found) + " ".join(airport))
        self.assertIsNone(flights.destination(FlightConnection(), "JFK"))

    def test_caa_only_with_the_flag(self):
        both = (("caa", "src-caa"), ("eurostat", "src-eu"))
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_ACCESS": "public", "CLOSE_KNIT_FLIGHTS_CAA": ""}):
            self.assertEqual(flights.network(FlightConnection(both))["source"], "eurostat")
        flights.clear_cache()
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_ACCESS": "public", "CLOSE_KNIT_FLIGHTS_CAA": "1"}):
            data = flights.network(FlightConnection(both))
            self.assertEqual((data["source"], data["period"]["end"]), ("caa", "2026-08"))
            self.assertTrue(data["routes"]["PMI"][0]["mostlyCharter"])
            # The flag on before a CAA load: Eurostat still answers.
            self.assertEqual(flights.network(FlightConnection())["source"], "eurostat")

    def test_no_tables_no_routes(self):
        class Bare(FakePlaceConnection):
            pass
        self.assertIsNone(flights.network(Bare()))
        self.assertEqual(flights.search(Bare(), "palma")["results"], [])
        self.assertEqual(personal_places.place_rows(Bare(), "rel", [FLIGHT]), [])


class FlightPlaceTests(unittest.TestCase):
    def setUp(self):
        flights.clear_cache()
        personal_places.clear_cache()

    def test_validates_like_a_place(self):
        matching.validate_places([FLIGHT])
        for bad in ("pmi", "PALMA", None):
            with self.subTest(bad=bad), self.assertRaises(matching.InvalidMatchRequest):
                matching.validate_places([{**FLIGHT, "target": {"kind": "flight", "destination": bad}}])

    def test_rows_take_the_quickest_airport_with_the_route(self):
        rows = {row["geography_id"]: row for row in personal_places.place_rows(FlightConnection(), "rel", [FLIGHT])}
        # No routing network in the fake: straight-line estimates to each airport, the quicker kept.
        for area, (lat, lon) in {"a": (51.53, -0.12), "b": (51.45, -0.30)}.items():
            expected = min(personal_places.estimate_minutes(personal_places.haversine_km(lat, lon, a["latitude"], a["longitude"]),
                                                            "transit", 4.0 if area == "a" else None)
                           for a in AIRPORTS[:2])
            self.assertEqual(rows[area]["raw_value"], round(expected, 1))
            self.assertEqual(rows[area]["factor_id"], "place:palma")
        self.assertEqual(rows["b"]["detail"], {"airport": "LGW"})

    def test_over_two_hours_to_any_airport_is_out(self):
        profile = {"schemaVersion": "preference-profile.v2", "market": "buy", "targetBudget": 1, "maximumBudget": 2,
                   "criteria": [{"kind": "place", **{k: v for k, v in FLIGHT.items() if k != "weight"}}]}
        row = {"geography_id": "a", "name": "A", "carrier_geography_id": "a", "quality": "observed",
               "factor_id": "place:palma", "unit": "minutes", "source_release_id": "net", "utility": None}
        pack = match_model.score_pack(profile, [{**row, "raw_value": 45}, {**row, "geography_id": "b", "raw_value": 120,
                                                                          "capped": True}])
        fits = {v["geographyId"]: v["components"][0]["fit"] for v in pack["values"]}
        self.assertEqual(fits, {"a": 1.0, "b": 0.0})

    def test_share_links_carry_the_destination(self):
        packed = share_links._pack_place_base(FLIGHT)
        self.assertEqual(packed[2:4], [5, "PMI"])
        self.assertEqual(share_links._unpack_target(packed), FLIGHT["target"])
        self.assertEqual(share_links._unpack_v3_target(share_links._pack_target(FLIGHT["target"])), FLIGHT["target"])

    def test_area_entry_names_the_airport_and_the_door_line(self):
        from area_api import commute

        def routed(connection, network, area_id, places, release_id=None):
            minutes = {51.148: 80, 51.885: 120}  # LGW 1 h 20, STN 2 h by public transport
            return [{"placeId": p["id"], "label": p["label"], "hub": None, "routes": [], "paths": {},
                     "modes": {"transit": {"minutes": minutes[p["target"]["latitude"]]}}} for p in places]

        with mock.patch.object(commute, "area_commute", side_effect=routed):
            entry = flights.area_entry(FlightConnection(), {"id": "net"}, "a", FLIGHT)
            flight = entry["flight"]
            self.assertEqual((flight["airport"], flight["doorMinutes"]), ("LGW", 340))
            self.assertEqual([a["iata"] for a in flight["airports"]], ["LGW", "STN"])
            menorca = flights.area_entry(FlightConnection(), {"id": "net"}, "a",
                                         {**FLIGHT, "target": {"kind": "flight", "destination": "MAH"}})
            self.assertEqual(menorca["flight"]["airports"][0]["monthsLabel"], "May–Oct")
            self.assertNotIn("allYear", menorca["flight"])  # STN does not fly to Menorca
        none = flights.area_entry(FlightConnection(), {"id": "net"}, "a",
                                  {**FLIGHT, "target": {"kind": "flight", "destination": "JFK"}})
        self.assertEqual(none["reason"], "no-direct-route")


if __name__ == "__main__":
    unittest.main()
