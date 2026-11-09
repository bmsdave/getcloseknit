"""Every agent answer links the site page its figures came from, and MCP tags site links by client family."""
import os
import re
import unittest
from pathlib import Path
from unittest import mock

from tests.test_home_search import StubReader, _match_rows
from tests.test_production_evidence import seed_production_fixture

from area_api import guidance, mcp_server, share_links, tool_links, tools
from area_api.evidence import EvidenceReader

SITE = "https://getcloseknit.com"
GUIDE_ROUTES = Path(__file__).resolve().parents[2] / "web" / "src" / "lib" / "guide-routes.ts"


def site():
    return mock.patch.dict(os.environ, {"CLOSE_KNIT_SITE_URL": SITE})


class ClientFamilyTests(unittest.TestCase):
    def test_known_clients_map_to_a_short_fixed_list(self):
        cases = {"claude-ai": "claude", "Claude Desktop": "claude", "claude-code": "claude-code",
                 "openai-mcp": "chatgpt", "ChatGPT": "chatgpt", "cursor-vscode": "cursor",
                 "Visual Studio Code": "vscode", "vscode-copilot": "vscode", None: "other", "": "other"}
        for name, family in cases.items():
            self.assertEqual(tool_links.client_family(name), family, name)

    def test_an_unknown_name_is_never_echoed(self):
        self.assertEqual(tool_links.client_family("acme-internal-bot 3.1 (jane@example.com)"), "other")
        for name in ("claude-ai", "x-y-z", "Cursor"):
            self.assertIn(tool_links.client_family(name), tool_links.CLIENT_FAMILIES)


class TagTests(unittest.TestCase):
    def tag(self, value, medium="claude"):
        return tool_links.tag(value, medium, SITE)

    def test_site_pages_get_utm_before_the_fragment(self):
        self.assertEqual(self.tag(f"{SITE}/area/lsoa/E01000001"),
                         f"{SITE}/area/lsoa/E01000001?utm_source=mcp&utm_medium=claude")
        self.assertEqual(self.tag(f"{SITE}/?layer=personal-match#profile=v3.abc", "chatgpt"),
                         f"{SITE}/?layer=personal-match&utm_source=mcp&utm_medium=chatgpt#profile=v3.abc")
        self.assertEqual(self.tag(SITE), f"{SITE}/?utm_source=mcp&utm_medium=claude")

    def test_other_links_and_text_are_left_alone(self):
        for text in (f"{SITE}/go/rightmove?kind=listings&from=mcp", f"{SITE}/api/v1/areas/x", f"{SITE}/mcp",
                     "https://www.rightmove.co.uk/property-for-sale/NW1.html", f"{SITE}.evil.example/x",
                     f"{SITE}/save-listing?utm_source=extension#listing=v1.x", "uk:lsoa:E01000001", "Crime is low"):
            self.assertEqual(self.tag(text), text)

    def test_walks_nested_answers_without_changing_the_input(self):
        answer = {"value": {"areas": [{"links": {"area": f"{SITE}/area/lad/E09000001"}}], "n": 3}}
        tagged = self.tag(answer, "cursor")
        self.assertEqual(tagged["value"]["areas"][0]["links"]["area"],
                         f"{SITE}/area/lad/E09000001?utm_source=mcp&utm_medium=cursor")
        self.assertEqual(answer["value"]["areas"][0]["links"]["area"], f"{SITE}/area/lad/E09000001")
        self.assertEqual(tagged["value"]["n"], 3)


class PageLinkTests(unittest.TestCase):
    """Persona check: a typical shortlist and area answer hands the agent an absolute page link to cite."""

    def setUp(self):
        self.context = tools.ToolContext(reader=StubReader(), load_match_rows=_match_rows,
                                         load_zone_lsoas=lambda zones: None)

    def test_find_areas_links_the_shortlist_on_the_map(self):
        with site():
            out = tools.call_tool("find_areas", self.context, {"max_budget": 600_000, "bedrooms": 2,
                                                                "priorities": [{"factor": "crime", "importance": 4}]})
        self.assertEqual(out["links"]["page"], out["value"]["briefUrl"])
        self.assertTrue(out["links"]["page"].startswith(f"{SITE}/?"))
        self.assertEqual(out["links"]["methodology"], f"{SITE}/guide/your-match")
        self.assertTrue(all(area["links"]["area"].startswith(f"{SITE}/area/") for area in out["value"]["areas"]))

    def test_get_area_overview_links_the_area_page(self):
        with site():
            out = tools.call_tool("get_area_overview", self.context, {"area_id": "uk:lsoa:E01000001"})
        self.assertEqual(out["links"], {"page": f"{SITE}/area/lsoa/E01000001",
                                        "methodology": f"{SITE}/guide/reading-the-map"})

    def test_lookups_carry_no_page(self):
        out = tools.call_tool("list_school_measures", self.context, {})
        self.assertNotIn("links", out)


class MetricPageTests(unittest.TestCase):
    def setUp(self):
        tools.clear_catalogue_cache()
        connection = seed_production_fixture()
        self.context = tools.ToolContext(reader=EvidenceReader(connect=lambda: connection))

    def test_area_metric_links_the_area_and_the_metric_guide(self):
        with site():
            out = tools.call_tool("get_area_metric", self.context,
                                  {"area_id": "uk:lsoa:E01000004", "metric_id": "crime", "period": "2026-06"})
        self.assertEqual(out["links"], {"page": f"{SITE}/area/lsoa/E01000004", "methodology": f"{SITE}/guide/crime"})

    def test_a_ranking_links_the_map_layer(self):
        with site():
            out = tools.call_tool("rank_areas_by_metric", self.context, {"metric_id": "crime", "period": "2026-06",
                                                                         "top_n": 1, "order": "desc"})
        self.assertEqual(out["links"]["page"], f"{SITE}/?layer=crime")


class PageHelperTests(unittest.TestCase):
    def test_homes_and_listings_link_property_or_postcode_pages(self):
        with site():
            self.assertEqual(tool_links._home(None, {"uprn": "100023336956", "postcode": "E1 6AN"}),
                             f"{SITE}/property/100023336956")
            self.assertEqual(tool_links._home(None, {"uprn": None, "postcode": "e16an"}), f"{SITE}/postcode/E1-6AN")
            self.assertIsNone(tool_links.postcode_url("not a postcode"))

    def test_every_paged_tool_exists(self):
        self.assertLessEqual(set(tool_links.PAGES) | set(tool_links.TOOL_GUIDE), set(tools.TOOLS))

    def test_metric_guides_match_the_site(self):
        text = GUIDE_ROUTES.read_text(encoding="utf-8")
        block = text.split("export const METRIC_GUIDE", 1)[1].split("};", 1)[0]
        entries = re.findall(r'^\s*("[^"]+"|[a-z]+): "([a-z0-9-]+)"', block, re.M)
        site_map = {key.strip('"'): slug for key, slug in entries}
        self.assertEqual(tool_links.METRIC_GUIDE, site_map)


class McpTagTests(unittest.TestCase):
    def test_mcp_answers_tag_site_links_with_the_client_family(self):
        context = tools.ToolContext(reader=StubReader(), load_match_rows=_match_rows)
        with site(), mock.patch.dict(os.environ, {"CLOSE_KNIT_MCP_DATA": "1"}):
            out = mcp_server._call_with_codes("get_area_overview", context, {"area_id": "uk:lsoa:E01000001"},
                                              "claude-ai")
        tail = "utm_source=mcp&utm_medium=claude"
        self.assertEqual(out["links"]["page"], f"{SITE}/area/lsoa/E01000001?{tail}")
        self.assertEqual(out["links"]["methodology"], f"{SITE}/guide/reading-the-map?{tail}")
        self.assertTrue(out["value"]["links"]["map"].endswith(tail))
        self.assertNotIn("claude-ai", str(out))


class GuidanceRuleTests(unittest.TestCase):
    def test_instructions_ask_agents_to_link_the_page(self):
        self.assertIn("link the Close Knit page they came from (links.page;", guidance.INSTRUCTIONS)


if __name__ == "__main__":
    unittest.main()
