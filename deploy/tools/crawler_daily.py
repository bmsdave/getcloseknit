#!/usr/bin/env python3
"""Count bot, assistant and crawler-trap requests per day from the Caddy access log, for the crawler_daily table
(migrations 145 and 149).

  python3 deploy/tools/crawler_daily.py [--log-dir DIR] [--days N | DAY ...]             CSV rows on stdout
  python3 deploy/tools/crawler_daily.py --traffic [--log-dir DIR] [--days N | DAY ...]   the same days, for traffic_hourly

One row per (day, bot, kind, target, status class) with its requests, bytes served, refusals (forbidden: 403 or 429),
503s (unavailable) and shells. kind: training (collecting pages to train a model), seo (an SEO tool's crawler), search
(a search engine's index), ai-search (an AI answer engine's index), assistant (a fetch for someone's live question:
ChatGPT-User, Claude-User, Perplexity-User), preview (a link preview), mcp-registry (an MCP directory checking the
server), other (any other bot, under the name its user agent gives), unnamed (a user agent that names no bot: bot is
browser or script) or spoofed-bots (a bot whose operator publishes its addresses, from outside them: bot is the name
it claims; api/area_api/crawler_ranges.py BOT_RANGES, read by path because -I keeps the api package out). Unnamed
visitors are counted only at the crawler trap (target trap, web/src/lib/crawler-trap.ts) and for 403s (a ban), never
their other pages. target is the kind of page, never its address. A shell is a data page answered 2xx that is the
"didn't load" page, not the page (is_shell). Our own requests are left out: the X-Close-Knit-Team: 1 header (Caddy's
JSON log keeps request headers) or a user agent starting ck-. Days are UTC; the default is yesterday. Run by
deploy/tools/crawler-daily.sh, which loads the rows.

--traffic counts every visitor, not only bots, for the traffic_hourly table (migration 154): one row per (hour,
audience, section, target) with its requests, outcomes and response times (count_traffic). An address is held in memory for the
run to tell a person from the rest, and never written.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import ipaddress
import json
import re
import runpy
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Iterator

# web/src/lib/ai-crawlers.ts AI_TRAINING_CRAWLERS and SEO_CRAWLERS (a test checks every name there is kinded so),
# and cohere-ai; each is its own bot. Bytespider is on the web's SEO list, the one that refuses a bot every page, but what
# it collects is training data, so it is kinded for what it is.
TRAINING = (
    "GPTBot", "ClaudeBot", "anthropic-ai", "Claude-Web", "CCBot", "Google-Extended", "GoogleOther", "GoogleOther-Image",
    "GoogleOther-Video", "Applebot-Extended", "Amazonbot", "Meta-ExternalAgent", "FacebookBot", "Bytespider", "TikTokSpider",
    "AI2Bot", "Ai2Bot-Dolma", "cohere-training-data-crawler", "cohere-ai", "MistralAI-Training", "DeepSeekBot", "ERNIEBot",
    "Hunyuan", "QwenBot", "KimiBot", "MoonshotBot", "PanguBot", "ChatGLM-Spider", "YiBot", "xAI-Grok", "YandexAdditional",
    "YandexAdditionalBot", "Reflectionbot", "ElevenlabsCrawler", "Timpibot", "ICC-Crawler", "SBIntuitionsBot", "Cotoyogi",
    "YouBot", "Diffbot", "ApifyBot", "ApifyWebsiteContentCrawler", "Brightbot", "Crawlspace", "Crawl4AI", "Scrapy",
    "img2dataset", "LAIONDownloader", "laion-huggingface-processor", "ImagesiftBot", "imageSpider", "Webzio-Extended",
    "omgili", "omgilibot", "VelenPublicWebCrawler", "Factset_spyderbot", "FriendlyCrawler", "ISSCyberRiskCrawler",
    "Kangaroo Bot", "WARDBot", "Awario", "Datenbank Crawler", "netEstate Imprint Crawler", "Echobot Bot", "Panscient",
    "aiHitBot", "MyCentralAIScraperBot", "NagetBot", "newsai", "CloudVertexBot",
)
SEO = (
    "QlyzeBot", "DataForSeoBot", "AhrefsBot", "AhrefsSiteAudit", "SemrushBot", "SiteAuditBot", "SplitSignalBot", "MJ12bot",
    "DotBot", "rogerbot", "BLEXBot", "SEOkicks", "serpstatbot", "Barkrowler", "Cocolyzebot", "MegaIndex.ru", "linkdexbot",
    "Screaming Frog SEO Spider", "SERankingBacklinksBot", "SERankingBot",
)


def _name(token: str) -> str:
    """A bot's name for the table: lowercase letters, digits and single dashes ("Factset_spyderbot" -> "factset-spyderbot")."""
    return re.sub(r"[^a-z0-9]+", "-", token.lower()).strip("-")[:40].strip("-")


# (regex inside a word boundary, bot, kind), first match wins: assistants, AI search and MCP registries before the
# training list (which holds Applebot-Extended, GoogleOther, YandexAdditional) before SEO, previews and search.
_NAMED: tuple[tuple[str, str, str], ...] = (
    ("chatgpt-user", "chatgpt-user", "assistant"),
    ("claude-user", "claude-user", "assistant"),
    ("perplexity-user", "perplexity-user", "assistant"),
    ("mistralai-user", "mistralai-user", "assistant"),
    ("duckassistbot", "duckassistbot", "assistant"),
    ("meta-externalfetcher", "meta-externalfetcher", "assistant"),
    ("gemini-deep-research|google-notebooklm", "gemini-user", "assistant"),
    ("oai-searchbot", "oai-searchbot", "ai-search"),
    ("claude-searchbot", "claude-searchbot", "ai-search"),
    ("perplexitybot", "perplexitybot", "ai-search"),
    ("amzn-searchbot", "amzn-searchbot", "ai-search"),
    ("meta-webindexer", "meta-webindexer", "ai-search"),
    ("smithery[a-z]*", "smithery", "mcp-registry"),
    ("glama[a-z]*", "glama", "mcp-registry"),
    ("pulsemcp[a-z]*", "pulsemcp", "mcp-registry"),
    ("mcpbeat", "mcpbeat", "mcp-registry"),
    (r"mcp\.so", "mcp-so", "mcp-registry"),
    (r"mcp-registry|modelcontextprotocol[a-z-]*", "mcp-registry", "mcp-registry"),
    *((re.escape(name), _name(name), "training") for name in TRAINING),
    *((re.escape(name), _name(name), "seo") for name in SEO),
    ("facebookexternalhit|facebookcatalog", "facebookexternalhit", "preview"),
    ("linkedinbot", "linkedinbot", "preview"),
    ("twitterbot", "twitterbot", "preview"),
    ("slackbot(?:-linkexpanding)?", "slackbot", "preview"),
    ("discordbot", "discordbot", "preview"),
    ("telegrambot", "telegrambot", "preview"),
    ("whatsapp", "whatsapp", "preview"),
    ("skypeuripreview", "skypeuripreview", "preview"),
    ("redditbot", "redditbot", "preview"),
    ("pinterest(?:bot)?", "pinterestbot", "preview"),
    ("embedly|iframely", "embed-service", "preview"),
    ("cardyb", "bluesky", "preview"),
    ("googlebot(?:-[a-z]+)?|google-inspectiontool", "googlebot", "search"),
    ("adsbot-google(?:-[a-z]+)?|mediapartners-google", "google-ads", "search"),
    ("storebot-google", "storebot-google", "search"),
    ("bingbot|bingpreview|msnbot(?:-[a-z]+)?|adidxbot", "bingbot", "search"),
    ("applebot", "applebot", "search"),
    ("duckduckbot(?:-[a-z0-9]+)?", "duckduckbot", "search"),
    ("yandex[a-z]*", "yandexbot", "search"),
    ("baiduspider(?:-[a-z]+)?", "baiduspider", "search"),
    ("petalbot", "petalbot", "search"),
    ("seznambot", "seznambot", "search"),
    ("qwant[a-z]*", "qwantbot", "search"),
    ("ecosia[a-z]*", "ecosiabot", "search"),
    ("yahoo! slurp|slurp", "yahoo-slurp", "search"),
    ("sogou web spider|sogou[a-z ]*spider", "sogou", "search"),
    ("yeti", "naver-yeti", "search"),
)
BOTS: tuple[tuple[re.Pattern[str], str, str], ...] = tuple(
    (re.compile(rf"(?:^|[^a-z0-9-])(?:{pattern})(?![a-z0-9-])", re.IGNORECASE), bot, kind) for pattern, bot, kind in _NAMED)
# Any other bot, as the API's limiter names one (api/area_api/ratelimit.py BOT_TOKEN, NOT_BOTS): a whole product
# token ending in "bot" or holding crawl, spider or slurp. A phone's model is no bot ("CUBOT X30").
BOT_TOKEN = re.compile(r"(?:^|[^a-z0-9_.-])([a-z0-9_.-]*?(?:bot(?![a-z])|crawl|spider|slurp)[a-z0-9_.-]*)",
                       re.IGNORECASE)
NOT_BOTS = frozenset({"cubot"})
TEAM_AGENT = re.compile(r"^ck-", re.IGNORECASE)
# (prefix or pattern, target), first match wins; anything else is "other".
TARGETS: tuple[tuple[re.Pattern[str], str], ...] = tuple((re.compile(pattern), target) for pattern, target in (
    (r"^/full-index(/|$)", "trap"),
    (r"^/$", "home"),
    (r"^/area/", "area"),
    (r"^/property/", "property"),
    (r"^/postcode/", "postcode"),
    (r"^/sector/", "sector"),
    (r"^/schools?(/|$)", "school"),
    (r"^/rankings(/|$)", "rankings"),
    (r"^/(compare|explore|brief)(/|$)", "tool-page"),
    (r"^/agents(/|$)", "agents"),
    (r"^/guide(/|$)", "guide"),
    (r"^/(about|changelog|privacy|terms|tools|civic)(/|$)", "info"),
    (r"^/llms(-full)?\.txt$", "llms-txt"),
    (r"^/robots\.txt$", "robots-txt"),
    (r"^/sitemap", "sitemap"),
    (r"^/(api/v\d+/)?openapi\.json$", "openapi"),
    (r"^/\.well-known/", "well-known"),
    (r"^/mcp(/|$)", "mcp"),
    (r"^/api/", "api"),
    (r"^/go/", "go"),
    (r"^/(_next|fonts|tiles|icons?)/|\.(png|jpe?g|webp|svg|ico|css|js|woff2?|pbf|pmtiles)$|^/(favicon|apple-touch-icon|manifest)",
     "asset"),
))
# Pages whose evidence can fail to load: one answered 2xx may be a shell, the "didn't load" page
# (web/src/components/unavailable-page.tsx), not the page itself.
DATA_PAGES = frozenset({"area", "property", "postcode", "sector", "school"})
# The web marks every HTML page: 1 for a shell, 0 for the page (web/scripts/warm-start.mjs).
SHELL_HEADER = "X-Close-Knit-Unavailable"
# A log line from before the mark: an HTML data page served in fewer bytes than this, by its encoding. Shells
# rendered 26-31 KB raw and 5.4-5.8 KB gzipped, alike for every kind of page; the smallest real pages on production
# were 65 KB raw (a sector) and 11.4 KB compressed (a postcode, 12.5 KB a sector), so no 20 KB cut fits both.
SHELL_BYTES = {"identity": 45_000, "compressed": 9_000}
# A refused bot: the web's 403 (src/proxy.ts) or the edge's 429 (deploy/crawler-refusals.caddy).
REFUSED = (403, 429)
HEADER_ROW = ("day", "bot", "kind", "target", "status_class", "requests", "bytes", "forbidden", "unavailable", "shells")


# The groups of traffic_hourly (migrations 154 and 155). Good bots bring people or answer them; a named bot of any other
# kind takes the pages and gives nothing back. MCP clients name no bot and may be real users, and MCP is the main
# interface, so they get their own success rate. unknown is only what the log cannot place (browser_group).
AUDIENCES = ("people", "mcp-clients", "good-bots", "bad-bots", "unknown")
GOOD_KINDS = frozenset({"search", "ai-search", "assistant", "preview", "mcp-registry"})
# web/src/lib/ai-crawlers.ts REFUSED_SEARCH_CRAWLERS (a test checks it): search bots, but refused like a training bot.
REFUSED_SEARCH = frozenset({"amzn-searchbot"})
# A script naming no bot that names itself a watcher: uptime monitors and MCP catalogues checking the server.
MONITOR_AGENT = re.compile(r"probe|monitor|sentinel|oracle|collector|audit|scanner|census|harvest|certif|trust|verify|"
                           r"registry|catalog|liveness|health|heartbeat|uptime|watch", re.IGNORECASE)
# Where an MCP client goes: the server and the files that describe it. A script anywhere else reads pages or probes.
MCP_TARGETS = frozenset({"mcp", "well-known", "openapi", "llms-txt"})
# A person's page sends this, cached assets or not. A browser that never does ran no script.
USAGE_BATCH = "/api/v1/usage"
# Of a person's pages at most this share is 404s; more is a scanner that happens to run scripts.
MAX_MISSES = 0.2
MS_LIMITS = (100, 300, 1000, 3000, 10_000)
GAVE_UP_SECONDS = 10
TRAFFIC_VALUES = ("requests", "ok", "shells", "failed", "refused", "not_found",
                  *(f"ms_{limit}" for limit in MS_LIMITS), "ms_over", "cache_hits")
# nginx answered from the page cache (X-Cache, deploy/edge-cache/nginx.conf): an old copy while a new one renders counts.
CACHE_HIT = frozenset({"HIT", "STALE", "UPDATING"})
TRAFFIC_HEADER = ("hour", "audience", "section", "target", *TRAFFIC_VALUES)
FIRST_MS = TRAFFIC_VALUES.index("ms_100")
PRIVATE_NETWORKS = tuple(ipaddress.ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
SPOOFED = "spoofed-bots"
RANGES_FILE = Path(__file__).resolve().parents[2] / "api" / "area_api" / "crawler_ranges.py"
PUBLISHED = {bot: tuple(ipaddress.ip_network(prefix) for prefix in ranges)
             for bot, ranges in runpy.run_path(str(RANGES_FILE))["BOT_RANGES"].items()}


def bot_of(agent: str) -> tuple[str, str] | None:
    """(bot, kind) for a bot's user agent; None for a browser, a script or our own requests."""
    if not agent or TEAM_AGENT.match(agent):
        return None
    found = next(((bot, kind) for pattern, bot, kind in BOTS if pattern.search(agent)), None)
    if found:
        return found
    for match in BOT_TOKEN.finditer(agent):
        token = match.group(1).lower()
        if re.split(r"[_.-]", token)[0] not in NOT_BOTS:
            name = _name(token)
            return (name if len(name) >= 2 else "other"), "other"
    return None


def visitor_of(agent: str) -> tuple[str, str] | None:
    """(bot, kind) for any visitor: a bot as bot_of names it, else browser or script (kind unnamed); None for ours."""
    if agent and TEAM_AGENT.match(agent):
        return None
    return bot_of(agent) or (("browser" if agent.lower().startswith("mozilla/") else "script"), "unnamed")


def target_of(uri: str) -> str:
    path = uri.split("?", 1)[0].split("#", 1)[0] or "/"
    return next((target for pattern, target in TARGETS if pattern.search(path)), "other")


def _header(headers: dict, name: str) -> str:
    values = headers.get(name) or []
    return values[0] if isinstance(values, list) and values and isinstance(values[0], str) else ""


def is_shell(headers: dict, size: int) -> bool:
    """A data page answered 2xx is a shell when the web marked it so; before the mark, when it is HTML smaller than
    its encoding's SHELL_BYTES."""
    marked = _header(headers, SHELL_HEADER).strip()
    if marked:
        return marked == "1"
    if not _header(headers, "Content-Type").startswith("text/html"):
        return False
    return size < SHELL_BYTES["compressed" if _header(headers, "Content-Encoding") else "identity"]


def count(lines: Iterable[str], days: set[date]) -> dict[tuple, list[int]]:
    """[requests, bytes, forbidden, unavailable, shells] per (day, bot, kind, target, status class) on the given UTC days."""
    counts: defaultdict[tuple, list[int]] = defaultdict(lambda: [0, 0, 0, 0, 0])
    for line in lines:
        try:
            entry = json.loads(line)
            day = datetime.fromtimestamp(float(entry["ts"]), timezone.utc).date()
        except (ValueError, KeyError, TypeError, OverflowError):
            continue
        if day not in days or not isinstance(entry.get("request"), dict):
            continue
        request = entry["request"]
        headers = request.get("headers") if isinstance(request.get("headers"), dict) else {}
        if _header(headers, "X-Close-Knit-Team").strip() == "1":
            continue
        found = visitor_of(_header(headers, "User-Agent"))
        status = entry.get("status")
        if found is None or not isinstance(status, int) or not 100 <= status <= 599:
            continue
        target = target_of(str(request.get("uri") or "/"))
        if found[1] == "unnamed" and target != "trap" and status not in REFUSED:
            continue
        found = checked(found, str(request.get("client_ip") or request.get("remote_ip") or ""))
        size = entry.get("size")
        size = size if isinstance(size, int) and size > 0 else 0
        row = counts[(day, *found, target, f"{status // 100}xx")]
        row[0] += 1
        row[1] += size
        row[2] += status in REFUSED
        row[3] += status == 503
        sent = entry.get("resp_headers") if isinstance(entry.get("resp_headers"), dict) else {}
        row[4] += 200 <= status < 300 and target in DATA_PAGES and is_shell(sent, size)
    return dict(counts)


@lru_cache(maxsize=65536)
def spoofed(bot: str, address: str) -> bool:
    """A bot with a published list, from an address outside it. An address the log cannot read, or one behind Docker's
    bridge, proves nothing either way."""
    networks = PUBLISHED.get(bot)
    if not networks or is_private(address):
        return False
    try:
        client = ipaddress.ip_address(address)
    except ValueError:
        return False
    return not any(client in network for network in networks)


def checked(found: tuple[str, str], address: str) -> tuple[str, str]:
    """visitor_of's (bot, kind), with the kind spoofed-bots when the address denies the name."""
    return (found[0], SPOOFED) if spoofed(found[0], address) else found


def group_of(found: tuple[str, str], agent: str = "", target: str = "") -> tuple[str, str]:
    """(audience, section) of a named bot or a script, as visitor_of names it; a browser's waits for its day."""
    bot, kind = found
    if kind == "unnamed":
        if MONITOR_AGENT.search(agent):
            return "good-bots", "monitors"
        return ("mcp-clients", "mcp-clients") if target in MCP_TARGETS else ("bad-bots", "scripts")
    if bot in REFUSED_SEARCH:
        return "bad-bots", "refused-search"
    if kind in GOOD_KINDS:
        return "good-bots", kind
    return "bad-bots", "other-bots" if kind == "other" else kind


def browser_group(assets: int, batches: int, pages: int, misses: int) -> tuple[str, str]:
    """A browser address's (audience, section) for one day. Assets with no batch may be a person with analytics off."""
    if misses > MAX_MISSES * pages:
        return "bad-bots", "scanners"
    if batches:
        return "people", "people"
    return ("unknown", "unknown") if assets else ("bad-bots", "disguised-browsers")


def add_outcome(row: list[int], status: int, shell: bool, seconds: float, cached: bool = False) -> None:
    """One request into a traffic row. Status 0: the client left before an answer; a quick one is the map cancelling
    tiles it panned past, and only one that waited GAVE_UP_SECONDS failed."""
    row[0] += 1
    row[TRAFFIC_VALUES.index("cache_hits")] += cached
    if status >= 500 or shell or (status == 0 and seconds >= GAVE_UP_SECONDS):
        row[TRAFFIC_VALUES.index("failed")] += 1
        row[TRAFFIC_VALUES.index("shells")] += shell
    elif status in REFUSED:
        row[TRAFFIC_VALUES.index("refused")] += 1
    elif status == 404:
        row[TRAFFIC_VALUES.index("not_found")] += 1
    elif 0 < status < 400:
        row[TRAFFIC_VALUES.index("ok")] += 1
    milliseconds = seconds * 1000
    row[FIRST_MS + sum(milliseconds >= limit for limit in MS_LIMITS)] += 1


def is_private(address: str) -> bool:
    """Not the public site: the private site behind the VPN shares this log, and Docker's bridge hides the client."""
    try:
        return any(ipaddress.ip_address(address) in network for network in PRIVATE_NETWORKS)
    except ValueError:
        return False


def count_traffic(lines: Iterable[str], days: set[date]) -> dict[tuple, list[int]]:
    """TRAFFIC_VALUES per (hour, audience, section, target) on the given UTC days, our own requests and private addresses left out.
    A person is a browser address that on that day sent a usage batch, with few 404s (browser_group)."""
    counts: defaultdict[tuple, list[int]] = defaultdict(lambda: [0] * len(TRAFFIC_VALUES))
    browsers: defaultdict[tuple, dict] = defaultdict(lambda: {"assets": 0, "batches": 0, "pages": 0, "misses": 0,
                                                              "rows": defaultdict(lambda: [0] * len(TRAFFIC_VALUES))})
    for line in lines:
        try:
            entry = json.loads(line)
            moment = datetime.fromtimestamp(float(entry["ts"]), timezone.utc)
        except (ValueError, KeyError, TypeError, OverflowError):
            continue
        if moment.date() not in days or not isinstance(entry.get("request"), dict):
            continue
        request = entry["request"]
        headers = request.get("headers") if isinstance(request.get("headers"), dict) else {}
        agent = _header(headers, "User-Agent")
        found = visitor_of(agent)
        status = entry.get("status")
        address = str(request.get("client_ip") or request.get("remote_ip") or "")
        if (found is None or _header(headers, "X-Close-Knit-Team").strip() == "1" or is_private(address)
                or not isinstance(status, int) or not 0 <= status <= 599):
            continue
        uri = str(request.get("uri") or "/")
        target = target_of(uri)
        size = entry.get("size") if isinstance(entry.get("size"), int) else 0
        sent = entry.get("resp_headers") if isinstance(entry.get("resp_headers"), dict) else {}
        shell = 200 <= status < 300 and target in DATA_PAGES and is_shell(sent, size)
        seconds = entry.get("duration") if isinstance(entry.get("duration"), (int, float)) else 0
        cached = _header(sent, "X-Cache") in CACHE_HIT
        hour = moment.replace(minute=0, second=0, microsecond=0)
        if found[0] != "browser":
            add_outcome(counts[(hour, *group_of(checked(found, address), agent, target), target)], status, shell, seconds, cached)
            continue
        browser = browsers[(moment.date(), address)]
        add_outcome(browser["rows"][(hour, target)], status, shell, seconds, cached)
        if target == "asset":
            browser["assets"] += 1
        elif request.get("method") == "POST" and uri.split("?", 1)[0] == USAGE_BATCH:
            browser["batches"] += 1
        else:
            browser["pages"] += 1
            browser["misses"] += status == 404
    for browser in browsers.values():
        group = browser_group(browser["assets"], browser["batches"], browser["pages"], browser["misses"])
        for (hour, target), values in browser["rows"].items():
            row = counts[(hour, *group, target)]
            row[:] = [total + value for total, value in zip(row, values)]
    return dict(counts)


def log_lines(log_dir: Path, since: date) -> Iterator[str]:
    """Every line of access*.log and the rolled access*.log.gz files written on or after `since`, oldest first."""
    start = datetime(since.year, since.month, since.day, tzinfo=timezone.utc).timestamp()
    files = sorted((f for f in log_dir.glob("access*") if f.stat().st_mtime >= start), key=lambda f: f.stat().st_mtime)
    for file in files:
        opener = gzip.open if file.suffix == ".gz" else open
        with opener(file, "rt", encoding="utf-8", errors="replace") as handle:
            yield from handle


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("days", nargs="*", type=date.fromisoformat, help="UTC days (YYYY-MM-DD); default yesterday")
    parser.add_argument("--days", dest="last", type=int, help="the last N whole days instead (the log keeps 30)")
    parser.add_argument("--log-dir", type=Path, default=Path("/var/log/close-knit"))
    parser.add_argument("--traffic", action="store_true", help="rows for traffic_hourly instead of crawler_daily")
    args = parser.parse_args(argv)
    today = datetime.now(timezone.utc).date()
    days = set(args.days) or {today - timedelta(days=n) for n in range(1, (args.last or 1) + 1)}
    counts = (count_traffic if args.traffic else count)(log_lines(args.log_dir, min(days)), days)
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(TRAFFIC_HEADER if args.traffic else HEADER_ROW)
    for key, values in sorted(counts.items()):
        out.writerow((key[0].isoformat(), *key[1:], *values))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
