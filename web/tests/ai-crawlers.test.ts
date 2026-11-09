import assert from "node:assert/strict";
import test from "node:test";

import { optOutHeaders, refusedSearchCrawl, refusedSearchCrawler, searchCrawlerRefused, seoCrawl, seoCrawler, seoRefused, TDMREP,
  trainingCrawler, trainingRefused, trainingReserved } from "../src/lib/ai-crawlers";

// User agents as the crawlers send them (their own docs and our Caddy log).
const TRAINING = [
  "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; GPTBot/1.1; +https://openai.com/gptbot)",
  "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; ClaudeBot/1.0; +claudebot@anthropic.com)",
  "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Amazonbot/0.1; +https://developer.amazon.com/support/amazonbot) Chrome/119.0.6045.214 Safari/537.36",
  "Mozilla/5.0 (compatible; ElevenlabsCrawler/1.0; +https://elevenlabs.io/docs/bots)",
  "CCBot/2.0 (https://commoncrawl.org/faq/)",
  "meta-externalagent/1.1 (+https://developers.facebook.com/docs/sharing/webmasters/crawler)",
  "Scrapy/2.11.2 (+https://scrapy.org)",
];
// Search engines, assistants fetching for a person, MCP registries, SEO tools and browsers stay in.
const OTHERS = [
  "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; OAI-SearchBot/1.0; +https://openai.com/searchbot)",
  "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; ChatGPT-User/1.0; +https://openai.com/bot",
  "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Claude-SearchBot/1.0; +Claude-SearchBot@anthropic.com)",
  "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Claude-User/1.0; +Claude-User@anthropic.com)",
  "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; PerplexityBot/1.0; +https://perplexity.ai/perplexitybot)",
  "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
  "Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)",
  "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.10 Safari/605.1.15 (Applebot/0.1; +http://www.apple.com/go/applebot)",
  "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
  "Mozilla/5.0 (compatible; Baiduspider/2.0; +http://www.baidu.com/search/spider.html)",
  "mcpbeat/0.1 (+https://mcpbeat.com/bot/; liveness check)",
  "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36",
  "",
];

test("training crawlers are told apart from search engines, assistants' fetchers and browsers by their own token", () => {
  for (const agent of TRAINING) assert.ok(trainingCrawler(agent), agent);
  for (const agent of OTHERS) assert.ok(!trainingCrawler(agent), agent || "(no user agent)");
  assert.ok(!trainingCrawler(null));
});

test("with the flag off a public site refuses training crawlers everything but who we are", () => {
  const gpt = TRAINING[0];
  for (const path of ["/area/lsoa/E01000001", "/postcode/N5-1AA", "/rankings/safest", "/api/areas", "/agents", "/aboutx"]) {
    assert.ok(trainingRefused(path, gpt, true, false), `${path} refused`);
  }
  for (const path of ["/", "/about", "/guide", "/guide/how-scores-work", "/changelog"]) {
    assert.ok(!trainingRefused(path, gpt, true, false), `${path} stays readable`);
  }
  assert.ok(!trainingRefused("/area/lsoa/E01000001", gpt, true, true), "CLOSE_KNIT_AI_TRAINING_CRAWL=1 lets them in");
  assert.ok(!trainingRefused("/area/lsoa/E01000001", gpt, false, false), "a private preview keeps its own login and noindex");
  assert.ok(!trainingRefused("/area/lsoa/E01000001", OTHERS[0], true, false), "a search bot is never refused");
});

test("robots.txt keeps Next's layout and adds the no-training signals to the groups that still read pages", async () => {
  const { robotsText } = await import("../src/lib/seo");
  const text = robotsText("https://getcloseknit.com", true, false);
  const groups = text.trim().split("\n\n");
  assert.ok(groups[0].startsWith("User-Agent: *\nAllow: /\nDisallow: /api/"), groups[0]);
  for (const group of groups.slice(0, 2)) {
    assert.ok(group.includes("Content-Signal: search=yes, ai-input=yes, ai-train=no"), group);
    assert.ok(group.includes("Content-Usage: train-ai=n"), group);
  }
  assert.ok(groups[2].startsWith("User-Agent: GPTBot\n") && groups[2].includes("Disallow: /"));
  assert.ok(!groups[2].includes("Content-Signal"), "a group kept out needs no signal");
  assert.equal(groups.at(-1), "Sitemap: https://getcloseknit.com/sitemap-index.xml");
  for (const [indexable, aiTraining] of [[false, false], [true, true]]) {
    assert.ok(!robotsText("https://getcloseknit.com", indexable, aiTraining).includes("Content-Signal"), `${indexable}/${aiTraining}`);
  }
});

test("the headers and tdmrep.json reserve training only while the site does", () => {
  assert.ok(trainingReserved(true, false));
  assert.ok(!trainingReserved(true, true) && !trainingReserved(false, false));
  assert.deepEqual(optOutHeaders(true), { "Content-Usage": "train-ai=n", "tdm-reservation": "1" });
  assert.deepEqual(optOutHeaders(false), {});
  assert.deepEqual(TDMREP, [{ location: "/*", "tdm-reservation": 1 }]);
});

test("SEO data crawlers are kept out of a public site unless CLOSE_KNIT_SEO_CRAWL=1", async () => {
  const seo = ["Mozilla/5.0 (compatible; QlyzeBot/1.0; +https://app.qlyze.io/bot)",
    "Mozilla/5.0 (compatible; DataForSeoBot/1.0; +https://dataforseo.com/dataforseo-bot)",
    "Mozilla/5.0 (compatible; AhrefsBot/7.0; +http://ahrefs.com/robot/)",
    "Mozilla/5.0 (compatible; SemrushBot/7~bl; +http://www.semrush.com/bot.html)",
    "Mozilla/5.0 (compatible; MJ12bot/v1.4.8; http://mj12bot.com/)",
    "Mozilla/5.0 (compatible; SERankingBacklinksBot/1.0; +https://seranking.com/backlinks-crawler)",
    "Mozilla/5.0 (Linux; Android 5.0) AppleWebKit/537.36 (KHTML, like Gecko) Mobile Safari/537.36 (compatible; Bytespider; spider-feedback@bytedance.com)"];
  for (const agent of seo) {
    assert.ok(seoCrawler(agent) && !trainingCrawler(agent), agent);
    assert.ok(seoRefused(agent, true, false), agent);
    assert.ok(!seoRefused(agent, true, true) && !seoRefused(agent, false, false), agent);
  }
  for (const agent of [...OTHERS, ...TRAINING]) assert.ok(!seoCrawler(agent), agent || "(no user agent)");
  assert.equal(seoCrawl(undefined, "public"), false);
  assert.equal(seoCrawl(undefined, "private"), true);
  assert.equal(seoCrawl("1", "public"), true);
  const { robotsRules } = await import("../src/lib/seo");
  const group = robotsRules("https://getcloseknit.com", true, false, false).rules.find((rule) => Array.isArray(rule.userAgent) && rule.userAgent.includes("QlyzeBot"));
  assert.deepEqual(group?.disallow, ["/"]);
  assert.ok(!robotsRules("https://getcloseknit.com", true, false, true).rules.some((rule) => Array.isArray(rule.userAgent) && rule.userAgent.includes("QlyzeBot")));
});

test("refused search crawlers keep who we are on a public site unless CLOSE_KNIT_REFUSED_SEARCH_CRAWL=1", async () => {
  // As it reached us from Amazon's published SearchBot addresses (Caddy log, 1-2 Nov 2026).
  const amazon = "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Amzn-SearchBot/0.1) Chrome/119.0.6045.214 Safari/537.36";
  assert.ok(refusedSearchCrawler(amazon) && !trainingCrawler(amazon) && !seoCrawler(amazon));
  for (const agent of [...OTHERS, ...TRAINING]) assert.ok(!refusedSearchCrawler(agent), agent || "(no user agent)");
  for (const path of ["/schools", "/agents/E1", "/area/lsoa/E01000001", "/postcode/E1%206AN"]) {
    assert.ok(searchCrawlerRefused(path, amazon, true, false), path);
    assert.ok(!searchCrawlerRefused(path, amazon, true, true), `${path}: the flag lets it in`);
    assert.ok(!searchCrawlerRefused(path, amazon, false, false), `${path}: a private site is noindex anyway`);
  }
  for (const path of ["/", "/about", "/guide/start", "/llms.txt"]) assert.ok(!searchCrawlerRefused(path, amazon, true, false), path);
  assert.equal(refusedSearchCrawl(undefined, "public"), false);
  assert.equal(refusedSearchCrawl(undefined, "private"), true);
  assert.equal(refusedSearchCrawl("1", "public"), true);
  const { robotsRules } = await import("../src/lib/seo");
  const group = robotsRules("https://getcloseknit.com", true, false, false, false).rules
    .find((rule) => Array.isArray(rule.userAgent) && rule.userAgent.includes("Amzn-SearchBot"));
  assert.deepEqual(group, { userAgent: ["Amzn-SearchBot"], allow: ["/$", "/about", "/guide", "/changelog", "/llms.txt"], disallow: ["/"] });
  assert.ok(!robotsRules("https://getcloseknit.com", true, false, false, true).rules
    .some((rule) => Array.isArray(rule.userAgent) && rule.userAgent.includes("Amzn-SearchBot")));
});
