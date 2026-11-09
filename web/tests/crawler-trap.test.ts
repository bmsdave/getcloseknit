import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import { CrawlerTrapLink } from "../src/components/crawler-trap-link";
import { isTrapPath, springTrap, TRAP_PATH, trapBanned, type TrapOptions } from "../src/lib/crawler-trap";
import { TtlCache } from "../src/lib/ttl-cache";

/** The API at http://api.test: `banned` decides each answer; the calls it saw. */
function stubApi(banned: (address: string, method: string) => boolean, now = () => 0) {
  const calls: { url: string; method: string; headers: Record<string, string> }[] = [];
  const fetch = (async (url: string | URL, init?: RequestInit) => {
    const headers = (init?.headers ?? {}) as Record<string, string>;
    const method = init?.method ?? "GET";
    calls.push({ url: String(url), method, headers });
    if (banned(headers["x-forwarded-for"], method)) return new Response("{}", { status: 403, headers: { "retry-after": "86400" } });
    return new Response(null, { status: method === "POST" ? 404 : 204 });
  }) as typeof globalThis.fetch;
  const options: TrapOptions = { base: "http://api.test", key: null, fetch, now, cache: new TtlCache(100, 86_400_000, now) };
  return { calls, options };
}

const visitor = (address: string, extra: Record<string, string> = {}) => new Headers({ "x-forwarded-for": `${address}, 10.0.0.1`, ...extra });

test("following the trap asks the API to ban the visitor, with what it needs to never ban team traffic or embeds", async () => {
  const { calls, options } = stubApi((_, method) => method === "POST");
  const headers = visitor("203.0.113.5", { "sec-fetch-site": "cross-site", "x-close-knit-team": "1", "user-agent": "QlyzeBot/1.0", cookie: "a=b" });
  assert.equal(await springTrap(headers, options), 86400);
  assert.deepEqual(calls.map((call) => [call.method, call.url]), [["POST", "http://api.test/api/v1/crawler-trap"]]);
  assert.deepEqual(calls[0].headers, { "x-forwarded-for": "203.0.113.5", "x-close-knit-visitor-sec-fetch-site": "cross-site", "x-close-knit-team": "1" });
  assert.equal(await trapBanned(headers, options), 86400, "the proxy keeps the ban it was told");
  assert.equal(calls.length, 1);
});

test("a page asks the API once a while per visitor whether it is banned; an unreachable API bans no one", async () => {
  let now = 0;
  const { calls, options } = stubApi((address) => address === "198.51.100.7", () => now);
  assert.equal(await trapBanned(visitor("203.0.113.5"), options), null);
  assert.equal(await trapBanned(visitor("203.0.113.5"), options), null);
  assert.equal(calls.length, 1, "a clear answer is kept");
  now += 31_000;
  assert.equal(await trapBanned(visitor("203.0.113.5"), options), null);
  assert.equal(calls.length, 2, "and asked again after 30 s, so a ban made in another process holds");
  assert.equal(await trapBanned(visitor("198.51.100.7"), options), 86400);
  assert.equal(calls[2].method, "GET");
  const down = { ...options, cache: new TtlCache<{ ends: number | null; until: number }>(10, 1000), fetch: (async () => { throw new Error("down"); }) as typeof fetch };
  assert.equal(await trapBanned(visitor("198.51.100.8"), down), null);
  assert.equal(await springTrap(visitor("198.51.100.8"), down), null);
});

const KEY = "k".repeat(64);
const CLAUDE_SEARCHBOT = "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Claude-SearchBot/1.0; +Claude-SearchBot@anthropic.com)";

test("the API hears the visitor's user agent beside the internal key and its fetch metadata, so it never bans a good bot or a browser", async () => {
  const { calls, options } = stubApi(() => false);
  const headers = visitor("216.73.216.40", { "user-agent": CLAUDE_SEARCHBOT, "sec-fetch-mode": "navigate", "sec-fetch-user": "?1", "sec-fetch-dest": "document" });
  assert.equal(await springTrap(headers, { ...options, key: KEY }), null);
  assert.deepEqual(calls[0].headers, {
    "x-forwarded-for": "216.73.216.40", "x-close-knit-visitor-sec-fetch-mode": "navigate",
    "x-close-knit-visitor-sec-fetch-user": "?1", "x-close-knit-visitor-sec-fetch-dest": "document",
    "x-close-knit-internal": KEY, "x-close-knit-agent": CLAUDE_SEARCHBOT,
  });
});

test("a ban is asked again within 30 s, so turning the flag on lifts it everywhere", async () => {
  let now = 0;
  let banning = true;
  const { calls, options } = stubApi(() => banning, () => now);
  assert.equal(await trapBanned(visitor("203.0.113.5"), options), 86400);
  now += 10_000;
  assert.equal(await trapBanned(visitor("203.0.113.5"), options), 86390, "the ban kept counts down");
  banning = false;
  now += 21_000;
  assert.equal(await trapBanned(visitor("203.0.113.5"), options), null);
  assert.equal(calls.length, 2);
});

test("an unreachable API costs one check per visitor every few seconds, not one per request", async () => {
  let now = 0;
  let asked = 0;
  const down = { ...stubApi(() => false, () => now).options, fetch: (async () => { asked += 1; throw new Error("timeout"); }) as typeof fetch };
  assert.equal(await trapBanned(visitor("203.0.113.5"), down), null);
  assert.equal(await trapBanned(visitor("203.0.113.5"), down), null);
  assert.equal(asked, 1);
  now += 6_000;
  assert.equal(await trapBanned(visitor("203.0.113.5"), down), null);
  assert.equal(asked, 2);
});

test("each answer is kept per address and user agent, as the API bans an IPv4 address", async () => {
  const { calls, options } = stubApi((_, method) => method === "POST");
  assert.equal(await springTrap(visitor("203.0.113.5", { "user-agent": "curl/8.4.0" }), options), 86400);
  assert.equal(await trapBanned(visitor("203.0.113.5", { "user-agent": "Mozilla/5.0 Chrome/130.0" }), options), null);
  assert.equal(calls.length, 2, "the browser beside it is asked about on its own");
});

test("no visitor address or no API: nothing is asked and no one is banned", async () => {
  const { calls, options } = stubApi(() => true);
  assert.equal(await springTrap(new Headers(), options), null, "the web server's own address is never sent");
  assert.equal(await trapBanned(new Headers(), options), null);
  assert.equal(await springTrap(visitor("203.0.113.5"), { ...options, base: null }), null);
  assert.equal(calls.length, 0);
});

test("the trap path and its hidden link", () => {
  assert.ok(isTrapPath(TRAP_PATH) && isTrapPath(`${TRAP_PATH}/2`));
  assert.ok(!isTrapPath("/") && !isTrapPath(`${TRAP_PATH}x`) && !isTrapPath("/area/lsoa/E01000001"));
  const html = renderToStaticMarkup(createElement(CrawlerTrapLink));
  assert.match(html, new RegExp(`^<a href="${TRAP_PATH}" hidden="" aria-hidden="true" tabindex="-1" rel="nofollow">`));
  const layout = readFileSync(new URL("../src/app/layout.tsx", import.meta.url), "utf8");
  assert.match(layout, /<CrawlerTrapLink \/>/, "every page links it");
  const proxy = readFileSync(new URL("../src/proxy.ts", import.meta.url), "utf8");
  assert.match(proxy, /springTrap\(/);
  assert.match(proxy, /trapBanned\(/);
});

test("robots.txt disallows the trap in every group that does not already disallow everything", async () => {
  const { robotsRules } = await import("../src/lib/seo");
  for (const [indexable, aiTraining, seo] of [[true, false, false], [true, true, true], [false, false, false]]) {
    const { rules } = robotsRules("https://getcloseknit.com", indexable, aiTraining, seo);
    for (const rule of rules) {
      const disallow = Array.isArray(rule.disallow) ? rule.disallow : [rule.disallow];
      assert.ok(disallow.includes("/") || disallow.includes(TRAP_PATH), `${String(rule.userAgent)}: ${disallow.join(" ")}`);
    }
  }
});
