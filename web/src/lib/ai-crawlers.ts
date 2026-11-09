/**
 * Who may copy the public site for AI training (flag CLOSE_KNIT_AI_TRAINING_CRAWL, FLAGS.md): robots.txt names them
 * (lib/seo.ts › robotsRules) and the proxy refuses the ones that ignore it (src/proxy.ts). No imports: the proxy
 * loads it on every request.
 */

/**
 * Whether search engines may list the site: only with CLOSE_KNIT_ACCESS=public set explicitly for the web
 * container (deploy/docker-compose.yml passes it, default private). Unset (local, tests) stays noindex.
 */
export function searchIndexable(access: string | undefined = process.env.CLOSE_KNIT_ACCESS): boolean {
  return access?.trim() === "public";
}

/**
 * Crawlers that collect pages to train AI models or to sell as datasets, not to answer a search or an assistant's
 * live question (OAI-SearchBot, ChatGPT-User, Claude-SearchBot, Claude-User, PerplexityBot, Applebot stay in;
 * REFUSED_SEARCH_CRAWLERS below are search crawlers kept out all the same). They bring no visitors and ran into the per-address budget all day (~76,000 fetches in 35 h, ClaudeBot
 * 65% refused). Picked from the community list github.com/ai-robots-txt/ai.robots.txt (MIT): its training crawlers,
 * AI data scrapers and dataset sellers; its assistants, agents, coding agents and AI search crawlers stay in.
 */
export const AI_TRAINING_CRAWLERS: readonly string[] = [
  // Model makers' training crawlers and opt-out tokens.
  "GPTBot", "ClaudeBot", "anthropic-ai", "Claude-Web", "CCBot", "Google-Extended", "GoogleOther", "GoogleOther-Image",
  "GoogleOther-Video", "Applebot-Extended", "Amazonbot", "Meta-ExternalAgent", "FacebookBot", "TikTokSpider",
  "AI2Bot", "Ai2Bot-Dolma", "cohere-training-data-crawler", "MistralAI-Training", "DeepSeekBot", "ERNIEBot", "Hunyuan",
  "QwenBot", "KimiBot", "MoonshotBot", "PanguBot", "ChatGLM-Spider", "YiBot", "xAI-Grok", "YandexAdditional",
  "YandexAdditionalBot", "Reflectionbot", "ElevenlabsCrawler", "Timpibot", "ICC-Crawler", "SBIntuitionsBot", "Cotoyogi",
  "YouBot",
  // Datasets and scraping for sale.
  "Diffbot", "ApifyBot", "ApifyWebsiteContentCrawler", "Brightbot", "Crawlspace", "Crawl4AI", "Scrapy", "img2dataset",
  "LAIONDownloader", "laion-huggingface-processor", "ImagesiftBot", "imageSpider", "Webzio-Extended", "omgili",
  "omgilibot", "VelenPublicWebCrawler", "Factset_spyderbot", "FriendlyCrawler", "ISSCyberRiskCrawler", "Kangaroo Bot",
  "WARDBot", "Awario", "Datenbank Crawler", "netEstate Imprint Crawler", "Echobot Bot", "Panscient", "aiHitBot",
  "MyCentralAIScraperBot", "NagetBot", "newsai", "CloudVertexBot",
];

const escaped = (name: string) => name.replace(/[.*+?^$()|[\]\\{}]/g, "\\$&");
// A whole product token: not inside a longer name (Claude-SearchBot is not ClaudeBot, omgilibot is not omgili).
const TRAINING_AGENT = new RegExp(`(?:^|[^a-z0-9-])(?:${AI_TRAINING_CRAWLERS.map(escaped).join("|")})(?![a-z0-9-])`, "i");

/** A request from one of AI_TRAINING_CRAWLERS, by its user agent's product token. */
export function trainingCrawler(userAgent: string | null | undefined): boolean {
  return !!userAgent && TRAINING_AGENT.test(userAgent);
}

/**
 * A page AI training crawlers are refused (403) while robots.txt keeps them out: the flag off on a public site, any
 * path but AI_TRAINING_ALLOW. robots.txt only asks; this stops the ones that ignore it but name themselves.
 */
export function trainingRefused(path: string, userAgent: string | null | undefined, indexable: boolean = searchIndexable(),
  aiTraining: boolean = aiTrainingCrawl()): boolean {
  if (!trainingReserved(indexable, aiTraining) || !trainingCrawler(userAgent)) return false;
  return !whoWeAre(path);
}

/** One of AI_TRAINING_ALLOW's pages: who we are, never a data page. */
function whoWeAre(path: string): boolean {
  return AI_TRAINING_ALLOW.some((page) => (page.endsWith("$") ? path === page.slice(0, -1) : path === page || path.startsWith(`${page}/`)));
}

/**
 * What AI training crawlers may still read with the flag off: who we are and how to reach the data (the home page,
 * About, the Guide, the Changelog, llms.txt), never the data pages. "/$" is the home page alone.
 */
export const AI_TRAINING_ALLOW: readonly string[] = ["/$", "/about", "/guide", "/changelog", "/llms.txt"];

/**
 * Flag CLOSE_KNIT_AI_TRAINING_CRAWL (FLAGS.md): "1" lets AI training crawlers in, "0" keeps them out; unset follows
 * the site like the API's flags (in on a private preview, out once public).
 */
export function aiTrainingCrawl(
  flag: string | undefined = process.env.CLOSE_KNIT_AI_TRAINING_CRAWL,
  access: string | undefined = process.env.CLOSE_KNIT_ACCESS,
): boolean {
  return crawlFlag(flag, access);
}

/** "1" lets them in, "0" keeps them out; unset follows the site like the API's flags (in on a private preview). */
function crawlFlag(flag: string | undefined, access: string | undefined): boolean {
  const value = flag?.trim();
  if (value === "1") return true;
  if (value === "0") return false;
  return access?.trim() === "private";
}

/**
 * Crawlers that copy whole sites into SEO databases sold by subscription or API (backlinks, rankings, site audits).
 * They bring no visitors: QlyzeBot and DataForSeoBot alone fetched ~92,000 pages in a day and a half. Bytespider is here
 * though it collects for training, not SEO: this is the list that refuses every page, and it had no reason to keep who we
 * are. It is not read as an SEO tool anywhere else (crawler_daily.py kinds it training).
 */
export const SEO_CRAWLERS: readonly string[] = [
  "QlyzeBot", "DataForSeoBot", "AhrefsBot", "AhrefsSiteAudit", "SemrushBot", "SiteAuditBot", "SplitSignalBot", "MJ12bot",
  "DotBot", "rogerbot", "BLEXBot", "SEOkicks", "serpstatbot", "Barkrowler", "Cocolyzebot", "MegaIndex.ru", "linkdexbot",
  "Screaming Frog SEO Spider", "SERankingBacklinksBot", "SERankingBot", "Bytespider",
];

const SEO_AGENT = new RegExp(`(?:^|[^a-z0-9-])(?:${SEO_CRAWLERS.map(escaped).join("|")})(?![a-z0-9-])`, "i");

/** A request from one of SEO_CRAWLERS, by its user agent's product token. */
export function seoCrawler(userAgent: string | null | undefined): boolean {
  return !!userAgent && SEO_AGENT.test(userAgent);
}

/** Flag CLOSE_KNIT_SEO_CRAWL (FLAGS.md): SEO data crawlers, read like CLOSE_KNIT_AI_TRAINING_CRAWL. */
export function seoCrawl(
  flag: string | undefined = process.env.CLOSE_KNIT_SEO_CRAWL,
  access: string | undefined = process.env.CLOSE_KNIT_ACCESS,
): boolean {
  return crawlFlag(flag, access);
}

/** An SEO data crawler refused (403) on a public site with CLOSE_KNIT_SEO_CRAWL off: every path (robots.txt is a file). */
export function seoRefused(userAgent: string | null | undefined, indexable: boolean = searchIndexable(),
  seo: boolean = seoCrawl()): boolean {
  return indexable && !seo && seoCrawler(userAgent);
}

/**
 * Search crawlers kept to who we are like AI training crawlers (AI_TRAINING_ALLOW), by the owner's call per crawler
 * (flag CLOSE_KNIT_REFUSED_SEARCH_CRAWL, FLAGS.md). Amzn-SearchBot took over Amazonbot's crawl in the hour Amazonbot
 * was refused (1 Nov 2026, 17:00 UTC): ~8,900 data pages a day from 432 addresses on Amazon's published list, for
 * answers (Alexa) that send no visitors.
 */
export const REFUSED_SEARCH_CRAWLERS: readonly string[] = ["Amzn-SearchBot"];

const REFUSED_SEARCH_AGENT = new RegExp(`(?:^|[^a-z0-9-])(?:${REFUSED_SEARCH_CRAWLERS.map(escaped).join("|")})(?![a-z0-9-])`, "i");

/** A request from one of REFUSED_SEARCH_CRAWLERS, by its user agent's product token. */
export function refusedSearchCrawler(userAgent: string | null | undefined): boolean {
  return !!userAgent && REFUSED_SEARCH_AGENT.test(userAgent);
}

/** Flag CLOSE_KNIT_REFUSED_SEARCH_CRAWL (FLAGS.md): REFUSED_SEARCH_CRAWLERS, read like CLOSE_KNIT_AI_TRAINING_CRAWL. */
export function refusedSearchCrawl(
  flag: string | undefined = process.env.CLOSE_KNIT_REFUSED_SEARCH_CRAWL,
  access: string | undefined = process.env.CLOSE_KNIT_ACCESS,
): boolean {
  return crawlFlag(flag, access);
}

/** A refused search crawler (403) on a public site with CLOSE_KNIT_REFUSED_SEARCH_CRAWL off: any path but AI_TRAINING_ALLOW. */
export function searchCrawlerRefused(path: string, userAgent: string | null | undefined, indexable: boolean = searchIndexable(),
  refusedSearch: boolean = refusedSearchCrawl()): boolean {
  return indexable && !refusedSearch && refusedSearchCrawler(userAgent) && !whoWeAre(path);
}

/**
 * The machine-readable "no AI training" signals a public site sends with the flag off, beside the robots.txt groups:
 * Cloudflare's Content Signals and the IETF AIPREF draft's Content-Usage (robots.txt lines and a response header),
 * and W3C TDMRep's text-and-data-mining reservation (the tdm-reservation header and /.well-known/tdmrep.json).
 * Search and answering a person's question (ai-input) stay allowed; only training is reserved.
 */
export const CONTENT_SIGNAL = "search=yes, ai-input=yes, ai-train=no";
export const CONTENT_USAGE = "train-ai=n";
export const TDMREP = [{ location: "/*", "tdm-reservation": 1 }];

/** Whether the site reserves AI training: public, with CLOSE_KNIT_AI_TRAINING_CRAWL off. */
export function trainingReserved(indexable: boolean = searchIndexable(), aiTraining: boolean = aiTrainingCrawl()): boolean {
  return indexable && !aiTraining;
}

/** Response headers for every page and API answer the proxy passes. */
export function optOutHeaders(reserved: boolean = trainingReserved()): Record<string, string> {
  return reserved ? { "Content-Usage": CONTENT_USAGE, "tdm-reservation": "1" } : {};
}
