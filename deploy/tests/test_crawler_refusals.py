"""Caddy refuses named AI training, refused search and SEO data crawlers at the edge (deploy/tools/crawler_refusals.py)."""
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "deploy" / "tools"))
import crawler_refusals  # noqa: E402

GENERATED = (ROOT / "deploy" / "crawler-refusals.caddy").read_text()


def pattern(name: str) -> re.Pattern:
    found = re.search(rf"header_regexp {name} User-Agent `([^`]+)`", GENERATED)
    assert found, name
    return re.compile(found.group(1).removeprefix("(?i)"), re.I)


class CrawlerRefusalTests(unittest.TestCase):
    def test_the_snippet_is_up_to_date_with_the_web_lists(self):
        self.assertEqual(GENERATED, crawler_refusals.render(crawler_refusals.SOURCE.read_text()),
                         "run python3 deploy/tools/crawler_refusals.py")

    def test_named_crawlers_match_and_search_assistant_and_browser_agents_do_not(self):
        training, search, seo = pattern("training"), pattern("search"), pattern("seo")
        amazon_search = "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Amzn-SearchBot/0.1) Chrome/119.0.6045.214 Safari/537.36"
        self.assertTrue(search.search(amazon_search))
        self.assertFalse(training.search(amazon_search) or seo.search(amazon_search))
        for agent in ("Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Amazonbot/0.1; +https://developer.amazon.com/support/amazonbot)",
                      "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; GPTBot/1.1; +https://openai.com/gptbot)",
                      "CCBot/2.0 (https://commoncrawl.org/faq/)"):
            self.assertTrue(training.search(agent), agent)
        for agent in ("Mozilla/5.0 (compatible; DataForSeoBot/1.0; +https://dataforseo.com/dataforseo-bot)",
                      "Mozilla/5.0 (compatible; SERankingBacklinksBot/1.0; +https://seranking.com/backlinks-crawler)",
                      "Mozilla/5.0 (compatible; QlyzeBot/1.0; +https://app.qlyze.io/bot)"):
            self.assertTrue(seo.search(agent), agent)
        for agent in ("Mozilla/5.0 (compatible; Claude-SearchBot/1.0; +Claude-SearchBot@anthropic.com)",
                      "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; OAI-SearchBot/1.0; +https://openai.com/searchbot)",
                      "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
                      "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.10 Safari/605.1.15 (Applebot/0.1; +http://www.apple.com/go/applebot)",
                      "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; ChatGPT-User/1.0; +https://openai.com/bot",
                      "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.10 Safari/605.1.15"):
            self.assertFalse(training.search(agent) or search.search(agent) or seo.search(agent), agent)

    def test_bytespider_is_refused_like_an_seo_crawler_with_no_page_left(self):
        agent = "Mozilla/5.0 (Linux; Android 5.0) AppleWebKit/537.36 (compatible; Bytespider; spider-feedback@bytedance.com)"
        self.assertTrue(pattern("seo").search(agent))
        self.assertFalse(pattern("training").search(agent), "the training group keeps who we are")

    def test_who_we_are_and_robots_stay_readable_and_flags_lift_it(self):
        self.assertIn("not path /robots.txt /.well-known/tdmrep.json / /about /about/*", GENERATED)
        self.assertIn("'{$CLOSE_KNIT_AI_TRAINING_CRAWL}' != '1'", GENERATED)
        self.assertIn("'{$CLOSE_KNIT_SEO_CRAWL}' != '1'", GENERATED)
        self.assertIn("'{$CLOSE_KNIT_REFUSED_SEARCH_CRAWL}' != '1'", GENERATED)
        self.assertEqual(GENERATED.count("not path /robots.txt /.well-known/tdmrep.json / /about /about/*"), 2)
        self.assertIn("'{$CLOSE_KNIT_ACCESS:public}' == 'public'", GENERATED)
        self.assertEqual(GENERATED.count("header Retry-After 86400"), 3)
        self.assertEqual(GENERATED.count(" 429\n"), 3)

    def test_caddy_imports_it_and_the_prod_container_has_the_file_and_flags(self):
        caddyfile = (ROOT / "deploy" / "Caddyfile").read_text()
        prod = (ROOT / "deploy" / "docker-compose.prod.yml").read_text()
        self.assertIn("import crawler-refusals.caddy", caddyfile)
        self.assertIn("\timport refuse_crawlers", caddyfile)
        self.assertIn("./crawler-refusals.caddy:/etc/caddy/crawler-refusals.caddy:ro", prod)
        for flag in ("CLOSE_KNIT_AI_TRAINING_CRAWL", "CLOSE_KNIT_REFUSED_SEARCH_CRAWL", "CLOSE_KNIT_SEO_CRAWL"):
            self.assertIn(f"{flag}: ${{{flag}:-}}", prod)


if __name__ == "__main__":
    unittest.main()
