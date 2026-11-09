"""The reach map's HTTP routes (docs/reach-map.md section 4): the shared fixture (contracts/fixtures/reach.json) through
FastAPI, with the flag on, off and on without the weak bands."""
import base64
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from tests.test_production_evidence import seed_production_fixture

try:
    from fastapi.testclient import TestClient

    import area_api.app as app_module
    from area_api import commute, feature_flags, personal_places
    from area_api.evidence import EvidenceReader
except ImportError:  # pragma: no cover - dependency-free environments
    TestClient = None

FIXTURE = json.loads((Path(__file__).resolve().parents[2] / "contracts" / "fixtures" / "reach.json").read_text())
NETWORK = {"id": "net-test", "timetable_source_release_id": "src-tfl-timetables-test"}
FIRST, SECOND = FIXTURE["order"][0], FIXTURE["order"][1]
ALL_FLAGS = {"CLOSE_KNIT_REACH_MAP": "1", "CLOSE_KNIT_REACH_WEAK_BANDS": "1"}
EVERY_FLAG = {**ALL_FLAGS, "CLOSE_KNIT_REACH_ALL_TRANSPORT": "1", "CLOSE_KNIT_REACH_STREET_MODES": "1"}
META_NULL = ("networkReleaseId", "orderHash", "order", "points", "nationalRailOnly", "defaultBand", "bands",
             "attribution", "caveats", "pinBlend")
ROW_NULL = ("matrixVersion", "orderHash", "encoding", "length", "p10", "p50", "p90")


def reach_rows() -> dict:
    """reach_matrix as FakeConnection serves it: (band, destination) -> bytes, from the shared fixture."""
    return {(band, destination): {"matrix_version": FIXTURE["version"][band],
                                  **{key: bytes(row[key]) for key in ("p10", "p50", "p90")}}
            for band, rows in FIXTURE["rows"].items() for destination, row in rows.items()}


def reach_connection():
    connection = seed_production_fixture()
    connection.network = NETWORK
    connection.reach_rows = reach_rows()
    connection.area_points = [
        {"geography_id": area_id, "name": area_id, "lon": lon, "lat": lat, "station_walk": 6.0}
        for area_id, (lon, lat) in zip(FIXTURE["order"], FIXTURE["points"])]
    connection.nr_stations = [{"geography_id": FIXTURE["order"][2], "name": "Lea Bridge", "modes": ["national-rail"]}]
    return connection


@unittest.skipIf(TestClient is None, "dependencies are not installed")
class ReachRouteBase(unittest.TestCase):
    def setUp(self):
        commute.clear_cache()
        personal_places.clear_cache()
        self.connection = reach_connection()
        self.previous = app_module._reader
        app_module._reader = EvidenceReader(connect=lambda: self.connection)
        self.client = TestClient(app_module.app, raise_server_exceptions=False)
        self.addCleanup(self._restore)

    def _restore(self):
        app_module._reader = self.previous

    def _get(self, path, env=ALL_FLAGS, **params):
        with mock.patch.dict(os.environ, env, clear=False):
            for name in set(EVERY_FLAG) - set(env):
                os.environ.pop(name, None)
            return self.client.get(path, params=params)


@unittest.skipIf(TestClient is None, "dependencies are not installed")
class ReachRouteTests(ReachRouteBase):
    def test_meta_gives_the_order_points_and_bands(self):
        answer = self._get("/api/v1/reach/meta")
        self.assertEqual(answer.status_code, 200, answer.text)
        self.assertEqual(answer.headers["cache-control"], "public, max-age=300")
        body = answer.json()
        self.assertEqual(body["schemaVersion"], "reach-meta.v1")
        self.assertEqual((body["available"], body["reason"], body["withheld"]),
                         (True, None, ["reachAllTransport", "reachStreetModes", "reachExactPins"]))
        self.assertEqual(body["networkReleaseId"], NETWORK["id"])
        self.assertEqual(body["orderHash"], FIXTURE["orderHash"])
        self.assertEqual(body["order"], FIXTURE["order"])
        self.assertEqual(body["points"], FIXTURE["points"])
        self.assertEqual(body["nationalRailOnly"], FIXTURE["nationalRailOnly"])
        self.assertEqual((body["unreachable"], body["capMinutes"], body["rangeMarginMinutes"]), (255, 120, 10))
        self.assertEqual(body["defaultBand"], "weekday-am")
        self.assertEqual(body["attribution"], "Powered by TfL Open Data")
        self.assertTrue(body["caveats"])
        bands = {band["id"]: band for band in body["bands"]}
        self.assertEqual(list(bands), ["weekday-am", "weekday-day", "weekday-pm", "late-evening", "saturday"])
        self.assertEqual(bands["weekday-am"], {
            "id": "weekday-am", "label": "Weekday morning", "departure": "Tuesday 08:00-09:00",
            "confidence": "normal", "status": "ready", "version": FIXTURE["version"]["weekday-am"], "caveat": None})
        self.assertEqual((bands["weekday-day"]["status"], bands["weekday-day"]["version"]), ("not-loaded", None))
        self.assertEqual((bands["saturday"]["status"], bands["saturday"]["confidence"]), ("ready", "low"))
        self.assertIn("under-reports", bands["saturday"]["caveat"])

    def test_a_row_is_the_base64_of_each_percentile(self):
        answer = self._get(f"/api/v1/reach/rows/{FIRST}")
        self.assertEqual(answer.status_code, 200, answer.text)
        body = answer.json()
        self.assertEqual(body["schemaVersion"], "reach-row.v1")
        self.assertEqual((body["lsoaId"], body["band"]), (FIRST, "weekday-am"))
        self.assertEqual((body["matrixVersion"], body["orderHash"]), (FIXTURE["version"]["weekday-am"],
                                                                     FIXTURE["orderHash"]))
        self.assertEqual((body["encoding"], body["length"]), ("base64-u8", 4))
        self.assertEqual(body["p50"], "AB8wJg==")  # expected answer 1
        self.assertEqual(self._get(f"/api/v1/reach/rows/{SECOND}").json()["p50"], "IQAPdg==")  # expected answer 2
        self.assertEqual(list(base64.b64decode(body["p90"])), FIXTURE["rows"]["weekday-am"][FIRST]["p90"])

    def test_a_row_is_immutable_only_at_its_own_version(self):
        immutable = self._get(f"/api/v1/reach/rows/{FIRST}", v=FIXTURE["version"]["weekday-am"])
        self.assertEqual(immutable.headers["cache-control"], app_module.IMMUTABLE)
        for params in ({}, {"v": "stale"}):
            self.assertEqual(self._get(f"/api/v1/reach/rows/{FIRST}", **params).headers["cache-control"],
                             app_module.PACK_CACHE)

    def test_the_saturday_row_is_its_own(self):
        body = self._get(f"/api/v1/reach/rows/{FIRST}", band="saturday").json()
        self.assertEqual(list(base64.b64decode(body["p50"])), FIXTURE["rows"]["saturday"][FIRST]["p50"])
        self.assertEqual(body["matrixVersion"], FIXTURE["version"]["saturday"])

    def test_flag_off_keeps_every_key_with_no_sql(self):
        # Expected answer 13.
        on_meta, on_row = self._get("/api/v1/reach/meta").json(), self._get(f"/api/v1/reach/rows/{FIRST}").json()
        self.connection.statements.clear()
        for band in ("weekday-am", "saturday"):
            meta = self._get("/api/v1/reach/meta", env={})
            row = self._get(f"/api/v1/reach/rows/{FIRST}", env={}, band=band)
            self.assertEqual(self.connection.statements, [])
            self.assertEqual((meta.status_code, row.status_code), (200, 200))
            self.assertEqual(meta.headers["cache-control"], "public, max-age=300")
            self.assertEqual(row.headers["cache-control"], "public, max-age=300")
            for body, nulled in ((meta.json(), META_NULL), (row.json(), ROW_NULL)):
                self.assertEqual((body["available"], body["reason"], body["withheld"]),
                                 (False, "withheld", ["reachMap"]))
                for key in nulled:
                    self.assertIsNone(body[key], key)
            self.assertEqual(set(meta.json()), set(on_meta))
            self.assertEqual(set(row.json()), set(on_row))
            self.assertEqual((meta.json()["unreachable"], meta.json()["capMinutes"],
                              meta.json()["rangeMarginMinutes"]), (255, 120, 10))
            self.assertEqual((row.json()["lsoaId"], row.json()["band"]), (FIRST, band))

    def test_a_weak_band_with_its_flag_off_is_withheld(self):
        # Expected answer 14.
        env = {"CLOSE_KNIT_REACH_MAP": "1"}
        row = self._get(f"/api/v1/reach/rows/{FIRST}", env=env, band="saturday").json()
        self.assertEqual((row["available"], row["reason"], row["withheld"]), (False, "withheld", ["reachWeakBands"]))
        self.assertIsNone(row["p50"])
        self.assertEqual(self._get(f"/api/v1/reach/rows/{FIRST}", env=env).json()["p50"], "AB8wJg==")
        meta = self._get("/api/v1/reach/meta", env=env).json()
        bands = {band["id"]: band for band in meta["bands"]}
        self.assertEqual((meta["available"], meta["withheld"][0]), (True, "reachWeakBands"))
        self.assertEqual((bands["saturday"]["status"], bands["saturday"]["version"]), ("withheld", None))
        self.assertEqual(bands["weekday-am"]["status"], "ready")

    def test_checks_run_in_order_and_the_first_two_with_the_flag_off(self):
        for env in (ALL_FLAGS, {}):
            bad_area = self._get("/api/v1/reach/rows/uk:msoa:E02000001", env=env, band="nope")
            self.assertEqual((bad_area.status_code, bad_area.json()["detail"]["error"]), (400, "invalid-area"))
            bad_band = self._get(f"/api/v1/reach/rows/{FIRST}", env=env, band="nope")
            self.assertEqual((bad_band.status_code, bad_band.json()["detail"]["error"]), (400, "invalid-band"))
            self.assertEqual(bad_band.json()["detail"]["allowed"],
                             ["weekday-am", "weekday-day", "weekday-pm", "late-evening", "saturday"])

    def test_a_band_that_is_not_loaded_says_so(self):
        answer = self._get(f"/api/v1/reach/rows/{FIRST}", band="weekday-pm")
        self.assertEqual(answer.status_code, 200)
        body = answer.json()
        self.assertEqual((body["available"], body["reason"], body["withheld"]), (False, "not-loaded", []))
        self.assertIsNone(body["p50"])

    def test_nothing_loaded_reads_not_loaded_also_with_no_table(self):
        for rows in ({}, None):
            commute.clear_cache()
            self.connection.reach_rows = rows
            meta = self._get("/api/v1/reach/meta")
            self.assertEqual(meta.status_code, 200, meta.text)
            body = meta.json()
            self.assertEqual((body["available"], body["reason"]), (False, "not-loaded"))
            self.assertEqual({band["status"] for band in body["bands"]}, {"not-loaded"})
            self.assertEqual(self._get(f"/api/v1/reach/rows/{FIRST}").json()["reason"], "not-loaded")

    def test_no_network_reads_not_loaded(self):
        self.connection.network = None
        body = self._get("/api/v1/reach/meta").json()
        self.assertEqual((body["available"], body["reason"], body["networkReleaseId"]), (False, "not-loaded", None))

    def test_a_valid_id_with_no_row_is_outside_reach(self):
        # Expected answer 12.
        answer = self._get(f"/api/v1/reach/rows/{FIXTURE['outsideLondon']}")
        self.assertEqual(answer.status_code, 404)
        self.assertEqual(answer.json()["detail"]["error"], "outside-reach")
        self.assertIn("London only", answer.json()["detail"]["message"])


def matrix_rows(mode: str, band: str, version: str, faster: int) -> dict:
    """Another matrix from the fixture's morning: `faster` minutes off every reachable cell."""
    return {(mode, band, destination): {"matrix_version": version, **{
        key: bytes(255 if value == 255 else max(0, value - faster) for value in row[key])
        for key in ("p10", "p50", "p90")}} for destination, row in FIXTURE["rows"]["weekday-am"].items()}


@unittest.skipIf(TestClient is None, "dependencies are not installed")
class ReachModeTests(ReachRouteBase):
    """The all-transport matrix and the street modes, each behind its own flag (docs/reach-map.md section 11)."""

    def setUp(self):
        super().setUp()
        self.connection.reach_rows = {**reach_rows(), **matrix_rows("transit-all", "weekday-am", "all-am", 3),
                                      **matrix_rows("transit-all", "saturday", "all-sat", 2),
                                      **matrix_rows("walk", "any", "walk-1", 0), **matrix_rows("car", "any", "car-1", 1)}

    def test_all_transport_serves_its_own_matrix(self):
        body = self._get("/api/v1/reach/meta", EVERY_FLAG).json()
        self.assertEqual(body["transitSource"], "all")
        self.assertEqual(body["nationalRailOnly"], [])
        self.assertIn("National Rail", body["attribution"])
        self.assertNotIn("not modelled", " ".join(body["caveats"]))
        bands = {band["id"]: band for band in body["bands"]}
        self.assertEqual(bands["weekday-am"]["version"], "all-am")
        self.assertEqual(bands["saturday"]["confidence"], "normal")
        self.assertIsNone(bands["saturday"]["caveat"])
        self.assertEqual(bands["weekday-day"]["status"], "not-loaded")

    def test_all_transport_off_serves_the_tfl_matrix_though_loaded(self):
        body = self._get("/api/v1/reach/meta", ALL_FLAGS).json()
        self.assertEqual(body["transitSource"], "tfl")
        self.assertEqual(body["nationalRailOnly"], FIXTURE["nationalRailOnly"])
        self.assertEqual({band["id"]: band["version"] for band in body["bands"]}["weekday-am"],
                         FIXTURE["version"]["weekday-am"])
        self.assertIn("reachAllTransport", body["withheld"])
        self.assertIn("reachStreetModes", body["withheld"])

    def test_all_transport_not_loaded_falls_back_to_tfl(self):
        self.connection.reach_rows = reach_rows()
        self.assertEqual(self._get("/api/v1/reach/meta", EVERY_FLAG).json()["transitSource"], "tfl")

    def test_transit_row_follows_the_flag(self):
        path = f"/api/v1/reach/rows/{FIXTURE['order'][0]}"
        self.assertEqual(self._get(path, EVERY_FLAG).json()["matrixVersion"], "all-am")
        self.assertEqual(self._get(path, ALL_FLAGS).json()["matrixVersion"], FIXTURE["version"]["weekday-am"])

    def test_modes_list_what_is_ready(self):
        modes = {mode["id"]: mode for mode in self._get("/api/v1/reach/meta", EVERY_FLAG).json()["modes"]}
        self.assertEqual(modes["walk"]["status"], "ready")
        self.assertEqual(modes["walk"]["version"], "walk-1")
        self.assertEqual(modes["cycle"]["status"], "not-loaded")
        self.assertEqual(modes["transit"]["status"], "ready")

    def test_street_modes_off_are_withheld(self):
        modes = {mode["id"]: mode for mode in self._get("/api/v1/reach/meta", ALL_FLAGS).json()["modes"]}
        self.assertEqual(modes["walk"]["status"], "withheld")
        self.assertIsNone(modes["walk"]["version"])
        body = self._get(f"/api/v1/reach/rows/{FIXTURE['order'][0]}", ALL_FLAGS, mode="walk").json()
        self.assertFalse(body["available"])
        self.assertEqual(body["withheld"], ["reachStreetModes"])
        self.assertIsNone(body["p50"])

    def test_a_street_row_has_no_band(self):
        body = self._get(f"/api/v1/reach/rows/{FIXTURE['order'][0]}", EVERY_FLAG, mode="car", band="saturday").json()
        self.assertTrue(body["available"])
        self.assertEqual((body["mode"], body["band"], body["matrixVersion"]), ("car", "any", "car-1"))

    def test_an_unknown_mode_is_refused(self):
        response = self._get(f"/api/v1/reach/rows/{FIXTURE['order'][0]}", EVERY_FLAG, mode="hover")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"]["error"], "invalid-mode")


class ReachFlagTests(unittest.TestCase):
    def test_flags_are_default_off_and_follow_the_preview(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertFalse(feature_flags.reach_map())
            self.assertFalse(feature_flags.reach_weak_bands())
            self.assertEqual(feature_flags.withheld(("reachMap", "reachWeakBands")), ["reachMap", "reachWeakBands"])
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_ACCESS": "private"}, clear=True):
            self.assertTrue(feature_flags.reach_map())
            self.assertTrue(feature_flags.reach_weak_bands())
            with feature_flags.public_call():
                self.assertFalse(feature_flags.reach_map())

    def test_the_new_modes_are_default_off_and_need_the_map(self):
        for name, check in (("CLOSE_KNIT_REACH_ALL_TRANSPORT", feature_flags.reach_all_transport),
                            ("CLOSE_KNIT_REACH_STREET_MODES", feature_flags.reach_street_modes)):
            with mock.patch.dict(os.environ, {name: "1"}, clear=True):
                self.assertFalse(check())
            with mock.patch.dict(os.environ, {name: "1", "CLOSE_KNIT_REACH_MAP": "1"}, clear=True):
                self.assertTrue(check())

    def test_the_weak_bands_need_the_map(self):
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_REACH_WEAK_BANDS": "1"}, clear=True):
            self.assertFalse(feature_flags.reach_weak_bands())
        with mock.patch.dict(os.environ, ALL_FLAGS, clear=True):
            self.assertTrue(feature_flags.reach_weak_bands())
            self.assertEqual(feature_flags.withheld(("reachMap", "reachWeakBands")), [])
