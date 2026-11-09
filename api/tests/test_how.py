"""`how` on an answer: one line, the exact calls that explain its figures, and the guide's note once per conversation."""
import dataclasses
import json
import unittest
from unittest import mock

from area_api import data_guides, data_sections, how, tool_aliases, tools

from data_api_fixture import Reader, context
from test_tool_errors import McpCase


class ReadCallTest(unittest.TestCase):
    def setUp(self):
        how.reset()

    def attach(self, name, answer, *, session="abc", args=None, reader=None):
        ctx = dataclasses.replace(context(reader or Reader()), session=session)
        return how.attach(name, ctx, args or {}, answer)

    def test_the_first_use_in_a_conversation_carries_the_note_later_ones_the_line(self):
        first = self.attach("find_areas", {"rankBasis": "standing"})["how"]
        later = self.attach("find_areas", {"rankBasis": "standing"})["how"]
        self.assertIn("note", first)
        self.assertNotIn("note", later)
        self.assertEqual(first["line"], later["line"])
        self.assertEqual(first["read"], later["read"])

    def test_each_method_is_first_once_and_each_conversation_on_its_own(self):
        self.attach("find_areas", {})
        self.assertIn("note", self.attach("get_commute", {})["how"])
        self.assertIn("note", self.attach("find_areas", {}, session="other")["how"])

    def test_no_real_conversation_gets_no_note_but_keeps_the_call(self):
        for session in (None, "d-1234567890abcd"):  # d-: a whole address, not one conversation
            answer = self.attach("find_areas", {}, session=session)
            self.assertNotIn("note", answer["how"])
            self.assertTrue(answer["how"]["read"])

    def test_a_pointer_is_an_mcp_call_that_answers(self):
        call = self.attach("find_areas", {})["how"]["read"][0]["call"]
        self.assertEqual(call["tool"], "get")
        body = data_guides.read(call["args"]["ids"])
        self.assertIn("How we calculate it", body["value"]["items"][0]["text"])

    def test_query_points_at_the_guide_of_each_metric_used(self):
        reader = Reader()
        metric = reader.list_metrics()["metrics"][0]
        read = self.attach("query", {"defs": {metric["id"]: {"what": "x"}}}, reader=reader)["how"]["read"]
        path = metric.get("methodologyPath") or ""
        self.assertIn(path.rsplit("/", 1)[-1], read[0]["call"]["args"]["ids"][0])
        self.assertEqual(read[0]["for"], [metric["id"]])

    def test_find_areas_points_at_its_own_criteria_after_the_score(self):
        reader = Reader()
        metric = reader.list_metrics()["metrics"][0]
        read = self.attach("find_areas", {}, reader=reader, args={"ranges": [{"layer": metric["id"]}],
                                                                  "places": [{"label": "Work"}]})["how"]["read"]
        self.assertEqual(read[0]["call"]["args"]["ids"], ["guide:your-match#how-we-calculate-it"])
        self.assertEqual(read[1]["for"], [metric["id"]])
        self.assertEqual(read[-1]["for"], ["places"])

    def test_a_top_school_search_points_at_the_admissions_rules(self):
        read = self.attach("find_areas", {}, args={"places": [{"label": "School", "top_school": 20}]})["how"]["read"]
        self.assertEqual(read[1]["for"], ["top_school"])
        self.assertIn("last distance offered", data_guides.read(read[1]["call"]["args"]["ids"])["value"]["items"][0]["text"])

    def test_get_points_at_the_guide_of_each_section_asked(self):
        read = self.attach("get", {"defs": {}}, args={"sections": ["recent-sales", "flood"]})["how"]["read"]
        self.assertEqual([row["for"] for row in read], [["recent-sales"], ["flood"]])

    def test_reading_a_guide_needs_no_how(self):
        answer = {"schemaVersion": data_guides.SCHEMA_VERSION}
        self.assertNotIn("how", self.attach("get", answer))

    def test_a_failed_lookup_never_fails_the_answer(self):
        class Broken(Reader):
            def list_metrics(self, cancel=None):
                raise RuntimeError("down")
        answer = self.attach("query", {"defs": {"crime-rate": {}}}, reader=Broken())
        self.assertTrue(answer["how"]["read"])

    def test_the_answer_itself_is_not_changed(self):
        answer = {"caveats": []}
        self.attach("find_areas", answer)
        self.assertEqual(answer, {"caveats": []})


class RegistryTest(unittest.TestCase):
    def test_every_current_tool_has_a_method_or_says_it_has_no_figures(self):
        kept = set(tools.TOOLS) - set(tool_aliases.MOVES)
        self.assertEqual(kept - set(how.METHODS) - how.NO_FIGURES, set())
        self.assertEqual(set(how.METHODS) & how.NO_FIGURES, set())

    def test_every_data_section_has_a_guide_or_says_it_has_none(self):
        self.assertEqual(set(data_sections.REGISTRY) - set(how.SECTION_GUIDES) - how.NO_GUIDE_SECTIONS, set())

    def test_every_pointer_reads_and_every_text_fits(self):
        pointers = [how.METHODS[name].call_id() for name in how.METHODS]
        pointers += [how.guide_id(slug) for slug in how.SECTION_GUIDES.values()]
        for pointer in pointers:
            self.assertTrue(data_guides.read([pointer])["value"]["items"][0]["text"])
        for name, method in how.METHODS.items():
            self.assertLessEqual(len(method.note()), how.NOTE_CAP, name)
            self.assertGreater(len(method.note()), 80, name)
            self.assertLessEqual(len(method.line), how.LINE_CAP, name)


class OverMcpTest(McpCase):
    """The real /mcp path and session; the answer itself is stubbed, the seeded fixture has no `get` reads."""

    def setUp(self):
        super().setUp()
        how.reset()

    def body(self):
        with mock.patch("area_api.mcp_server.call_tool", return_value={"caveats": []}):
            result = self._call("get", {"ids": ["uk:lsoa:E01000004"]})
        return json.loads(result["content"][0]["text"])

    def test_a_conversation_gets_the_note_once_and_the_call_every_time(self):
        self.assertTrue(self.session)
        first, second = self.body(), self.body()
        self.assertIn("note", first["how"])
        self.assertNotIn("note", second["how"])
        self.assertEqual(first["how"]["read"], second["how"]["read"])
