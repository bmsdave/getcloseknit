"""Cross-checks against TfL and Google (docs/reach-map.md section 11): errors in minutes and percent, cached-only
reruns, and the Google check's request shape, cache rules and call cap, with a mocked HTTP layer."""
import argparse
import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

DEPLOY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEPLOY / "routing"))
sys.path.insert(0, str(DEPLOY.parent / "api"))
import google_crosscheck as gc  # noqa: E402
import reach_crosscheck as rc  # noqa: E402
import tfl_crosscheck as tc  # noqa: E402

ORDER = ["uk:lsoa:E01000001", "uk:lsoa:E01000002", "uk:lsoa:E01000003"]
POINTS = {"uk:lsoa:E01000001": (51.5, -0.1), "uk:lsoa:E01000002": (51.6, -0.2), "uk:lsoa:E01000003": (51.4, -0.3)}
NOW = 1_794_000_000.0  # 2026-11-05


def write_packed(folder: Path, band: str, minutes: dict) -> None:
    """minutes[(from, to)] = p50; p10 = p50 - 1, p90 = p50 + 1; missing pairs are 255."""
    n = len(ORDER)
    data = bytearray([255]) * (n * 3 * n)
    for (source, target), value in minutes.items():
        o, d = ORDER.index(source), ORDER.index(target)
        for j, shift in enumerate((-1, 0, 1)):
            data[d * 3 * n + j * n + o] = value + shift
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "order.txt").write_text("".join(f"{area}\n" for area in ORDER))
    (folder / f"{band}.u8").write_bytes(bytes(data))


def write_origins(path: Path) -> None:
    with open(path, "w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["id", "lat", "lon"])
        writer.writerows([area, *point] for area, point in POINTS.items())


def tfl_answer(cache: Path, source: str, target: str, minutes: int, legs=("walking", "tube")) -> None:
    cache.mkdir(parents=True, exist_ok=True)
    tc.cache_path(POINTS[source], POINTS[target], "transit", cache).write_text(json.dumps(
        {"journeys": [{"duration": minutes, "legs": [{"mode": {"id": leg}} for leg in legs]}]}))


class PercentErrors(unittest.TestCase):
    def test_percent_is_of_the_reference(self):
        self.assertAlmostEqual(tc.percent_error(55, 50), 10.0)
        self.assertAlmostEqual(tc.percent_error(45, 50), 10.0)

    def test_errors_give_minutes_and_percent_side_by_side(self):
        stats = tc.errors([(55, 50), (20, 10), (30, 30)])
        self.assertEqual(stats["compared"], 3)
        self.assertEqual(stats["mae"], 5.0)
        self.assertEqual(stats["bias"], 5.0)
        self.assertEqual(stats["mean_abs_pct"], round((10 + 100 + 0) / 3, 1))
        self.assertEqual(stats["median_abs_pct"], 10.0)
        # 20 vs 10 is outside max(5, 2); the others are inside.
        self.assertEqual(stats["within_tolerance"], round(2 / 3, 3))

    def test_a_zero_reference_is_left_out(self):
        self.assertEqual(tc.errors([(3, 0)]), {"compared": 0})

    def test_the_hub_summary_carries_percent(self):
        rows = [{"ours": 55, "tfl": 50, "diff": 5, "agrees": True, "area": "a", "hub": "h", "legs": ""}]
        stats = tc.summary(rows)
        self.assertEqual((stats["mean_abs_pct"], stats["median_abs_pct"], stats["within_tolerance"]), (10.0, 10.0, 1.0))

    def test_the_reach_summary_counts_a_lost_trip_apart(self):
        rows = [{"tfl": 40, "ours": 44}, {"tfl": 40, "ours": None}, {"tfl": None, "ours": 30}]
        stats = rc.summary(rows, "ours")
        self.assertEqual((stats["pairs"], stats["compared"], stats["no_trip"]), (3, 1, 1))
        self.assertEqual((stats["mae"], stats["mean_abs_pct"], stats["agree_share"]), (4.0, 10.0, 1.0))


class CachedOnly(unittest.TestCase):
    def test_offline_never_calls_tfl(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch("urllib.request.urlopen") as urlopen:
            self.assertIsNone(tc.fetch((51.5, -0.1), (51.6, -0.2), "transit", Path(tmp), offline=True))
            urlopen.assert_not_called()

    def test_packed_minutes_read_the_published_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_packed(Path(tmp), "weekday-am", {(ORDER[0], ORDER[1]): 40})
            index, data, n = rc.read_packed(Path(tmp), "weekday-am")
            self.assertEqual(rc.packed_minutes(index, data, n, ORDER[0], ORDER[1]), 40)
            self.assertEqual(rc.packed_minutes(index, data, n, ORDER[0], ORDER[1], 0), 39)
            self.assertEqual(rc.packed_minutes(index, data, n, ORDER[0], ORDER[1], 2), 41)
            self.assertIsNone(rc.packed_minutes(index, data, n, ORDER[1], ORDER[0]))
            self.assertIsNone(rc.packed_minutes(index, data, n, ORDER[0], "uk:lsoa:E09999999"))

    def test_packed_check_compares_every_matrix_with_cached_tfl(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch("urllib.request.urlopen") as urlopen:
            root = Path(tmp)
            write_packed(root / "a", "saturday", {(ORDER[0], ORDER[1]): 44, (ORDER[0], ORDER[2]): 30})
            write_packed(root / "b", "saturday", {(ORDER[0], ORDER[1]): 40})
            write_origins(root / "origins.csv")
            tfl_answer(root / "tfl", ORDER[0], ORDER[1], 40)
            tfl_answer(root / "tfl", ORDER[0], ORDER[2], 20)
            (root / "pairs.csv").write_text(f"band,from,to\nsaturday,{ORDER[0]},{ORDER[1]}\nsaturday,{ORDER[0]},{ORDER[2]}\n"
                                            f"late-evening,{ORDER[1]},{ORDER[2]}\n")
            args = argparse.Namespace(band="saturday", pairs=root / "pairs.csv", origins=root / "origins.csv",
                                      tfl_cache=root / "tfl", out=root / "out", packed=[("all", root / "a"), ("tfl-only", root / "b")])
            report = rc.packed_check(args)
            urlopen.assert_not_called()
            self.assertEqual((report["not_cached"], report["all"]["pairs"]), (0, 2))
            self.assertEqual((report["all"]["mae"], report["all"]["mean_abs_pct"]), (7.0, 30.0))
            self.assertEqual(report["tfl-only"]["no_trip"], 1)
            self.assertTrue((root / "out" / "packed-crosscheck-saturday.csv").exists())


def route(seconds: int, vehicles=("SUBWAY",)) -> dict:
    steps = [{"travelMode": "WALK"}] + [{"travelMode": "TRANSIT", "transitDetails": {"transitLine": {"vehicle": {"type": v}}}}
                                        for v in vehicles] + [{"travelMode": "WALK"}]
    return {"routes": [{"duration": f"{seconds}s", "distanceMeters": 9000, "legs": [{"steps": steps}]}]}


class GoogleRequest(unittest.TestCase):
    def test_transit_departs_at_the_band_middle_in_utc(self):
        self.assertEqual(gc.departure("2026-11-10", "weekday-am"), "2026-11-10T08:30:00Z")
        self.assertEqual(gc.departure("2026-06-09", "weekday-am"), "2026-06-09T07:30:00Z")  # BST
        self.assertEqual(gc.departure("2026-11-14", "saturday"), "2026-11-14T11:30:00Z")

    def test_transit_body_matches_compute_routes(self):
        body = gc.request_body((51.5, -0.1), (51.6, -0.2), "transit", "2026-11-10T08:30:00Z", True)
        self.assertEqual(body["travelMode"], "TRANSIT")
        self.assertEqual(body["origin"], {"location": {"latLng": {"latitude": 51.5, "longitude": -0.1}}})
        self.assertEqual(body["departureTime"], "2026-11-10T08:30:00Z")
        self.assertNotIn("routingPreference", body)

    def test_street_modes(self):
        when = "2026-11-10T08:30:00Z"
        self.assertEqual(gc.request_body((0, 0), (1, 1), "walk", when, True)["travelMode"], "WALK")
        self.assertNotIn("departureTime", gc.request_body((0, 0), (1, 1), "cycle", when, True))
        car = gc.request_body((0, 0), (1, 1), "car", when, True)
        self.assertEqual((car["travelMode"], car["routingPreference"], car["departureTime"]), ("DRIVE", "TRAFFIC_AWARE", when))
        plain = gc.request_body((0, 0), (1, 1), "car", when, False)
        self.assertEqual(plain["routingPreference"], "TRAFFIC_UNAWARE")
        self.assertNotIn("departureTime", plain)
        self.assertEqual((gc.sku("car", True), gc.sku("car", False), gc.sku("transit", True)), ("pro", "essentials", "essentials"))

    def test_fastest_reads_duration_and_vehicles(self):
        minutes, modes = gc.fastest(route(1800, ("BUS", "HEAVY_RAIL")))
        self.assertEqual(minutes, 30.0)
        self.assertEqual(modes, ["WALK", "BUS", "HEAVY_RAIL", "WALK"])
        self.assertIsNone(gc.fastest({}))
        self.assertIsNone(gc.fastest({"error": 403}))


class GoogleRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        write_packed(root / "packed", "weekday-am", {(ORDER[0], ORDER[1]): 33, (ORDER[1], ORDER[2]): 50})
        write_origins(root / "origins.csv")
        tfl_answer(root / "tfl", ORDER[0], ORDER[1], 32)
        (root / "pairs.csv").write_text(f"from,to\n{ORDER[0]},{ORDER[1]}\n{ORDER[1]},{ORDER[2]}\n")
        self.args = argparse.Namespace(mode="transit", band="weekday-am", date="2026-11-10", packed=root / "packed",
                                       origins=root / "origins.csv", pairs=root / "pairs.csv", sample=0, seed=1,
                                       tfl_cache=root / "tfl", drive_traffic="aware", max_calls=100, pause=0,
                                       cache=root / "cache", out=root / "out", dry_run=False)
        self.calls = []

    def tearDown(self):
        self.tmp.cleanup()

    def transport(self, url, body, headers):
        self.calls.append((url, body, headers))
        return route(1800 if body["destination"]["location"]["latLng"]["latitude"] == 51.6 else 2700)

    def test_compares_ours_and_tfl_with_google_in_minutes_and_percent(self):
        report = gc.run(self.args, "test-key", self.transport, NOW)
        url, body, headers = self.calls[0]
        self.assertEqual(url, "https://routes.googleapis.com/directions/v2:computeRoutes")
        self.assertEqual(headers["X-Goog-Api-Key"], "test-key")
        self.assertIn("routes.duration", headers["X-Goog-FieldMask"])
        self.assertEqual(report["calls"], 2)
        # ours 33 vs 30 (10%), 50 vs 45 (11.1%)
        self.assertEqual(report["ours_vs_google"]["mae"], 4.0)
        self.assertEqual(report["ours_vs_google"]["mean_abs_pct"], round((10 + 500 / 45) / 2, 1))
        self.assertEqual(report["tfl_vs_google"]["compared"], 1)
        self.assertEqual(report["ours_vs_tfl"]["mae"], 1.0)
        with open(self.args.cache / "google-transit-weekday-am.csv") as handle:
            self.assertEqual([row["google"] for row in csv.DictReader(handle)], ["30.0", "45.0"])
        self.assertEqual(list(self.args.out.glob("*.csv")), [])

    def test_an_error_is_never_cached(self):
        # Review finding: a 403 from a bad key was cached and stood in for Google for 30 days.
        failing = lambda url, body, headers: (self.calls.append(body), {"error": 403, "message": "denied"})[1]
        gc.run(self.args, "bad-key", failing, NOW)
        self.assertEqual(list(self.args.cache.glob("*.json")), [])
        report = gc.run(self.args, "good-key", self.transport, NOW + 60)
        self.assertEqual((report["calls"], report["ours_vs_google"]["mae"]), (2, 4.0))

    def test_a_second_run_reads_the_cache(self):
        gc.run(self.args, "test-key", self.transport, NOW)
        report = gc.run(self.args, None, self.transport, NOW + 86400)
        self.assertEqual((len(self.calls), report["calls"], report["cached"]), (2, 0, 2))

    def test_responses_expire_after_30_days(self):
        gc.run(self.args, "test-key", self.transport, NOW)
        self.args.date = "2026-12-08"
        report = gc.run(self.args, "test-key", self.transport, NOW + 31 * 86400)
        self.assertEqual(len(list(self.args.cache.glob("*.json"))), 2)
        self.assertEqual((report["expired_purged"], len(self.calls)), (2, 4))

    def test_max_calls_caps_the_calls(self):
        self.args.max_calls = 1
        report = gc.run(self.args, "test-key", self.transport, NOW)
        self.assertEqual((len(self.calls), report["pairs"]), (1, 1))

    def test_dry_run_calls_nothing_and_needs_no_key(self):
        self.args.dry_run = True
        report = gc.run(self.args, None, self.transport, NOW)
        self.assertEqual((self.calls, report["calls"], report["estimated_cost_usd"]), ([], 2, 0.01))

    def test_no_key_stops_with_a_clear_message(self):
        with self.assertRaises(SystemExit) as stop:
            gc.run(self.args, None, self.transport, NOW)
        self.assertIn("GOOGLE_MAPS_API_KEY", str(stop.exception))
        self.assertEqual(self.calls, [])

    def test_the_cache_may_not_sit_in_the_repo(self):
        self.args.cache = DEPLOY / "google-cache"
        with self.assertRaises(SystemExit):
            gc.run(self.args, "test-key", self.transport, NOW)
        self.assertFalse(self.args.cache.exists())

    def test_a_date_google_cannot_plan_stops_before_calling(self):
        self.args.date = "2027-06-01"
        with self.assertRaises(SystemExit):
            gc.run(self.args, "test-key", self.transport, NOW)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
