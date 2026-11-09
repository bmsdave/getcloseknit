import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import http, { type IncomingMessage, type ServerResponse } from "node:http";
import type { AddressInfo } from "node:net";
import test from "node:test";

import { robotsRules, robotsText, sitemapEntries, sitemapIndexXml } from "../src/lib/seo";

const ORIGIN = "https://getcloseknit.com";
const RELEASE = "rel-202610280650-prices-england";

/** robots.txt's verdict for a path in one group: the longest matching rule wins, Allow on a tie (RFC 9309). */
function allowed(rule: { allow?: string | string[]; disallow?: string | string[] }, path: string): boolean {
  const list = (value: string | string[] | undefined) => (value === undefined ? [] : Array.isArray(value) ? value : [value]);
  const matches = (pattern: string) => {
    const anchored = pattern.endsWith("$");
    const body = anchored ? pattern.slice(0, -1) : pattern;
    const regex = new RegExp(`^${body.split("*").map((part) => part.replace(/[.+?^${}()|[\]\\]/g, "\\$&")).join(".*")}${anchored ? "$" : ""}`);
    return regex.test(path);
  };
  const best = (patterns: string[]) => Math.max(-1, ...patterns.filter(matches).map((pattern) => pattern.length));
  return best(list(rule.allow)) >= best(list(rule.disallow));
}

const NEEDED = ["/area/lsoa/E01000001", "/area/lad/E09000001", "/school/100001", "/schools", "/postcode/N5-1AA",
  "/postcode/N5-1AA/homes", "/sector/n5-1", "/property/100023336956", "/rankings/safest", "/compare/camden-vs-islington",
  "/guide", "/guide/how-scores-work", "/llms.txt", "/sitemap-index.xml"];

test("robots.txt: the groups search engines and assistants read never disallow a page they need", () => {
  for (const [aiTraining, seo] of [[false, false], [true, true]]) {
    const { rules } = robotsRules(ORIGIN, true, aiTraining, seo);
    const good = rules.filter((rule) => !(Array.isArray(rule.disallow) && rule.disallow.includes("/")));
    assert.equal(good.length, 2, "everyone (*) and the assistant fetchers");
    for (const rule of good) for (const path of NEEDED) assert.ok(allowed(rule, path), `${String(rule.userAgent)}: ${path}`);
  }
});

test("robots.txt names the sitemap index for every group: one Sitemap line outside the groups", () => {
  const text = robotsText(ORIGIN, true, false, false);
  assert.equal(text.match(/^Sitemap: /gm)?.length, 1);
  assert.match(text, /\n\nSitemap: https:\/\/getcloseknit\.com\/sitemap-index\.xml\n$/, "after the last group, so no group owns it");
});

test("sitemaps: data pages carry their release's day, changelog entries their own date, the index each shard's", () => {
  const entries = sitemapEntries(ORIGIN, ["/area/lsoa/E01000001", "/changelog/v1-2", "/guide", "/property/1"], RELEASE,
    { "/changelog/v1-2": "2026-10-20" });
  assert.deepEqual(entries, [
    { url: `${ORIGIN}/area/lsoa/E01000001`, lastModified: "2026-10-28" },
    { url: `${ORIGIN}/changelog/v1-2`, lastModified: "2026-10-20" },
    { url: `${ORIGIN}/guide` },
    { url: `${ORIGIN}/property/1`, lastModified: "2026-10-28" },
  ]);
  const index = sitemapIndexXml([`${ORIGIN}/sitemap.xml`, `${ORIGIN}/area/sitemap/1.xml`], "2026-10-28");
  assert.equal(index.match(/<lastmod>2026-10-28<\/lastmod>/g)?.length, 2);
  assert.ok(!sitemapIndexXml([`${ORIGIN}/sitemap.xml`]).includes("<lastmod>"), "no release known: no date made up");
  const route = readFileSync(new URL("../src/app/sitemap-index.xml/route.ts", import.meta.url), "utf8");
  assert.match(route, /releaseDate\(/, "the index route dates its shards");
  const main = readFileSync(new URL("../src/app/sitemap.ts", import.meta.url), "utf8");
  assert.match(main, /entry\.date/, "the main sitemap dates the changelog entries");
});

type Listener = (req: IncomingMessage, res: ServerResponse) => void;
// @ts-expect-error: a plain .mjs script (the container runs it without a build)
const load = async () => (await import("../scripts/warm-start.mjs")) as { cacheableForCrawlers(listener: Listener): Listener };

async function serve(listener: Listener, requests: { path: string; headers?: Record<string, string> }[]) {
  const { cacheableForCrawlers } = await load();
  const server = http.createServer(cacheableForCrawlers(listener));
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address() as AddressInfo;
  try {
    const answers = [];
    for (const { path, headers } of requests) {
      const response = await fetch(`http://127.0.0.1:${port}${path}`, { headers });
      answers.push({ status: response.status, body: await response.text(), headers: response.headers });
    }
    return answers;
  } finally {
    server.close();
  }
}

const GOOGLEBOT = "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)";
const PAGE: Listener = (req, res) => {
  res.statusCode = req.url === "/missing" ? 404 : 200;
  res.setHeader("Content-Type", "text/html; charset=utf-8");
  res.setHeader("Cache-Control", "private, no-cache, no-store, max-age=0, must-revalidate");
  res.write("<html><body>");
  res.end("Camden</body></html>");
};

test("a crawler's page gets an ETag and a cacheable Cache-Control, and a recrawl of an unchanged page a 304", async () => {
  const [first, again, other] = await serve(PAGE, [{ path: "/area/x", headers: { "user-agent": GOOGLEBOT } }, { path: "/area/x" }, { path: "/area/x" }]);
  assert.equal(first.status, 200);
  assert.equal(first.body, "<html><body>Camden</body></html>");
  const etag = first.headers.get("etag");
  assert.match(etag ?? "", /^"[A-Za-z0-9_-]{22}"$/);
  assert.equal(first.headers.get("cache-control"), "public, max-age=3600");
  assert.equal(first.headers.get("vary"), "User-Agent");
  const [recrawl] = await serve(PAGE, [{ path: "/area/x", headers: { "user-agent": GOOGLEBOT, "if-none-match": etag! } }]);
  assert.equal(recrawl.status, 304);
  assert.equal(recrawl.body, "");
  assert.equal(recrawl.headers.get("etag"), etag);
  for (const person of [again, other]) {
    assert.equal(person.headers.get("etag"), null, "a person's page is left as Next sent it");
    assert.equal(person.headers.get("cache-control"), "private, no-cache, no-store, max-age=0, must-revalidate");
  }
});

test("a phone whose model reads like a bot keeps a person's page, and Next's own Vary is kept", async () => {
  const cubot = "Mozilla/5.0 (Linux; Android 9; CUBOT X30) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Mobile Safari/537.36";
  const varied: Listener = (req, res) => {
    res.setHeader("Vary", "rsc, next-router-state-tree");
    PAGE(req, res);
  };
  const [phone, crawler] = await serve(varied, [{ path: "/area/x", headers: { "user-agent": cubot } }, { path: "/area/x", headers: { "user-agent": GOOGLEBOT } }]);
  assert.equal(phone.headers.get("etag"), null);
  assert.equal(phone.headers.get("cache-control"), "private, no-cache, no-store, max-age=0, must-revalidate");
  assert.equal(crawler.headers.get("vary"), "rsc, next-router-state-tree, User-Agent");
});

test("only a crawler's successful GET of a page is touched: errors, API answers and other methods pass as they are", async () => {
  const answers = await serve(PAGE, [
    { path: "/missing", headers: { "user-agent": GOOGLEBOT } },
    { path: "/api/v1/metrics", headers: { "user-agent": GOOGLEBOT } },
  ]);
  for (const answer of answers) assert.equal(answer.headers.get("etag"), null);
  assert.equal(answers[0].status, 404);
});
