"""The data API's registration (docs/architecture/mcp-data-api.md §1, §2, §11): the core tools listed, old tools as
30-day aliases (moved before the sunset, the moved error after), DataError as compact JSON on MCP and REST."""
import json
import os
import unittest
from unittest import mock

from area_api import data_get, data_sections, tool_aliases, tools
from area_api.data_envelope import DataError
from area_api.evidence import EvidenceReader

from tests.test_production_evidence import seed_production_fixture

try:
    import area_api.app as app_module
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover - dependency-free environments
    TestClient = None

CORE = {"describe_data", "search_places", "get", "query", "get_places", "find_areas", "get_commute", "assess_listing",
        "get_listing_search_links", "build_watch_spec", "open_shared_search", "send_feedback"}  # + rate_answer (notes)
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def context():
    return tools.ToolContext(reader=EvidenceReader(connect=seed_production_fixture))


class RegistryTest(unittest.TestCase):
    def test_the_core_tools_are_listed_and_not_aliases(self):
        self.assertLessEqual(CORE, set(tools.TOOLS))
        for name in CORE:
            self.assertNotIn("alias", tools.TOOLS[name].tags, name)
        self.assertEqual({spec.schema_version for spec in tools.DATA_TOOLS},
                         {"tool-describe-data.v1", "tool-get.v2", "tool-query.v1", "tool-get-places.v1"})

    def test_old_tools_are_listed_as_one_line_moves_with_their_old_schema(self):
        aliases = {name for name, spec in tools.TOOLS.items() if "alias" in spec.tags}
        self.assertEqual(aliases, set(tool_aliases.MOVES))
        for name in aliases:
            spec, original = tools.TOOLS[name], tools.ORIGINAL[name]
            self.assertRegex(spec.description, r"^Moved: use .+\. Answers until \d{4}-\d{2}-\d{2}\.$", name)
            self.assertIs(spec.input_model, original.input_model, name)
            self.assertEqual(spec.schema_version, original.schema_version, name)
        # find_areas(like:) does not exist yet: these keep answering as they are.
        for name in ("find_similar_areas", "match_areas"):
            self.assertNotIn("alias", tools.TOOLS[name].tags)

    def test_every_move_is_a_valid_call_of_the_new_tool(self):
        """The `to` args validate against the new tool's input, and a get move's paths are registry sections."""
        examples = {"get_area_metric": {"area_id": "uk:lsoa:E01000001", "metric_id": "crime"},
                    "rank_areas_by_metric": {"metric_id": "crime", "region": "North West"},
                    "evaluate_custom_criterion": {"preset_id": "food-variety"},
                    "get_rent_levels": {"area_ids": ["uk:lsoa:E01000001"]}, "search_areas": {"q": "Camden"},
                    "get_flood_risk": {"postcode": "NW1 0AA"}, "get_home_prices": {"property_ref": "100021"}}
        for name, (tool, _, _) in tool_aliases.MOVES.items():
            spec = tools.ORIGINAL[name]
            fields = {"area_id": "uk:lsoa:E01000001", "address_id": "uk:addr:0123456789ab", **examples.get(name, {})}
            known = {key: value for key, value in fields.items() if key in spec.input_model.model_fields}
            args = spec.input_model.model_construct(**known)
            to = tool_aliases.move(name, args)
            self.assertEqual(to["tool"], tool, name)
            if tool == "get" and not to["args"]["ids"][0].startswith("uprn:<"):
                checked = data_get.GetInput.model_validate(to["args"])
            elif tool == "get":
                checked = data_get.GetInput.model_validate({**to["args"], "ids": ["uprn:1"]})
            else:
                checked = tools.TOOLS[tool].input_model.model_validate(to["args"])
            for path in (getattr(checked, "select", None) or []) + list(getattr(checked, "sections", None) or []):
                self.assertIn(path.split(".")[0], data_sections.REGISTRY, name)


class AliasCallTest(unittest.TestCase):
    def test_the_sunset_is_thirty_days_after_the_deploy(self):
        self.assertEqual(tool_aliases.DEPLOY_DATE.isoformat(), "2026-10-31")
        self.assertEqual(tool_aliases.SUNSET, "2026-11-30")
        self.assertIn("Answers until 2026-11-30.", tool_aliases.description("get_area_metric"))

    def test_before_the_sunset_the_old_answer_carries_moved_and_a_caveat(self):
        with mock.patch.object(tool_aliases, "today", return_value="2026-11-02"):
            out = tools.call_tool("list_custom_presets", context(), {})
        self.assertEqual(out["moved"], {"to": {"tool": "describe_data", "args": {"kind": "custom"}},
                                        "until": tool_aliases.SUNSET})
        self.assertIn("describe_data", out["caveats"][-1])
        self.assertTrue(out["value"])  # the old answer, unchanged

    def test_from_the_sunset_it_answers_moved_with_no_data(self):
        called = []
        with mock.patch.object(tool_aliases, "today", return_value=tool_aliases.SUNSET):
            with self.assertRaises(DataError) as caught:
                tool_aliases.call("get_market_depth", mock.Mock(area_id="uk:lsoa:E01000001"),
                                  lambda: called.append(1))
        self.assertEqual(caught.exception.payload(), {"error": "moved", "to": {
            "tool": "get", "args": {"ids": ["uk:lsoa:E01000001"], "select": ["market"]}}})
        self.assertEqual(called, [])


@unittest.skipIf(TestClient is None, "fastapi test client is not installed")
class DataErrorTransportTest(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {"CLOSE_KNIT_MCP_DATA": "1"})
        env.start()
        self.addCleanup(env.stop)
        connection = seed_production_fixture()
        previous = app_module._reader
        app_module._reader = EvidenceReader(connect=lambda: connection)
        self.addCleanup(setattr, app_module, "_reader", previous)
        self.client = TestClient(app_module.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def test_rest_returns_the_compact_error_with_its_status(self):
        bad = self.client.post("/api/v2/tools/get", json={"ids": ["nonsense"]})
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.json()["detail"]["error"], "bad-id")
        self.assertIn("uk:lsoa:", bad.json()["detail"]["hint"])
        many = self.client.post("/api/v2/tools/get", json={"ids": [f"uk:lsoa:E0100{n:04d}" for n in range(11)]})
        self.assertEqual((many.status_code, many.json()["detail"]), (400, {"error": "too-many-ids", "max": 10}))

    def test_mcp_error_text_is_the_compact_json(self):
        response = self.client.post("/mcp", headers=MCP_HEADERS, json={
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "ck-test"}}})
        headers = {**MCP_HEADERS, "mcp-session-id": response.headers["mcp-session-id"]}
        self.client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        result = self.client.post("/mcp", headers=headers, json={
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "get", "arguments": {"ids": ["nonsense"]}}}).json()["result"]
        self.assertTrue(result["isError"], result)
        body = json.loads(result["content"][0]["text"])
        self.assertEqual(body["error"], "bad-id")
        self.assertNotIn(" ", result["content"][0]["text"].split('"hint"')[0])  # compact separators

    def test_prompts_are_listed(self):
        response = self.client.post("/mcp", headers=MCP_HEADERS, json={
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "ck-test"}}})
        headers = {**MCP_HEADERS, "mcp-session-id": response.headers["mcp-session-id"]}
        self.client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        prompts = self.client.post("/mcp", headers=headers, json={
            "jsonrpc": "2.0", "id": 3, "method": "prompts/list"}).json()["result"]["prompts"]
        self.assertEqual({prompt["name"] for prompt in prompts},
                         {"find-a-home", "plan-a-family-move", "explore-crime", "check-a-listing", "explore-data"})
        text = self.client.post("/mcp", headers=headers, json={
            "jsonrpc": "2.0", "id": 4, "method": "prompts/get",
            "params": {"name": "explore-crime", "arguments": {"area": "Camden"}}}).json()["result"]
        message = text["messages"][0]["content"]["text"]
        self.assertIn("describe_data", message)
        self.assertIn("The area I'm curious about: Camden", message)


if __name__ == "__main__":
    unittest.main()
