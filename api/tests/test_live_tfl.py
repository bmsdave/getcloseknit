"""The live TfL Journey Planner check (CLOSE_KNIT_LIVE_TFL, default off): recorded-shape fixtures only, no network.
A measured answer replaces the modelled minutes, a failed must refills from the next candidates, every failure keeps
the modelled fact with a caveat, answers are cached for a week, and the request carries only coordinates."""
import datetime
import json
import os
import socket
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest import mock

from area_api import commute, feature_flags, live_tfl, personal_places
from tests.test_commute import KINGS_CROSS, NETWORK, OFFICE, _connection
from tests.test_production_evidence import OLD_RELEASE

FIXTURES = Path(__file__).parent / "fixtures"
TUESDAY = datetime.date(2026, 10, 27)  # journey_date: Thursday 29 October


def _fixture(name: str) -> bytes:
    return (FIXTURES / f"tfl_journey_{name}.json").read_bytes()


class Fetch:
    """Answers by origin point (the URL path's first coordinates): bytes, or an exception to raise."""

    def __init__(self, answers, default=None):
        self.answers, self.default, self.urls = answers, default, []

    def __call__(self, url, timeout):
        self.urls.append((url, timeout))
        origin = urllib.parse.urlsplit(url).path.split("/")[3]
        answer = self.answers.get(origin, self.default)
        if isinstance(answer, BaseException):
            raise answer
        if callable(answer):
            return answer()
        return answer


def _origin(area: dict) -> str:
    return f"{area['lat']:.5f},{area['lon']:.5f}"


AREAS = [{"geography_id": f"uk:lsoa:E0100000{index}", "name": f"Area {index}", "lon": -0.12 + index / 100,
          "lat": 51.53 + index / 100, "station_walk": 5.0} for index in range(1, 6)]


class LiveTflTests(unittest.TestCase):
    def setUp(self):
        commute.clear_cache()
        personal_places.clear_cache()
        self.addCleanup(commute.clear_cache)
        self.addCleanup(personal_places.clear_cache)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.env = {"CLOSE_KNIT_LIVE_TFL": "1", "CLOSE_KNIT_LIVE_CACHE": os.path.join(directory.name, "live.sqlite"),
                    "CLOSE_KNIT_TFL_APP_KEY": ""}
        patcher = mock.patch.dict(os.environ, self.env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.connection = _connection()
        self.connection.area_points = AREAS
        for area in AREAS:
            self.connection.hub_minutes[(area["geography_id"], "kings-cross", "transit")] = (17, 14, 22)

    def _entry(self, fetch, area_id="uk:lsoa:E01000004"):
        [entry] = commute.area_commute(self.connection, NETWORK, area_id, [OFFICE], OLD_RELEASE, fetch=fetch,
                                       today=TUESDAY)
        return entry

    def test_journey_date_is_the_next_tuesday_to_thursday_two_days_ahead(self):
        self.assertEqual(live_tfl.journey_date(datetime.date(2026, 10, 26)), datetime.date(2026, 10, 28))  # Mon -> Wed
        self.assertEqual(live_tfl.journey_date(TUESDAY), datetime.date(2026, 10, 29))
        self.assertEqual(live_tfl.journey_date(datetime.date(2026, 10, 29)), datetime.date(2026, 11, 3))  # Thu -> Tue

    def test_verify_url_is_api_without_key(self):
        # Round 4 3a: an assistant's fetch tool cannot run TfL's JavaScript planner, so verifyUrl is the keyless
        # JourneyResults JSON for the same points and time (never our app_key); the planner page is planUrl.
        origin, hub, day = (51.532363, -0.095354), (51.5306, -0.1239), datetime.date(2026, 10, 29)
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_TFL_APP_KEY": "secret"}):
            url = live_tfl.verify_url(origin, hub, day)
        self.assertEqual(url, live_tfl.request_url(origin, hub, day))
        self.assertTrue(url.startswith("https://api.tfl.gov.uk/Journey/JourneyResults/51.53236,-0.09535/to/"))
        self.assertNotIn("app_key", url)
        self.assertTrue(live_tfl.plan_url(origin, hub, day).startswith("https://tfl.gov.uk/plan-a-journey/results?"))
        area = AREAS[3]
        measured = self._entry(Fetch({_origin(area): _fixture("old_street_kx")}))["fact"]
        hub = (KINGS_CROSS["latitude"], KINGS_CROSS["longitude"])
        point = (area["lat"], area["lon"])
        self.assertEqual(measured["verifyUrl"], live_tfl.verify_url(point, hub, datetime.date(2026, 10, 29)))
        self.assertEqual(measured["planUrl"], live_tfl.plan_url(point, hub, datetime.date(2026, 10, 29)))
        self.assertEqual(measured["label"], f"{measured['value']} min, TfL Journey Planner, Thu 08:30")
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_LIVE_TFL": "0"}):
            modelled = self._entry(Fetch({}))["fact"]
        self.assertEqual((modelled["quality"], modelled["verifyUrl"]), ("modelled", measured["verifyUrl"]))
        self.assertEqual(modelled["planUrl"], measured["planUrl"])

    def test_source_carries_the_attribution_tfl_asks_for(self):
        # TfL's transport data terms (DATA-LICENCES.md, TfL Journey Planner row): "Powered by TfL Open Data" and both
        # the OS and the Geomni statements with the Information; every live fact names them in its source.
        for line in ("Powered by TfL Open Data", "Contains OS data © Crown copyright and database rights 2016",
                     "Geomni UK Map data © and database rights [2019]"):
            self.assertIn(line, live_tfl.SOURCE)
        from area_api import facts
        measured = facts.minutes_fact(22, "measured", basis="tfl-journey-planner", verify_url=None)
        self.assertEqual(measured["source"], live_tfl.SOURCE)

    def test_measured_overrides_modelled(self):
        area = AREAS[3]
        fetch = Fetch({_origin(area): _fixture("old_street_kx")})
        entry = self._entry(fetch)
        walk = commute.whole_minutes(commute.last_leg_minutes(commute.nearest_hub([KINGS_CROSS], 51.5353, -0.1246)[1]))
        fact = entry["fact"]
        self.assertEqual((fact["quality"], fact["basis"], fact["value"]), ("measured", "tfl-journey-planner", 26 + walk))
        self.assertEqual(fact["source"], live_tfl.SOURCE)
        self.assertEqual(fact["range"], [26, 26 + walk])  # TfL to the hub, then our walk on
        self.assertEqual(entry["modes"]["transit"]["range"], [26, 26 + walk])
        self.assertEqual((fact["lines"], fact["changes"], fact["departs"]), (["Northern"], 0, "2026-10-29T08:30"))
        self.assertTrue(fact["verifyUrl"].startswith("https://api.tfl.gov.uk/Journey/JourneyResults/"))
        self.assertIn("20261029", fact["verifyUrl"])
        # The JP route is both the headline and the example, and it adds up to the minutes shown.
        self.assertEqual(entry["modes"]["transit"]["minutes"], fact["value"])
        [route] = entry["routes"]
        self.assertEqual((route["source"], route["representative"], route["totalMinutes"]),
                         ("tfl-journey-planner", True, fact["value"]))
        self.assertEqual(route["origin"], {"kind": "lsoa-point", "geographyId": "uk:lsoa:E01000004"})
        self.assertEqual(route["legs"][-1], {"mode": "walk", "to": OFFICE["label"], "minutes": walk})
        self.assertEqual(sum(leg["minutes"] + leg.get("waitMinutes", 0) for leg in route["legs"]), fact["value"])
        self.assertEqual([leg.get("line") for leg in route["legs"] if leg["mode"] == "tube"], ["Northern"])

    def test_the_measured_minutes_never_undercut_tfls_own_journey(self):
        # r5 family-mover, Highams Park -> the Liverpool St pin: TfL walks 8 min from the rail station to the hub's
        # point ("1 LIVERPOOL STREET"), and the pin is 140 m further on. Asked to the pin itself TfL gives 41 min
        # (11 min on foot from the station), so the station walk is TfL's and our hub-to-place leg follows it: a
        # straight-line walk from the platform in its place (6 min) would show 37, under TfL's own 39 to the hub.
        hub = {"id": "liverpool-street", "latitude": 51.517663, "longitude": -0.084481}
        pair = {"areaId": "uk:lsoa:E01004379", "origin": (51.61014, -0.00149), "hub": hub, "lastLegMinutes": 2.0,
                "fact": {"value": 47, "quality": "modelled"}}
        journey = live_tfl.parse(json.loads(_fixture("highams_park_lst")))
        fact = live_tfl._measured(pair, journey, datetime.date(2026, 11, 3))
        self.assertGreaterEqual(fact["value"], journey["minutes"])
        self.assertEqual((fact["value"], fact["hubMinutes"]), (41, 39))
        self.assertEqual(fact["legs"][-1]["to"], "1 LIVERPOOL STREET, LONDON")

    def test_a_stalled_call_is_asked_once_more(self):
        # Measured 2026-11-05: 6 of 27 calls stalled past 3 s, some past 15 s; asked again, 4 answered in about 1 s.
        answer = _fixture("old_street_kx").encode() if isinstance(_fixture("old_street_kx"), str) else _fixture("old_street_kx")
        calls = []

        def stalls_once(url, timeout):
            calls.append(timeout)
            if len(calls) == 1:
                raise TimeoutError("timed out")
            return answer
        self.assertIsNotNone(live_tfl._ask(stalls_once, "url", "pair"))
        self.assertEqual(calls, [live_tfl.CALL_TIMEOUT_S] * 2)

    def test_a_busy_tfl_is_asked_once_more_and_a_refusal_is_not(self):
        def fails(code, seen):
            def fetch(url, timeout):
                seen.append(url)
                raise urllib.error.HTTPError(url, code, "no", {}, None)
            return fetch
        busy, refused = [], []
        self.assertIsNone(live_tfl._ask(fails(503, busy), "url", "pair"))
        self.assertIsNone(live_tfl._ask(fails(404, refused), "url", "pair"))
        self.assertEqual((len(busy), len(refused)), (2, 1))

    def test_a_measured_range_runs_from_tfl_to_the_hub_to_our_walk_on(self):
        # Our walk on from the hub is an estimate: Canary Wharf rows read 3 over TfL to the pin, Liverpool St rows
        # about right. TfL is never asked for the pin, so the range says what is measured and what is ours.
        hub = {"id": "canary-wharf", "latitude": 51.504907, "longitude": -0.019079}
        pair = {"areaId": "uk:lsoa:E01000001", "origin": (51.48, 0.1), "hub": hub, "lastLegMinutes": 2.0,
                "fact": {"value": 40, "quality": "modelled"}}
        fact = live_tfl._measured(pair, {"minutes": 43, "legs": [], "lines": [], "modes": [], "changes": 0},
                                  datetime.date(2026, 11, 3))
        self.assertEqual((fact["value"], fact["range"], fact["walkOnMinutes"]), (45, [43, 45], 2))
        self.assertEqual(fact["quality"], "measured")

    def test_verify_refills_from_the_next_candidates(self):
        # A must of 40: area 1 measures 41 + walk (fails), so area 3 is checked in its place; area 4 never is.
        fetch = Fetch({_origin(AREAS[0]): _fixture("slow")}, default=_fixture("old_street_kx"))
        ids = [area["geography_id"] for area in AREAS]
        place = {**OFFICE, "targetMinutes": 40}
        checked = live_tfl.verify(self.connection, NETWORK, OLD_RELEASE, ids, [place], 2, fetch=fetch, today=TUESDAY)
        self.assertEqual(list(checked), ids[:3])
        self.assertTrue(all(facts["office"]["quality"] == "measured" for facts in checked.values()))
        self.assertGreater(checked[ids[0]]["office"]["value"], 40)
        self.assertEqual(len(fetch.urls), 3)
        self.assertTrue(all(timeout == live_tfl.CALL_TIMEOUT_S for _, timeout in fetch.urls))

    def test_verify_asks_until_top_n_pass_within_its_cap(self):
        # r5 L-live-musts: every row find_areas shows is measured, so the walk goes on until n pass; a must TfL
        # could not measure does not pass, and max_areas bounds the calls.
        fetch = Fetch({_origin(AREAS[0]): TimeoutError("down")}, default=_fixture("old_street_kx"))
        ids = [area["geography_id"] for area in AREAS]
        place = {**OFFICE, "targetMinutes": 40, "must": True}
        checked = live_tfl.verify(self.connection, NETWORK, OLD_RELEASE, ids, [place], 2, fetch=fetch, today=TUESDAY)
        self.assertEqual(list(checked), ids[:3])
        self.assertEqual(checked[ids[0]]["office"]["quality"], "modelled")
        capped = live_tfl.verify(self.connection, NETWORK, OLD_RELEASE, ids, [place], 5, max_areas=2, fetch=fetch,
                                 today=TUESDAY)
        self.assertEqual(list(capped), ids[:2])
        soft = {**OFFICE, "targetMinutes": 20, "must": False}
        self.assertFalse(live_tfl.passes({"office": {"quality": "measured", "value": 27}}, [soft]))
        self.assertTrue(live_tfl.passes({"office": {"quality": "modelled", "value": 27}}, [soft]))
        self.assertFalse(live_tfl.passes({}, [place]))

    def test_failures_keep_the_modelled_fact_with_a_caveat(self):
        def http(code):
            return urllib.error.HTTPError("https://api.tfl.gov.uk/x", code, "error", {}, None)

        modelled = commute.commute_fact(self.connection, NETWORK, OLD_RELEASE, "uk:lsoa:E01000004", OFFICE,
                                        today=TUESDAY)
        for name, answer in (("timeout", socket.timeout("timed out")), ("429", http(429)), ("503", http(503)),
                             ("garbage", _fixture("garbage")), ("not json", b"<html>busy</html>"),
                             ("url", urllib.error.URLError("refused"))):
            with self.subTest(name):
                commute.clear_cache()
                with mock.patch.dict(os.environ, {"CLOSE_KNIT_LIVE_CACHE": self.env["CLOSE_KNIT_LIVE_CACHE"] + name}):
                    entry = self._entry(Fetch({}, default=answer))
                self.assertEqual(entry["fact"], {**modelled, "caveat": live_tfl.FALLBACK_CAVEAT})
                self.assertEqual(entry["fact"]["quality"], "modelled")
                self.assertNotEqual(entry["routes"][0].get("source"), "tfl-journey-planner")

    def test_the_stage_stops_at_its_cap(self):
        def slow():
            time.sleep(1.0)
            return _fixture("old_street_kx")

        pairs = [commute.live_pair(self.connection, NETWORK, OLD_RELEASE, area["geography_id"], OFFICE, TUESDAY)
                 for area in AREAS]
        started = time.monotonic()
        facts = live_tfl.measure(pairs, fetch=Fetch({}, default=slow), today=TUESDAY, stage_timeout=0.2)
        self.assertLess(time.monotonic() - started, 0.8)
        self.assertEqual({fact["quality"] for fact in facts}, {"modelled"})
        self.assertTrue(all(fact["caveat"] == live_tfl.FALLBACK_CAVEAT for fact in facts))

    def test_a_refused_token_skips_the_call(self):
        pairs = [commute.live_pair(self.connection, NETWORK, OLD_RELEASE, area["geography_id"], OFFICE, TUESDAY)
                 for area in AREAS]
        fetch = Fetch({}, default=_fixture("old_street_kx"))
        with mock.patch.object(live_tfl, "KEYLESS_PER_MINUTE", 2):
            facts = live_tfl.measure(pairs, fetch=fetch, today=TUESDAY)
        self.assertEqual([fact["quality"] for fact in facts], ["measured"] * 2 + ["modelled"] * 3)
        self.assertEqual(len(fetch.urls), 2)

    def test_cache_hit(self):
        fetch = Fetch({}, default=_fixture("old_street_kx"))
        first = self._entry(fetch)
        commute.clear_cache()
        again = self._entry(Fetch({}, default=socket.timeout("down")))
        self.assertEqual(again["fact"], first["fact"])
        self.assertEqual(len(fetch.urls), 1)
        self.assertEqual(live_tfl.cache_key("uk:lsoa:E01000004", "kings-cross", datetime.date(2026, 10, 29)),
                         "uk:lsoa:E01000004|kings-cross|wkday-0830|2026-W44")
        # A week on, the answer is fetched again.
        later = time.time() + live_tfl.CACHE_TTL_S + 1
        with mock.patch.object(live_tfl.time, "time", return_value=later):
            commute.clear_cache()
            stale = Fetch({}, default=_fixture("slow"))
            self._entry(stale)
        self.assertEqual(len(stale.urls), 1)

    def test_expired_answers_are_deleted(self):
        with tempfile.TemporaryDirectory() as directory:
            store = live_tfl._Store(os.path.join(directory, "cache.sqlite"))
            self.addCleanup(store.close)
            week_ago = time.time() - live_tfl.CACHE_TTL_S - 1
            with mock.patch.object(live_tfl.time, "time", return_value=week_ago):
                store.put("old", {"minutes": 20})
            with mock.patch.object(live_tfl, "SWEEP_EVERY", 1):
                store.put("new", {"minutes": 25})
            keys = [row[0] for row in store._connection().execute("SELECT key FROM journey")]
        self.assertEqual(keys, ["new"])

    def test_flag_off_no_op(self):
        fetch = Fetch({}, default=_fixture("old_street_kx"))
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_LIVE_TFL": "", "CLOSE_KNIT_ACCESS": "private"}):
            self.assertFalse(feature_flags.live_tfl())  # off in the preview too: only "1" turns it on
            entry = self._entry(fetch)
            ids = [area["geography_id"] for area in AREAS]
            self.assertEqual(live_tfl.verify(self.connection, NETWORK, OLD_RELEASE, ids, [OFFICE], 2, fetch=fetch), {})
        self.assertEqual(fetch.urls, [])
        self.assertEqual(entry["fact"], commute.commute_fact(self.connection, NETWORK, OLD_RELEASE,
                                                             "uk:lsoa:E01000004", OFFICE, today=TUESDAY))
        self.assertNotIn("caveat", entry["fact"])

    def test_request_url_carries_only_coordinates(self):
        fetch = Fetch({}, default=_fixture("old_street_kx"))
        self._entry(fetch)
        [(url, _)] = fetch.urls
        parts = urllib.parse.urlsplit(url)
        self.assertEqual((parts.scheme, parts.netloc), ("https", "api.tfl.gov.uk"))
        area = AREAS[3]
        self.assertEqual(parts.path, f"/Journey/JourneyResults/{_origin(area)}/to/"
                                     f"{KINGS_CROSS['latitude']:.5f},{KINGS_CROSS['longitude']:.5f}")
        self.assertEqual(urllib.parse.parse_qs(parts.query), {"date": ["20261029"], "time": ["0830"],
                                                               "timeIs": ["Departing"],
                                                               "journeyPreference": ["leasttime"]})
        pin = OFFICE["target"]
        self.assertNotIn(f"{pin['latitude']:.4f}", url)  # the pin never leaves us: the walk from the hub is ours
        self.assertNotIn("office", url.lower())
        commute.clear_cache()
        keyed = Fetch({}, default=_fixture("old_street_kx"))
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_TFL_APP_KEY": "test-key",
                                          "CLOSE_KNIT_LIVE_CACHE": self.env["CLOSE_KNIT_LIVE_CACHE"] + "keyed"}):
            self._entry(keyed)
        self.assertEqual(urllib.parse.parse_qs(urllib.parse.urlsplit(keyed.urls[0][0]).query)["app_key"], ["test-key"])

    def test_parse_reads_the_quickest_journey(self):
        journey = live_tfl.parse(json.loads(_fixture("old_street_kx")))
        self.assertEqual((journey["minutes"], journey["lines"], journey["modes"], journey["changes"]),
                         (26, ["Northern"], ["walking", "tube"], 0))
        self.assertEqual(live_tfl.parse(json.loads(_fixture("slow")))["changes"], 1)
        self.assertIsNone(live_tfl.parse(json.loads(_fixture("garbage"))))
        self.assertIsNone(live_tfl.parse({"journeys": []}))
        self.assertIsNone(live_tfl.parse(["not", "a", "result"]))


if __name__ == "__main__":
    unittest.main()
