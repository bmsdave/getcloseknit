/**
 * Search and AI crawlers by user agent, and the assistants that fetch a page for one person's question (ChatGPT-User,
 * Claude-User, Perplexity-User…). A page whose evidence did not answer (the API's per-viewer rate limit refused a
 * fast crawl, or it was down) must not reach them as a 200 with "This area didn't load" and a noindex: they would
 * index or quote the error, or drop the page. They get a 503 with Retry-After instead (components/unavailable-page.tsx,
 * scripts/warm-start.mjs), which says "temporary, come back" and slows their crawl. People keep the page with Try
 * again.
 */
const CRAWLER = new RegExp([
  // Search engines.
  "googlebot", "google-inspectiontool", "googleother", "google-cloudvertexbot", "adsbot-google", "mediapartners-google",
  "storebot-google", "bingbot", "bingpreview", "msnbot", "duckduckbot", "yandex", "baiduspider", "applebot", "slurp",
  "petalbot", "seznambot", "qwantbot", "ecosia",
  // AI search, assistants fetching for a user, and training crawlers (robots.txt says which may read what).
  "gptbot", "oai-searchbot", "chatgpt-user", "claudebot", "claude-searchbot", "claude-user", "claude-web", "anthropic-ai",
  "perplexitybot", "perplexity-user", "duckassistbot", "mistralai-user", "meta-externalagent", "meta-externalfetcher",
  "amazonbot", "youbot", "cohere-ai", "ccbot",
  // Link previews.
  "facebookexternalhit", "linkedinbot", "twitterbot", "slackbot",
].join("|"), "i");

/**
 * Any other bot, as deploy/tools/crawler_daily.py counts them and the API's limiter names them (ratelimit.py bot_name):
 * a whole product token ending in "bot" or holding crawl, spider or slurp. QlyzeBot and DataForSeoBot, not named above,
 * got the 200 "didn't load" page. A phone's model is no bot (Android user agents carry it: "CUBOT X30").
 */
const BOT_TOKEN = /(?:^|[^a-z0-9_.-])([a-z0-9_.-]*?(?:bot(?![a-z])|crawl|spider|slurp)[a-z0-9_.-]*)/gi;
const NOT_BOTS = new Set(["cubot"]);

function namesBot(userAgent: string): boolean {
  return [...userAgent.matchAll(BOT_TOKEN)].some((match) => !NOT_BOTS.has(match[1].toLowerCase().split(/[_.-]/)[0]));
}

export function isCrawler(userAgent: string | null | undefined): boolean {
  return !!userAgent && (CRAWLER.test(userAgent) || namesBot(userAgent));
}

/**
 * Called by RetryLater, if set: scripts/warm-start.mjs sets it to mark the response of the request it is thrown in,
 * which then goes out as a 503 with Retry-After instead of Next's 500 (a page cannot set its own status).
 */
const RETRY_LATER_MARK = Symbol.for("close-knit.retry-later");

/** Thrown for a crawler instead of rendering a page that did not load: a 503 with Retry-After (see RETRY_LATER_MARK). */
export class RetryLater extends Error {
  constructor(status: number, what: string) {
    super(`${what} did not load (API ${status}): retry later`);
    this.name = "RetryLater";
    (globalThis as { [RETRY_LATER_MARK]?: () => void })[RETRY_LATER_MARK]?.();
  }
}

/**
 * Called by markUnavailable, if set: scripts/warm-start.mjs sets it to send the response of the request it is called in
 * with X-Close-Knit-Unavailable: 1 (other pages 0), which deploy/tools/crawler_daily.py counts as a shell.
 */
const UNAVAILABLE_MARK = Symbol.for("close-knit.unavailable");

/** Marks this request's page as one whose evidence did not load: the "didn't load" page, not the page itself. */
export function markUnavailable(): void {
  (globalThis as { [UNAVAILABLE_MARK]?: () => void })[UNAVAILABLE_MARK]?.();
}
