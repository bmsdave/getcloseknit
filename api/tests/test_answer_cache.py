"""The MCP answer cache (area_api.answer_cache): what is kept, what stays per call, and the repeat counter."""
import datetime
import json
import os
import unittest
from dataclasses import replace
from unittest import mock

from area_api import (answer_cache, area_levels, call_shapes, card_cache, data_get, data_ids, mcp_server,
                      property_profile, tools, usage)
from area_api.data_envelope import DataError
from area_api.toolspec import ToolContext
from mcp.server.mcpserver.exceptions import ToolError

ARGS = {"ids": ["uk:lad:E09000001"]}
COMMUTE = {"area_id": "uk:lsoa:E01000001", "places": [{"label": "Work", "latitude": 51.5, "longitude": -0.1}]}
ANSWER = {"value": {"name": "City"}, "confidence": "high", "caveats": [],
          "url": "https://getcloseknit.com/area/uk:lad:E09000001"}


class Reader:
    def _connect(self):
        raise AssertionError("the test sets the release itself")


class CacheCase(unittest.TestCase):
    def setUp(self):
        for patcher in (mock.patch.dict(os.environ, {"CLOSE_KNIT_ANSWER_CACHE": "1", "CLOSE_KNIT_MCP_DATA": "1",
                                                     "CLOSE_KNIT_PUBLIC_URL": "https://getcloseknit.com",
                                                     "CLOSE_KNIT_OBJECTION_SALT": "salt-one"}),
                        mock.patch.object(card_cache, "release_id", side_effect=lambda reader: self.release)):
            patcher.start()
            self.addCleanup(patcher.stop)
        answer_cache.clear()
        self.addCleanup(answer_cache.clear)
        self.release = "release-1"
        self.runs = 0
        self.context = ToolContext(reader=Reader())

    def tool(self, name="get", answer=ANSWER):
        """`name` with a handler that counts its runs; `answer` may be a callable or an exception."""
        def handler(context, args):
            self.runs += 1
            if isinstance(answer, Exception):
                raise answer
            return json.loads(json.dumps(answer)) if not callable(answer) else answer()
        patcher = mock.patch.dict(tools.TOOLS, {name: replace(tools.TOOLS[name], handler=handler)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, name="get", arguments=ARGS, seen=None):
        return tools.call_tool(name, self.context, arguments, seen)


class WhatIsKept(CacheCase):
    def test_a_repeat_runs_nothing_and_is_a_copy_of_the_first_answer(self):
        self.tool()
        first = self.call()
        second = self.call()
        self.assertEqual(self.runs, 1)
        self.assertEqual(first, second)
        second["caveats"].append("a note of this call")
        self.assertEqual(self.call()["caveats"], [])

    def test_the_cache_is_off_unless_the_service_turns_it_on(self):
        self.tool()
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_ANSWER_CACHE": ""}):
            self.call()
            self.call()
        self.assertEqual(self.runs, 2)

    def test_a_new_release_retires_every_entry(self):
        self.tool()
        self.call()
        self.release = "release-2"
        self.call()
        self.assertEqual(self.runs, 2)

    def test_without_a_release_nothing_is_kept(self):
        self.tool()
        self.release = ""
        self.call()
        self.call()
        self.assertEqual(self.runs, 2)

    def test_a_new_day_starts_over_but_counts_as_the_same_call(self):
        """Answers carry dated TfL links, this month's default period and the old tools' last day."""
        self.tool()
        first, second = {}, {}
        self.call(seen=first)
        with mock.patch.object(answer_cache, "today", return_value=datetime.date(2099, 1, 1)):
            self.call(seen=second)
        self.assertEqual(self.runs, 2)
        self.assertEqual(first["repeat"], second["repeat"])
        self.assertIs(second["hit"], False)

    def test_argument_order_and_old_ids_share_an_entry_and_other_arguments_do_not(self):
        self.tool()
        self.call(arguments={"ids": ["uk:lad:E09000001"], "sections": ["crime", "schools"]})
        self.call(arguments={"sections": ["crime", "schools"], "ids": ["uk:borough:E09000001"]})
        self.assertEqual(self.runs, 1)
        self.call(arguments={"ids": ["uk:lad:E09000002"], "sections": ["crime", "schools"]})
        self.assertEqual(self.runs, 2)

    def test_a_flag_state_never_shares_an_entry(self):
        self.tool()
        self.call()
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_ACCESS": "private"}):
            self.call()
        self.assertEqual(self.runs, 2)

    def test_invalid_arguments_are_refused_before_the_cache(self):
        self.tool()
        for _ in range(2):
            with self.assertRaises(tools.InvalidToolArguments):
                self.call(arguments={"ids": 7})
        self.assertEqual(self.runs, 0)

    def test_an_error_is_never_kept(self):
        for error in (DataError("timeout", ms=1), RuntimeError("database went away")):
            self.tool(answer=error)
            self.runs = 0
            for _ in range(2):
                with self.assertRaises(type(error)):
                    self.call()
            self.assertEqual(self.runs, 2)

    def test_an_empty_answer_is_never_kept(self):
        for empty in ({"value": None, "confidence": "none"}, {"value": {}, "confidence": "none"}):
            self.tool(answer=empty)
            self.runs = 0
            self.call()
            self.call()
            self.assertEqual(self.runs, 2)

    def test_an_answer_that_lost_a_layer_is_given_but_not_kept(self):
        def degraded():
            answer_cache.spoil()
            return dict(ANSWER)
        self.tool(answer=degraded)
        self.assertEqual(self.call(), ANSWER)
        self.call()
        self.assertEqual(self.runs, 2)

    def test_spoil_outside_a_call_does_nothing(self):
        answer_cache.spoil()

    def assert_not_kept(self, degraded):
        """`degraded` runs inside the handler; the tool's next call has to run again."""
        def answer():
            degraded()
            return dict(ANSWER)
        self.tool(answer=answer)
        self.assertEqual(self.call(), ANSWER)
        self.call()
        self.assertEqual(self.runs, 2)

    def test_a_get_past_its_deadline_is_not_kept(self):
        """Its caveat says to get the rest in a second call: that call has to read them."""
        ref = data_ids.Ref("lad", "uk:lad:E09000001", "uk:lad:E09000001")
        item = data_ids.Named(ref, "City")
        for wants in ({"crime": []}, {}):
            late = data_get.Answer(catalogue={}, deadline=float("-inf"))
            with mock.patch.object(data_get.verify_links, "links", return_value=None), \
                    mock.patch.object(data_get.data_nav, "nav", return_value=None), \
                    mock.patch.object(data_get.data_sections, "for_kind", return_value=[]), \
                    mock.patch.object(data_get, "_payload", return_value=None):
                self.runs = 0
                self.assert_not_kept(lambda: data_get._item(self.context, item, None, {ref.public_id: wants},
                                                            [ref.public_id], late))
            self.assertTrue(late.late)

    def test_a_shortlist_past_its_layer_budget_is_not_kept(self):
        """The rest warm in the background for the next answer, which must not be this one again."""
        context = mock.Mock(load_fact_values=lambda layers, served: {layer: {} for layer in layers})
        with mock.patch.object(area_levels, "FACT_LOAD_BUDGET_SECONDS", -1.0):
            self.assert_not_kept(lambda: area_levels._load_layers(context, ["a", "b"], None))

    def test_a_shortlist_with_every_layer_is_kept(self):
        context = mock.Mock(load_fact_values=lambda layers, served: {layer: {} for layer in layers})
        def answer():
            area_levels._load_layers(context, ["a", "b"], None)
            return dict(ANSWER)
        self.tool(answer=answer)
        self.call()
        self.call()
        self.assertEqual(self.runs, 1)

    def test_a_failed_layer_read_is_not_kept(self):
        context = mock.Mock(load_fact_values=mock.Mock(side_effect=OSError("database gone")))
        self.assert_not_kept(lambda: area_levels._load_layers(context, ["a"], None))

    def test_a_failed_hierarchy_read_is_not_kept(self):
        """Nor is the short while the failure itself is remembered."""
        def broken():
            raise OSError("database gone")
        context = mock.Mock(reader=mock.Mock(_connect=broken))
        with mock.patch.object(area_levels, "_cache", None):
            for _ in range(2):
                self.runs = 0
                self.assert_not_kept(lambda: area_levels._answer(
                    context, pack=None, standing=None, fit_class=None, in_scope=None, served=None,
                    nearby_standing=None, zones=[], profile={}, candidates=[], areas=[], top_n=1, detail="",
                    segment=None, house_share={}, live_failed=set(), catalogue={}, places_of=None, verify_urls=None))

    def test_a_failed_station_read_is_not_kept(self):
        def broken():
            raise OSError("database gone")
        self.assert_not_kept(lambda: area_levels._stations(broken, ["uk:lsoa:E01000001"]))

    def test_a_failed_borough_market_is_not_kept(self):
        with mock.patch.object(property_profile.market, "area_market", side_effect=OSError("database gone")):
            self.assert_not_kept(lambda: property_profile._borough_index(
                lambda: None, {"id": "uk:lad:E09000001"}, next(iter(property_profile.market.PROPERTY_TYPES)), None))

    def test_a_failed_epc_check_is_not_kept(self):
        connection = mock.Mock(execute=mock.Mock(side_effect=OSError("database gone")))
        with mock.patch.object(property_profile.feature_flags, "epc_addresses", return_value=True):
            self.assert_not_kept(lambda: property_profile.epc_addresses_ready(connection))

    def test_a_failed_postcode_lookup_is_not_kept(self):
        context = mock.Mock(reader=mock.Mock(postcode_area=mock.Mock(side_effect=OSError("database gone"))))
        self.assert_not_kept(lambda: tools._shared_area(context, [{"postcode": "E17 4PP"}]))

    def test_the_offline_warm_up_leaves_nothing_behind(self):
        """Its find_areas read the model's minutes: a person with the same arguments gets TfL's."""
        from area_api import live_tfl
        self.tool()
        with live_tfl.offline():
            self.call()
        self.call()
        self.assertEqual(self.runs, 2)

    def test_only_listed_tools_are_kept(self):
        self.assertLessEqual(answer_cache.CACHED_TOOLS, set(tools.TOOLS))
        for name in ("send_feedback", "get_commute", "get_listing_search_links", "assess_listing",
                     "build_watch_spec", "rate_answer"):
            self.assertNotIn(name, answer_cache.CACHED_TOOLS)

    def test_a_tool_off_the_list_runs_every_time(self):
        self.tool("get_commute")
        self.call("get_commute", COMMUTE)
        self.call("get_commute", COMMUTE)
        self.assertEqual(self.runs, 2)


class Bounds(unittest.TestCase):
    def test_the_oldest_unused_entry_goes_first(self):
        store = answer_cache.Answers(max_entries=2, max_bytes=100, max_answer=100)
        store.put("a", b"1")
        store.put("b", b"2")
        store.get("a")
        store.put("c", b"3")
        self.assertEqual((store.get("a"), store.get("b"), store.get("c")), (b"1", None, b"3"))

    def test_bytes_are_capped_and_counted_on_a_replace(self):
        store = answer_cache.Answers(max_entries=10, max_bytes=10, max_answer=10)
        store.put("a", b"x" * 6)
        store.put("a", b"x" * 4)
        store.put("b", b"x" * 6)
        self.assertEqual(store.bytes, 10)
        store.put("c", b"x" * 6)
        self.assertIsNone(store.get("a"))
        self.assertEqual(store.bytes, 6 + 6 - 6)

    def test_an_answer_too_big_for_a_slot_is_not_kept(self):
        store = answer_cache.Answers(max_entries=10, max_bytes=100, max_answer=5)
        store.put("a", b"x" * 6)
        self.assertIsNone(store.get("a"))
        self.assertEqual(store.bytes, 0)


class PerCall(CacheCase):
    def setUp(self):
        super().setUp()
        self.events = []
        patcher = mock.patch.object(usage, "record", side_effect=lambda *args: self.events.append(args))
        patcher.start()
        self.addCleanup(patcher.stop)
        notes = mock.patch.object(mcp_server.call_notes, "record_call")
        notes.start()
        self.addCleanup(notes.stop)

    def mcp(self, client="claude-ai", note=None, shape_notes=None):
        return mcp_server._call_with_codes("get", self.context, dict(ARGS), client, note, "live", shape_notes)

    def test_each_call_keeps_its_own_links_id_notes_and_usage_event(self):
        self.tool()
        first = self.mcp("claude-ai", (None, None))
        second = self.mcp("cursor", (None, None), ["sort read as a list"])
        third = self.mcp("cursor", (None, None))
        self.assertEqual(self.runs, 1)
        self.assertIn("utm_medium=claude", first["url"])
        self.assertIn("utm_medium=cursor", second["url"])
        self.assertNotEqual(first["callId"], second["callId"])
        self.assertEqual(second["caveats"], ["sort read as a list"])
        self.assertEqual(third["caveats"], [])
        self.assertEqual(len(self.events), 3)
        self.assertEqual([event[3]["hit"] for event in self.events], [False, True, True])

    def test_the_event_holds_a_short_salted_tag_and_never_the_arguments(self):
        self.tool()
        self.mcp()
        self.mcp()
        first, second = (event[3] for event in self.events)
        self.assertEqual(first["repeat"], second["repeat"])
        self.assertRegex(first["repeat"], r"^[0-9a-f]{12}$")
        self.assertNotIn("E09000001", json.dumps(first))
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_OBJECTION_SALT": "salt-two"}):
            answer_cache.clear()
            self.mcp()
        self.assertNotEqual(self.events[-1][3]["repeat"], first["repeat"])

    def test_a_failed_call_counts_as_a_repeat_too(self):
        self.tool(answer=DataError("timeout", ms=1))
        self.mcp()
        self.mcp()
        self.assertEqual(self.events[0][3]["repeat"], self.events[1][3]["repeat"])
        self.assertIs(self.events[0][3]["ok"], False)

    def test_tools_off_the_list_are_counted_without_a_hit(self):
        self.tool("get_commute")
        seen = {}
        self.call("get_commute", COMMUTE, seen)
        self.assertIn("repeat", seen)
        self.assertNotIn("hit", seen)

    def test_feedback_text_is_never_hashed(self):
        self.tool("send_feedback", {"ok": True})
        seen = {}
        self.call("send_feedback", {"kind": "bug", "message": "The map is slow."}, seen)
        self.assertEqual(seen, {})

    def test_props_leave_out_what_the_call_did_not_set(self):
        props = usage.tool_call_props("get", 0.0, seen={"repeat": "abc", "hit": False})
        self.assertEqual((props["repeat"], props["hit"]), ("abc", False))
        self.assertNotIn("repeat", usage.tool_call_props("get", 0.0))


class Report(unittest.TestCase):
    def test_error_recovery_reads_tagged_sessions_of_the_asked_traffic(self):
        sql = usage.REPORT_SQL["Errors followed by a success of the same tool in the same session, last 30 days"]
        self.assertIn("PARTITION BY session_id, props->>'tool'", sql)
        self.assertIn(usage.LIVE_SQL, usage.traffic_filtered(sql))

    def test_repeat_and_hit_rates_read_only_tagged_calls_of_the_asked_traffic(self):
        sql = usage.REPORT_SQL["Repeat calls and cache hits by tool, last 30 days"]
        self.assertIn("props->>'repeat' IS NOT NULL", sql)
        self.assertIn(usage.LIVE_SQL, usage.traffic_filtered(sql))
