"""The crawler trap: a client that follows the link robots.txt disallows for everyone is banned for 24 hours."""
import asyncio
import contextlib
import io
import os
import re
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from area_api import crawler_trap, ratelimit
from area_api.ratelimit import RateLimiter, RateLimitMiddleware, TokenBuckets, assistant_ranges_from_env, \
    crawler_ranges_from_env, limits_from_env

GOOGLEBOT_ADDRESS = "66.249.66.1"
CLAUDE_EGRESS = "160.79.104.17"
TEAM_KEY = b"t" * 32
CLAUDE_SEARCHBOT = "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Claude-SearchBot/1.0)"
PUBLIC = {"CLOSE_KNIT_ACCESS": "public", "CLOSE_KNIT_TRAP_FREE_CRAWL": ""}
KEY = b"k" * 64
CURL = "curl/8.4.0"
CHROME = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
MIGRATION = Path(__file__).resolve().parents[2] / "deploy" / "migrations" / "152-crawler-trap-daily.sql"
EPOCH_DAY = "1970-01-01"  # FakeClock's day


def from_web(agent, *headers):
    """What the web proxy sends for a visitor: its own user agent and the fetch metadata Node's fetch adds to every
    request, the visitor's user agent and fetch metadata beside the internal key."""
    visitor = tuple((b"x-close-knit-visitor-" + name, value) for name, value in headers if name.startswith(b"sec-fetch-"))
    others = tuple(header for header in headers if not header[0].startswith(b"sec-fetch-"))
    return ((b"user-agent", b"node"), (b"sec-fetch-mode", b"cors"), (b"x-close-knit-internal", KEY),
            (b"x-close-knit-agent", agent.encode()), *visitor, *others)


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def request(path, address, method="GET", headers=()):
    return {"type": "http", "method": method, "path": path, "client": ("10.0.0.2", 1234),
            "headers": [(b"x-forwarded-for", address.encode()), *headers]}


async def _ok(scope, receive, send):
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"{}"})


def call(middleware, scope):
    """(status, headers) of one request through the middleware."""
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)
    asyncio.run(middleware(scope, receive, send))
    start = next(message for message in sent if message["type"] == "http.response.start")
    return start["status"], dict(start.get("headers", []))


class BanListTests(unittest.TestCase):
    def test_a_ban_lasts_24_hours(self):
        bans = crawler_trap.MemoryBans()
        self.assertEqual(bans.ban("203.0.113.5", 1000.0), 1)
        self.assertAlmostEqual(bans.left("203.0.113.5", 1000.0 + 3600), 86400 - 3600)
        self.assertIsNone(bans.left("203.0.113.6", 1000.0))
        self.assertIsNone(bans.left("203.0.113.5", 1000.0 + 86400), "lifted after 24 h")
        self.assertEqual(bans.ban("203.0.113.6", 1000.0 + 86400), 1, "an expired ban is dropped, address and all")

    def test_processes_share_the_ban_through_one_file(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = os.path.join(folder.name, "bans.sqlite3")
        api, mcp = crawler_trap.SharedBans(path).open(), crawler_trap.SharedBans(path).open()
        self.assertEqual(api.ban("203.0.113.5", 1000.0), 1)
        self.assertAlmostEqual(mcp.left("203.0.113.5", 1001.0), 86399)
        self.assertEqual(mcp.ban("2001:db8::/64", 2000.0), 2)
        self.assertIsNone(api.left("203.0.113.5", 1000.0 + 86400))
        self.assertEqual(api.ban("198.51.100.1", 1000.0 + 86400), 2, "the expired row is gone")

    def test_an_ended_ban_is_deleted_within_a_minute_without_another_ban(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        memory, shared = crawler_trap.MemoryBans(), crawler_trap.SharedBans(os.path.join(folder.name, "b.sqlite3")).open()
        for bans in (memory, shared):
            bans.ban("203.0.113.5", 1000.0)
            self.assertIsNone(bans.left("203.0.113.6", 1000.0 + 86400 + crawler_trap.SWEEP_SECONDS), bans)
        self.assertEqual(memory.expires, {})
        self.assertEqual(shared._db().execute("SELECT COUNT(*) FROM ban").fetchone()[0], 0)

    def test_the_store_comes_from_the_environment(self):
        self.assertIsInstance(crawler_trap.bans_from_env({}), crawler_trap.MemoryBans)
        self.assertIsInstance(crawler_trap.bans_from_env({"CLOSE_KNIT_BAN_STORE": "memory", "WEB_CONCURRENCY": "3"}),
                              crawler_trap.MemoryBans)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = os.path.join(folder.name, "bans.sqlite3")
        self.assertIsInstance(crawler_trap.bans_from_env({"CLOSE_KNIT_BAN_STORE": path}), crawler_trap.SharedBans)
        self.assertIsInstance(crawler_trap.bans_from_env({"CLOSE_KNIT_BAN_STORE": "/nonexistent/dir/bans.sqlite3"}),
                              crawler_trap.MemoryBans, "a file that cannot be opened keeps the bans in memory")


class TrapTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, PUBLIC)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.clock = FakeClock()
        self.limiter = RateLimiter(limits=limits_from_env({}), trust_proxy=True, buckets=TokenBuckets(clock=self.clock),
                                   crawler_ranges=crawler_ranges_from_env({}),
                                   assistant_ranges=assistant_ranges_from_env({}), team_key=TEAM_KEY,
                                   bans=crawler_trap.MemoryBans(clock=self.clock), internal_key=KEY,
                                   verified_agents=ratelimit.verified_agents_from_env({}))
        self.middleware = RateLimitMiddleware(_ok, limiter=self.limiter)

    def spring(self, address, headers=()):
        return call(self.middleware, request(crawler_trap.TRAP_API_PATH, address, "POST", headers))[0]

    def test_a_trapped_client_gets_403_on_every_api_path_for_24_hours(self):
        self.assertEqual(call(self.middleware, request(crawler_trap.TRAP_API_PATH, "203.0.113.5"))[0], 204,
                         "the web proxy's check: not banned")
        self.assertEqual(self.spring("203.0.113.5"), 403)
        for path in ("/api/v1/metrics", "/api/v2/tools/find_areas", "/mcp", crawler_trap.TRAP_API_PATH):
            status, headers = call(self.middleware, request(path, "203.0.113.5"))
            self.assertEqual(status, 403, path)
            self.assertEqual(headers[b"retry-after"], b"86400", path)
        self.assertEqual(call(self.middleware, request("/api/v1/metrics", "203.0.113.6"))[0], 200, "others are not")
        self.assertEqual(call(self.middleware, request("/health", "203.0.113.5"))[0], 200, "health stays open")
        self.clock.now += 86400
        self.assertEqual(call(self.middleware, request("/api/v1/metrics", "203.0.113.5"))[0], 200, "lifted after 24 h")

    def test_an_ipv6_client_is_banned_by_its_64(self):
        self.assertEqual(self.spring("2001:db8:1:2::5"), 403)
        self.assertEqual(call(self.middleware, request("/api/v1/metrics", "2001:db8:1:2:ffff::1"))[0], 403)
        self.assertEqual(call(self.middleware, request("/api/v1/metrics", "2001:db8:1:3::5"))[0], 200)

    def test_team_traffic_search_crawlers_assistants_and_our_own_containers_are_never_banned(self):
        cases = {
            "X-Close-Knit-Team: 1": ("203.0.113.7", ((b"x-close-knit-team", b"1"),)),
            "the team key": ("203.0.113.8", ((b"x-close-knit-team-key", TEAM_KEY),)),
            "Googlebot's range": (GOOGLEBOT_ADDRESS, ()),
            "a verified Claude-SearchBot": ("216.73.216.40", ((b"user-agent", CLAUDE_SEARCHBOT.encode()),)),
            "an assistant range": (CLAUDE_EGRESS, ()),
            "a container address": ("172.18.0.4", ()),
            "loopback": ("127.0.0.1", ()),
            "another site's page loading the link": ("203.0.113.9", ((b"sec-fetch-site", b"cross-site"),)),
        }
        for label, (address, headers) in cases.items():
            self.assertEqual(self.spring(address, headers), 404, label)
            self.assertEqual(call(self.middleware, request("/api/v1/metrics", address))[0], 200, label)

    def test_a_wrong_team_key_or_a_spoofed_good_bot_is_banned(self):
        self.assertEqual(self.spring("203.0.113.10", ((b"x-close-knit-team-key", b"wrong"),)), 403)
        self.assertEqual(self.spring("5.83.201.7", ((b"user-agent", CLAUDE_SEARCHBOT.encode()),)), 403,
                         "the token from outside its verified block")

    def test_a_verified_claude_searchbot_is_never_banned_through_the_web(self):
        self.assertEqual(self.spring("216.73.216.40", from_web(CLAUDE_SEARCHBOT)), 404)

    def test_browsers_and_bots_that_name_themselves_are_never_banned(self):
        cases = {
            "a typed URL or a bookmark": ((b"sec-fetch-site", b"none"), (b"sec-fetch-mode", b"navigate")),
            "a link from another site": ((b"sec-fetch-site", b"cross-site"), (b"sec-fetch-user", b"?1")),
            "any fetch metadata": ((b"sec-fetch-mode", b"no-cors"),),
            "an iMessage preview": ((b"x-close-knit-agent", b"facebookexternalhit/1.1 Facebot Twitterbot/1.0"),),
            "Applebot outside a published range": ((b"x-close-knit-agent", b"Mozilla/5.0 (compatible; Applebot/0.1)"),),
            "a WhatsApp preview": ((b"x-close-knit-agent", b"WhatsApp/2.23.20.0 A"),),
            "Naver's Yeti": ((b"x-close-knit-agent", b"Mozilla/5.0 (compatible; Yeti/1.1; +https://naver.me/spd)"),),
        }
        for index, (label, headers) in enumerate(cases.items()):
            agent = dict(headers).get(b"x-close-knit-agent", CHROME.encode()).decode()
            sent = tuple(header for header in headers if header[0] != b"x-close-knit-agent")
            self.assertEqual(self.spring(f"203.0.113.{40 + index}", from_web(agent, *sent)), 404, label)

    def test_a_script_or_a_browser_agent_without_fetch_metadata_is_banned(self):
        self.assertEqual(self.spring("203.0.113.60", from_web(CURL)), 403)
        self.assertEqual(self.spring("203.0.113.61", from_web(CHROME)), 403)

    def test_an_ipv4_ban_holds_for_that_user_agent_only_so_a_shared_address_keeps_its_people(self):
        self.assertEqual(self.spring("203.0.113.62", from_web(CURL)), 403)
        check = request(crawler_trap.TRAP_API_PATH, "203.0.113.62", headers=from_web(CHROME))
        self.assertEqual(call(self.middleware, check)[0], 204, "a browser on the same NAT")
        own = ((b"user-agent", CURL.encode()),)
        self.assertEqual(call(self.middleware, request("/api/v1/metrics", "203.0.113.62", headers=own))[0], 403)
        chrome = ((b"user-agent", CHROME.encode()),)
        self.assertEqual(call(self.middleware, request("/api/v1/metrics", "203.0.113.62", headers=chrome))[0], 200)

    def test_the_web_servers_own_reads_are_left_to_its_check(self):
        self.assertEqual(self.spring("203.0.113.63"), 403)
        render = request("/api/v1/metrics", "203.0.113.63", headers=((b"x-close-knit-internal", KEY),))
        self.assertEqual(call(self.middleware, render)[0], 200, "the web proxy already answered the page")
        wrong = request("/api/v1/metrics", "203.0.113.63", headers=((b"x-close-knit-internal", b"x" * 64),))
        self.assertEqual(call(self.middleware, wrong)[0], 403)

    def test_the_trap_is_off_on_a_private_preview_and_with_the_flag(self):
        for env in ({"CLOSE_KNIT_ACCESS": "private"}, {"CLOSE_KNIT_TRAP_FREE_CRAWL": "1"}):
            with mock.patch.dict(os.environ, env):
                self.assertEqual(self.spring("203.0.113.11"), 404, env)
                self.assertEqual(call(self.middleware, request("/api/v1/metrics", "203.0.113.11"))[0], 200, env)
        self.assertEqual(self.spring("203.0.113.12"), 403)
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_TRAP_FREE_CRAWL": "1"}):
            self.assertEqual(call(self.middleware, request("/api/v1/metrics", "203.0.113.12"))[0], 200,
                             "turning the flag on lifts every ban")

    def test_the_trap_and_its_check_cost_no_tokens(self):
        self.limiter.limits = {**self.limiter.limits, "default": (ratelimit.Rate(1, 60),)}
        for _ in range(5):
            call(self.middleware, request(crawler_trap.TRAP_API_PATH, "203.0.113.13"))
        self.assertEqual(call(self.middleware, request("/api/v1/metrics", "203.0.113.13"))[0], 200)

    def test_the_log_counts_bans_and_never_names_the_address(self):
        with self.assertLogs("area_api.crawler_trap", level="INFO") as logs:
            self.spring("203.0.113.14")
            self.spring("203.0.113.15")
        self.assertIn("2 banned", logs.output[-1])
        self.assertTrue(all("network=203.0.113.0/24" in line for line in logs.output), logs.output)
        self.assertFalse(any("203.0.113.14" in line or "203.0.113.15" in line for line in logs.output), logs.output)

    def test_every_visit_is_logged_with_why_and_the_agent(self):
        with self.assertLogs("area_api.crawler_trap", level="INFO") as logs:
            self.spring("203.0.113.16", from_web("Mozilla/5.0 (compatible; FooBot/1.0)"))
            self.spring("203.0.113.17", from_web(CURL))
        self.assertIn("not banned (named bot)", logs.output[0])
        self.assertIn("FooBot/1.0", logs.output[0])
        self.assertIn("banned for 24 h", logs.output[1])
        self.assertIn("curl", logs.output[1])

    def test_a_browser_that_follows_the_hidden_link_is_banned(self):
        followed = ((b"sec-fetch-site", b"same-origin"), (b"sec-fetch-mode", b"navigate"), (b"sec-fetch-user", b"?1"))
        self.assertEqual(self.spring("203.0.113.18", from_web(CHROME, *followed)), 403)


    def test_every_visit_is_counted_by_outcome_and_network_kind(self):
        followed = ((b"sec-fetch-site", b"same-origin"), (b"sec-fetch-mode", b"navigate"))
        self.spring("203.0.113.70", from_web(CURL))
        self.spring("203.0.113.70", from_web(CURL))
        self.spring("2001:db8:1:2::5", from_web(CURL))
        self.spring("203.0.113.71", from_web(CHROME, *followed))
        self.spring("203.0.113.72", ((b"x-close-knit-team", b"1"),))
        self.spring(GOOGLEBOT_ADDRESS)
        self.spring(CLAUDE_EGRESS)
        self.spring("172.18.0.4")
        self.spring("203.0.113.73", from_web(CHROME, (b"sec-fetch-site", b"none")))
        self.spring("2001:db8:9::1", from_web("Mozilla/5.0 (compatible; FooBot/1.0)"))
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_TRAP_FREE_CRAWL": "1"}):
            self.spring("203.0.113.74", from_web(CURL))
        self.assertEqual(self.limiter.bans.tallies([EPOCH_DAY]), {
            (EPOCH_DAY, "banned", "ipv4"): 2, (EPOCH_DAY, "banned-again", "ipv4"): 1, (EPOCH_DAY, "banned", "ipv6"): 1,
            (EPOCH_DAY, "team", "ipv4"): 1, (EPOCH_DAY, "verified-crawler", "ipv4"): 1,
            (EPOCH_DAY, "assistant-range", "ipv4"): 1, (EPOCH_DAY, "own-network", "ipv4"): 1,
            (EPOCH_DAY, "browser", "ipv4"): 1, (EPOCH_DAY, "named-bot", "ipv6"): 1, (EPOCH_DAY, "trap-off", "ipv4"): 1,
        })
        self.assertEqual(self.limiter.bans.tallies(["1970-01-02"]), {})

    def test_the_outcomes_are_the_tables(self):
        checked = re.search(r"CHECK \(outcome IN \(([^)]*)\)\)", MIGRATION.read_text()).group(1)
        self.assertEqual(re.findall(r"'([a-z-]+)'", checked), list(crawler_trap.OUTCOMES))
        self.assertEqual([crawler_trap.network_kind(client) for client in ("203.0.113.5", "2001:db8:1:2::/64", "x", "")],
                         ["ipv4", "ipv6", "none", "none"])


class TallyTests(unittest.TestCase):
    def test_processes_count_into_one_file_and_old_days_go(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "bans.sqlite3")
            clock = FakeClock()
            first, second = crawler_trap.SharedBans(path, clock).open(), crawler_trap.SharedBans(path, clock).open()
            first.tally("banned", "ipv4", clock.now)
            second.tally("banned", "ipv4", clock.now)
            second.tally("named-bot", "ipv6", clock.now)
            self.assertEqual(first.tallies([EPOCH_DAY]), {(EPOCH_DAY, "banned", "ipv4"): 2,
                                                          (EPOCH_DAY, "named-bot", "ipv6"): 1})
            clock.now += 86400 * (crawler_trap.TALLY_DAYS + 1)
            first.tally("browser", "ipv4", clock.now)
            self.assertEqual(first.tallies([EPOCH_DAY]), {}, "a day older than TALLY_DAYS is deleted")

    def test_a_memory_store_keeps_tally_days_only(self):
        clock = FakeClock()
        bans = crawler_trap.MemoryBans(clock)
        bans.tally("banned", "ipv4", clock.now)
        clock.now += 86400 * (crawler_trap.TALLY_DAYS + 1)
        bans.tally("banned", "ipv4", clock.now)
        self.assertEqual(bans.tallies([EPOCH_DAY]), {})
        later = (date(1970, 1, 1) + timedelta(days=crawler_trap.TALLY_DAYS + 1)).isoformat()
        self.assertEqual(bans.tallies([later]), {(later, "banned", "ipv4"): 1})

    def test_the_counts_command_prints_csv_by_day_with_no_address(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "bans.sqlite3")
            bans = crawler_trap.SharedBans(path).open()
            noon = 1_793_361_600.0  # 2026-10-30 12:00 UTC
            bans.tally("banned", "ipv4", noon)
            bans.tally("browser", "ipv6", noon)
            bans.tally("banned", "ipv4", noon + 86400)
            out = io.StringIO()
            with mock.patch.dict(os.environ, {crawler_trap.STORE_ENV: path}), contextlib.redirect_stdout(out):
                self.assertEqual(crawler_trap.main(["counts", "2026-10-30"]), 0)
        self.assertEqual(out.getvalue().splitlines(), ["day,outcome,network,visits", "2026-10-30,banned,ipv4,1",
                                                       "2026-10-30,browser,ipv6,1"])

    def test_the_counts_command_reads_no_memory_store(self):
        err = io.StringIO()
        with mock.patch.dict(os.environ, {crawler_trap.STORE_ENV: "memory"}), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(err):
            self.assertEqual(crawler_trap.main(["counts", "--days", "2"]), 1)
        self.assertIn("memory", err.getvalue())


if __name__ == "__main__":
    unittest.main()
