"""deploy/tools/etl_flights.py: direct-route thresholds, Eurostat JSON-stat and CAA parsing, migration 146."""
from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEPLOY / "tools"))

import etl_flights as etl  # noqa: E402

AIRPORTS = [
    ("1", "EGKK", "large_airport", "London Gatwick Airport", "51.148", "-0.190", "GB", "GB-ENG", "London", "yes", "EGKK", "LGW"),
    ("2", "EGPH", "large_airport", "Edinburgh Airport", "55.950", "-3.372", "GB", "GB-SCT", "Edinburgh", "yes", "EGPH", "EDI"),
    ("3", "LEPA", "large_airport", "Palma de Mallorca Airport", "39.551", "2.738", "ES", "ES-PM", "Palma De Mallorca", "yes", "LEPA", "PMI"),
    ("4", "LEMH", "medium_airport", "Menorca Airport", "39.862", "4.218", "ES", "ES-PM", "Mahón", "yes", "LEMH", "MAH"),
    ("5", "LEBL", "large_airport", "Josep Tarradellas Barcelona-El Prat Airport", "41.297", "2.078", "ES", "ES-CT", "Barcelona", "yes", "LEBL", "BCN"),
]
HEADER = ("id", "ident", "type", "name", "latitude_deg", "longitude_deg", "iso_country", "iso_region", "municipality",
          "scheduled_service", "icao_code", "iata_code")


def months(start: date, values: list[int]) -> dict[date, int]:
    return {date(start.year + (start.month - 1 + i) // 12, (start.month - 1 + i) % 12 + 1, 1): v
            for i, v in enumerate(values)}


def jsonstat(pairs: dict[str, list[int | None]], periods: list[str]) -> dict:
    """A minimal avia_par JSON-stat file: dims freq, unit, tra_meas, airp_pr, time."""
    codes = list(pairs)
    value = {}
    for p, code in enumerate(codes):
        for t, pax in enumerate(pairs[code]):
            if pax is not None:
                value[str(p * len(periods) + t)] = pax
    dim = lambda items: {"category": {"index": {c: i for i, c in enumerate(items)}}}  # noqa: E731
    return {"id": ["freq", "unit", "tra_meas", "airp_pr", "time"], "size": [1, 1, 1, len(codes), len(periods)],
            "dimension": {"freq": dim(["M"]), "unit": dim(["PAS"]), "tra_meas": dim(["PAS_CRD"]),
                          "airp_pr": dim(codes), "time": dim(periods)}, "value": value}


class DirectRouteTests(unittest.TestCase):
    start = date(2024, 1, 1)

    def route(self, values: list[int]) -> etl.Route:
        return etl.Route("LGW", "PMI", months(self.start, values))

    def test_three_weekly_months_make_a_seasonal_route(self):
        rows = etl.direct([self.route([0, 0, 0, 0, 5000, 5000, 1200, 0, 0, 0, 0, 0])], self.start, date(2024, 12, 1))
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["seasonal"])
        self.assertEqual(etl.months_text(rows[0]["months_flown"]), "....MJJ.....")

    def test_two_months_or_a_thin_month_do_not_count(self):
        self.assertEqual(etl.direct([self.route([0, 0, 0, 0, 5000, 5000, 1199] + [0] * 5)], self.start, date(2024, 12, 1)), [])

    def test_ten_months_is_all_year(self):
        rows = etl.direct([self.route([2000] * 10 + [0, 0])], self.start, date(2024, 12, 1))
        self.assertFalse(rows[0]["seasonal"])

    def test_a_route_gone_quiet_may_have_ended(self):
        rows = etl.direct([self.route([2000] * 9 + [0, 0, 0])], self.start, date(2024, 12, 1))
        self.assertTrue(rows[0]["maybe_ended"])
        rows = etl.direct([self.route([0] * 4 + [2000] * 5 + [0, 0, 0])], self.start, date(2024, 12, 1))
        self.assertFalse(rows[0]["maybe_ended"])

    def test_mask_is_by_calendar_month_across_a_year_end(self):
        start = date(2025, 9, 1)
        rows = etl.direct([etl.Route("LGW", "PMI", months(start, [2000, 2000, 2000] + [0] * 9))], start, date(2026, 8, 1))
        self.assertEqual(etl.months_text(rows[0]["months_flown"]), "........SON.")

    def test_window_is_the_last_twelve_months(self):
        self.assertEqual(etl.window([self.route([1] * 12)]), (date(2024, 1, 1), date(2024, 12, 1)))
        late = etl.Route("LGW", "PMI", {date(2026, 8, 1): 1})
        self.assertEqual(etl.window([late]), (date(2025, 9, 1), date(2026, 8, 1)))


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        with open(self.dir / "airports.csv", "w", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(HEADER)
            writer.writerows(AIRPORTS)

    def test_eurostat_keeps_english_partners_only(self):
        periods = [f"2024-{m:02d}" for m in range(1, 13)]
        (self.dir / "avia_par_es.json").write_text(json.dumps(jsonstat({
            "ES_LEPA_UK_EGKK": [60000] * 12, "ES_LEPA_UK_EGPH": [9000] * 12,
            "ES_LEMH_UK_EGKK": [None, None, None, None, 3000, 3000, 3000, 3000, None, None, None, None],
            "ES_LEPA_DE_EDDF": [9000] * 12}, periods)))
        source, rows, airports, notes = etl.build(self.dir)
        self.assertEqual(source, "eurostat")
        self.assertEqual([(r["uk_iata"], r["foreign_iata"], r["seasonal"]) for r in rows],
                         [("LGW", "MAH", True), ("LGW", "PMI", False)])
        self.assertEqual(rows[1]["pax_12m"], 720000)
        self.assertIsNone(rows[1]["pax_charter_12m"])
        self.assertEqual(notes, [])

    def test_caa_sums_months_and_fails_on_an_unknown_name(self):
        paths = []
        for m in range(1, 13):
            path = self.dir / f"caa-{m}.csv"
            with open(path, "w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(("rundate", "this_period", "foreign_region", "foreign_country", "UK_airport", "foreign_airport",
                                 "total_pax_this_period", "total_pax_scheduled_this_period", "total_pax_charter_this_period"))
                writer.writerow(("x", f"2025{m:02d}", "EU", "SPAIN", "GATWICK", "PALMA DE MALLORCA", 2000, 1500, 500))
                writer.writerow(("x", f"2025{m:02d}", "EU", "SPAIN", "EDINBURGH", "PALMA DE MALLORCA", 2000, 2000, 0))
                writer.writerow(("x", f"2025{m:02d}", "", "", "GATWICK", "OIL RIGS", 50, 0, 50))
            paths.append(str(path))
        routes = etl.caa_routes(paths, {"PALMA DE MALLORCA": "PMI", "OIL RIGS": "-"})
        self.assertEqual([(r.uk, r.foreign, r.charter) for r in routes], [("LGW", "PMI", 6000)])
        with self.assertRaises(ValueError):
            etl.caa_routes(paths, {"OIL RIGS": "-"})

    def test_caa_names_draft_prefers_the_named_airport(self):
        path = self.dir / "caa.csv"
        path.write_text("this_period,foreign_country,UK_airport,foreign_airport\n202608,SPAIN,GATWICK,BARCELONA\n"
                        "202608,SPAIN,GATWICK,MAHON\n")
        drafted = dict(etl.draft_caa_names(etl.read_airports(self.dir / "airports.csv"), [str(path)], {"ES": "Spain"}))
        self.assertEqual(drafted, {"BARCELONA": "BCN", "MAHON": "MAH"})

    def test_names_file_has_codes(self):
        names = etl.read_caa_names()
        self.assertEqual(names["PALMA DE MALLORCA"], "PMI")
        self.assertTrue(all(code == etl.NOT_AN_AIRPORT or (len(code) == 3 and code.isalnum()) for code in names.values() if code))


class MigrationTests(unittest.TestCase):
    def test_migration_146_tables(self):
        sql = (DEPLOY / "migrations" / "146-flights.sql").read_text()
        for table in ("airport", "airport_route", "airport_route_active"):
            self.assertIn(f"CREATE TABLE IF NOT EXISTS {table} (", sql)
        self.assertIn("months_flown smallint", sql)
        self.assertIn("source IN ('caa', 'eurostat')", sql)


if __name__ == "__main__":
    unittest.main()
