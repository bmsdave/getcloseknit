"""Rate limiting: layered token buckets per client and class, 429 with Retry-After, health exempt."""
import asyncio
import json
import os
import unittest
from unittest import mock

from area_api import crawler_ranges, ratelimit
from area_api.ratelimit import (
    CRAWLER_LIMITS, DEFAULT_LIMITS, EXPENSIVE, MAX_SESSION_ID, RENDER_ID_TTL, TOOL_POLICY, Rate, RateLimiter, RecentIds, TokenBuckets,
    assistant_range, assistant_ranges_from_env, classify, classify_mcp, client_key, crawler_ranges_from_env, limits_from_env,
    parse_ranges,
    parse_rate, parse_rates, render_id)

try:
    from fastapi.testclient import TestClient

    import area_api.app as app_module
    from area_api import ratelimit, tools
    from area_api.evidence import EvidenceReader
    from tests.test_production_evidence import seed_production_fixture
except ImportError:  # pragma: no cover
    TestClient = None

MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def without_rate_limits(case):
    """For HTTP tests that are not about limits: the app's limiter is process-wide,
    so give the test fresh buckets with room for any burst, restored afterwards."""
    limiter = app_module.rate_limiter
    saved = limiter.limits, limiter.buckets
    limiter.limits = {name: (Rate(10_000, 60.0),) for name in limiter.limits}
    limiter.buckets = ratelimit.TokenBuckets()
    case.addCleanup(lambda: (setattr(limiter, "limits", saved[0]), setattr(limiter, "buckets", saved[1])))


def scope(address, forwarded=None):
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded else []
    return {"client": (address, 1234), "headers": headers}


def _charge_in_process(path, count, queue):  # a uvicorn worker of its own (SharedBucketTests)
    store = ratelimit.SharedBuckets(path)
    queue.put(sum(store.charge([("default:1.2.3.4", Rate(120, 86400.0))]).allowed for _ in range(count)))


class SharedBucketTests(unittest.TestCase):
    """WEB_CONCURRENCY workers share one allowance per client through a SQLite file."""

    def setUp(self):
        import tempfile
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "limits.sqlite3")
        self.clock = FakeClock()

    def worker(self):
        return ratelimit.SharedBuckets(self.path, clock=self.clock).open()

    def test_a_burst_spread_over_three_workers_is_refused_at_the_configured_minute(self):
        # Regression: with per-worker minute windows, 240 requests spread over 3 workers all passed.
        workers = [self.worker() for _ in range(3)]
        minute = [("default:203.0.113.9", Rate(120, 60.0))]
        allowed = [workers[index % 3].charge(minute).allowed for index in range(240)]
        self.assertEqual(sum(allowed), 120)
        refused = workers[0].charge(minute)
        self.assertFalse(refused.allowed)
        self.assertAlmostEqual(refused.wait, 0.5)  # one token back at 2 a second: Retry-After 1
        self.clock.now += 0.5
        self.assertTrue(workers[1].charge(minute).allowed, "the refill is shared too")

    def test_my_match_gets_the_whole_minute_across_workers(self):
        # One person re-scoring My match (cost 10) gets 30 runs a minute whichever worker answers, not 10.
        workers = [self.worker() for _ in range(3)]
        windows = [("default:198.51.100.7", rate) for rate in limits_from_env({}, shared=True)["default"]]
        runs = [workers[index % 3].charge(windows, cost=10) for index in range(31)]
        self.assertEqual([run.allowed for run in runs], [True] * 30 + [False])
        self.assertEqual(runs[0].limit, 300)
        self.assertEqual(runs[0].remaining, 290)

    def test_a_refusal_takes_nothing_from_any_window(self):
        store = self.worker()
        windows = [("k", Rate(5, 60.0)), ("k", Rate(100, 86400.0))]
        self.assertTrue(store.charge(windows, cost=5).allowed)
        self.assertFalse(store.charge(windows).allowed)
        self.clock.now += 60
        self.assertEqual(store.charge(windows, cost=5).remaining, 0)
        # The day lost only the 10 it granted (and refilled 0.07): 89 left after one more.
        self.assertEqual(self.worker().charge([("k", Rate(100, 86400.0))]).remaining, 89)

    def test_render_ids_are_shared_and_expire(self):
        first, second = self.worker(), self.worker()
        first.add("1.2.3.4|render-1", self.clock.now)
        self.assertTrue(second.fresh("1.2.3.4|render-1", self.clock.now + 1))
        self.assertFalse(second.fresh("1.2.3.4|render-1", self.clock.now + RENDER_ID_TTL))
        self.assertFalse(second.fresh("1.2.3.4|other", self.clock.now))

    def test_idle_full_buckets_are_swept(self):
        store = self.worker()
        store.charge([("old", Rate(10, 60.0))])
        self.clock.now += 61
        with mock.patch.object(ratelimit, "SWEEP_EVERY", 1):
            store.charge([("new", Rate(10, 60.0))])
        keys = [row[0] for row in store._db().execute("SELECT key FROM bucket")]
        self.assertEqual(keys, ["new|10/60"])

    def test_processes_share_one_allowance(self):
        import multiprocessing
        context = multiprocessing.get_context("spawn")  # as uvicorn starts its workers
        queue = context.Queue()
        processes = [context.Process(target=_charge_in_process, args=(self.path, 100, queue)) for _ in range(3)]
        for process in processes:
            process.start()
        allowed = sum(queue.get(timeout=60) for _ in processes)
        for process in processes:
            process.join(timeout=60)
        self.assertEqual(allowed, 120)

    def test_a_broken_store_falls_back_to_the_workers_own_buckets(self):
        store = self.worker()
        store._db().close()  # every statement now raises sqlite3.ProgrammingError
        with self.assertLogs("area_api.ratelimit", "WARNING"):
            self.assertTrue(store.charge([("k", Rate(1, 60.0))]).allowed)
        with self.assertLogs("area_api.ratelimit", "WARNING"):
            self.assertFalse(store.charge([("k", Rate(1, 60.0))]).allowed)

    def test_the_store_is_used_only_with_several_workers(self):
        self.assertIsNone(ratelimit.store_path({}))
        self.assertIsNone(ratelimit.store_path({"WEB_CONCURRENCY": "3", "CLOSE_KNIT_RATE_STORE": "memory"}))
        self.assertEqual(ratelimit.store_path({"WEB_CONCURRENCY": "3", "CLOSE_KNIT_RATE_STORE": self.path}), self.path)
        self.assertTrue(ratelimit.store_path({"WEB_CONCURRENCY": "3"}).endswith(ratelimit.STORE_FILE))
        env = {"WEB_CONCURRENCY": "3", "CLOSE_KNIT_RATE_STORE": self.path}
        with mock.patch.dict(os.environ, env):
            limiter = RateLimiter.from_env()
        self.assertIsInstance(limiter.buckets, ratelimit.SharedBuckets)
        self.assertIs(limiter.renders, limiter.buckets)
        self.assertEqual(limiter.limits, limits_from_env({}))
        unusable = {"WEB_CONCURRENCY": "3", "CLOSE_KNIT_RATE_STORE": os.path.dirname(self.path)}  # a folder
        with mock.patch.dict(os.environ, unusable), self.assertLogs("area_api.ratelimit", "WARNING"):
            limiter = RateLimiter.from_env()
        self.assertIsInstance(limiter.buckets, TokenBuckets)
        self.assertEqual(limiter.limits, limits_from_env({"WEB_CONCURRENCY": "3"}), "per-worker buckets split")


class BucketTests(unittest.TestCase):
    def test_rates_parse_and_reject_nonsense(self):
        self.assertEqual(parse_rate("120/minute", "1/second"), Rate(120, 60.0))
        self.assertEqual(parse_rate(None, "5/second"), Rate(5, 1.0))
        self.assertEqual(parse_rates("1000/day, 200/minute"), (Rate(200, 60.0), Rate(1000, 86400.0)))
        for text in ("lots", "120/minute,lots", ""):
            with self.assertRaises(ValueError):
                parse_rates(text)

    def test_env_classes_and_legacy_minute_rates(self):
        limits = limits_from_env({})
        self.assertEqual(set(limits), set(DEFAULT_LIMITS) | set(CRAWLER_LIMITS))
        self.assertEqual(limits["hizoom"], (Rate(300, 60), Rate(1200, 3600), Rate(6000, 86400)))
        legacy = limits_from_env({"CLOSE_KNIT_RATE_LIMIT": "90/minute", "CLOSE_KNIT_TILE_RATE_LIMIT": "300/minute"})
        self.assertEqual(legacy["default"], (Rate(90, 60), Rate(3000, 3600), Rate(15000, 86400)))
        self.assertEqual(legacy["bulk"], (Rate(300, 60), Rate(6000, 3600)))
        explicit = limits_from_env({"CLOSE_KNIT_RATE_LIMIT": "90/minute", "CLOSE_KNIT_RATE_DEFAULT": "10/minute"})
        self.assertEqual(explicit["default"], (Rate(10, 60),), "the class variable wins over the legacy one")

    def test_a_persons_day_is_five_full_hours(self):
        limits = limits_from_env({})
        for name in ("default", "render", "detail", "hizoom"):
            hour, day = limits[name][-2:]
            self.assertEqual((hour.period_seconds, day.period_seconds), (3600, 86400), name)
            self.assertEqual(day.requests, 5 * hour.requests, name)

    def test_per_worker_buckets_split_long_allowances_except_renders(self):
        # Without the shared store (CLOSE_KNIT_RATE_STORE=memory): hours and days split, rounded up; a minute
        # stays whole, since one person's burst lands on one worker.
        split = limits_from_env({"WEB_CONCURRENCY": "3"})
        self.assertEqual(split["hizoom"], (Rate(300, 60), Rate(400, 3600), Rate(2000, 86400)))
        self.assertEqual(split["report"], (Rate(5, 60), Rate(7, 86400)))
        self.assertEqual(split["default"][0], Rate(300, 60))
        self.assertEqual(split["render"], limits_from_env({})["render"], "each worker a render reaches charges it")
        # The shared store holds one set of buckets for every worker: each allowance is the configured one.
        self.assertEqual(limits_from_env({"WEB_CONCURRENCY": "3"}, shared=True), limits_from_env({}))
        self.assertEqual(limits_from_env({"WEB_CONCURRENCY": "1"}), limits_from_env({}))
        self.assertEqual(limits_from_env({"WEB_CONCURRENCY": "lots"}), limits_from_env({}))

    def test_burst_then_refill(self):
        clock = FakeClock()
        buckets = TokenBuckets(clock=clock)
        rate = Rate(3, 60.0)
        self.assertEqual([buckets.take("a", rate)[0] for _ in range(4)], [True, True, True, False])
        allowed, remaining, wait = buckets.take("a", rate)
        self.assertFalse(allowed)
        self.assertAlmostEqual(wait, 20.0, places=1)
        clock.now += 20.0
        self.assertTrue(buckets.take("a", rate)[0])
        self.assertTrue(buckets.take("b", rate)[0], "other clients have their own bucket")

    def test_day_window_holds_after_the_minute_refills(self):
        clock = FakeClock()
        buckets = TokenBuckets(clock=clock)
        windows = [("k", Rate(2, 60)), ("k", Rate(3, 86400))]
        self.assertEqual([buckets.charge(windows).allowed for _ in range(3)], [True, True, False])
        clock.now += 60
        self.assertTrue(buckets.charge(windows).allowed)
        clock.now += 60
        refused = buckets.charge(windows)
        self.assertFalse(refused.allowed)
        self.assertEqual(refused.limit, 3, "the day window is the one to wait for")
        self.assertGreater(refused.wait, 3600)

    def test_charge_is_atomic(self):
        buckets = TokenBuckets(clock=FakeClock())
        wide, narrow = ("k", Rate(10, 60)), ("k", Rate(4, 3600))
        self.assertTrue(buckets.charge([wide, narrow], cost=3).allowed)
        self.assertFalse(buckets.charge([wide, narrow], cost=3).allowed, "narrow has 1 left")
        decision = buckets.charge([wide], cost=7)
        self.assertTrue(decision.allowed, "the refused charge took nothing from wide")
        self.assertEqual(decision.remaining, 0)

    def test_least_recently_used_bucket_is_evicted(self):
        buckets = TokenBuckets(clock=FakeClock(), capacity=2)
        rate = Rate(1, 60)
        buckets.take("a", rate)
        buckets.take("b", rate)
        buckets.take("a", rate)  # refused, but a is now the most recent
        buckets.take("c", rate)
        self.assertEqual([key for key, _ in buckets.buckets], ["a", "c"])
        self.assertFalse(buckets.take("a", rate)[0], "a kept its empty bucket")

    def test_classify_table(self):
        cases = {
            "/api/v1/search": ("default", 1),
            "/mcp": ("default", 1),
            "/api/v1/areas/uk:lsoa:E01000001/profile": ("default", 1),
            "/api/v1/tiles/properties/14/1/1.pbf": ("bulk", 1),
            "/api/v1/tiles/properties/15/1/1.pbf": ("hizoom", 1),
            "/api/v1/tiles/sales/16/1/1.pbf": ("hizoom", 1),
            "/api/v1/tiles/places/16/1/1.pbf": ("bulk", 1),
            "/api/v1/value-packs/price-per-square-metre/2026-06": ("bulk", 1),
            "/api/v1/price-scale": ("bulk", 1),
            "/api/v1/areas/boxes": ("bulk", 1),
            "/api/v1/properties/100023336956": ("detail", 1),
            "/api/v1/properties/100023336956/profile": ("detail", 5),
            "/api/v1/addresses/a1/history": ("detail", 1),
            "/api/v1/addresses/a1/nearby-sales": ("detail", 1),
            "/api/v1/postcodes/E1%201AA/homes": ("detail", 5),
            "/api/v1/areas/uk:lsoa:E01000001/recent-sales": ("detail", 1),
            "/api/v1/custom-criteria/evaluate": EXPENSIVE,
            "/api/v1/matches": ("default", 10),
            "/api/v1/corrections": ("report", 1),
            "/api/v2/downloads/places.csv": ("download", 1),
            "/api/v2/tools/find_areas": ("default", 10),
            "/api/v2/tools/get_address_history": ("detail", 1),
            "/api/v2/tools/search_areas": ("default", 1),
        }
        for path, policy in cases.items():
            self.assertEqual(classify(path), policy, path)
        self.assertIsNone(classify("/health"))
        self.assertIsNone(classify("/llms.txt"))

    def test_tool_policy_names_real_tools(self):
        from area_api.tools import TOOLS
        self.assertLessEqual(set(TOOL_POLICY), set(TOOLS))

    def test_mcp_messages_are_classed_by_tool(self):
        call = b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"get_address_history"}}'
        expensive = b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"find_areas"}}'
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_MCP_DATA": "1"}):
            self.assertEqual(classify_mcp(call), ("detail", 1))
            self.assertEqual(classify_mcp(expensive), EXPENSIVE)
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_MCP_DATA": "0"}):
            # Closed tools only answer "coming soon": one default token, never detail or expensive.
            self.assertEqual(classify_mcp(call), ("default", 1))
            self.assertEqual(classify_mcp(expensive), ("default", 1))
        for method in ("notifications/initialized", "tools/list", "ping"):
            message = f'{{"jsonrpc":"2.0","id":1,"method":"{method}"}}'.encode()
            self.assertEqual(classify_mcp(message), ("discovery", 1), method)
        # Each initialize holds a server session for 30 minutes: it stays on the default budget.
        self.assertEqual(classify_mcp(b'{"jsonrpc":"2.0","id":1,"method":"initialize"}'), ("default", 1))
        self.assertEqual(classify_mcp(b"not json"), ("default", 1))
        self.assertIsNone(classify_mcp(b'[{"jsonrpc":"2.0","id":1,"method":"tools/list"}]'))

    def test_get_reading_per_home_data_is_detail_per_id(self):
        def call(arguments):
            return json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": "get", "arguments": arguments}}).encode()
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_MCP_DATA": "1"}):
            self.assertEqual(classify_mcp(call({"ids": ["uk:lsoa:E01000001", "pc:E17 4PP"]})), ("default", 1))
            self.assertEqual(classify_mcp(call({"ids": ["uprn:1", "UPRN:2", "uk:lsoa:E01000001"]})), ("detail", 2))
            self.assertEqual(classify_mcp(call({"ids": ["E17 4PP", "uk:lsoa:E01000001"], "sections": "all"})),
                             ("detail", 2))
            self.assertEqual(classify_mcp(call({"ids": ["pc:E17 4PP"], "sections": ["homes"]})), ("detail", 1))
            self.assertEqual(classify_mcp(call({"ids": ["uk:lsoa:E01000001"], "select": ["recent-sales.sales"]})),
                             ("detail", 1))
            self.assertEqual(classify_mcp(call({"ids": "uprn:1"})), ("default", 1))  # the tool refuses it

    def test_client_key_honours_forwarded_for_only_when_trusted(self):
        forwarded = scope("10.0.0.1", "203.0.113.5, 10.0.0.1")
        self.assertEqual(client_key(forwarded, trust_proxy=False), "10.0.0.1")
        self.assertEqual(client_key(forwarded, trust_proxy=True), "203.0.113.5")

    def test_client_key_shares_an_ipv6_64_and_unmaps_ipv4(self):
        one = client_key(scope("2001:db8:1:2::1"), False)
        self.assertEqual(one, "2001:db8:1:2::/64")
        self.assertEqual(client_key(scope("2001:db8:1:2:ffff::9"), False), one)
        self.assertNotEqual(client_key(scope("2001:db8:1:3::1"), False), one)
        self.assertEqual(client_key(scope("::ffff:203.0.113.5"), False), "203.0.113.5")
        self.assertEqual(client_key(scope("10.0.0.1", "x" * 200), True), "x" * 64)

    def test_ipv6_48_shares_the_detail_day_quota(self):
        limiter = RateLimiter(limits={"detail": (Rate(100, 60), Rate(2, 86400))}, trust_proxy=False,
                              buckets=TokenBuckets(clock=FakeClock()))
        # Each /64 gets 2 a day, the /48 around them 2 * WIDE_DAY_FACTOR = 8.
        for subnet in range(1, 5):
            for _ in range(2):
                self.assertTrue(limiter.charge(scope(f"2001:db8:1:{subnet}::1"), ("detail", 1)).allowed)
        self.assertFalse(limiter.charge(scope("2001:db8:1:1::1"), ("detail", 1)).allowed, "its /64 is spent")
        self.assertFalse(limiter.charge(scope("2001:db8:1:5::1"), ("detail", 1)).allowed, "the /48 is spent")
        self.assertTrue(limiter.charge(scope("2001:db8:2:1::1"), ("detail", 1)).allowed, "another /48")


KEY = "k" * 64


def render_scope(key=KEY, render="render-0001", address="203.0.113.5"):
    headers = [(b"x-forwarded-for", address.encode())]
    if key is not None:
        headers.append((b"x-close-knit-internal", key.encode()))
    if render is not None:
        headers.append((b"x-close-knit-render", render.encode()))
    return {"client": ("10.0.0.2", 1234), "headers": headers}


class RenderClassTests(unittest.TestCase):
    """A server render of a page is one page view: CLOSE_KNIT_INTERNAL_KEY + a render id."""

    def limiter(self, clock):
        return RateLimiter(limits={**limits_from_env({}), "render": (Rate(2, 60),)}, trust_proxy=True,
                           buckets=TokenBuckets(clock=clock), internal_key=KEY.encode())

    def test_render_id_needs_the_key(self):
        self.assertEqual(render_id(render_scope(), KEY.encode()), "render-0001")
        self.assertIsNone(render_id(render_scope(key="k" * 63 + "j"), KEY.encode()), "a wrong key")
        self.assertIsNone(render_id(render_scope(key="short"), KEY.encode()), "a wrong key of another length")
        self.assertIsNone(render_id(render_scope(key=None), KEY.encode()), "no key header")
        self.assertIsNone(render_id(render_scope(), None), "no key configured: the header means nothing")
        self.assertIsNone(render_id(render_scope(), b""), "an empty key is no key")
        self.assertIsNone(render_id(render_scope(render=None), KEY.encode()), "no render id")
        self.assertIsNone(render_id(render_scope(render="a b"), KEY.encode()), "a malformed render id")
        self.assertEqual(limits_from_env({})["render"], (Rate(200, 60), Rate(1200, 3600), Rate(6000, 86400)))
        self.assertEqual(limits_from_env({"CLOSE_KNIT_RATE_RENDER": "5/minute"})["render"], (Rate(5, 60),))

    def test_one_charge_per_render_id(self):
        clock = FakeClock()
        limiter = self.limiter(clock)
        decisions = [limiter.charge_render(render_scope(render="render-0001"), "render-0001") for _ in range(22)]
        self.assertTrue(all(decision.allowed for decision in decisions))
        self.assertEqual({decision.remaining for decision in decisions}, {1}, "22 reads, one page")
        self.assertTrue(limiter.charge_render(render_scope(render="render-0002"), "render-0002").allowed)
        self.assertFalse(limiter.charge_render(render_scope(render="render-0003"), "render-0003").allowed,
                         "the third page in a minute is over 2/minute")
        self.assertTrue(limiter.charge_render(render_scope(render="render-0002"), "render-0002").allowed,
                        "a render already paid for keeps reading")
        other = render_scope(render="render-0003", address="198.51.100.7")
        self.assertTrue(limiter.charge_render(other, "render-0003").allowed, "each viewer has their own pages")

    def test_a_render_id_costs_again_after_its_ttl(self):
        clock = FakeClock()
        limiter = self.limiter(clock)
        limiter.limits = {**limiter.limits, "render": (Rate(2, 86400),)}
        self.assertTrue(limiter.charge_render(render_scope(), "render-0001").allowed)
        clock.now += RENDER_ID_TTL - 1
        self.assertEqual(limiter.charge_render(render_scope(), "render-0001").remaining, 1, "still free")
        clock.now += 2
        self.assertEqual(limiter.charge_render(render_scope(), "render-0001").remaining, 0, "charged again")

    def test_seen_ids_are_bounded(self):
        ids = RecentIds(ttl=60, capacity=2)
        for index, key in enumerate(("a", "b", "c")):
            ids.add(key, 1000.0 + index)
        self.assertEqual(list(ids.seen), ["b", "c"])
        ids.add("d", 1062.5)
        self.assertEqual(list(ids.seen), ["d"], "expired ids are dropped as new ones come")
        self.assertFalse(ids.fresh("c", 1062.5))


CLAUDE_EGRESS = "160.79.104.17"


def mcp_scope(address, session=None, method="POST"):
    headers = [(b"x-forwarded-for", address.encode())]
    if session is not None:
        headers.append((b"mcp-session-id", session.encode()))
    return {"type": "http", "method": method, "path": "/mcp", "client": ("10.0.0.2", 1234), "headers": headers}


class AssistantSessionTests(unittest.TestCase):
    """ChatGPT and Claude reach /mcp for every user from shared egress addresses: their sessions get own budgets."""

    def limiter(self):
        limits = {**limits_from_env({}), "default": (Rate(2, 60),), "assistant_init": (Rate(5, 60),)}
        return RateLimiter(limits=limits, trust_proxy=True, buckets=TokenBuckets(clock=FakeClock()),
                           assistant_ranges=parse_ranges("160.79.104.0/21"))

    def test_ranges_default_to_the_published_ones_and_parse(self):
        self.assertEqual(assistant_range(CLAUDE_EGRESS, assistant_ranges_from_env({})), "160.79.104.0/21")
        self.assertIsNotNone(assistant_range("9.129.1.1", assistant_ranges_from_env({})), "ChatGPT connectors")
        self.assertIsNone(assistant_range("203.0.113.5", assistant_ranges_from_env({})))
        self.assertEqual(assistant_ranges_from_env({"CLOSE_KNIT_ASSISTANT_RANGES": "none"}), ())
        ranges = assistant_ranges_from_env({"CLOSE_KNIT_ASSISTANT_RANGES": "203.0.113.0/24, 2001:db8::/32"})
        self.assertEqual(assistant_range("203.0.113.5", ranges), "203.0.113.0/24")
        self.assertEqual(assistant_range("2001:db8:1:2::/64", ranges), "2001:db8::/32", "an IPv6 /64 key")
        self.assertIsNone(assistant_range("unknown", ranges))

    def test_two_sessions_from_an_assistant_range_do_not_share_a_bucket(self):
        limiter = self.limiter()
        for session in ("a" * 32, "b" * 32):
            for _ in range(2):
                self.assertTrue(limiter.charge(mcp_scope(CLAUDE_EGRESS, session), ("default", 1)).allowed, session)

    def test_the_same_session_shares_its_bucket_across_egress_addresses(self):
        limiter = self.limiter()
        self.assertTrue(limiter.charge(mcp_scope("160.79.104.1", "a" * 32), ("default", 1)).allowed)
        self.assertTrue(limiter.charge(mcp_scope("160.79.111.254", "a" * 32), ("default", 1)).allowed)
        self.assertFalse(limiter.charge(mcp_scope(CLAUDE_EGRESS, "a" * 32), ("default", 1)).allowed)
        self.assertFalse(limiter.charge(mcp_scope(CLAUDE_EGRESS, "a" * 32, method="GET"), ("default", 1)).allowed)

    def test_session_ids_outside_the_ranges_share_the_address_bucket(self):
        limiter = self.limiter()
        self.assertTrue(limiter.charge(mcp_scope("203.0.113.5", "a" * 32), ("default", 1)).allowed)
        self.assertTrue(limiter.charge(mcp_scope("203.0.113.5", "b" * 32), ("default", 1)).allowed)
        self.assertFalse(limiter.charge(mcp_scope("203.0.113.5", "c" * 32), ("default", 1)).allowed)

    def test_a_session_id_off_mcp_or_without_one_keeps_the_address(self):
        limiter = self.limiter()
        api = {**mcp_scope(CLAUDE_EGRESS, "a" * 32), "path": "/api/v1/areas"}
        self.assertTrue(limiter.charge(api, ("default", 1)).allowed)
        self.assertTrue(limiter.charge(mcp_scope(CLAUDE_EGRESS), ("default", 1)).allowed)
        self.assertFalse(limiter.charge(mcp_scope(CLAUDE_EGRESS), ("default", 1)).allowed)
        self.assertTrue(limiter.charge(mcp_scope(CLAUDE_EGRESS, "a" * 32), ("default", 1)).allowed)

    def test_a_long_session_id_is_cut(self):
        limiter = self.limiter()
        key = limiter.bucket_key(mcp_scope(CLAUDE_EGRESS, "x" * 500), "default", CLAUDE_EGRESS)
        self.assertEqual(key, "160.79.104.0/21|session:" + "x" * MAX_SESSION_ID)

    def test_initialize_from_an_assistant_range_uses_the_higher_limit_by_address(self):
        initialize = b'{"jsonrpc":"2.0","id":1,"method":"initialize"}'
        self.assertEqual(classify_mcp(initialize, assistant=True), ("assistant_init", 1))
        self.assertEqual(classify_mcp(initialize), ("default", 1))
        self.assertEqual(limits_from_env({})["assistant_init"], (Rate(300, 60), Rate(3000, 3600), Rate(30000, 86400)))
        limiter = self.limiter()

        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"{}"})

        async def post(address, session=None):
            statuses = []

            async def receive():
                return {"type": "http.request", "body": initialize, "more_body": False}

            async def send(message):
                if message["type"] == "http.response.start":
                    statuses.append(message["status"])
            await ratelimit.RateLimitMiddleware(app, limiter=limiter)(mcp_scope(address, session), receive, send)
            return statuses[0]

        async def run():
            # A forged session id on initialize does not escape the address budget.
            assistant = [await post(CLAUDE_EGRESS, session=f"s{index}") for index in range(6)]
            other = [await post("203.0.113.5") for _ in range(3)]
            return assistant, other
        assistant, other = asyncio.run(run())
        self.assertEqual(assistant, [200] * 5 + [429], "assistant_init: 5/minute in this test")
        self.assertEqual(other, [200, 200, 429], "elsewhere initialize stays on default: 2/minute in this test")


GOOGLEBOT_ADDRESS = "66.249.66.1"
BINGBOT_ADDRESS = "157.55.39.10"


def team_scope(address, key=None, user=None):
    headers = [(b"x-forwarded-for", address.encode())]
    if key is not None:
        headers.append((b"x-close-knit-team-key", key.encode()))
    if user is not None:
        headers.append((b"x-close-knit-team-user", user.encode()))
    return {"type": "http", "method": "POST", "path": "/mcp", "client": ("10.0.0.2", 1234), "headers": headers}


class TeamRunTests(unittest.TestCase):
    """Persona runs call production for many users from one laptop: each named run gets one person's budgets."""

    def limiter(self, key=b"k" * 32):
        limits = {**limits_from_env({}), "default": (Rate(2, 60),)}
        return RateLimiter(limits=limits, trust_proxy=True, buckets=TokenBuckets(clock=FakeClock()), team_key=key)

    def test_two_named_runs_from_one_address_do_not_share_a_bucket(self):
        limiter = self.limiter()
        for user in ("ck-landlord", "ck-relocator"):
            for _ in range(2):
                self.assertTrue(limiter.charge(team_scope("203.0.113.5", "k" * 32, user), ("default", 1)).allowed)
            self.assertFalse(limiter.charge(team_scope("203.0.113.5", "k" * 32, user), ("default", 1)).allowed,
                             "a run still gets one person's budget")

    def test_the_page_cache_warm_up_has_no_budget_but_only_with_the_key(self):
        limiter = self.limiter()
        for _ in range(50):
            self.assertTrue(limiter.charge(team_scope("203.0.113.5", "k" * 32, "ck-warm"), ("render", 1)).allowed)
        for _ in range(2):
            self.assertTrue(limiter.charge(team_scope("203.0.113.6", "wrong", "ck-warm"), ("default", 1)).allowed)
        self.assertFalse(limiter.charge(team_scope("203.0.113.6", "wrong", "ck-warm"), ("default", 1)).allowed)

    def test_a_wrong_key_no_name_or_no_configured_key_keeps_the_address_bucket(self):
        for limiter, sent, user in ((self.limiter(), "wrong", "ck-a"), (self.limiter(), "k" * 32, None),
                                    (self.limiter(key=None), "k" * 32, "ck-a")):
            for _ in range(2):
                self.assertTrue(limiter.charge(team_scope("203.0.113.5", sent, user), ("default", 1)).allowed)
            self.assertFalse(limiter.charge(team_scope("203.0.113.5"), ("default", 1)).allowed, (sent, user))

    def test_the_key_comes_from_the_environment(self):
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_TEAM_KEY": " secret "}):
            self.assertEqual(RateLimiter.from_env().team_key, b"secret")
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_TEAM_KEY": ""}):
            self.assertIsNone(RateLimiter.from_env().team_key)


class QueryPageCostTests(unittest.TestCase):
    def test_later_query_pages_cost_less_than_the_first(self):
        self.assertEqual(ratelimit.tool_policy("query", {"level": "lad"}), ratelimit.QUERY_FIRST_PAGE)
        self.assertEqual(ratelimit.tool_policy("query", {"level": "lad", "page": 1}), ratelimit.QUERY_FIRST_PAGE)
        self.assertEqual(ratelimit.tool_policy("query", {"level": "lad", "page": 2}), ratelimit.QUERY_NEXT_PAGE)
        self.assertEqual(ratelimit.tool_policy("query", {"page": True}), ratelimit.QUERY_FIRST_PAGE)
        self.assertLess(ratelimit.QUERY_NEXT_PAGE[1], ratelimit.QUERY_FIRST_PAGE[1])
        self.assertLess(ratelimit.QUERY_FIRST_PAGE[1], EXPENSIVE[1])


class CrawlerClassTests(unittest.TestCase):
    """Googlebot and Bingbot, by their published ranges, crawl on the crawler class; people and other bots stay limited."""

    def limiter(self):
        return RateLimiter(limits=limits_from_env({}), trust_proxy=True, buckets=TokenBuckets(clock=FakeClock()),
                           internal_key=KEY.encode(), crawler_ranges=crawler_ranges_from_env({}))

    def test_ranges_default_to_googles_and_bings_published_ones(self):
        ranges = crawler_ranges_from_env({})
        self.assertIsNotNone(assistant_range(GOOGLEBOT_ADDRESS, ranges), "Googlebot")
        self.assertIsNotNone(assistant_range(BINGBOT_ADDRESS, ranges), "Bingbot")
        self.assertIsNotNone(assistant_range("2001:4860:4801:10::/64", ranges), "Googlebot over IPv6 (a /64 key)")
        self.assertIsNone(assistant_range("203.0.113.5", ranges))
        self.assertIsNone(assistant_range(CLAUDE_EGRESS, ranges), "an assistant is not a crawler")
        self.assertEqual(crawler_ranges_from_env({"CLOSE_KNIT_CRAWLER_RANGES": "none"}), ())
        self.assertEqual(limits_from_env({})["crawler"], (Rate(1200, 60),), "a capacity ceiling, no hour or day caps")

    def test_ai_search_and_assistant_fetchers_crawl_on_the_class_but_training_crawlers_do_not(self):
        ranges = crawler_ranges_from_env({})
        searchbot = next(p for p in crawler_ranges.OAI_SEARCHBOT if ":" not in p)
        for label, address in (("OAI-SearchBot", searchbot.split("/")[0]), ("ChatGPT-User", "104.208.184.193"),
                               ("PerplexityBot", "107.20.236.150"), ("Perplexity-User", "18.97.43.80")):
            self.assertIsNotNone(assistant_range(address, ranges), label)
        self.assertIsNone(assistant_range("132.196.86.1", ranges), "GPTBot trains models: a person's budgets")
        self.assertIsNone(assistant_range("4.227.36.1", ranges), "a prefix OpenAI lists for GPTBot too stays out")

    def test_a_crawl_of_every_sitemap_is_never_refused_while_a_person_is(self):
        limiter = self.limiter()
        # 1,140 sitemaps in a minute: each reads the API once or twice on the default class.
        crawled = [limiter.charge(scope("10.0.0.2", GOOGLEBOT_ADDRESS), ("default", 1)).allowed for _ in range(1140)]
        self.assertTrue(all(crawled), crawled.count(False))
        person = [limiter.charge(scope("10.0.0.2", "203.0.113.5"), ("default", 1)).allowed for _ in range(400)]
        self.assertEqual(person.count(True), 300, "a person keeps 300/minute")

    def test_page_renders_of_a_crawler_are_not_refused_at_a_persons_200_a_minute(self):
        limiter = self.limiter()
        for index in range(300):
            render = f"render-{index:06d}"
            self.assertTrue(limiter.charge_render(render_scope(render=render, address=BINGBOT_ADDRESS), render).allowed, index)
        refused = [limiter.charge_render(render_scope(render=f"person-{i:06d}"), f"person-{i:06d}").allowed for i in range(260)]
        self.assertEqual(refused.count(True), 200)

    def test_a_crawler_still_has_a_ceiling_and_keeps_report_and_download_limits(self):
        limiter = self.limiter()
        googlebot = scope("10.0.0.2", GOOGLEBOT_ADDRESS)
        self.assertEqual(sum(limiter.charge(googlebot, ("default", 1)).allowed for _ in range(1300)), 1200)
        self.assertEqual(sum(limiter.charge(googlebot, ("report", 1)).allowed for _ in range(10)), 5)
        self.assertEqual(sum(limiter.charge(googlebot, ("download", 1)).allowed for _ in range(5)), 2)

    def test_a_crawler_user_agent_from_another_address_is_an_unknown_bot(self):
        limiter = self.limiter()
        fake = agent_scope("198.51.100.7", "Googlebot/2.1")
        self.assertEqual(sum(limiter.charge(fake, ("default", 1)).allowed for _ in range(200)), 60,
                         "not a person's 300/minute: the bot class's 60/minute for the name")


AMAZONBOT = ("Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Amazonbot/0.1; "
             "+https://developer.amazon.com/support/amazonbot) Chrome/119.0.6045.214 Safari/537.36")
CLAUDE_SEARCHBOT = ("Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Claude-SearchBot/1.0; "
                    "+Claude-SearchBot@anthropic.com)")


def agent_scope(address, agent, headers=()):
    return {"client": ("10.0.0.2", 1234),
            "headers": [(b"x-forwarded-for", address.encode()), (b"user-agent", agent.encode()), *headers]}


def render_agent_scope(address, agent, render="render-0001"):
    """A page render's read: the web server's own user agent, the visitor's in X-Close-Knit-Agent."""
    request = render_scope(render=render, address=address)
    request["headers"] += [(b"user-agent", b"node"), (b"x-close-knit-agent", agent.encode())]
    return request


class BotBudgetTests(unittest.TestCase):
    """A bot is charged to its name's bucket as well as its address: a crawl spread over many addresses
    (Amazonbot: 433 AWS addresses, each under a person's budget) still has one ceiling."""

    def limiter(self, **kwargs):
        limits = {**limits_from_env({}), "bot": (Rate(5, 60),)}
        return RateLimiter(limits=limits, trust_proxy=True, buckets=TokenBuckets(clock=FakeClock()),
                           internal_key=KEY.encode(), crawler_ranges=crawler_ranges_from_env({}),
                           assistant_ranges=assistant_ranges_from_env({}), **kwargs)

    def test_a_bot_is_named_by_its_product_token_and_browsers_and_phones_are_not_bots(self):
        for agent, name in ((AMAZONBOT, "amazonbot"), (CLAUDE_SEARCHBOT, "claude-searchbot"),
                            ("Mozilla/5.0 (compatible; QlyzeBot/1.0; +https://app.qlyze.io/bot)", "qlyzebot"),
                            ("Mozilla/5.0 (compatible; DataForSeoBot/1.0; +https://dataforseo.com/dataforseo-bot)",
                             "dataforseobot"),
                            ("Googlebot-Image/1.0", "googlebot-image"),
                            ("Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)", "googlebot"),
                            ("Sogou web spider/4.0(+http://www.sogou.com/docs/help/webmasters.htm#07)", "spider"),
                            ("Mozilla/5.0 (compatible; Yahoo! Slurp; http://help.yahoo.com/help/us/ysearch/slurp)", "slurp"),
                            ("ia-crawler/2.0", "ia-crawler")):
            self.assertEqual(ratelimit.bot_name(agent), name, agent)
        for agent in ("", "node", "python-requests/2.32.3", "curl/8.7.1", "ck-crawler-check/1.0",
                      "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
                      "Version/18.0 Mobile/15E148 Safari/604.1",
                      "Mozilla/5.0 (Linux; Android 10; CUBOT X30) AppleWebKit/537.36 (KHTML, like Gecko) "
                      "Chrome/120.0.0.0 Mobile Safari/537.36",
                      "Mozilla/5.0 (Linux; Android 14; SM-S921B) AppleWebKit/537.36 (KHTML, like Gecko) "
                      "Chrome/141.0.0.0 Mobile Safari/537.36",
                      "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0",
                      "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Claude-User/1.0; "
                      "+Claude-User@anthropic.com)"):
            self.assertIsNone(ratelimit.bot_name(agent), agent)
        self.assertEqual(len(ratelimit.bot_name("x" * 200 + "bot")), ratelimit.MAX_BOT_NAME)

    def test_a_bot_on_many_addresses_shares_one_bucket(self):
        limiter = self.limiter()
        allowed = [limiter.charge(agent_scope(f"52.70.{i // 250}.{i % 250}", AMAZONBOT), ("default", 1)).allowed
                   for i in range(433)]
        self.assertEqual(sum(allowed), 5)
        refused = limiter.charge(agent_scope("52.71.0.1", AMAZONBOT), ("default", 1))
        self.assertFalse(refused.allowed)
        self.assertGreater(refused.wait, 0, "a Retry-After like any 429")
        self.assertTrue(limiter.charge(scope("10.0.0.2", "52.71.0.1"), ("default", 1)).allowed,
                        "a person on one of those addresses keeps their own budget")

    def test_page_renders_pass_the_visitors_agent_under_the_internal_key(self):
        limiter = self.limiter()
        renders = [limiter.charge_render(render_agent_scope(f"52.70.0.{i}", AMAZONBOT, f"render-{i:06d}"),
                                         f"render-{i:06d}").allowed for i in range(20)]
        self.assertEqual(sum(renders), 5, "renders from 20 addresses share the bot's bucket")
        forged = [limiter.charge(agent_scope(f"52.70.1.{i}", "Mozilla/5.0 Firefox/133.0", (
            (b"x-close-knit-internal", b"wrong"), (b"x-close-knit-agent", AMAZONBOT.encode()))), ("default", 1)).allowed
            for i in range(20)]
        self.assertEqual(sum(forged), 20, "without the key X-Close-Knit-Agent is ignored")

    def test_search_crawlers_assistants_and_team_runs_are_not_slowed_by_it(self):
        team_key = b"t" * 32
        limiter = self.limiter(team_key=team_key)
        cases = {
            "Googlebot in Google's ranges": agent_scope(GOOGLEBOT_ADDRESS, "Googlebot/2.1"),
            "a bot in an assistant range": agent_scope(CLAUDE_EGRESS, "SomeAssistantBot/1.0"),
            "a team run": agent_scope("203.0.113.5", "ck-sitemap-bot/1.0",
                                      ((b"x-close-knit-team-key", team_key), (b"x-close-knit-team-user", b"ck-check"))),
            "a team run whose agent names a bot": agent_scope("203.0.113.6", "SitemapBot/1.0",
                                      ((b"x-close-knit-team-key", team_key), (b"x-close-knit-team-user", b"ck-check"))),
        }
        for label, request in cases.items():
            self.assertEqual(sum(limiter.charge(request, ("default", 1)).allowed for _ in range(10)), 10, label)

    def test_the_budget_is_configurable_and_well_below_an_amazonbot_day(self):
        limits = limits_from_env({})
        self.assertEqual(limits["bot"], (Rate(60, 60), Rate(1000, 3600), Rate(6000, 86400)))
        self.assertLess(limits["bot"][-1].requests, 24000 / 2)
        self.assertEqual(limits_from_env({"CLOSE_KNIT_RATE_BOT": "10/minute"})["bot"], (Rate(10, 60),))


CLAUDE_USER = ("Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Claude-User/1.0; "
               "+Claude-User@anthropic.com)")
CLAUDEBOT = "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; ClaudeBot/1.0; +claudebot@anthropic.com)"


class VerifiedAgentTests(unittest.TestCase):
    """Anthropic's list does not say which bot uses which address: Claude-SearchBot and Claude-User are verified by
    token AND address (crawler_ranges.VERIFIED_AGENTS); the token from anywhere else is a bot on its name's bucket."""

    def limiter(self, env=None):
        limits = {**limits_from_env({}), "bot": (Rate(5, 60),)}
        return RateLimiter(limits=limits, trust_proxy=True, buckets=TokenBuckets(clock=FakeClock()),
                           internal_key=KEY.encode(), verified_agents=ratelimit.verified_agents_from_env(env or {}))

    def test_verified_claude_searchbot_and_claude_user_render_at_the_crawler_class(self):
        for agent, address in ((CLAUDE_SEARCHBOT, "216.73.216.40"), (CLAUDE_SEARCHBOT, "216.73.219.40"),
                               (CLAUDE_SEARCHBOT, "34.162.230.222"), (CLAUDE_USER, "160.79.106.12"),
                               (CLAUDE_USER, "216.73.217.40")):
            limiter = self.limiter()
            renders = [limiter.charge_render(render_agent_scope(address, agent, f"render-{i:06d}"),
                                             f"render-{i:06d}").allowed for i in range(300)]
            self.assertTrue(all(renders), (agent, renders.count(False)))

    def test_claudebot_stays_a_training_crawler_on_a_bots_budget(self):
        limiter = self.limiter()
        self.assertEqual(sum(limiter.charge(agent_scope(f"216.73.216.{i}", CLAUDEBOT), ("default", 1)).allowed
                             for i in range(50)), 5, "its address is on Anthropic's list, its token is on none")

    def test_spoofers_of_the_tokens_share_one_bucket_per_name(self):
        # Seen in our log: both tokens from 5.83.201.x (IPXO hosting).
        for agent in (CLAUDE_SEARCHBOT, CLAUDE_USER):
            limiter = self.limiter()
            allowed = [limiter.charge(agent_scope(f"5.83.201.{i}", agent), ("default", 1)).allowed for i in range(50)]
            self.assertEqual(sum(allowed), 5, agent)
        limiter = self.limiter()
        self.assertEqual(sum(limiter.charge(agent_scope("160.79.106.12", CLAUDE_SEARCHBOT), ("default", 1)).allowed
                             for _ in range(50)), 5, "Anthropic's connector block is Claude-User's, not the crawler's")
        limiter = self.limiter()
        self.assertEqual(sum(limiter.charge(agent_scope("216.73.220.1", CLAUDE_SEARCHBOT), ("default", 1)).allowed
                             for _ in range(50)), 5, "the AWS neighbours of Anthropic's /22 are not Anthropic's")

    def test_the_blocks_are_configurable(self):
        self.assertEqual(ratelimit.verified_agents_from_env({}), {
            "claude-searchbot": parse_ranges(",".join(crawler_ranges.ANTHROPIC_BOTS)),
            "claude-user": parse_ranges(",".join((*crawler_ranges.ANTHROPIC_BOTS, "160.79.104.0/21")))})
        off = self.limiter({"CLOSE_KNIT_CLAUDE_SEARCHBOT_RANGES": "none"})
        self.assertEqual(sum(off.charge(agent_scope("216.73.216.40", CLAUDE_SEARCHBOT), ("default", 1)).allowed
                             for _ in range(50)), 5, "none: a bot again")
        moved = ratelimit.verified_agents_from_env({"CLOSE_KNIT_CLAUDE_USER_RANGES": "198.51.100.0/24"})
        self.assertEqual(moved["claude-user"], parse_ranges("198.51.100.0/24"))
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_CLAUDE_USER_RANGES": "none"}):
            self.assertEqual(RateLimiter.from_env().verified_agents["claude-user"], ())


class VerifiedCrawlerCeilingTests(unittest.TestCase):
    """Verified good bots have no per-person limits: a minute ceiling for capacity, no hour or day windows."""

    def test_googlebot_crawls_all_day_at_the_minute_ceiling(self):
        clock = FakeClock()
        limiter = RateLimiter(limits=limits_from_env({}), trust_proxy=True, buckets=TokenBuckets(clock=clock),
                              crawler_ranges=crawler_ranges_from_env({}))
        googlebot = agent_scope(GOOGLEBOT_ADDRESS, "Googlebot/2.1")
        allowed = 0
        for _ in range(24 * 6):  # 1,000 reads every 10 minutes for a day: 144,000
            allowed += sum(limiter.charge(googlebot, ("render", 1)).allowed for _ in range(1000))
            clock.now += 600
        self.assertEqual(allowed, 144_000)
        self.assertEqual(sum(limiter.charge(googlebot, ("default", 1)).allowed for _ in range(1300)), 1200,
                         "a capacity ceiling a minute")


class CrawlerClassIsForPageReadsTests(unittest.TestCase):
    """The crawler class covers page and API reads, never MCP or the tools: a Claude.ai connector's MCP calls come
    from Claude-User's verified block, and each session keeps the assistant per-session caps."""

    def limiter(self):
        return RateLimiter(limits=limits_from_env({}), trust_proxy=True, buckets=TokenBuckets(clock=FakeClock()),
                           assistant_ranges=assistant_ranges_from_env({}), crawler_ranges=crawler_ranges_from_env({}),
                           verified_agents=ratelimit.verified_agents_from_env({}))

    def test_a_claude_user_mcp_session_keeps_the_detail_session_caps(self):
        limiter = self.limiter()
        call = mcp_scope("160.79.106.20", "abc")
        call["headers"].append((b"user-agent", CLAUDE_USER.encode()))
        self.assertEqual(sum(limiter.charge(call, ("detail", 1)).allowed for _ in range(100)), 60)

    def test_a_crawler_range_calling_the_tools_keeps_a_persons_caps(self):
        limiter = self.limiter()
        call = {**agent_scope(GOOGLEBOT_ADDRESS, "Googlebot/2.1"), "path": "/api/v2/tools/get_home_prices"}
        self.assertEqual(sum(limiter.charge(call, ("detail", 1)).allowed for _ in range(100)), 60)
        page = {**agent_scope(GOOGLEBOT_ADDRESS, "Googlebot/2.1"), "path": "/api/v1/properties/1"}
        self.assertEqual(sum(limiter.charge(page, ("detail", 1)).allowed for _ in range(100)), 100, "its page reads")


class PersonSessionTests(unittest.TestCase):
    """A person opens about 20 home, area and school pages within a few minutes, and a few hundred a day, without a
    page that did not load: a page render is one charge of each budget (RENDER_DETAIL_COST in detail)."""

    PAGES = {
        # A page's server render: (path, class and cost as classify gives them).
        "property": ["/api/v1/properties/100023336956/profile", "/api/v1/properties/100023336956",
                     "/api/v1/areas/uk%3Alsoa%3AE01000001/recent-sales", "/api/v1/metrics", "/api/v1/deployment",
                     *[f"/api/v1/areas/uk%3Alsoa%3AE01000001/section-{n}" for n in range(20)]],
        "area": ["/api/v1/areas/uk%3Alsoa%3AE01000001/recent-sales", "/api/v1/metrics",
                 *[f"/api/v1/areas/uk%3Alsoa%3AE01000001/section-{n}" for n in range(25)]],
        "school": ["/api/v1/schools/100001", "/api/v1/metrics", "/api/v1/deployment"],
    }
    # What the browser reads after a home's page opens (no render id: the person's own budgets).
    BROWSER = {"property": ["/api/v1/addresses/100023336956/nearby-sales", "/api/v1/metrics"], "area": [], "school": []}

    def setUp(self):
        self.clock = FakeClock()
        self.limiter = RateLimiter(limits=limits_from_env({}), trust_proxy=True, buckets=TokenBuckets(clock=self.clock),
                                   internal_key=KEY.encode())
        self.views = 0

    def view(self, kind):
        """Open one page; whether every read of it answered."""
        self.views += 1
        render = f"render-{self.views:06d}"
        ok = True
        for path in self.PAGES[kind]:
            request = {**render_scope(render=render), "path": path}
            policy = classify(path)
            charge = (self.limiter.charge_render_detail(request, render, policy) if policy[0] == "detail"
                      else self.limiter.charge_render(request, render))
            ok &= charge.allowed
        for path in self.BROWSER[kind]:
            ok &= self.limiter.charge({**scope("10.0.0.2", "203.0.113.5"), "path": path}, classify(path)).allowed
        return ok

    def test_twenty_homes_areas_and_schools_in_three_minutes(self):
        kinds = ["property"] * 14 + ["area"] * 3 + ["school"] * 3
        failed = []
        for index, kind in enumerate(kinds):
            if not self.view(kind):
                failed.append((index, kind))
            self.clock.now += 9
        self.assertEqual(failed, [])

    def test_a_few_hundred_pages_a_day(self):
        failed = 0
        for index in range(400):  # 400 pages over 10 hours, most of them homes
            failed += not self.view(("property", "property", "area", "school")[index % 4])
            self.clock.now += 90
        self.assertEqual(failed, 0)

    def test_a_scraper_on_one_address_still_meets_an_hour_cap(self):
        allowed = 0
        for _ in range(3000):
            allowed += self.view("property")
            self.clock.now += 2
        self.assertLess(allowed, 1500, "the detail hour cap holds per address")

    def test_a_browser_on_one_address_reads_at_most_about_a_persons_day_of_homes(self):
        self.BROWSER = {"property": []}  # its render alone
        allowed = 0
        for _ in range(24 * 1200):  # a home's page every 3 s for a day
            allowed += self.view("property")
            self.clock.now += 3
        self.assertLessEqual(allowed, 3000, "1,500 home pages a day, and a day's allowance at the start")


class QueryGuardTests(unittest.TestCase):
    def test_statement_timeout_is_a_503_and_internal_errors_say_nothing(self):
        from unittest import mock

        from psycopg.errors import QueryCanceled

        from area_api import errors, repository
        self.assertEqual(errors.status_and_code(QueryCanceled("canceling statement")), (503, "query-timeout"))
        self.assertEqual(errors.classify(RuntimeError("SELECT * FROM secret")), ("internal-error", "internal error"))
        with mock.patch.dict("os.environ", {"CLOSE_KNIT_DB_STATEMENT_TIMEOUT_MS": ""}):
            self.assertEqual(repository._statement_timeout_ms(), 20000)
        with mock.patch.dict("os.environ", {"CLOSE_KNIT_DB_STATEMENT_TIMEOUT_MS": "500"}):
            self.assertEqual(repository._statement_timeout_ms(), 500)


@unittest.skipIf(TestClient is None, "fastapi test client is not installed")
class RateLimitHttpTests(unittest.TestCase):
    def setUp(self):
        tools.clear_catalogue_cache()
        connection = seed_production_fixture()
        self._previous = (app_module._reader, app_module._health_loader)
        app_module._reader = EvidenceReader(connect=lambda: connection)
        app_module._health_loader = lambda: {"status": "ready", "code": "ready", "productReleaseId": "rel", "checks": [], "unavailableReasons": []}
        self.limiter = app_module.rate_limiter
        self._saved = self.limiter.limits
        self.limiter.limits = {**self._saved, "default": (Rate(3, 60.0),)}
        self.limiter.buckets = ratelimit.TokenBuckets(clock=FakeClock())
        self.client = TestClient(app_module.app)

    def tearDown(self):
        app_module._reader, app_module._health_loader = self._previous
        self.limiter.limits = self._saved
        self.limiter.buckets = ratelimit.TokenBuckets()

    def test_fourth_request_is_429_with_headers_and_health_stays_open(self):
        statuses = [self.client.get("/api/v1/metrics").status_code for _ in range(4)]
        self.assertEqual(statuses, [200, 200, 200, 429])
        blocked = self.client.get("/api/v1/metrics")
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.json()["detail"]["error"], "too-many-requests")
        self.assertIn("retry-after", blocked.headers)
        self.assertEqual(blocked.headers["x-ratelimit-limit"], "3")
        self.assertEqual([self.client.get("/health").status_code for _ in range(20)], [200] * 20)
        self.assertNotIn("x-ratelimit-limit", self.client.get("/health").headers)

    def test_agent_tool_by_name_costs_ten(self):
        self.limiter.limits = {**self.limiter.limits, "default": (Rate(15, 60.0),)}
        first = self.client.post("/api/v2/tools/find_areas", json={})
        self.assertNotEqual(first.status_code, 429)
        self.assertEqual(first.headers["x-ratelimit-remaining"], "5")
        self.assertEqual(self.client.post("/api/v2/tools/find_areas", json={}).status_code, 429)

    def test_rest_get_of_homes_drains_the_detail_class(self):
        self.limiter.limits = {**self.limiter.limits, "default": (Rate(100, 60.0),), "detail": (Rate(3, 60.0),)}
        homes = self.client.post("/api/v2/tools/get", json={"ids": ["uprn:1", "uprn:2"]})
        self.assertEqual(homes.headers["x-ratelimit-remaining"], "1")
        self.assertEqual(self.client.post("/api/v2/tools/get", json={"ids": ["uprn:1", "uprn:2"]}).status_code, 429)
        area = self.client.post("/api/v2/tools/get", json={"ids": ["uk:lsoa:E01000001"]})
        self.assertNotEqual(area.status_code, 429, "an area summary stays in default")
        self.assertEqual(area.headers["x-ratelimit-limit"], "100")

    def test_mcp_batch_is_400_and_oversized_body_413(self):
        batch = [{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}] * 2
        response = self.client.post("/mcp", json=batch, headers=MCP_HEADERS)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], -32600)
        huge = self.client.post("/mcp", content=b" " * (64 * 1024 + 1), headers=MCP_HEADERS)
        self.assertEqual(huge.status_code, 413)

    def _mcp_session(self):
        init = self.client.post("/mcp", headers=MCP_HEADERS, json={
            "jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                "protocolVersion": "2025-06-18", "capabilities": {},
                "clientInfo": {"name": "test", "version": "0"}}})
        self.assertEqual(init.status_code, 200, init.text)
        headers = {**MCP_HEADERS, "mcp-session-id": init.headers["mcp-session-id"]}
        self.client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        return headers

    def test_mcp_discovery_calls_have_their_own_budget(self):
        # default is 3 a minute here (setUp): a directory's 100 listings and pings must not touch it.
        with self.client:
            headers = self._mcp_session()
            statuses = [self.client.post("/mcp", headers=headers, json={
                "jsonrpc": "2.0", "id": 2, "method": method}).status_code for method in ("tools/list", "ping") * 50]
            self.assertEqual(statuses, [200] * 100)
            self.assertNotEqual(self.client.get("/api/v1/metrics").status_code, 429)

    def test_closed_mcp_tool_calls_cost_one_default_token(self):
        # 25 = the session's initialize + 24 closed calls.
        self.limiter.limits = {**self.limiter.limits, "default": (Rate(25, 60.0),), "detail": (Rate(2, 60.0),)}
        with self.client, mock.patch.dict(os.environ, {"CLOSE_KNIT_MCP_DATA": "0"}):
            headers = self._mcp_session()
            calls = [("find_areas", {"max_budget": 500000}),
                     ("get_address_history", {"address_id": "uk:addr:0123456789ab"}),
                     ("rank_areas_by_metric", {"metric_id": "crime", "period": "2026-06"})] * 8
            responses = [self.client.post("/mcp", headers=headers, json={
                "jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
                for name, arguments in calls]
            self.assertEqual([r.status_code for r in responses], [200] * 24)
            self.assertEqual(responses[-1].headers["x-ratelimit-remaining"], "0")
            self.assertEqual(responses[0].json()["result"]["structuredContent"]["status"], "coming-soon")
            self.assertEqual(self.client.post("/mcp", headers=headers, json={
                "jsonrpc": "2.0", "id": 3, "method": "tools/call",
                "params": {"name": "find_areas", "arguments": {}}}).status_code, 429)

    def test_mcp_tool_call_drains_the_detail_class(self):
        self.limiter.limits = {**self.limiter.limits, "default": (Rate(100, 60.0),),
                               "detail": (Rate(2, 60.0),)}
        with self.client, mock.patch.dict(os.environ, {"CLOSE_KNIT_MCP_DATA": "1"}):
            init = self.client.post("/mcp", headers=MCP_HEADERS, json={
                "jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                    "protocolVersion": "2025-06-18", "capabilities": {},
                    "clientInfo": {"name": "test", "version": "0"}}})
            self.assertEqual(init.status_code, 200, init.text)
            headers = {**MCP_HEADERS, "mcp-session-id": init.headers["mcp-session-id"]}
            self.client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
            call = {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                    "params": {"name": "get_address_history", "arguments": {"address_id": "nowhere"}}}
            statuses = [self.client.post("/mcp", headers=headers, json=call).status_code for _ in range(3)]
            self.assertEqual(statuses, [200, 200, 429])
            listing = {"jsonrpc": "2.0", "id": 3, "method": "tools/list"}
            self.assertEqual(self.client.post("/mcp", headers=headers, json=listing).status_code, 200,
                             "other MCP calls use the discovery budget")


AREA = "/api/v1/areas/uk:lsoa:E01000001"
# 22 reads, as the area page's server render makes them (sections, metrics, health, follow-ups).
PAGE = [f"{AREA}?metric=price-per-square-metre&period=2026-06", f"{AREA}?metric=crime&period=2026-06",
        f"{AREA}?metric=food-hygiene&period=2026-06", f"{AREA}/profile?period=9999-12",
        *(f"{AREA}/{part}" for part in ("market-by-type", "people", "flood", "places", "market", "civic", "safety",
                                        "rents", "noise", "nature", "kids", "schools", "health", "home",
                                        "location", "standouts")),
        "/api/v1/metrics", "/api/v1/health"]


@unittest.skipIf(TestClient is None, "fastapi test client is not installed")
class RenderHttpTests(unittest.TestCase):
    """The web server's reads for one area page (web/src/lib/area-page-seed.ts) through the middleware."""

    def setUp(self):
        tools.clear_catalogue_cache()
        connection = seed_production_fixture()
        self._previous = (app_module._reader, app_module._health_loader)
        app_module._reader = EvidenceReader(connect=lambda: connection)
        app_module._health_loader = lambda: {"status": "ready", "code": "ready", "productReleaseId": "rel", "checks": [], "unavailableReasons": []}
        self.limiter = app_module.rate_limiter
        self._saved = (self.limiter.limits, self.limiter.trust_proxy, self.limiter.internal_key, self.limiter.renders)
        self.limiter.limits = limits_from_env({})
        self.limiter.trust_proxy = True
        self.limiter.internal_key = KEY.encode()
        self.limiter.renders = RecentIds()
        self.limiter.buckets = ratelimit.TokenBuckets(clock=FakeClock())
        # Only the limiter is under test: the fixture does not answer every section (a 500 is fine here).
        self.client = TestClient(app_module.app, raise_server_exceptions=False)

    def tearDown(self):
        app_module._reader, app_module._health_loader = self._previous
        self.limiter.limits, self.limiter.trust_proxy, self.limiter.internal_key, self.limiter.renders = self._saved
        self.limiter.buckets = ratelimit.TokenBuckets()

    def render(self, render, key=KEY, viewer="203.0.113.5"):
        headers = {"x-forwarded-for": viewer, "x-close-knit-render": render}
        if key is not None:
            headers["x-close-knit-internal"] = key
        self.assertEqual(len(PAGE), 22)
        return [self.client.get(path, headers=headers) for path in PAGE]

    def test_six_quick_renders_are_six_page_views(self):
        for index in range(6):
            responses = self.render(f"render-{index:04d}")
            self.assertNotIn(429, [response.status_code for response in responses], f"render {index + 1}")
        self.assertEqual(responses[-1].headers["x-ratelimit-limit"], "200")
        self.assertEqual(responses[-1].headers["x-ratelimit-remaining"], "194", "6 of 200 pages a minute")
        plain = self.client.get("/api/v1/metrics", headers={"x-forwarded-for": "203.0.113.5"})
        self.assertEqual(plain.headers["x-ratelimit-remaining"], "299", "the viewer's own budget is untouched")

    def test_without_a_valid_key_each_read_is_charged_as_before(self):
        for key in ("wrong" * 13, None):
            self.limiter.buckets = ratelimit.TokenBuckets(clock=FakeClock())
            statuses = [response.status_code for index in range(14) for response in self.render(f"render-{index:04d}", key)]
            self.assertEqual(statuses.index(429), 300, f"key={key!r}: the default 300/minute, read by read")

    def test_the_header_means_nothing_when_the_key_is_unset(self):
        self.limiter.internal_key = None
        statuses = [response.status_code for index in range(14) for response in self.render(f"render-{index:04d}")]
        self.assertIn(429, statuses)

    def test_detail_reads_keep_their_class_inside_a_render_at_one_charge_a_render(self):
        self.limiter.limits = {**self.limiter.limits, "detail": (Rate(ratelimit.RENDER_DETAIL_COST, 60.0),)}
        headers = {"x-forwarded-for": "203.0.113.5", "x-close-knit-render": "render-0001", "x-close-knit-internal": KEY}
        statuses = [self.client.get(path, headers=headers).status_code
                    for path in (f"{AREA}/recent-sales", "/api/v1/properties/100023336956")]
        self.assertNotIn(429, statuses, "one page view is one charge, whatever homes it reads")
        other = {**headers, "x-close-knit-render": "render-0002"}
        self.assertEqual(self.client.get(f"{AREA}/recent-sales", headers=other).status_code, 429,
                         "the next render pays the detail class again")

    def test_a_render_reading_one_detail_path_twice_pays_once(self):
        # v4 Task 27: /property's metadata and page both read the home's profile (cost 5 each); charging
        # both left the next view a 429, which the page turned into an HTTP 500 (React #441).
        self.limiter.limits = {**self.limiter.limits, "detail": (Rate(ratelimit.RENDER_DETAIL_COST, 60.0),)}
        headers = {"x-forwarded-for": "203.0.113.5", "x-close-knit-render": "render-0001", "x-close-knit-internal": KEY}
        path = "/api/v1/properties/100023336956/profile"
        statuses = [self.client.get(path, headers=headers).status_code for _ in range(3)]
        self.assertNotIn(429, statuses)
        other = {**headers, "x-close-knit-render": "render-0002"}
        self.assertEqual(self.client.get(path, headers=other).status_code, 429, "a new render pays again")


if __name__ == "__main__":
    unittest.main()
