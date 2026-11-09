"""Crawler counts from the Caddy access log (deploy/tools/crawler_daily.py, migrations 145 and 149): every bot
named and kinded, pages by type, bytes, 403s, 503s, shells and trap visits, our own requests left out, people
counted only where the trap or a 403 met them, and nothing that names a page or a client kept."""
import csv
import gzip
import io
import json
import os
import re
import sys
import tempfile
import unittest
import unittest.mock
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "deploy" / "tools"))
import crawler_daily  # noqa: E402

MIGRATION = (ROOT / "deploy" / "migrations" / "145-geo-analytics.sql").read_text()
WIDER = (ROOT / "deploy" / "migrations" / "149-crawler-daily-kinds-bytes.sql").read_text()
TRAP = (ROOT / "deploy" / "migrations" / "152-crawler-trap-daily.sql").read_text()
HOURLY = (ROOT / "deploy" / "migrations" / "154-traffic-hourly.sql").read_text()
GROUPS = (ROOT / "deploy" / "migrations" / "155-traffic-hourly-groups.sql").read_text()
CACHE_HITS = (ROOT / "deploy" / "migrations" / "156-traffic-hourly-cache-hits.sql").read_text()
AI_CRAWLERS = (ROOT / "web" / "src" / "lib" / "ai-crawlers.ts").read_text()
DAY = date(2026, 10, 29)
BROWSER = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Safari/605.1.15"
GOOGLE = "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"
KINDS = {"training", "seo", "search", "ai-search", "assistant", "preview", "mcp-registry", "other", "unnamed", "spoofed-bots"}
SPOOF_KINDS = (ROOT / "deploy" / "migrations" / "159-spoofed-bots.sql").read_text()
# ByteDance's crawler trains models: it is on the web's SEO list only because that list refuses a bot everything.
REFUSED_LIKE_SEO = {"Bytespider"}


def address_of(agent: str) -> str:
    """An address the operator publishes for a bot with a list; a documentation address for anyone else."""
    found = crawler_daily.bot_of(agent)
    networks = crawler_daily.PUBLISHED.get(found[0]) if found else None
    return str(next(net for net in networks if net.version == 4)[0]) if networks else "203.0.113.9"


def line(agent: str, uri: str = "/area/lsoa/E01000001", status: int = 200, day: date = DAY, size: int = 90_000,
         resp: dict[str, str] | None = None, address: str | None = None, **headers) -> str:
    ts = datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc).timestamp()
    request = {"client_ip": address or address_of(agent), "method": "GET", "uri": uri,
               "headers": {"User-Agent": [agent], **{name.replace("_", "-"): [value] for name, value in headers.items()}}}
    sent = {"Content-Type": ["text/html; charset=utf-8"], **{name: [value] for name, value in (resp or {}).items()}}
    return json.dumps({"ts": ts, "status": status, "size": size, "request": request, "resp_headers": sent})


def listed(name: str) -> list[str]:
    """The names in one of web/src/lib/ai-crawlers.ts's string arrays."""
    body = re.search(rf"export const {name}: readonly string\[\] = \[(.*?)\];", AI_CRAWLERS, re.DOTALL).group(1)
    return re.findall(r'"([^"]+)"', body)


class CrawlerDailyTests(unittest.TestCase):
    def test_bots_are_named_and_kinded(self):
        for agent, expected in (
                ("Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; ChatGPT-User/1.0; +https://openai.com/bot)", ("chatgpt-user", "assistant")),
                ("Mozilla/5.0 (compatible; Claude-User/1.0; +Claude-User@anthropic.com)", ("claude-user", "assistant")),
                ("Mozilla/5.0 (compatible; Perplexity-User/1.0; +https://perplexity.ai/perplexity-user)", ("perplexity-user", "assistant")),
                ("Mozilla/5.0 (compatible; OAI-SearchBot/1.0; +https://openai.com/searchbot)", ("oai-searchbot", "ai-search")),
                ("Mozilla/5.0 (compatible; Claude-SearchBot/1.0; +https://www.anthropic.com)", ("claude-searchbot", "ai-search")),
                ("Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Amzn-SearchBot/0.1) Chrome/119.0.6045.214 Safari/537.36",
                 ("amzn-searchbot", "ai-search")),
                ("Mozilla/5.0 (compatible; PerplexityBot/1.0; +https://perplexity.ai/perplexitybot)", ("perplexitybot", "ai-search")),
                ("meta-webindexer/1.1 (+https://developers.facebook.com/docs/sharing/webmasters/web-crawlers)", ("meta-webindexer", "ai-search")),
                ("Mozilla/5.0 Chrome/145.0.0.0 Safari/537.36 (compatible; meta-webindexer/1.1; +https://developers.facebook.com/docs/sharing/webmasters/crawler)",
                 ("meta-webindexer", "ai-search")),
                ("Mozilla/5.0 (Linux; Android 5.0) AppleWebKit/537.36 (compatible; Bytespider; spider-feedback@bytedance.com)", ("bytespider", "training")),
                (GOOGLE, ("googlebot", "search")),
                ("Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)", ("bingbot", "search")),
                ("Mozilla/5.0 (Macintosh) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15 (Applebot/0.1)", ("applebot", "search")),
                ("Mozilla/5.0 (Macintosh) Safari/605.1.15 (Applebot-Extended/0.1)", ("applebot-extended", "training")),
                ("Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; GPTBot/1.2; +https://openai.com/gptbot)", ("gptbot", "training")),
                ("Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; ClaudeBot/1.0; +claudebot@anthropic.com)", ("claudebot", "training")),
                ("Mozilla/5.0 (compatible; Amazonbot/0.1; +https://developer.amazon.com/support/amazonbot)", ("amazonbot", "training")),
                ("CCBot/2.0 (https://commoncrawl.org/faq/)", ("ccbot", "training")),
                ("Mozilla/5.0 (compatible; ElevenlabsCrawler/1.0)", ("elevenlabscrawler", "training")),
                ("Mozilla/5.0 (compatible; QlyzeBot/1.0; +https://app.qlyze.io/bot)", ("qlyzebot", "seo")),
                ("Mozilla/5.0 (compatible; DataForSeoBot/1.0; +https://dataforseo.com/dataforseo-bot)", ("dataforseobot", "seo")),
                ("Mozilla/5.0 (compatible; AhrefsBot/7.0; +http://ahrefs.com/robot/)", ("ahrefsbot", "seo")),
                ("facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)", ("facebookexternalhit", "preview")),
                ("Slackbot-LinkExpanding 1.0 (+https://api.slack.com/robots)", ("slackbot", "preview")),
                ("mcpbeat/1.0 (+https://mcpbeat.com)", ("mcpbeat", "mcp-registry")),
                ("SmitheryBot/1.0", ("smithery", "mcp-registry")),
                ("Mozilla/5.0 (compatible; Barfoo_Spider/2.1)", ("barfoo-spider", "other")),
                ("Mozilla/5.0 (compatible; SomeNewBot/3.0; +https://example.com)", ("somenewbot", "other")),
                ("Mozilla/5.0 (Linux; Android 10; CUBOT X30) AppleWebKit/537.36 Chrome/120.0 Mobile Safari/537.36", None),
                (BROWSER, None), ("curl/8.4.0", None), ("ck-geo-check Googlebot", None), ("", None)):
            with self.subTest(agent=agent):
                self.assertEqual(crawler_daily.bot_of(agent), expected)

    def test_people_and_scripts_are_unnamed_and_our_own_left_out(self):
        self.assertEqual(crawler_daily.visitor_of(BROWSER), ("browser", "unnamed"))
        self.assertEqual(crawler_daily.visitor_of("python-requests/2.32.3"), ("script", "unnamed"))
        self.assertEqual(crawler_daily.visitor_of(""), ("script", "unnamed"))
        self.assertEqual(crawler_daily.visitor_of(GOOGLE), ("googlebot", "search"))
        self.assertIsNone(crawler_daily.visitor_of("ck-geo-check"))

    def test_the_web_lists_of_training_and_seo_crawlers_are_kinded_so(self):
        for kind, names in (("training", [*listed("AI_TRAINING_CRAWLERS"), *REFUSED_LIKE_SEO]),
                            ("seo", set(listed("SEO_CRAWLERS")) - REFUSED_LIKE_SEO)):
            for name in names:
                with self.subTest(name=name):
                    found = crawler_daily.bot_of(f"Mozilla/5.0 (compatible; {name}/1.0; +https://example.com)")
                    self.assertIsNotNone(found)
                    self.assertEqual(found[1], kind)

    def test_a_bot_named_from_outside_its_operators_list_is_a_spoofer(self):
        for agent, bot in ((GOOGLE, "googlebot"), ("Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)", "bingbot"),
                           ("Mozilla/5.0 (compatible; Claude-SearchBot/1.0; +claudebot@anthropic.com)", "claude-searchbot"),
                           ("Mozilla/5.0 (compatible; Claude-User/1.0; +claudebot@anthropic.com)", "claude-user"),
                           ("Mozilla/5.0 (compatible; ClaudeBot/1.0; +claudebot@anthropic.com)", "claudebot"),
                           ("Mozilla/5.0 AppleWebKit/537.36; compatible; ChatGPT-User/1.0; +https://openai.com/bot", "chatgpt-user"),
                           ("Mozilla/5.0 AppleWebKit/537.36; compatible; OAI-SearchBot/1.0; +https://openai.com/searchbot", "oai-searchbot"),
                           ("Mozilla/5.0 AppleWebKit/537.36; compatible; GPTBot/1.2; +https://openai.com/gptbot", "gptbot"),
                           ("Mozilla/5.0 (compatible; PerplexityBot/1.0; +https://perplexity.ai/perplexitybot)", "perplexitybot"),
                           ("Mozilla/5.0 (compatible; Perplexity-User/1.0; +https://perplexity.ai/perplexity-user)", "perplexity-user"),
                           ("Mozilla/5.0 Safari/605.1.15 (Applebot/0.1; +http://www.apple.com/go/applebot)", "applebot"),
                           ("Mozilla/5.0 (X11; Linux x86_64; Storebot-Google/1.0) Chrome/120 Safari/537.36", "storebot-google"),
                           ("AdsBot-Google (+http://www.google.com/adsbot.html)", "google-ads")):
            with self.subTest(agent=agent):
                self.assertEqual(crawler_daily.checked(crawler_daily.bot_of(agent), "45.148.10.7"), (bot, "spoofed-bots"))
                real = crawler_daily.bot_of(agent)
                self.assertEqual(crawler_daily.checked(real, address_of(agent)), real)

    def test_only_an_operator_with_a_published_list_can_be_spoofed(self):
        for agent in ("meta-externalagent/1.1 (+https://developers.facebook.com/docs/sharing/webmasters/crawler)",
                      "meta-webindexer/1.1 (+https://developers.facebook.com/docs/sharing/webmasters/web-crawlers)",
                      "Mozilla/5.0 (compatible; Baiduspider/2.0; +http://www.baidu.com/search/spider.html)",
                      "Mozilla/5.0 (compatible; SomeNewBot/3.0)"):
            found = crawler_daily.bot_of(agent)
            self.assertEqual(crawler_daily.checked(found, "45.148.10.7"), found, agent)
        self.assertEqual(crawler_daily.checked(("browser", "unnamed"), "45.148.10.7"), ("browser", "unnamed"))

    def test_an_address_that_proves_nothing_makes_no_spoofer(self):
        found = crawler_daily.bot_of(GOOGLE)
        for address in ("", "not-an-address", "172.18.0.3", "10.77.0.2"):
            self.assertEqual(crawler_daily.checked(found, address), found, address)

    def test_openais_shared_prefixes_stay_real_for_both_its_bots(self):
        shared = "4.227.36.1"
        for agent in ("OAI-SearchBot/1.0", "GPTBot/1.2"):
            found = crawler_daily.bot_of(agent)
            self.assertEqual(crawler_daily.checked(found, shared), found, agent)

    def test_claude_user_is_real_from_the_block_beside_anthropics_list(self):
        found = crawler_daily.bot_of("Claude-User/1.0")
        self.assertEqual(crawler_daily.checked(found, "160.79.106.12"), found)
        claude = crawler_daily.bot_of("Claude-SearchBot/1.0")
        self.assertEqual(crawler_daily.checked(claude, "160.79.106.12"), ("claude-searchbot", "spoofed-bots"))

    def test_a_spoofer_is_counted_apart_under_the_name_it_claims(self):
        counted = crawler_daily.count([line(GOOGLE), line(GOOGLE, address="45.148.10.7"), line(GOOGLE, address="45.148.10.8")], {DAY})
        self.assertEqual(counted[(DAY, "googlebot", "search", "area", "2xx")][0], 1)
        self.assertEqual(counted[(DAY, "googlebot", "spoofed-bots", "area", "2xx")][0], 2)

    def test_the_bot_names_fit_the_table(self):
        names = {bot for _, bot, _ in crawler_daily.BOTS} | {"browser", "script"}
        kinds = {kind for _, _, kind in crawler_daily.BOTS} | {"unnamed", crawler_daily.SPOOFED}
        targets = {target for _, target in crawler_daily.TARGETS} | {"other"}
        self.assertLessEqual(kinds, KINDS)
        for value in names:
            self.assertRegex(value, r"^[a-z0-9-]{2,40}$")
        for value in targets:
            self.assertRegex(value, r"^[a-z0-9-]{2,20}$")
        self.assertIn("CREATE TABLE IF NOT EXISTS crawler_daily", MIGRATION)
        self.assertIn("GRANT SELECT ON crawler_daily TO close_knit_analytics", MIGRATION)
        checked = re.search(r"CHECK \(kind IN \(([^)]*)\)\)", SPOOF_KINDS).group(1)
        self.assertEqual(set(re.findall(r"'([a-z-]+)'", checked)), KINDS)
        for column in ("bytes", "forbidden", "unavailable", "shells"):
            self.assertIn(f"ADD COLUMN IF NOT EXISTS {column} ", WIDER)
        self.assertEqual(crawler_daily.HEADER_ROW, ("day", "bot", "kind", "target", "status_class", "requests",
                                                    "bytes", "forbidden", "unavailable", "shells"))

    def test_pages_are_kinds_never_addresses(self):
        for uri, target in (("/", "home"), ("/area/lsoa/E01000001?layer=crime", "area"), ("/property/123", "property"),
                            ("/postcode/SW1A1AA", "postcode"), ("/sector/SW1A1", "sector"), ("/school/100000", "school"),
                            ("/rankings/london", "rankings"), ("/agents", "agents"), ("/guide", "guide"),
                            ("/about", "info"), ("/llms.txt", "llms-txt"), ("/robots.txt", "robots-txt"),
                            ("/sitemap-index.xml", "sitemap"), ("/openapi.json", "openapi"), ("/mcp", "mcp"),
                            ("/api/v1/areas/x", "api"), ("/go/rightmove?x=1", "go"), ("/_next/static/a.js", "asset"),
                            ("/favicon.ico", "asset"), ("/.well-known/mcp.json", "well-known"),
                            ("/full-index", "trap"), ("/full-index/more?x=1", "trap"), ("/what", "other")):
            with self.subTest(uri=uri):
                self.assertEqual(crawler_daily.target_of(uri), target)

    def test_counts_requests_bytes_and_status_by_day_bot_and_page_without_our_own(self):
        claude = "Mozilla/5.0 (compatible; Claude-User/1.0; +Claude-User@anthropic.com)"
        lines = [line(GOOGLE), line(GOOGLE, size=1000), line(GOOGLE, status=503, size=50), line(claude, "/postcode/E1 6AN"),
                 line(GOOGLE, X_Close_Knit_Team="1"), line("ck-geo-impl"), line(BROWSER),
                 line(GOOGLE, day=date(2026, 10, 28)), "not json", json.dumps({"ts": "x"})]
        counts = crawler_daily.count(lines, {DAY})
        self.assertEqual({key: tuple(value) for key, value in counts.items()}, {
            (DAY, "googlebot", "search", "area", "2xx"): (2, 91_000, 0, 0, 1),
            (DAY, "googlebot", "search", "area", "5xx"): (1, 50, 0, 1, 0),
            (DAY, "claude-user", "assistant", "postcode", "2xx"): (1, 90_000, 0, 0, 0),
        })

    def test_a_shell_is_the_data_page_the_web_marks_unavailable(self):
        marked = {"X-Close-Knit-Unavailable": "1"}
        loaded = {"X-Close-Knit-Unavailable": "0"}
        lines = [line(GOOGLE, size=95_000, resp=marked), line(GOOGLE, size=3_000, resp=loaded),
                 line(GOOGLE, "/sector/E1-6", size=12_517, resp={**loaded, "Content-Encoding": "gzip"}),
                 line(GOOGLE, "/about", size=100, resp=marked), line(GOOGLE, "/school/1", size=100, status=404, resp=marked)]
        counts = crawler_daily.count(lines, {DAY})
        self.assertEqual(counts[(DAY, "googlebot", "search", "area", "2xx")][4], 1)
        self.assertEqual(counts[(DAY, "googlebot", "search", "sector", "2xx")][4], 0, "a small real sector page")
        self.assertEqual(counts[(DAY, "googlebot", "search", "info", "2xx")][4], 0)
        self.assertEqual(counts[(DAY, "googlebot", "search", "school", "4xx")][4], 0)

    def test_without_the_mark_a_shell_is_an_html_data_page_below_its_encodings_size(self):
        # Logs from before the mark: shells measured 26-31 KB raw and 5.4-5.8 KB gzipped for every kind of page;
        # the smallest real pages 65 KB raw (a sector) and 11.4 KB gzipped (a postcode).
        gzip_ = {"Content-Encoding": "gzip"}
        lines = [line(GOOGLE, "/postcode/E1-6AN", size=29_000), line(GOOGLE, "/postcode/N1-9GU", size=73_115),
                 line(GOOGLE, "/sector/E1-6", size=5_837, resp=gzip_), line(GOOGLE, "/sector/SW1A-1", size=12_517, resp=gzip_),
                 line(GOOGLE, "/area/lsoa/E01000001", size=5_818, resp={"Content-Encoding": "zstd"}),
                 line(GOOGLE, "/area/lsoa/E01000001", size=17_144, resp=gzip_),
                 line(GOOGLE, "/school/1", size=1_100, resp={"Content-Type": "text/x-component", **gzip_}),
                 line(GOOGLE, "/school/2", size=2_052, resp={"Content-Type": "application/xml", **gzip_})]
        counts = crawler_daily.count(lines, {DAY})
        shells = {key[3]: value[4] for key, value in counts.items()}
        self.assertEqual(shells, {"postcode": 1, "sector": 1, "area": 1, "school": 0})
        self.assertGreater(crawler_daily.SHELL_BYTES["identity"], 31_267)
        self.assertLess(crawler_daily.SHELL_BYTES["identity"], 65_472)
        self.assertGreater(crawler_daily.SHELL_BYTES["compressed"], 5_837)
        self.assertLess(crawler_daily.SHELL_BYTES["compressed"], 11_377)

    def test_the_trap_and_403s_are_counted_for_everyone_else_only_bots(self):
        gpt = "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; GPTBot/1.2; +https://openai.com/gptbot)"
        script = "python-requests/2.32.3"
        lines = [line(BROWSER, "/full-index", status=404, size=10), line(script, "/full-index", status=403, size=90),
                 line(script, "/area/x", status=403, size=90), line(script, "/area/x"),
                 line(BROWSER, "/mcp", status=403, size=40), line(BROWSER, "/area/x", status=404),
                 line(gpt, "/area/x", status=403, size=80), line(gpt, "/about")]
        counts = {key: tuple(value) for key, value in crawler_daily.count(lines, {DAY}).items()}
        self.assertEqual(counts, {
            (DAY, "browser", "unnamed", "trap", "4xx"): (1, 10, 0, 0, 0),
            (DAY, "script", "unnamed", "trap", "4xx"): (1, 90, 1, 0, 0),
            (DAY, "script", "unnamed", "area", "4xx"): (1, 90, 1, 0, 0),
            (DAY, "browser", "unnamed", "mcp", "4xx"): (1, 40, 1, 0, 0),
            (DAY, "gptbot", "training", "area", "4xx"): (1, 80, 1, 0, 0),
            (DAY, "gptbot", "training", "info", "2xx"): (1, 90_000, 0, 0, 0),
        })

    def test_reads_rolled_logs_and_writes_csv_rows(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "access.log").write_text(line(GOOGLE, "/", size=5) + "\n")
            with gzip.open(Path(folder, "access-2026-10-29.log.gz"), "wt") as handle:
                handle.write(line(GOOGLE, "/", size=7) + "\n" + line(GOOGLE, "/agents", status=404, size=3) + "\n")
            out = io.StringIO()
            with unittest.mock.patch.object(sys, "stdout", out):
                self.assertEqual(crawler_daily.main(["--log-dir", folder, DAY.isoformat()]), 0)
        rows = list(csv.reader(io.StringIO(out.getvalue())))
        self.assertEqual(rows[0], list(crawler_daily.HEADER_ROW))
        self.assertEqual(rows[1:], [["2026-10-29", "googlebot", "search", "agents", "4xx", "1", "3", "0", "0", "0"],
                                    ["2026-10-29", "googlebot", "search", "home", "2xx", "2", "12", "0", "0", "0"]])
        self.assertNotIn("203.0.113.9", out.getvalue())

    def test_the_loader_replaces_whole_days_and_documents_its_cron_line(self):
        script = (ROOT / "deploy" / "tools" / "crawler-daily.sh").read_text()
        self.assertIn("DELETE FROM crawler_daily WHERE day IN (SELECT DISTINCT day FROM crawler_load)", script)
        self.assertIn("--single-transaction", script)
        self.assertIn("tools/crawler-daily.sh >> /srv/backups/crawler-daily.out", script)
        # The CSV's columns by name, so the file and the table cannot drift apart silently.
        self.assertIn(f"COPY crawler_load ({', '.join(crawler_daily.HEADER_ROW)}) FROM STDIN", script)
        self.assertTrue(os.access(ROOT / "deploy" / "tools" / "crawler-daily.sh", os.X_OK))

    def test_the_loader_never_replaces_a_day_with_fewer_rows_or_requests_unless_forced(self):
        # A log that only partly covers a day (--days N past what it keeps) once replaced a fully counted day.
        # api/tests/test_rollups.py runs these statements against the PostGIS fixture.
        script = (ROOT / "deploy" / "tools" / "crawler-daily.sh").read_text()
        guard = next(sql for sql in re.findall(r'-c "([^"]+)"', script) if "kept" in sql)
        self.assertIn("f.n < s.n OR f.requests < s.requests", guard)
        self.assertIn("DELETE FROM crawler_load", guard)
        # psql runs the guard after loading the CSV and before replacing the days.
        self.assertLess(script.index("COPY crawler_load"), script.index('"${guard[@]}"'))
        self.assertLess(script.index('"${guard[@]}"'), script.index("DELETE FROM crawler_daily"))
        self.assertIn("--force", script.split("set -euo pipefail")[0])  # documented
        self.assertRegex(script, r"--force\) force=1")
        self.assertIn('"${guard[@]}"', script)


    def test_the_trap_counts_hold_outcomes_and_network_kinds_only(self):
        self.assertIn("CREATE TABLE IF NOT EXISTS crawler_trap_daily", TRAP)
        self.assertIn("GRANT SELECT ON crawler_trap_daily TO close_knit_analytics", TRAP)
        columns = re.search(r"CREATE TABLE IF NOT EXISTS crawler_trap_daily \((.*?)\n\);", TRAP, re.DOTALL).group(1)
        self.assertEqual(re.findall(r"^    ([a-z_]+) ", columns, re.MULTILINE), ["day", "outcome", "network", "visits"])
        self.assertIn("CHECK (network IN ('ipv4', 'ipv6', 'none'))", TRAP)

    def test_the_loader_loads_the_apis_trap_counts_with_the_same_guard(self):
        script = (ROOT / "deploy" / "tools" / "crawler-daily.sh").read_text()
        self.assertIn("exec -T api python -m area_api.crawler_trap counts", script)
        self.assertIn("COPY crawler_trap_load (day, outcome, network, visits) FROM STDIN", script)
        self.assertIn("DELETE FROM crawler_trap_daily WHERE day IN (SELECT DISTINCT day FROM crawler_trap_load)", script)
        guard = next(sql for sql in re.findall(r'-c "([^"]+)"', script) if "kept" in sql and "crawler_trap_load" in sql)
        self.assertIn("f.n < s.n OR f.visits < s.visits", guard)
        self.assertIn("DELETE FROM crawler_trap_load", guard)
        self.assertLess(script.index("COPY crawler_trap_load"), script.index('"${trap_guard[@]}"'))
        self.assertLess(script.index('"${trap_guard[@]}"'), script.index("DELETE FROM crawler_trap_daily"))
        self.assertRegex(script, r'\[ "\$force" = 1 \] && guard=\(\) && trap_guard=\(\)')


if __name__ == "__main__":
    unittest.main()


def visit(agent: str = BROWSER, uri: str = "/area/lsoa/E01000001", status: int = 200, address: str | None = None,
          seconds: float = 0.05, method: str = "GET", hour: int = 12, day: date = DAY, **fields) -> str:
    entry = json.loads(line(agent, uri, status, day, **fields))
    entry["ts"] = datetime(day.year, day.month, day.day, hour, 30, tzinfo=timezone.utc).timestamp()
    entry["duration"] = seconds
    entry["request"].update(client_ip=address or address_of(agent), method=method)
    return json.dumps(entry)


def person(address: str | None = None) -> list[str]:
    """A browser that ran the page: its script and the usage batch it sent."""
    return [visit(uri="/_next/static/chunks/a.js", address=address),
            visit(uri="/api/v1/usage", status=204, method="POST", address=address)]


class TrafficHourlyTests(unittest.TestCase):
    def rows(self, lines: list[str]) -> dict[tuple, dict[str, int]]:
        counted = crawler_daily.count_traffic(lines, {DAY})
        return {(key[1], key[3]): dict(zip(crawler_daily.TRAFFIC_VALUES, values)) for key, values in counted.items()}

    def sections(self, lines: list[str]) -> set[tuple[str, str]]:
        return {(key[1], key[2]) for key in crawler_daily.count_traffic(lines, {DAY})}

    def test_bots_are_good_or_bad_by_kind_and_a_refused_search_bot_is_bad(self):
        for name, audience in (("Googlebot/2.1", "good-bots"), ("Claude-SearchBot/1.0", "good-bots"),
                               ("Claude-User/1.0", "good-bots"), ("facebookexternalhit/1.1", "good-bots"),
                               ("mcpbeat/0.1", "good-bots"), ("GPTBot/1.0", "bad-bots"), ("QlyzeBot/1.0", "bad-bots"),
                               ("SomethingBot/1.0", "bad-bots")):
            with self.subTest(name=name):
                self.assertEqual(crawler_daily.group_of(crawler_daily.bot_of(name))[0], audience)
        for name in listed("REFUSED_SEARCH_CRAWLERS"):
            found = crawler_daily.bot_of(f"Mozilla/5.0 (compatible; {name}/1.0)")
            self.assertEqual(crawler_daily.group_of(found), ("bad-bots", "refused-search"), "its 429s are the block working")

    def test_a_spoofer_is_a_bad_bot_in_its_own_section_and_meta_webindexer_a_good_one(self):
        self.assertEqual(self.sections([visit(GOOGLE, address="45.148.10.7")]), {("bad-bots", "spoofed-bots")})
        self.assertEqual(self.sections([visit(GOOGLE)]), {("good-bots", "search")})
        self.assertEqual(self.sections([visit("Claude-SearchBot/1.0", address="34.185.238.9")]), {("bad-bots", "spoofed-bots")})
        self.assertEqual(self.sections([visit("GPTBot/1.2", address="34.185.238.9")]), {("bad-bots", "spoofed-bots")})
        self.assertEqual(self.sections([visit("meta-webindexer/1.1 (+https://developers.facebook.com/docs/sharing/webmasters/web-crawlers)",
                                              address="57.141.4.9")]), {("good-bots", "ai-search")})

    def test_a_person_ran_the_page_on_that_day(self):
        rows = self.rows([*person(), visit()])
        self.assertEqual(rows[("people", "area")]["requests"], 1)
        self.assertEqual(rows[("people", "asset")]["requests"], 1)
        self.assertEqual(rows[("people", "api")]["requests"], 1, "the usage batch is a request too")

    def test_a_returning_person_has_the_assets_cached(self):
        rows = self.rows([visit(), visit(uri="/api/v1/usage", status=204, method="POST")])
        self.assertEqual(rows[("people", "area")]["requests"], 1, "the usage batch alone shows the page ran")

    def test_a_browser_that_never_ran_the_page_is_a_bad_bot(self):
        rows = self.rows([visit(address="198.51.100.1"), visit(uri="/", address="198.51.100.2")])
        self.assertEqual({audience for audience, _ in rows}, {"bad-bots"})

    def test_a_scanner_is_a_bad_bot_even_if_it_runs_scripts(self):
        probing = [*person("198.51.100.3"), *[visit(uri=f"/wp-{n}", status=404, address="198.51.100.3") for n in range(9)]]
        self.assertEqual({audience for audience, _ in self.rows(probing)}, {"bad-bots"})

    def test_only_assets_with_no_usage_batch_stays_unknown(self):
        rows = self.rows([visit(uri="/_next/static/chunks/a.js", address="198.51.100.4"), visit(address="198.51.100.4")])
        self.assertEqual({audience for audience, _ in rows}, {"unknown"}, "maybe a person with analytics off")

    def test_scripts_on_mcp_are_clients_monitors_are_good_and_the_rest_are_bad(self):
        for agent, uri, audience in (("claude-code/2.1.308", "/mcp", "mcp-clients"), ("node", "/mcp", "mcp-clients"),
                                     ("", "/mcp", "mcp-clients"), ("undici", "/.well-known/oauth-protected-resource", "mcp-clients"),
                                     ("SentinelOracle/0.1 (liveness-only)", "/mcp", "good-bots"),
                                     ("mcp-health-probe/0.1", "/mcp", "good-bots"), ("AgentRankProbe/0.1", "/mcp", "good-bots"),
                                     ("python-requests/2.32", "/area/london", "bad-bots"), ("", "/wp-login.php", "bad-bots")):
            with self.subTest(agent=agent, uri=uri):
                self.assertEqual({group for group, _ in self.rows([visit(agent, uri)])}, {audience})

    def test_every_group_has_sections_and_bad_bots_split_by_what_they_are(self):
        self.assertEqual(self.sections([visit("GPTBot/1.0"), visit("QlyzeBot/1.0"), visit("SomethingBot/1.0"),
                                        visit("Amzn-SearchBot/1.0"), visit("python-requests/2.32"),
                                        visit(address="198.51.100.1"),
                                        *[visit(uri=f"/wp-{n}", status=404, address="198.51.100.2") for n in range(3)]]),
                         {("bad-bots", "training"), ("bad-bots", "seo"), ("bad-bots", "other-bots"),
                          ("bad-bots", "refused-search"), ("bad-bots", "scripts"), ("bad-bots", "disguised-browsers"),
                          ("bad-bots", "scanners")})
        self.assertEqual(self.sections([visit("Googlebot/2.1"), visit("Claude-SearchBot/1.0"), visit("Claude-User/1.0"),
                                        visit("facebookexternalhit/1.1"), visit("mcpbeat/0.1"), visit("mcp-health-probe/0.1")]),
                         {("good-bots", "search"), ("good-bots", "ai-search"), ("good-bots", "assistant"),
                          ("good-bots", "preview"), ("good-bots", "mcp-registry"), ("good-bots", "monitors")})
        self.assertEqual(self.sections([*person(), visit(), visit("node", "/mcp"),
                                        visit(uri="/_next/static/chunks/a.js", address="198.51.100.4")]),
                         {("people", "people"), ("mcp-clients", "mcp-clients"), ("unknown", "unknown")})

    def test_named_bots_keep_their_group_on_mcp(self):
        self.assertEqual({group for group, _ in self.rows([visit("Claude-User/1.0", "/mcp")])}, {"good-bots"})
        self.assertEqual({group for group, _ in self.rows([visit("GPTBot/1.0", "/mcp")])}, {"bad-bots"})

    def test_our_own_requests_and_private_addresses_are_left_out(self):
        rows = self.rows([visit("ck-check"), visit(X_Close_Knit_Team="1"), *person("10.77.0.2"), visit(address="10.77.0.2"),
                          visit(address="172.18.0.5")])
        self.assertEqual(rows, {})

    def test_outcomes(self):
        marked = {"X-Close-Knit-Unavailable": "1"}
        rows = self.rows([visit("Googlebot/2.1", resp={"X-Close-Knit-Unavailable": "0"}), visit("Googlebot/2.1", resp=marked),
                          visit("Googlebot/2.1", status=503), visit("Googlebot/2.1", status=0, seconds=0.2),
                          visit("Googlebot/2.1", status=0, seconds=12),
                          visit("Googlebot/2.1", status=429), visit("Googlebot/2.1", status=403),
                          visit("Googlebot/2.1", status=404), visit("Googlebot/2.1", status=400),
                          visit("Googlebot/2.1", status=308)])
        counted = rows[("good-bots", "area")]
        self.assertEqual({name: counted[name] for name in ("requests", "ok", "shells", "failed", "refused", "not_found")},
                         {"requests": 10, "ok": 2, "shells": 1, "failed": 3, "refused": 2, "not_found": 1},
                         "a quick cancel is the map moving on; only a client that waited and gave up failed")

    def test_response_times_fall_into_buckets(self):
        seconds = (0.05, 0.1, 0.2, 0.5, 2, 5, 12, 7206)
        rows = self.rows([visit("Googlebot/2.1", seconds=value) for value in seconds])
        counted = rows[("good-bots", "area")]
        self.assertEqual([counted[name] for name in crawler_daily.TRAFFIC_VALUES if name.startswith("ms_")],
                         [1, 2, 1, 1, 1, 2])

    def test_a_hit_a_stale_copy_and_an_update_are_cache_hits_and_a_render_is_not(self):
        lines = [visit("Googlebot/2.1", resp={"X-Cache": value}) for value in ("HIT", "STALE", "UPDATING", "MISS", "BYPASS")]
        counted = crawler_daily.count_traffic([*lines, visit("Googlebot/2.1")], {DAY})
        row = next(iter(counted.values()))
        self.assertEqual(row[crawler_daily.TRAFFIC_VALUES.index("cache_hits")], 3)
        self.assertEqual(row[0], 6)

    def test_a_persons_cache_hits_reach_their_group(self):
        lines = [*person(), visit(resp={"X-Cache": "HIT"})]
        rows = crawler_daily.count_traffic(lines, {DAY})
        self.assertEqual(sum(values[crawler_daily.TRAFFIC_VALUES.index("cache_hits")] for key, values in rows.items()
                             if key[1] == "people"), 1)

    def test_rows_are_per_hour_on_the_days_asked_with_nothing_that_names_a_client(self):
        lines = [visit("Googlebot/2.1", hour=3), visit("Googlebot/2.1", hour=4), visit("Googlebot/2.1", hour=4),
                 visit("Googlebot/2.1", day=date(2026, 10, 28))]
        counted = crawler_daily.count_traffic(lines, {DAY})
        self.assertEqual({key[0].hour: values[0] for key, values in counted.items()}, {3: 1, 4: 2})
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "access.log").write_text("\n".join(lines + person()) + "\n")
            out = io.StringIO()
            with unittest.mock.patch("sys.stdout", out):
                self.assertEqual(crawler_daily.main(["--traffic", "--log-dir", folder, DAY.isoformat()]), 0)
        text = out.getvalue()
        self.assertEqual(next(csv.reader(io.StringIO(text))), list(crawler_daily.TRAFFIC_HEADER))
        self.assertIn("2026-10-29T04:00:00+00:00,good-bots,search,area,2,", text)
        for private in ("203.0.113", "Googlebot", "E01000001", "chunks"):
            self.assertNotIn(private, text)

    def test_the_table_holds_the_groups_and_the_grafana_reader_may_select_it(self):
        self.assertIn("CREATE TABLE IF NOT EXISTS traffic_hourly", HOURLY)
        self.assertIn("GRANT SELECT ON traffic_hourly TO close_knit_analytics", HOURLY)
        checked = re.search(r"CHECK \(audience IN \(([^)]*)\)\)", GROUPS).group(1)
        self.assertEqual(set(re.findall(r"'([a-z-]+)'", checked)), set(crawler_daily.AUDIENCES))
        for column in crawler_daily.TRAFFIC_HEADER:
            if column != "section":
                self.assertRegex(HOURLY + CACHE_HITS.replace("ADD COLUMN IF NOT EXISTS ", "\n    "), rf"(?m)^    {column} ")
        self.assertIn("ADD COLUMN IF NOT EXISTS section ", GROUPS)
        self.assertIn("PRIMARY KEY (hour, audience, section, target)", GROUPS)

    def test_the_loader_loads_the_hours_with_the_same_guard(self):
        script = (ROOT / "deploy" / "tools" / "crawler-daily.sh").read_text()
        self.assertIn("tools/crawler_daily.py --traffic", script)
        self.assertIn("CREATE TEMP TABLE traffic_load (LIKE traffic_hourly)", script)
        self.assertIn(f"COPY traffic_load ({', '.join(crawler_daily.TRAFFIC_HEADER)}) FROM STDIN", script)
        self.assertIn("crawler-daily: kept traffic counts of", script)
        self.assertIn("DELETE FROM traffic_hourly WHERE (hour AT TIME ZONE 'UTC')::date IN", script)
