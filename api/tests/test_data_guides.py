"""The site's guide articles over MCP: describe_data(kind: "guide") lists them, get(ids: ["guide:crime"]) reads one, from
guides.json, which web/scripts/guides-json.tsx makes of the articles the site renders (web/tests/guides-json.test.ts)."""
import json
import unittest
from unittest import mock

from area_api import answer_cache, card_cache, data_catalogue, data_get, data_guides, tools
from area_api.data_catalogue import DescribeDataInput
from area_api.data_envelope import DataError, size
from area_api.data_get import GetInput

from data_api_fixture import Reader, context
from test_tool_errors import McpCase


class ReadTest(unittest.TestCase):
    def read(self, *ids: str, **args) -> dict:
        return data_get.get(context(Reader()), GetInput(ids=list(ids), **args))

    def test_an_article_reads_whole_with_its_page(self):
        with mock.patch("area_api.share_links.site_url", return_value="https://site.example"):
            body = self.read("guide:crime")
        item = body["value"]["items"][0]
        self.assertEqual((item["id"], item["name"]), ("guide:crime", "Recorded crime"))
        self.assertEqual(item["url"], "https://site.example/guide/crime")
        self.assertIn("## Example", item["text"])
        self.assertIn("## The fine print", item["text"])
        self.assertTrue(item["answer"])
        self.assertNotIn("<", item["text"].replace("<=", ""), "text, not markup")
        self.assertEqual(body["schemaVersion"], data_guides.SCHEMA_VERSION)
        self.assertFalse(body["truncated"])

    def test_a_section_reads_alone_and_the_whole_article_lists_its_sections(self):
        whole = self.read("guide:crime")["value"]["items"][0]
        self.assertIn("guide:crime#how-we-calculate-it", whole["sections"])
        part = self.read("guide:crime#how-we-calculate-it")["value"]["items"][0]
        self.assertEqual(part["id"], "guide:crime#how-we-calculate-it")
        self.assertTrue(part["text"].startswith("## How we calculate it"))
        self.assertNotIn("## Example", part["text"])
        self.assertNotIn("## The fine print", part["text"])
        self.assertLess(len(part["text"]), len(whole["text"]))

    def test_a_wrong_section_teaches_the_right_one(self):
        with self.assertRaises(DataError) as caught:
            self.read("guide:crime#how-we-calculate")
        self.assertEqual(caught.exception.code, "not-found")
        self.assertIn("guide:crime#how-we-calculate-it", caught.exception.fields["didYouMean"])

    def test_connecting_an_agent_and_the_data_stories_read_like_a_guide(self):
        connect = self.read("guide:connect-an-agent")["value"]["items"][0]
        self.assertIn("/mcp", connect["text"])
        self.assertIn("## Claude", connect["text"])
        stories = [row["id"] for row in data_guides.rows() if row["group"] == "Data stories"]
        self.assertGreater(len(stories), 1)
        for story in stories:
            text = self.read(story)["value"]["items"][0]["text"]
            self.assertIn("## How we calculate it", text)
            self.assertIn('query(level: "msoa", scope: "london", sort: {metric: "', text)

    def test_links_inside_an_article_point_at_the_site(self):
        with mock.patch("area_api.share_links.site_url", return_value="https://site.example"):
            texts = [self.read(item["id"])["value"]["items"][0]["text"] for item in data_guides.rows()]
        self.assertTrue(any("](https://site.example/" in text for text in texts))
        self.assertFalse(any("](/" in text for text in texts))

    def test_reads_no_data_so_it_holds_with_the_database_down(self):
        down = Reader()
        down.list_metrics = mock.Mock(side_effect=AssertionError("a guide reads no release"))
        self.assertTrue(data_get.get(context(down), GetInput(ids=["GUIDE:Crime"]))["value"]["items"])

    def test_every_listed_guide_can_be_read(self):
        rows = data_guides.rows()
        self.assertGreaterEqual(len(rows), 29)
        for row in rows:
            with self.subTest(id=row["id"]):
                self.assertTrue(self.read(row["id"])["value"]["items"][0]["text"].strip())

    def test_a_wrong_slug_teaches_the_next_call(self):
        with self.assertRaises(DataError) as caught:
            self.read("guide:crimes")
        payload = caught.exception.payload()
        self.assertEqual(payload["error"], "not-found")
        self.assertEqual(payload["id"], "guide:crimes")
        self.assertIn("guide:crime", payload["didYouMean"])
        self.assertIn("describe_data(kind: 'guide')", payload["hint"])

    def test_a_wrong_slug_among_others_is_its_own_entry(self):
        body = self.read("guide:crime", "guide:nope")
        self.assertEqual([item["id"] for item in body["value"]["items"]], ["guide:crime"])
        self.assertEqual(body["errors"][0]["id"], "guide:nope")
        self.assertIn("Answered 1 of 2 ids", " ".join(body["caveats"]))

    def test_guides_and_data_ids_are_separate_calls(self):
        with self.assertRaises(DataError) as caught:
            self.read("guide:crime", "uk:lsoa:E01000001")
        self.assertEqual(caught.exception.code, "bad-id")
        self.assertIn("own get call", caught.exception.payload()["hint"])

    def test_select_and_sections_say_they_do_not_apply(self):
        self.assertIn("select and sections do not apply to a guide", " ".join(self.read("guide:crime", sections="all")["caveats"]))

    def test_ten_guides_fit_the_budget_and_say_what_was_left_out(self):
        ids = sorted((row["id"] for row in data_guides.rows()), key=lambda id_: -len(data_guides.article(id_)["text"]))[:10]
        body = self.read(*ids)
        self.assertLessEqual(size(body), data_get.BUDGET_MANY)
        self.assertTrue(body["truncated"])
        self.assertTrue(any("one call" in caveat for caveat in body["caveats"]))
        self.assertEqual(len(body["value"]["items"]), 10, "every id keeps its answer and its page")


class ListTest(unittest.TestCase):
    def listing(self, **args) -> dict:
        return data_catalogue.describe_data(context(Reader()), DescribeDataInput(kind="guide", **args))

    def test_lists_every_guide_with_its_id_and_answer(self):
        body = self.listing()
        rows = body["value"]["guides"]
        self.assertEqual(body["total"] if "total" in body else len(rows), len(data_guides.rows()))
        self.assertIn("guide:crime", [row["id"] for row in rows])
        self.assertTrue(all(row["title"] and row["answer"] and row["group"] for row in rows))
        self.assertIn("get(ids: ['guide:crime'])", body["value"]["read"])
        self.assertFalse(body["truncated"])

    def test_query_narrows_by_words(self):
        rows = self.listing(query="flood")["value"]["guides"]
        self.assertIn("guide:flood", [row["id"] for row in rows])
        self.assertLess(len(rows), 10)


class OverMcp(McpCase):
    def test_a_guide_call_answers_the_compact_envelope(self):
        result = self._call("get", {"ids": ["guide:crime"]})
        self.assertFalse(result.get("isError"), result)
        body = result["structuredContent"] if "structuredContent" in result else json.loads(result["content"][0]["text"])
        self.assertEqual(body["value"]["items"][0]["id"], "guide:crime")

    def test_a_wrong_guide_is_a_refusal_with_the_error_shape(self):
        body = self._refused("get", {"ids": ["guide:nope"]})
        self.assertEqual(body["error"], "not-found")
        self.assertIn("describe_data(kind: 'guide')", body["hint"])

    def test_a_wrong_kind_is_invalid_arguments_naming_guide(self):
        body = self._refused("describe_data", {"kind": "guides"})
        self.assertEqual((body["error"], body["tool"]), ("invalid-arguments", "describe_data"))
        self.assertIn("guide", json.dumps(body))

    def test_the_answer_is_cached_as_any_read(self):
        self.assertIn("get", answer_cache.CACHED_TOOLS)
        self.assertIn("describe_data", answer_cache.CACHED_TOOLS)
        with mock.patch.dict("os.environ", {"CLOSE_KNIT_ANSWER_CACHE": "1"}), \
                mock.patch.object(card_cache, "release_id", return_value="release-1"):
            answer_cache.clear()
            first = tools.call_tool("get", context(Reader()), {"ids": ["guide:crime"]})
            second = tools.call_tool("get", context(Reader()), {"ids": ["guide:crime"]})
        self.assertEqual(first["value"], second["value"])
        self.assertGreater(answer_cache._answers.bytes, 0)


if __name__ == "__main__":
    unittest.main()
