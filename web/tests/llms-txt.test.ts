import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { TRAP_PATH } from "../src/lib/crawler-trap";
import { GUIDE_SLUGS, guidePath } from "../src/lib/guide-slugs";
import { firstSentence, llmsTxt } from "../src/lib/llms-txt";
import { AI_TRAINING_ALLOW, AI_TRAINING_CRAWLERS, aiTrainingCrawl, ASSISTANT_FETCHERS, robotsRules, searchIndexable } from "../src/lib/seo";
import { TOOLS } from "../src/lib/tools";

const origin = "https://getcloseknit.com";
const guides = GUIDE_SLUGS.map((slug) => ({ path: guidePath(slug), title: `Title ${slug}` }));

test("llms.txt follows llmstxt.org: H1, blockquote summary, H2 sections of Markdown links", () => {
  const text = llmsTxt({ origin, guides, hasApi: true });
  const lines = text.split("\n");
  assert.match(lines[0], /^# \S/, "starts with an H1");
  assert.equal(lines.filter((line) => line.startsWith("# ")).length, 1, "one H1");
  assert.match(lines[2], /^> \S/, "a blockquote summary after the title");
  assert.ok(lines.filter((line) => line.startsWith("## ")).length >= 5, "H2 sections");
  const links = [...text.matchAll(/^- \[([^\]]+)\]\(([^)\s]+)\)(?:: .+)?$/gm)];
  assert.ok(links.length >= 40, `many links (${links.length})`);
  for (const [, name, url] of links) {
    assert.ok(name.trim(), "every link is named");
    assert.ok(url.startsWith(`${origin}/`), `absolute on the public origin: ${url}`);
  }
  const urls = new Set(links.map(([, , url]) => url));
  for (const path of ["/", "/guide", "/guide/glossary", "/tools", "/rankings", "/area/london", "/area/lad/E09000001", "/agents",
    "/privacy", "/terms", "/about", "/schools", "/rankings/top-secondary-progress-8", ...guides.map((guide) => guide.path), ...TOOLS.map((tool) => `/tools/${tool.slug}`)]) {
    assert.ok(urls.has(`${origin}${path}`), `links ${path}`);
  }
  assert.ok(!/\]\(https?:\/\/(localhost|127\.0\.0\.1)/.test(text), "no local address");
});

test("llms.txt without the evidence API leaves out the API conduct and optional sections", () => {
  const text = llmsTxt({ origin, guides, hasApi: false });
  assert.ok(!text.includes("## Conduct"));
  assert.ok(!text.includes("## Optional"));
  assert.ok(text.includes(`[AI agents](${origin}/agents)`));
  // Pages that only redirect now (v3 Fix 16/17) are not listed.
  for (const gone of ["/claude", "/explore", "/glossary)"]) assert.ok(!text.includes(`${origin}${gone}`), gone);
});

test("llms.txt names every page type with today's paths, the MCP connector in its summary, and how to cite", () => {
  const text = llmsTxt({ origin, guides, hasApi: true });
  assert.ok(!text.includes("borough}"), "area pages are /area/lad/, not the old /area/borough/");
  assert.match(text, /\/area\/\{lsoa\|msoa\|lad\}\/\{GSS code\}/);
  for (const type of ["/area/england", "/area/london", "/pack", "/places", "/sector/{SECTOR}", "/postcode/{POSTCODE}", "/property/{uprn}",
    "/school/{urn}", "/compare/{area}-vs-{area}", "/rankings/{slug}", "/guide/{slug}"]) {
    assert.ok(text.includes(type), `page type ${type}`);
  }
  const summary = text.split("\n").filter((line) => line.startsWith("> ")).join(" ");
  assert.ok(summary.includes(`${origin}/mcp`), "the MCP connector is in the summary");
  assert.match(summary, /England, London in depth/);
  assert.match(text, /^Citing: when you use a figure, link the Close Knit page it came from/m);
  assert.ok(!/London areas ranked by one figure\)?$/m.test(text), "Rankings scope says where ranks come from outside London");
});

test("llms.txt lists the MCP tools by name and first sentence, only when the API answered", () => {
  const mcpTools = [
    { name: "get_area_overview", description: "One area's evidence in one call. Pass an area id from search_areas." },
    { name: "search_places", description: "Resolve a place name\nto coordinates" },
  ];
  const text = llmsTxt({ origin, guides, hasApi: true, mcpTools });
  assert.match(text, /^## MCP tools$/m);
  assert.ok(text.includes(`POST ${origin}/api/v2/tools/{name}`));
  assert.match(text, /^- get_area_overview: One area's evidence in one call\.$/m, "usage notes after the first sentence left out");
  assert.match(text, /^- search_places: Resolve a place name to coordinates$/m);
  assert.equal(firstSentence("Rank areas, e.g. by crime. More."), "Rank areas, e.g. by crime.");
  assert.ok(!llmsTxt({ origin, guides, hasApi: true }).includes("## MCP tools"), "no API answer, no section");
  const route = readFileSync(new URL("../src/app/llms.txt/route.ts", import.meta.url), "utf8");
  assert.match(route, /from "@\/lib\/mcp-tools"/, "llms.txt and /agents read one tool list");
  const tools = readFileSync(new URL("../src/lib/mcp-tools.ts", import.meta.url), "utf8");
  assert.match(tools, /fetchApi<[^>]+>\("\/api\/v2\/tools"/, "the list comes from the API's tool index, never a copy");
});

test("the API keeps no copy of llms.txt: the site's is the one agents read", () => {
  const discovery = readFileSync(new URL("../../api/area_api/discovery.py", import.meta.url), "utf8");
  assert.ok(!discovery.includes('"/llms.txt"'));
});

test("the route builds llms.txt from every guide article's title", () => {
  const route = readFileSync(new URL("../src/app/llms.txt/route.ts", import.meta.url), "utf8");
  assert.match(route, /GUIDE_ARTICLES\[slug\]\.title/);
  assert.match(route, /llmsTxt\(/);
});

test("only CLOSE_KNIT_ACCESS=public is indexable; robots.txt names the sitemap index only then", () => {
  assert.equal(searchIndexable("public"), true);
  assert.equal(searchIndexable(" public\n"), true);
  for (const access of [undefined, "", "private", "PUBLIC-ish"]) assert.equal(searchIndexable(access), false, String(access));
  const open = robotsRules(origin, true, true, true, true);
  assert.equal(open.sitemap, `${origin}/sitemap-index.xml`);
  assert.equal(open.rules.length, 2, "everyone, then the assistant fetchers");
  assert.deepEqual(open.rules[0].disallow, ["/api/", "/mcp", "/?", "/go/", TRAP_PATH], "crawl traps: map states on / and click-outs; the crawler trap");
  const closed = robotsRules(origin, false, false);
  assert.equal(closed.sitemap, undefined);
  assert.equal(closed.rules.length, 2, "a private site has no AI training group: every page stays crawlable");
  assert.deepEqual(closed.rules[0].disallow, ["/api/", "/mcp", TRAP_PATH]);
  assert.equal(closed.rules[0].allow, "/", "pages stay crawlable so the noindex is seen");
});

test("a public site keeps AI training crawlers off the data pages unless CLOSE_KNIT_AI_TRAINING_CRAWL=1; search and assistant bots stay in", () => {
  assert.equal(aiTrainingCrawl(undefined, "public"), false);
  assert.equal(aiTrainingCrawl("", "public"), false);
  assert.equal(aiTrainingCrawl(undefined, "private"), true);
  assert.equal(aiTrainingCrawl("1", "public"), true);
  assert.equal(aiTrainingCrawl("0", "private"), false);
  const { rules } = robotsRules(origin, true, false, true, true);
  assert.equal(rules.length, 3);
  assert.deepEqual(rules[2], { userAgent: [...AI_TRAINING_CRAWLERS], allow: [...AI_TRAINING_ALLOW], disallow: ["/"] });
  for (const page of ["/$", "/about", "/guide", "/llms.txt"]) assert.ok(AI_TRAINING_ALLOW.includes(page), `${page}: who we are stays readable`);
  for (const data of ["/area", "/sector", "/postcode", "/property", "/school", "/agents", "/rankings"]) {
    assert.ok(!AI_TRAINING_ALLOW.some((page) => !page.endsWith("$") && data.startsWith(page)), `${data} stays out`);
  }
  for (const bot of ["GPTBot", "ClaudeBot", "CCBot", "Google-Extended"]) assert.ok(AI_TRAINING_CRAWLERS.includes(bot), bot);
  for (const bot of ["OAI-SearchBot", "ChatGPT-User", "Claude-SearchBot", "Claude-User", "PerplexityBot", "Googlebot", "bingbot"]) {
    assert.ok(!AI_TRAINING_CRAWLERS.includes(bot), `${bot} stays in`);
  }
});

test("assistant fetchers read the pages, the map links and the /api/v1/ JSON that llms.txt and the tools hand out", () => {
  for (const indexable of [true, false]) {
    for (const aiTraining of [true, false]) {
      const { rules } = robotsRules(origin, indexable, aiTraining);
      const group = rules.find((rule) => Array.isArray(rule.userAgent) && rule.userAgent.includes("Claude-User"));
      assert.ok(group, "a group of their own: a named group replaces *");
      assert.deepEqual(group.userAgent, ["ChatGPT-User", "Claude-User", "Perplexity-User"]);
      assert.deepEqual(group.allow, ["/", "/api/v1/"], "the longer /api/v1/ allow wins over /api/");
      assert.deepEqual(group.disallow, ["/api/", "/mcp", "/go/", TRAP_PATH], "never the MCP endpoint, the rest of the API, a click-out or the crawler trap; map states stay: one URL a person asked about");
    }
  }
  for (const bot of ASSISTANT_FETCHERS) assert.ok(!AI_TRAINING_CRAWLERS.includes(bot), `${bot} is not a training crawler`);
  const { rules } = robotsRules(origin, true, false);
  assert.deepEqual(rules[0].disallow, ["/api/", "/mcp", "/?", "/go/", TRAP_PATH], "everyone else keeps the * rules");
});

test("Caddy sends the noindex header only for a private site", () => {
  const caddyfile = readFileSync(new URL("../../deploy/Caddyfile", import.meta.url), "utf8");
  const privateAccess = readFileSync(new URL("../../deploy/access-private.caddy", import.meta.url), "utf8");
  const publicAccess = readFileSync(new URL("../../deploy/access-public.caddy", import.meta.url), "utf8");
  // The server's own name (private sites) is never indexed; the public domain's blocks never send it.
  const sitesStart = caddyfile.indexOf("{$CLOSE_KNIT_SITES_HOST");
  const sitesBlock = caddyfile.slice(sitesStart, caddyfile.indexOf("\n}\n", sitesStart));
  assert.match(sitesBlock, /^\s*header X-Robots-Tag "noindex, nofollow"$/m);
  assert.ok(!/^\s*header X-Robots-Tag/m.test(caddyfile.replace(sitesBlock, "")));
  assert.ok(!/^\s*header X-Robots-Tag/m.test(publicAccess));
  assert.match(privateAccess, /^header X-Robots-Tag "noindex, nofollow"$/m);
  const compose = readFileSync(new URL("../../deploy/docker-compose.yml", import.meta.url), "utf8");
  assert.match(compose, /CLOSE_KNIT_ACCESS: \$\{CLOSE_KNIT_ACCESS:-private\}/, "the web container defaults stricter than Caddy: unset means noindex");
});
