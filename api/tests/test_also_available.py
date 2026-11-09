"""alsoAvailable: facts about calls that fit an answer, only for what the request did not use (docs/research/mcp-depth-experiment.md)."""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from area_api import also_available, mcp_server
from area_api.toolspec import ToolContext


class AlsoAvailableTests(unittest.TestCase):
    def test_a_bare_shortlist_hears_of_custom_criteria_ranges_and_liked_areas(self):
        facts = also_available.facts("find_areas", {"market": "rent", "max_budget": 2300})
        self.assertEqual(len(facts), also_available.MAX)
        self.assertIn("custom=[{preset_id, importance}]", facts[0])
        self.assertIn("ranges=[{layer", facts[1])
        self.assertIn("find_similar_areas", facts[2])

    def test_a_used_capability_is_not_mentioned_again(self):
        facts = also_available.facts("find_areas", {"custom": [{"preset_id": "food-variety"}],
                                                    "ranges": [{"layer": "broadband-gigabit"}],
                                                    "exclude_area_ids": ["uk:lsoa:E01000001"]})
        self.assertEqual(len(facts), 1)
        self.assertIn("compares them side by side", facts[0])

    def test_paging_a_query_hears_of_filters(self):
        self.assertIn("instead of paging", also_available.facts("query", {"page": 3})[0])
        self.assertNotIn("instead of paging", " ".join(also_available.facts("query", {"page": 1})))
        self.assertNotIn("instead of paging", " ".join(also_available.facts("query", {"page": True})))

    def test_facts_are_added_to_answers_but_never_to_errors(self):
        self.assertIn("alsoAvailable", also_available.add("get_places", {}, {"value": {}}))
        self.assertNotIn("alsoAvailable", also_available.add("get_places", {}, {"error": "bad-id"}))
        self.assertNotIn("alsoAvailable", also_available.add("get_places", {}, {"isError": True}))
        self.assertEqual(also_available.add("send_feedback", {}, {"ok": True}), {"ok": True})

    def test_facts_name_calls_never_people(self):
        words = " ".join(fact for rules in also_available.RULES.values() for _, fact in rules).lower()
        for banned in ("religion", "ethnic", "who lives", "you must", "always call"):
            self.assertNotIn(banned, words)

    @mock.patch.dict(os.environ, {"CLOSE_KNIT_MCP_DATA": "1"})
    def test_mcp_answers_carry_the_facts(self):
        context = ToolContext(reader=SimpleNamespace(), session="abcdef0123456789")
        with mock.patch.object(mcp_server, "call_tool", return_value={"value": {"items": []}}):
            out = mcp_server._call_with_codes("describe_data", context, {}, "claude-ai")
        self.assertIn("ranks a whole scope", out["alsoAvailable"][0])


if __name__ == "__main__":
    unittest.main()
