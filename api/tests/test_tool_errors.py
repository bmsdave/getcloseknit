"""Every Close Knit tool teaches its caller: a wrong call answers one JSON shape (the fields, how each is used, where
to find values, a valid example), and every field of every schema says how it is used."""
import json
import os
import re
import unittest
from unittest import mock

from tests.test_production_evidence import seed_production_fixture
from tests.test_ratelimit import without_rate_limits

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover - dependency-free environments
    TestClient = None

if TestClient is not None:  # outside the try: a module these tests need that fails to load must fail the build
    import area_api.app as app_module

    from area_api import (answer_cache, call_notes, call_shapes, kinds, matching, share_links, tool_errors, tool_guide,
                          tools, usage)
    from area_api.evidence import EvidenceReader

MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
# Validator text and SDK framing must never reach a client: it names no field, type or next step.
LEAK = re.compile(r"pydantic|validation error|input_value|input_type|\[type=|Error executing tool|Traceback")
LABELLED = re.compile(r"^\[([^\]]+)\] \S")
TOOLS_LIST_BYTES = 147_200  # tools/list loads in every session: 139 KB at the start, plus the labels


def fields_of(schema):
    """(path, property) of every field in a tool schema, $defs and nested objects included."""
    def walk(node, path):
        for name, prop in (node.get("properties") or {}).items():
            yield f"{path}{name}", prop
            yield from walk(prop, f"{path}{name}.")
    yield from walk(schema, "")
    for name, definition in (schema.get("$defs") or {}).items():
        yield from walk(definition, f"$defs.{name}.")


@unittest.skipIf(TestClient is None, "fastapi test client is not installed")
class McpCase(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {"CLOSE_KNIT_MCP_DATA": "1", "CLOSE_KNIT_MCP_REQUEST_NOTES": "1"})
        env.start()
        self.addCleanup(env.stop)
        without_rate_limits(self)
        tools.clear_catalogue_cache()
        answer_cache.clear()
        connection = seed_production_fixture()
        self._previous = app_module._reader
        app_module._reader = EvidenceReader(connect=lambda: connection)
        self.client = TestClient(app_module.app)
        self.client.__enter__()
        self.session = None
        response = self._rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                            "clientInfo": {"name": "test", "version": "0"}})
        self.session = response.headers.get("mcp-session-id")
        self._rpc("notifications/initialized", id=None)

    def tearDown(self):
        self.client.__exit__(None, None, None)
        app_module._reader = self._previous

    def _rpc(self, method, params=None, id=1):
        body = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if id is not None:
            body["id"] = id
        headers = dict(MCP_HEADERS)
        if self.session:
            headers["mcp-session-id"] = self.session
        return self.client.post("/mcp", json=body, headers=headers)

    def _tools(self):
        return self._rpc("tools/list").json()["result"]["tools"]

    def _call(self, name, arguments):
        return self._rpc("tools/call", {"name": name, "arguments": arguments}).json()["result"]

    def _refused(self, name, arguments):
        """The error's JSON, after checking it is an isError result free of validator text."""
        result = self._call(name, arguments)
        self.assertTrue(result.get("isError"), result)
        text = result["content"][0]["text"]
        self.assertIsNone(LEAK.search(text), text)
        return json.loads(text)


class EveryToolTeaches(McpCase):
    def test_a_wrong_call_on_every_tool_answers_the_error_shape(self):
        for tool in self._tools():
            with self.subTest(tool=tool["name"]):
                body = self._refused(tool["name"], {"zzz_wrong": 1})
                self.assertEqual((body["error"], body["tool"]), ("invalid-arguments", tool["name"]))
                self.assertEqual(body["problems"][0], {"field": "zzz_wrong", "problem": "unknown field"})
                self.assertIn("example", body)
                properties = set(tool["inputSchema"].get("properties") or {}) - {"intent", "rate_previous"}
                self.assertEqual(set(body["fields"]), properties)
                for line in body["fields"].values():
                    self.assertIn(line["use"], tool_guide.USAGE_LABELS)
                    self.assertTrue(line["type"])

    def test_a_tool_missing_its_required_fields_says_which(self):
        for tool in self._tools():
            required = tool["inputSchema"].get("required") or []
            if not required:
                continue
            with self.subTest(tool=tool["name"]):
                body = self._refused(tool["name"], {})
                self.assertEqual({problem["field"]: problem["problem"] for problem in body["problems"]},
                                 dict.fromkeys(required, "required"))
                for name in required:
                    self.assertTrue(body["fields"][name]["required"])

    def test_a_field_with_the_wrong_name_points_at_the_right_one(self):
        body = self._refused("get_rent_levels", {"area_id": "uk:lsoa:E01000004"})
        self.assertEqual(body["problems"], [{"field": "area_id", "problem": "unknown field", "didYouMean": "area_ids"},
                                            {"field": "bedrooms", "problem": "required"}])
        self.assertEqual(body["fields"]["area_ids"], {"type": "array of string", "required": True, "use": "id",
                                                      "findWith": tool_guide.FIND_WITH["area_ids"]})
        self.assertEqual(body["example"], tool_guide.EXAMPLES["get_rent_levels"])

    def test_a_shortened_name_points_at_the_full_one(self):
        self.assertEqual(self._refused("search_areas", {"query": "Ealing"})["problems"][0]["didYouMean"], "q")
        self.assertEqual(self._refused("get_commute", {"area_id": "uk:lsoa:E01000004", "places": [
            {"label": "Work", "lat": 51.5, "lon": -0.1, "max_minutes": "soon"}]})["problems"][0]["field"],
            "places.0.max_minutes")

    def test_a_nested_field_has_a_dotted_path(self):
        body = self._refused("find_areas", {"max_budget": 500000, "priorities": [{"factr": "crime", "importance": 3}]})
        self.assertEqual(body["problems"], [
            {"field": "priorities.0.factr", "problem": "unknown field", "didYouMean": "factor"}])

    def test_a_wrong_type_says_what_it_should_be_and_what_came(self):
        body = self._refused("find_areas", {"market": "buy", "max_budget": "cheap"})
        self.assertEqual(len(body["problems"]), 1)
        problem = body["problems"][0]
        self.assertEqual((problem["field"], problem["got"]), ("max_budget", "cheap"))
        self.assertIn("integer", problem["problem"])
        self.assertEqual(body["fields"]["market"]["allowed"], ["buy", "rent"])

    def test_a_field_of_several_types_is_one_problem(self):
        body = self._refused("query", {"scope": 5})
        self.assertEqual([problem["field"] for problem in body["problems"]], ["scope"])

    def test_a_long_input_is_never_echoed(self):
        secret = "x" * 5000
        for arguments in ({"max_budget": secret}, {secret: 1, "max_budget": 500000}, {"boroughs": [secret],
                                                                                      "max_budget": 500000}):
            with self.subTest(arguments=list(arguments)):
                text = self._call("find_areas", arguments)["content"][0]["text"]
                self.assertNotIn("x" * 100, text)

    def test_a_handler_quoting_a_long_input_is_cut_but_its_own_words_stay(self):
        spoken = " ".join(["Nowhere"] * 300)
        body = self._refused("find_areas", {"max_budget": 500000, "boroughs": [spoken],
                                            "priorities": [{"factor": "crime", "importance": 3}]})
        problem = body["problems"][0]["problem"]
        self.assertNotIn(" ".join(["Nowhere"] * 10), problem)
        self.assertIn("search_places", problem)

    def test_a_grammar_check_inside_a_handler_is_about_its_own_field(self):
        body = self._refused("query", {"filters": [{"metric": "crime"}]})
        self.assertEqual(body["problems"][0]["field"], "filters")
        self.assertIn("a value filter needs min or max", body["problems"][0]["problem"])

    def test_an_error_is_capped_and_says_where_the_rest_is(self):
        arguments = {f"unknown_field_{index}": index for index in range(60)}
        text = self._call("find_areas", arguments)["content"][0]["text"]
        self.assertLessEqual(len(text.encode()), tool_errors.MAX_BYTES)
        body = json.loads(text)
        self.assertIn("max_budget", body["fields"])
        self.assertIn("tools/list", body["more"])

    def test_a_small_error_is_not_capped(self):
        self.assertNotIn("more", self._refused("get_rent_levels", {}))

    def test_a_handler_refusal_has_the_same_shape(self):
        for name, arguments, code, field in (
                ("match_areas", {"profile": {}}, "invalid-profile", "profile"),
                ("find_areas", {"max_budget": 500000}, "invalid-query", "priorities"),
                ("find_areas", {"max_budget": 500000, "priorities": [{"factor": "crime", "importance": 3}],
                                "boroughs": ["Nowhere Town"]}, "invalid-query", "boroughs"),
                ("rank_areas_by_metric", {"metric_id": "crime", "period": "2026-06", "region": "Mars"},
                 "invalid-arguments", "region"),
                ("get_area_metric", {"area_id": "uk:lsoa:E01999999", "metric_id": "crime"}, "area-not-found", "area_id")):
            with self.subTest(name=name, code=code):
                body = self._refused(name, arguments)
                self.assertEqual((body["error"], body["tool"]), (code, name))
                self.assertEqual(body["problems"][0]["field"], field)
                self.assertTrue(body["problems"][0]["problem"])
                self.assertEqual(body["example"], tool_guide.EXAMPLES[name])
                self.assertIn(field, body["fields"])

    def test_a_data_error_keeps_its_own_compact_answer(self):
        body = self._refused("get", {"ids": ["nonsense"]})
        self.assertEqual(body["error"], "bad-id")
        self.assertIn("hint", body)
        self.assertNotIn("problems", body)

    def test_an_unknown_tool_names_the_nearest(self):
        body = self._refused("get_rent_level", {})
        self.assertEqual((body["error"], body["didYouMean"]), ("tool-not-found", "get_rent_levels"))

    def test_rate_answer_teaches_too(self):
        body = self._refused("rate_answer", {"rating": 9})
        self.assertEqual(body["problems"][0]["field"], "rating")
        self.assertEqual(body["example"], tool_guide.EXAMPLES["rate_answer"])

    def test_an_internal_error_stays_generic(self):
        spec = tools.TOOLS["search_areas"]

        def boom(context, args):
            raise RuntimeError("SELECT secret FROM table")
        with mock.patch.dict(tools.TOOLS, {"search_areas": tools.ToolSpec(
                spec.name, spec.description, spec.input_model, boom, spec.schema_version, spec.tags)}):
            result = self._call("search_areas", {"q": "Ealing"})
        self.assertTrue(result["isError"])
        self.assertIn("internal-error", result["content"][0]["text"])
        self.assertNotIn("secret", result["content"][0]["text"])
        self.assertNotIn("example", result["content"][0]["text"])

    def test_a_refused_call_counts_as_a_failed_tool_call(self):
        with mock.patch.object(usage, "record") as record:
            self._refused("get_rent_levels", {"area_id": "x"})
        props = [call.args[3] for call in record.call_args_list if call.args[2] == "tool_call"]
        self.assertEqual([(item["tool"], item["ok"], item["code"]) for item in props],
                         [("get_rent_levels", False, "invalid-arguments")])

    def test_a_refused_call_keeps_its_note(self):
        with mock.patch.object(call_notes, "record_call") as record:
            self._refused("get_rent_levels", {"area_id": "x", "intent": "2-bed rents in Ealing"})
        self.assertEqual(record.call_args.kwargs["code"], "invalid-arguments")
        self.assertEqual(record.call_args.kwargs["intent"], "2-bed rents in Ealing")
        self.assertFalse(record.call_args.kwargs["ok"])

    def test_the_answer_cache_never_keeps_a_refusal(self):
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_ANSWER_CACHE": "1"}):
            for _ in range(2):
                self._refused("match_areas", {"profile": {}})
                self._refused("get_rent_levels", {"area_id": "x"})
        self.assertEqual(answer_cache._answers.bytes, 0)

    def test_tools_list_stays_small(self):
        self.assertLessEqual(len(json.dumps(self._tools())), TOOLS_LIST_BYTES)


class EveryFieldSaysHowItIsUsed(McpCase):
    def test_every_field_starts_with_a_label_from_the_vocabulary(self):
        for tool in self._tools():
            for path, prop in fields_of(tool["inputSchema"]):
                with self.subTest(tool=tool["name"], field=path):
                    label = LABELLED.match(prop.get("description") or "")
                    self.assertIsNotNone(label, prop.get("description"))
                    self.assertIn(label[1], tool_guide.USAGE_LABELS)

    def test_a_field_named_as_an_id_says_where_ids_come_from(self):
        for tool in self._tools():
            for name, line in tool_errors.field_lines(tool["name"], tool_errors.model_of(tool["name"])).items():
                if line["use"] == "id":
                    with self.subTest(tool=tool["name"], field=name):
                        self.assertTrue(line.get("findWith"))

    def test_find_with_names_fields_and_tools_that_exist(self):
        names = {tool["name"] for tool in self._tools()}
        fields = {name for tool in self._tools() for name in tool["inputSchema"].get("properties") or {}}
        for key, text in tool_guide.FIND_WITH.items():
            with self.subTest(field=key):
                tool, _, field = key.rpartition(".")
                self.assertIn(field, fields)
                if tool:
                    self.assertIn(tool, names)
                self.assertTrue(set(re.findall(r"\b([a-z_]+)\(", text)) <= names, text)

    def test_every_tool_has_an_example_that_passes_its_own_validation(self):
        listed = {tool["name"] for tool in self._tools()}
        self.assertEqual(set(tool_guide.EXAMPLES), listed)
        for name, example in tool_guide.EXAMPLES.items():
            with self.subTest(tool=name):
                arguments, notes = call_shapes.normalise(name, dict(example))
                self.assertEqual(notes, [])
                tool_errors.model_of(name).model_validate(kinds.canonical_value(arguments))

    def test_examples_that_carry_a_document_are_valid_documents(self):
        matching.validate_match_request(tool_guide.EXAMPLES["match_areas"]["profile"])
        self.assertEqual(share_links.profile_from_link(tool_guide.EXAMPLES["open_shared_search"]["link"])["market"], "buy")


@unittest.skipIf(TestClient is None, "fastapi test client is not installed")
class RestShowsTheSameShape(unittest.TestCase):
    def setUp(self):
        without_rate_limits(self)
        connection = seed_production_fixture()
        self._previous = app_module._reader
        app_module._reader = EvidenceReader(connect=lambda: connection)
        self.client = TestClient(app_module.app)

    def tearDown(self):
        app_module._reader = self._previous

    def test_bad_arguments_answer_the_mcp_shape(self):
        response = self.client.post("/api/v2/tools/get_rent_levels", json={"area_id": "x"})
        self.assertEqual(response.status_code, 400)
        detail = response.json()["detail"]
        self.assertEqual((detail["error"], detail["tool"]), ("invalid-arguments", "get_rent_levels"))
        self.assertEqual(detail["problems"][0]["didYouMean"], "area_ids")
        self.assertIn("area_ids", detail["fields"])
        self.assertIn("example", detail)
        self.assertIsNone(LEAK.search(response.text), response.text)

    def test_a_handler_refusal_keeps_its_status_and_code(self):
        missing = self.client.post("/api/v2/tools/get_area_metric",
                                   json={"area_id": "uk:lsoa:E01999999", "metric_id": "crime"})
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()["detail"]["error"], "area-not-found")
        self.assertIn("problems", missing.json()["detail"])


if __name__ == "__main__":
    unittest.main()


class QueryScopeByName(McpCase):
    def test_a_borough_name_as_scope_says_how_to_find_its_id(self):
        body = self._refused("query", {"scope": "Hackney"})
        self.assertEqual((body["error"], body["id"]), ("bad-id", "Hackney"))
        self.assertIn("search_places(q: 'Hackney')", body["hint"])
        self.assertIn("region name", body["hint"])
