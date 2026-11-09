"""find_areas in live use: a database timeout names its stage and says how to retry, validation messages teach the
next call, the same-type price levels are read once per release, and a start-up warm-up fills the caches."""
import contextlib
import logging
import os
import unittest
from unittest import mock

from tests.test_home_search import _crime_rows, _level36, _lsoa, _ManyAreasReader

try:
    from psycopg.errors import QueryCanceled

    from area_api import errors, evidence, home_search, live_tfl, repository, tools, warm_up
except ImportError:  # pragma: no cover - dependency-free environments
    tools = None


def _context(rows):
    areas = {_lsoa(0): "Camden", _lsoa(1): "Hackney"}
    return tools.ToolContext(reader=_ManyAreasReader(areas), load_match_rows=rows, load_zone_lsoas=lambda zones: None)


ARGS = {"max_budget": 600_000, "bedrooms": 2, "priorities": [{"factor": "crime", "importance": 4}]}


@unittest.skipIf(tools is None, "pydantic is not installed")
class TimeoutTests(unittest.TestCase):
    def test_a_database_timeout_names_the_stage_and_how_to_retry(self):
        def slow(profile, served=None):
            raise QueryCanceled("canceling statement due to statement timeout")
        with self.assertLogs("area_api.home_search", logging.WARNING) as logged:
            with self.assertRaises(QueryCanceled) as raised:
                tools.call_tool("find_areas", _context(slow), ARGS)
        code, message = errors.classify(raised.exception)
        self.assertEqual(code, "query-timeout")
        self.assertIn("match-rows", message)  # the stage it ran out of time in
        self.assertIn("retry once", message)
        self.assertIn("regions", message)  # how to make the next call lighter
        self.assertTrue(any("code=query-timeout stage=match-rows" in line for line in logged.output))

    def test_a_slow_call_logs_its_stages(self):
        with mock.patch.object(home_search, "SLOW_LOG_SECONDS", 0), \
                self.assertLogs("area_api.home_search", logging.INFO) as logged:
            tools.call_tool("find_areas", _context(_crime_rows({_lsoa(0): 10, _lsoa(1): 20})), ARGS)
        line = next(line for line in logged.output if "find-areas code=slow" in line)
        for stage in ("match-rows", "pack", "select", "levels"):
            self.assertIn(f"{stage}=", line)


@unittest.skipIf(tools is None, "pydantic is not installed")
class MessageTests(unittest.TestCase):
    def test_a_place_without_a_target_shows_one_that_works(self):
        with self.assertRaises(evidence.MalformedQuery) as raised:
            tools.call_tool("find_areas", _context(_crime_rows({_lsoa(0): 10})),
                            {**ARGS, "places": [{"label": "string"}]})
        message = str(raised.exception)
        self.assertIn("search_places", message)
        self.assertIn('{"label": "Office", "latitude": 51.5155, "longitude": -0.0922, "max_minutes": 40}', message)
        self.assertIn('"category": "park"', message)

    def test_an_unknown_station_points_to_the_tool_that_has_its_id(self):
        @contextlib.contextmanager
        def connection():
            yield None
        with mock.patch.object(repository, "evidence_connection", connection), \
                mock.patch.object(repository, "known_zone_references", return_value=({}, set())), \
                self.assertRaises(evidence.MalformedQuery) as raised:
            tools.call_tool("find_areas", _context(_crime_rows({_lsoa(0): 10})),
                            {**ARGS, "near_stations": [{"station_id": "osm:n1"}]})
        self.assertIn("search_places", str(raised.exception))
        self.assertNotIn("search_stations", str(raised.exception))  # no such tool

    def test_no_criterion_says_what_one_looks_like(self):
        with self.assertRaises(evidence.MalformedQuery) as raised:
            tools.call_tool("find_areas", _context(_crime_rows({_lsoa(0): 10})),
                            {"max_budget": 600_000, "bedrooms": 2})
        self.assertIn('priorities=[{"factor": "crime", "importance": 4}]', str(raised.exception))


@unittest.skipIf(tools is None, "pydantic is not installed")
class TypeLevelsCacheTests(unittest.TestCase):
    """The 36-month same-type rows cover every area of the scope; one release reads them once (~0.5 s locally,
    several seconds on the production CPU per call)."""

    def setUp(self):
        repository.forget_match_inputs()
        self.addCleanup(repository.forget_match_inputs)

    def connection(self, release):
        calls = []

        class Connection:
            def execute(self, sql, params=()):
                calls.append(sql)
                if sql.strip() == "SELECT release_id FROM active_product_release":
                    return [{"release_id": release}]
                return [{**_level36(_lsoa(0), 700_000, 20), "geography_id": _lsoa(0)}]
        return Connection(), calls

    def test_one_release_reads_a_scope_and_type_once(self):
        connection, calls = self.connection("rel-a")
        first = repository.type_price_rows(connection, "house")
        again = repository.type_price_rows(connection, "house")
        self.assertIs(first, again)
        self.assertEqual(sum("type-price-levels" in sql for sql in calls), 1)
        repository.type_price_rows(connection, "flat")
        self.assertEqual(sum("type-price-levels" in sql for sql in calls), 2)  # another type is its own read
        newer, newer_calls = self.connection("rel-b")
        repository.type_price_rows(newer, "house")
        self.assertEqual(sum("type-price-levels" in sql for sql in newer_calls), 1)  # a new release reads afresh

    def test_a_few_areas_are_always_read(self):
        connection, calls = self.connection("rel-a")
        repository.type_price_rows(connection, "house", area_ids=[_lsoa(0)])
        repository.type_price_rows(connection, "house", area_ids=[_lsoa(0)])
        self.assertEqual(sum("type-price-areas" in sql for sql in calls), 2)


@unittest.skipIf(tools is None, "pydantic is not installed")
class BareFigureMemoTests(unittest.TestCase):
    """An area without 12-month sales is priced on the release's held 36-month levels alone: the same in every call,
    so a typed search prices England's ~33,000 areas once per release, not once per call (area_levels counts them
    all)."""

    def test_areas_without_recent_sales_are_priced_once(self):
        areas = {_lsoa(index): f"Borough {index}" for index in range(3)}
        houses = {area_id: _level36(area_id, 600_000, 20) for area_id in areas}
        flats = {}
        priced = []

        def figure(rows, level36, property_type, flat_level36=None):
            priced.append(bool(rows))
            return repository.type_figure(rows, level36, property_type, flat_level36)
        context = tools.ToolContext(reader=_ManyAreasReader(areas), load_match_rows=_crime_rows(
            {area_id: 10 for area_id in areas}, price=7000), load_zone_lsoas=lambda zones: None, type_figure=figure)
        arguments = {**ARGS, "max_budget": 750_000, "bedrooms": 3, "property_type": "house"}
        with mock.patch("area_api.home_search._with_connection", side_effect=lambda ctx, read: read(mock.MagicMock())), \
                mock.patch.object(repository, "type_price_rows",
                                  side_effect=lambda connection, kind, served=None, area_ids=None:
                                  houses if kind == "house" else flats), \
                mock.patch.object(repository, "type_market", side_effect=lambda connection, ids: {i: [] for i in ids}):
            first = tools.call_tool("find_areas", context, arguments)["value"]["areas"]
            once = len(priced)
            second = tools.call_tool("find_areas", context, arguments)["value"]["areas"]
        self.assertGreater(once, 0)
        self.assertEqual(len(priced), once)  # the second call priced nothing again
        self.assertEqual([(a["geographyId"], a["estimatedPrice"], a["priceBasis"]) for a in first],
                         [(a["geographyId"], a["estimatedPrice"], a["priceBasis"]) for a in second])
        self.assertEqual({a["priceBasis"] for a in first}, {"msoa-type-median-36m"})


@unittest.skipIf(tools is None, "pydantic is not installed")
class LiveOfflineTests(unittest.TestCase):
    def test_offline_asks_tfl_nothing_in_this_thread_only(self):
        fact = {"value": 30, "quality": "modelled"}
        pair = {"areaId": _lsoa(0), "origin": (51.5, -0.1), "hub": {"id": "h", "latitude": 51.52, "longitude": -0.1},
                "lastLegMinutes": 2, "fact": fact}

        def fetch(url, timeout):
            raise AssertionError("TfL was asked")
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_LIVE_TFL": "1"}):
            with live_tfl.offline():
                self.assertFalse(live_tfl.enabled())
                self.assertEqual(live_tfl.measure([pair], fetch=fetch), [fact])
                self.assertEqual(live_tfl.verify(None, {"id": "net"}, "rel", [_lsoa(0)], [], 1), {})
                self.assertEqual(home_search._live_items([{"id": "office", "target": {"kind": "point"},
                                                           "mode": "transit"}]), {})
            self.assertTrue(live_tfl.enabled())


@unittest.skipIf(tools is None, "pydantic is not installed")
class WarmUpTests(unittest.TestCase):
    def test_each_profile_runs_offline_and_a_failure_never_stops_the_rest(self):
        seen = []

        def call_tool(name, context, arguments):
            seen.append((name, live_tfl.enabled(), arguments.get("regions")))
            if len(seen) == 1:
                raise RuntimeError("database not ready")
            return {"value": {"areas": []}}
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_LIVE_TFL": "1"}), \
                mock.patch.object(warm_up, "call_tool", side_effect=call_tool), \
                self.assertLogs("area_api.warm_up", logging.INFO) as logged:
            self.assertTrue(live_tfl.enabled())
            warm_up.run(lambda: tools.ToolContext(reader=None))
        self.assertEqual(len(seen), len(warm_up.PROFILES))
        self.assertTrue(all(name == "find_areas" and not live for name, live, _ in seen))  # TfL is never asked
        self.assertTrue(any("warm-up code=failed" in line for line in logged.output))
        self.assertTrue(any("warm-up code=done" in line for line in logged.output))

    def test_it_starts_only_when_asked(self):
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_WARM_UP": ""}), \
                mock.patch.object(warm_up.threading, "Thread") as thread:
            self.assertFalse(warm_up.start(lambda: None))
            thread.assert_not_called()
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_WARM_UP": "1"}), \
                mock.patch.object(warm_up.threading, "Thread") as thread:
            self.assertTrue(warm_up.start(lambda: None))
            thread.assert_called_once()
            self.assertTrue(thread.call_args.kwargs["daemon"])
            thread.return_value.start.assert_called_once()

    def test_the_app_starts_it_with_its_tool_context(self):
        from fastapi.testclient import TestClient

        from area_api import app as app_module
        with mock.patch.object(warm_up, "start") as start, TestClient(app_module.app):
            pass
        start.assert_called_once_with(app_module._tool_context)


if __name__ == "__main__":
    unittest.main()
