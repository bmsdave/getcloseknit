"""How Close Knit is used, never who uses it: product usage events.

Pages send small batches to POST /api/v1/usage (through the web BFF) with an anonymous random
visitor id kept in the browser: none for EU time zones, nothing at all after "Analytics off" or
with Global Privacy Control (web/src/lib/usage.ts). The API itself records tool calls (MCP and
/api/v2/tools), MCP connects (initialize, McpConnects) and click-outs through /go/<portal>. No IP address, user agent, address, budget or
search profile is stored. Rows live in product_event (deploy/migrations/049-product-event.sql)
for RETENTION_DAYS and are summarised on the server with deploy/tools/usage.sh
(`python -m area_api.usage report|purge`). docs/product-analytics.md defines every event and metric.
"""
from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import logging
import math
import os
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.parse import urlencode

logger = logging.getLogger(__name__)

RETENTION_DAYS = 180
MAX_BATCH = 40
MAX_TEXT = 120
PURGE_EVERY_SECONDS = 3600

# Event names and the props each may carry; anything else is dropped (old clients keep working).
WEB_EVENTS: dict[str, frozenset[str]] = {
    "page_view": frozenset({"path", "source", "medium", "campaign", "landing", "shared"}),
    "engagement": frozenset({"path", "seconds"}),
    "search": frozenset({"kind", "results", "position", "query", "area", "label", "district"}),
    "search_empty": frozenset({"query"}),
    "match_run": frozenset({"market", "results"}),
    "area_open": frozenset({"from", "area"}),
    "portal_click": frozenset({"portal", "kind", "from", "market", "outcode", "area", "shape"}),
    "brief_share": frozenset({"audience", "outcome"}),
    "watch_open": frozenset({"from"}),
    "client_error": frozenset({"path", "digest"}),
    # Journey 1 starts here: My match opens (docs/critical-user-journeys.md; the wizard_* events left with the wizard).
    "match_open": frozenset({"from", "first"}),
    "guided_open": frozenset({"from"}),
    "guided_close": frozenset({"step", "answered"}),
    "guided_done": frozenset({"answered", "budget"}),
    # Which analytics and places people look at (docs/product-analytics.md).
    "layer_view": frozenset({"layer", "custom", "preset", "label", "initial"}),
    "layer_subview": frozenset({"layer", "view"}),
    "layer_time": frozenset({"layer", "seconds"}),
    "area_select": frozenset({"area", "from"}),
    "map_view": frozenset({"zoom", "lat", "lng", "layer"}),
    "zone_change": frozenset({"action", "kind", "zones", "place", "walk", "areas", "corners", "lat", "lng"}),
    "section_open": frozenset({"section", "from", "area"}),
    # Tailor: how many of its 4 steps were answered, never the answers (personalisation-spec.md §5).
    "tailor_saved": frozenset({"steps"}),
    # A shared #profile= link that did not open in full: the failure kind and count, never the link.
    "profile_link": frozenset({"result", "version", "skipped"}),
    # My match's one list: what was done and to which kind of criterion, never a value or a place.
    "match_edit": frozenset({"action", "criterion", "criteria", "rank"}),
    # Save image / Save story: the format, the kind of page (never which one) and how it went.
    "share_save": frozenset({"format", "page", "method"}),
    # A control pressed, by its fixed id, and what a panel was used for: never the words on the page or what was typed.
    "ui_click": frozenset({"control", "value"}),
    "panel_open": frozenset({"panel", "from"}),
    "panel_close": frozenset({"panel", "from", "used", "choices", "seconds", "end"}),
}
# Every control the site names (ui_controls.json, id: what it is); Grafana lists the ones nobody pressed.
UI_CONTROLS = frozenset(json.loads(Path(__file__).with_name("ui_controls.json").read_text()))
UI_SURFACES = ("site", "map", "layers", "show", "match", "area", "school", "rankings", "agents", "guide", "guided")
PANELS = ("layers", "show", "match")
PANEL_ENDS = ("closed", "hidden")
PANEL_FROM = frozenset({"auto", "return"})  # opened by the page, or still up when the tab came back; else a control
CONTROL_VALUE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
# An event that means nothing without this prop is dropped whole when the prop fails its check.
REQUIRED_PROP = {"ui_click": "control", "panel_open": "panel", "panel_close": "panel"}
MAX_PANEL_SECONDS = 24 * 3600
MAX_PANEL_CHOICES = 10_000
DEVICES = ("mobile", "tablet", "desktop")
VISITOR = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
SESSION = re.compile(r"^[A-Za-z0-9_-]{8,40}$")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
OUTCODE = re.compile(r"^[A-Z]{1,2}\d[A-Z\d]?$")
FULL_POSTCODE = re.compile(r"^([A-Z]{1,2}\d[A-Z\d]?) ?\d[A-Z]{2}$")
# Link previews and crawlers fetch links too; their visits are not people's.
BOT = re.compile(r"bot|crawl|spider|slurp|preview|facebookexternalhit|whatsapp|telegram|slack|discord|"
                 r"embedly|headless|lighthouse|curl|wget|python-|go-http|claude-user|chatgpt-user|perplexity",
                 re.IGNORECASE)
# Their fetches are counted per day from the Caddy log instead (deploy/tools/crawler_daily.py, table crawler_daily).

# Where a visit came from, one name per source (web/src/lib/usage.ts sourceName sends the same names): a page's
# referring host or utm_source is read as its name here too, so older pages and links agree. AI assistants
# (and our own MCP tools' links, utm_source=mcp) are props.source_group "ai", search engines "search".
# Migration 145 applies the same names to older rows (a test keeps them equal).
AI_SOURCES = ("chatgpt", "claude", "perplexity", "gemini", "copilot", "deepseek", "grok", "mistral", "meta-ai",
              "phind", "mcp")
SEARCH_SOURCES = ("google", "bing", "duckduckgo", "ecosia", "yahoo", "yandex", "brave")
SOURCE_ALIASES = {
    "chatgpt.com": "chatgpt", "chat.openai.com": "chatgpt", "openai.com": "chatgpt", "openai": "chatgpt",
    "claude.ai": "claude", "perplexity.ai": "perplexity", "gemini.google.com": "gemini", "bard.google.com": "gemini",
    "copilot.microsoft.com": "copilot", "copilot.cloud.microsoft": "copilot", "chat.deepseek.com": "deepseek",
    "deepseek.com": "deepseek", "grok.com": "grok", "chat.mistral.ai": "mistral", "meta.ai": "meta-ai",
    "phind.com": "phind", "bing.com": "bing", "duckduckgo.com": "duckduckgo", "ecosia.org": "ecosia",
    "search.yahoo.com": "yahoo", "yandex.ru": "yandex", "yandex.com": "yandex", "search.brave.com": "brave",
}


def source_name(raw: str) -> str:
    """A referring host or utm_source as its source's one name ("chatgpt.com" -> chatgpt); others unchanged."""
    host = raw.lower().removeprefix("www.")
    if host in SOURCE_ALIASES:
        return SOURCE_ALIASES[host]
    return "google" if re.match(r"^google\.[a-z.]+$", host) else host


def source_group(name: str) -> str | None:
    """ai for an AI assistant (or our MCP's links), search for a search engine; None for everything else."""
    return "ai" if name in AI_SOURCES else "search" if name in SEARCH_SOURCES else None


# An MCP client's family from its initialize name: a short fixed list, so a dashboard groups claude-ai,
# claude-code and Claude Desktop together and a made-up client name never becomes its own row.
CLIENT_FAMILIES = (
    ("cursor", re.compile(r"cursor", re.IGNORECASE)),
    ("claude", re.compile(r"claude|anthropic", re.IGNORECASE)),
    ("chatgpt", re.compile(r"openai|chatgpt", re.IGNORECASE)),
    ("gemini", re.compile(r"gemini|google", re.IGNORECASE)),
    ("copilot", re.compile(r"copilot|visual studio code|vscode", re.IGNORECASE)),
    ("perplexity", re.compile(r"perplexity", re.IGNORECASE)),
    ("mistral", re.compile(r"mistral|le ?chat", re.IGNORECASE)),
    ("windsurf", re.compile(r"windsurf|codeium", re.IGNORECASE)),
)


def client_family(client: str | None) -> str:
    return next((family for family, pattern in CLIENT_FAMILIES if client and pattern.search(client)), "other")


GO_PORTALS = ("rightmove", "zoopla", "onthemarket", "openrent")

# Whose use an event is, kept as props.traffic so the dashboards can show live use only (missing = live):
# "team" is Close Knit's own checks and visits (header X-Close-Knit-Team: 1, an MCP client named ck-* or one
# of the names our check scripts send, a browser that opened the site with ?team=1), "tech" is scanners,
# directory reviewers, probes and scripts (told by their MCP client name or a script's user agent, or a
# browser driven by automation), and "live" is everyone else (left out of props). claude-code is people using
# our plugin, so it is live unless the call carries the team header. Our scripts and tests name their MCP
# client ck-<what>. Migrations 136, 160 and 161 apply the patterns to older rows (a test keeps 161 equal).
TRAFFIC = ("live", "team", "tech")
TEAM_HEADER = "x-close-knit-team"
TEAM_CLIENT = re.compile(r"^ck-|^(board-shots|release-check|doc-check|recheck|check)$", re.IGNORECASE)
TECH_CLIENT = re.compile(r"probe|bot|scan|crawl|spider|collector|sentinel|inspector|monitor|check|test|smoke|"
                         r"health|curl|wget|python|httpx|postman|insomnia|glama|smithery|lobehub|directory|"
                         r"registry|audit|validat|uptime|verif|^qa|"
                         # MCP directories, indexes and trust scores: they connect daily and never call a tool.
                         # SDK defaults (rmcp, mcp-client) stay live: real apps send them too.
                         r"index|catalog|census|survey|harvest|observ|watch|trust|inventory|snapshot|reliab|score|"
                         r"grader|certif|classif|measure|ingest|listing|witness|almanac|sonda|sonar|harness|preflight|"
                         r"^mcpm(on|eter)$|research|mcpbeat|coda-agent|talaria|^hans$|sealkeeper|heldfast|legion|"
                         r"mcpwell|mcpcost|x402|didit-wallet|tacuri|agent2agent|golemreach|centinela|span-pipeline|"
                         r"sarnai|^agents-(feed|hub)$|^ibl\.ai$|lastseen|warden|capability|^mcplayer|calledfirst|"
                         r"m360m|zammo|patentmax", re.IGNORECASE)
# A request that names no MCP client: these user agents are scripts and uptime checks, never a person.
TECH_AGENT = re.compile(r"^(curl|wget|python-urllib|python-requests|go-http-client)/|uptimerobot|pingdom|"
                        r"statuscake|betteruptime|uptime-kuma", re.IGNORECASE)
MARK_TEAM_SQL = """-- usage:mark-team
UPDATE product_event SET props = props || '{"traffic": "team"}'
WHERE visitor_id = %s AND coalesce(props->>'traffic', 'live') <> 'team'"""
GO_SOURCES = ("mcp", "api", "web")
# /go links on the site's own pages: the page counts the click itself (lib/usage.ts honours Analytics off and
# keeps the visitor id the funnels count), so /go only validates and redirects them.
SITE_SOURCES = ("web", "home")
HOME_PORTALS = ("rightmove", "zoopla", "onthemarket")

INSERT_SQL = """-- usage:insert
INSERT INTO product_event (channel, name, visitor_id, session_id, device, props)
VALUES (%s, %s, %s, %s, %s, %s::jsonb)"""
# The DB-IP ranges an address falls in: its country (migration 141; ZZ is a reserved or unknown range) and, in
# the UK, its region (142). Every %s is the same address.
PLACE_SQL = """-- usage:place
SELECT c.country, CASE WHEN c.country = 'GB' THEN (
    SELECT region FROM (SELECT region, last_ip FROM ip_uk_region WHERE first_ip <= %s::inet ORDER BY first_ip DESC LIMIT 1) r
    WHERE last_ip >= %s::inet) END AS region
FROM (SELECT country, last_ip FROM ip_country WHERE first_ip <= %s::inet ORDER BY first_ip DESC LIMIT 1) c
WHERE c.last_ip >= %s::inet AND c.country <> 'ZZ'"""
PURGE_SQL = """-- usage:purge
WITH gone AS (DELETE FROM product_event WHERE occurred_at < %s RETURNING 1) SELECT count(*) AS purged FROM gone"""

_last_purge = 0.0


def is_bot(user_agent: str | None) -> bool:
    return not user_agent or bool(BOT.search(user_agent))


def traffic(client: str | None = None, team_header: str | None = None, user_agent: str | None = None) -> str:
    """live, team or tech for a server-side event (see TRAFFIC)."""
    if _team_header(team_header) or (client and TEAM_CLIENT.search(client)):
        return "team"
    if (client and TECH_CLIENT.search(client)) or (not client and user_agent and TECH_AGENT.search(user_agent)):
        return "tech"
    return "live"


def _team_header(value: str | None) -> bool:
    return (value or "").strip() == "1"


def request_traffic(headers: Mapping[str, str]) -> str:
    """live, team or tech for an HTTP request that names no MCP client: the team header, then the user agent."""
    return traffic(None, headers.get(TEAM_HEADER), headers.get("user-agent"))


def traffic_prop(kind: str) -> str | None:
    """The props.traffic value for a kind: None for live, which stays out of props."""
    return kind if kind in ("team", "tech") else None


def parse_traffic(text: str) -> tuple[str, ...]:
    """--traffic for the reports and lists: comma-separated kinds or "all"; live only unless asked."""
    kinds = TRAFFIC if text.strip() == "all" else tuple(dict.fromkeys(k.strip() for k in text.split(",") if k.strip()))
    if not kinds or any(kind not in TRAFFIC for kind in kinds):
        raise argparse.ArgumentTypeError(f"traffic is a comma-separated list of {', '.join(TRAFFIC)}, or all")
    return kinds


def team_visitor(payload: Any, team_header: str | None = None) -> str | None:
    """The browser id of a team batch (?team=1 on the site, or the team header), whose past events become team too."""
    if not isinstance(payload, Mapping) or (payload.get("team") is not True and not _team_header(team_header)):
        return None
    visitor = payload.get("visitor")
    return visitor if isinstance(visitor, str) and VISITOR.match(visitor) else None


def mark_team(connect: Callable[[], Any], visitor: str) -> None:
    with connect() as connection:
        connection.execute(MARK_TEAM_SQL, (visitor,))


def session_tag(raw: str | None) -> str | None:
    """A stable, non-reversible tag for an MCP session id (the header itself is never stored)."""
    return hashlib.sha256(raw.encode()).hexdigest()[:16] if raw else None


# A tag not taken from a session header starts with this, so the funnel can tell the two apart
# (session_id LIKE 'd-%'). Same length as session_tag's; matches SESSION, so /go links carry it too.
DERIVED_SESSION_PREFIX = "d-"


def derived_session_tag(client: str | None, user_agent: str | None, day: date | None = None,
                        salt: str | None = None) -> str | None:
    """A conversation tag for a client that sends no Mcp-Session-Id (#274): the same address and
    agent on the same UTC day share one. Salted and one-way, so nothing stored names the address."""
    if not client:
        return None
    day = day or datetime.now(timezone.utc).date()
    salt = os.environ.get("CLOSE_KNIT_OBJECTION_SALT", "close-knit-dev-salt") if salt is None else salt
    digest = hashlib.sha256(f"{salt}|{client}|{user_agent or ''}|{day.isoformat()}".encode()).hexdigest()
    return DERIVED_SESSION_PREFIX + digest[:14]


def repeat_tag(key: str, salt: str | None = None) -> str:
    """A short one-way tag of one tool call's identity (answer_cache.call_key), so repeats can be counted. Salted,
    because a budget or a postcode is a small space to guess in."""
    salt = os.environ.get("CLOSE_KNIT_OBJECTION_SALT", "close-knit-dev-salt") if salt is None else salt
    return hashlib.sha256(f"{salt}|{key}".encode()).hexdigest()[:12]


def _clean_value(value: Any) -> Any:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value if abs(value) < 10**12 else None
    if isinstance(value, float):
        return round(value, 3) if math.isfinite(value) else None
    if isinstance(value, str):
        text = CONTROL.sub("", value).strip()[:MAX_TEXT]
        return text or None
    return None


def mask_query(query: Any) -> str | None:
    """A query that found nothing, kept to improve search. Words stay; a full postcode keeps only its
    district; anything else with a digit (a house number, an address) is not kept at all."""
    text = _clean_value(query)
    if not isinstance(text, str):
        return None
    text = " ".join(text.split())[:60]
    postcode = FULL_POSTCODE.match(text.upper())
    if postcode:
        return postcode.group(1)
    if OUTCODE.match(text.upper()):
        return text.upper()
    if re.search(r"\d", text):
        return "[with digits]"
    return text.lower()


def clean_props(name: str, props: Any, allowed: frozenset[str]) -> dict[str, Any]:
    if not isinstance(props, Mapping):
        return {}
    cleaned = {key: _clean_value(value) for key, value in props.items() if key in allowed}
    if name in ("search_empty", "search"):
        cleaned["query"] = mask_query(props.get("query"))
    if name == "search":
        district = str(cleaned.get("district") or "").upper()
        cleaned["district"] = district if OUTCODE.match(district) else None
    if name == "page_view" and isinstance(cleaned.get("source"), str):
        cleaned["source"] = source_name(cleaned["source"])
        cleaned["source_group"] = source_group(cleaned["source"])
    if name == "ui_click":
        cleaned = _clean_click(cleaned)
    if name in ("panel_open", "panel_close"):
        cleaned = _clean_panel(cleaned)
    # Places on the map stay coarse (about a kilometre) whatever the page sends.
    for key in ("lat", "lng"):
        if key in cleaned:
            cleaned[key] = _coarse(cleaned[key], key)
    if "zoom" in cleaned:
        cleaned["zoom"] = round(cleaned["zoom"] * 2) / 2 if isinstance(cleaned["zoom"], (int, float)) and 0 <= cleaned["zoom"] <= 22 else None
    return {key: value for key, value in cleaned.items() if value is not None}


def _clean_click(props: dict[str, Any]) -> dict[str, Any]:
    """Only an id in the catalogue and a code's slug: a page can never send words through here."""
    value = props.get("value")
    return {"control": props.get("control") if props.get("control") in UI_CONTROLS else None,
            "value": value if isinstance(value, str) and CONTROL_VALUE.match(value) else None}


def _whole(value: Any, high: int) -> int | None:
    return value if type(value) is int and 0 <= value <= high else None


def _clean_panel(props: dict[str, Any]) -> dict[str, Any]:
    opener = props.get("from")
    return {"panel": props.get("panel") if props.get("panel") in PANELS else None,
            "from": opener if opener in PANEL_FROM or opener in UI_CONTROLS else None,
            "used": props.get("used") if isinstance(props.get("used"), bool) else None,
            "choices": _whole(props.get("choices"), MAX_PANEL_CHOICES),
            "seconds": _whole(props.get("seconds"), MAX_PANEL_SECONDS),
            "end": props.get("end") if props.get("end") in PANEL_ENDS else None}


def _coarse(value: Any, key: str) -> float | None:
    """A latitude or longitude to two decimals, and only around Great Britain."""
    low, high = (49.0, 61.0) if key == "lat" else (-8.5, 2.5)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        return None
    return round(value, 2)


def clean_batch(payload: Any, team_header: str | None = None) -> list[tuple]:
    """Rows for INSERT_SQL from a page's batch; unknown events and props are dropped, never an error. A team
    browser (?team=1, or the team header) is team; a browser driven by automation (navigator.webdriver) is tech."""
    if not isinstance(payload, Mapping):
        return []
    visitor = payload.get("visitor")
    visitor = visitor if isinstance(visitor, str) and VISITOR.match(visitor) else None
    session = payload.get("session")
    session = session if isinstance(session, str) and SESSION.match(session) else None
    device = payload.get("device") if payload.get("device") in DEVICES else None
    if payload.get("team") is True or _team_header(team_header):
        team = {"traffic": "team"}
    else:
        team = {"traffic": "tech"} if payload.get("automated") is True else {}
    events = payload.get("events")
    rows = []
    for event in events[:MAX_BATCH] if isinstance(events, list) else []:
        name = event.get("name") if isinstance(event, Mapping) else None
        if name not in WEB_EVENTS:
            continue
        props = clean_props(name, event.get("props"), WEB_EVENTS[name])
        if name in REQUIRED_PROP and REQUIRED_PROP[name] not in props:
            continue
        props = {**props, **team}
        rows.append(("web", name, visitor, session, device, json.dumps(props)))
    return rows


def client_address(peer: str | None, forwarded_for: str | None, trust_proxy: bool) -> str | None:
    """The visitor's IP address (the first X-Forwarded-For hop when the proxy is trusted, as ratelimit.client_key),
    an IPv4-mapped IPv6 address as IPv4; None when it is not an address."""
    first = (forwarded_for or "").split(",")[0].strip() if trust_proxy else ""
    try:
        address = ipaddress.ip_address(first or peer or "")
    except ValueError:
        return None
    return str(getattr(address, "ipv4_mapped", None) or address)


def place_of(connect: Callable[[], Any], address: str) -> dict[str, str]:
    """An address's two-letter country and, in the UK, its region's name (PLACE_SQL); empty when unknown or the
    lookup fails."""
    try:
        with connect() as connection:
            found = list(connection.execute(PLACE_SQL, (address,) * 4))
    except Exception as error:  # noqa: BLE001 - usage must never fail a page
        # The type only: a database error could quote the address.
        logger.warning("visitor country lookup failed: %s", type(error).__name__)
        return {}
    return {key: value for key, value in found[0].items() if value} if found else {}


def store(connect: Callable[[], Any], rows: list[tuple], address: str | None = None) -> int:
    """Insert rows; once an hour a process also purges rows past RETENTION_DAYS (purge). With an address (only while
    CLOSE_KNIT_VISITOR_COUNTRY is on) page views keep its country and UK region; the address itself is never stored."""
    global _last_purge
    if not rows:
        return 0
    place = place_of(connect, address) if address and any(row[1] == "page_view" for row in rows) else {}
    if place:
        rows = [(*row[:5], json.dumps({**json.loads(row[5]), **place})) if row[1] == "page_view" else row
                for row in rows]
    with connect() as connection:
        for row in rows:
            connection.execute(INSERT_SQL, row)
    if time.monotonic() - _last_purge > PURGE_EVERY_SECONDS:
        _last_purge = time.monotonic()
        try:
            purge(connect)
        except Exception:  # noqa: BLE001 - a failed count purges nothing; the events are stored
            logger.warning("usage purge skipped", exc_info=True)
    return len(rows)


def record(connect: Callable[[], Any] | None, channel: str, name: str, props: Mapping[str, Any],
           session: str | None = None) -> None:
    """One server-side event (a tool call, a click-out). Never raises: usage must not break a request."""
    if connect is None:
        return
    try:
        store(connect, [(channel, name, None, session, None,
                         json.dumps({key: value for key, value in props.items() if value is not None}))])
    except Exception:  # noqa: BLE001 - a missing table or database is logged, not raised
        logger.warning("usage event %s/%s not stored", channel, name, exc_info=True)


def tool_call_props(tool: str, started: float, result: Any = None, error_code: str | None = None,
                    client: str | None = None, traffic_kind: str = "live",
                    seen: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """`seen` is the call's repeat tag and cache hit (answer_cache.through), when it has them."""
    confidence = result.get("confidence") if isinstance(result, Mapping) else None
    return {"tool": tool, "ok": error_code is None, "code": error_code, "ms": round((time.monotonic() - started) * 1000),
            "confidence": confidence if isinstance(confidence, str) else None, "client": _clean_value(client),
            "traffic": traffic_prop(traffic_kind), **(seen or {})}


# ---- MCP connects: the first step of connect → tool call → visit → click-out ------------------------------

PROTOCOL = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAX_CONNECT_BODY = 64 * 1024


def mcp_connect_props(body: bytes, headers: Mapping[str, str]) -> dict[str, Any] | None:
    """The mcp_connect props for an MCP initialize request (client name and family, protocol version, traffic);
    None for any other message."""
    try:
        message = json.loads(body)
    except ValueError:
        return None
    if not isinstance(message, dict) or message.get("method") != "initialize":
        return None
    params = message.get("params") if isinstance(message.get("params"), dict) else {}
    info = params.get("clientInfo") if isinstance(params.get("clientInfo"), dict) else {}
    client = _clean_value(info.get("name")) if isinstance(info.get("name"), str) else None
    protocol = params.get("protocolVersion")
    kind = traffic(client, headers.get(TEAM_HEADER), headers.get("user-agent"))
    return {key: value for key, value in {
        "client": client, "family": client_family(client),
        "protocol": protocol if isinstance(protocol, str) and PROTOCOL.match(protocol) else None,
        "traffic": traffic_prop(kind)}.items() if value is not None}


class McpConnects:
    """ASGI wrapper for /mcp: an initialize the server accepts is stored as an mcp_connect event, tagged with the
    session it opened (session_tag of the answer's Mcp-Session-Id, else derived_session_tag as for tool calls).
    The request reaches the server unchanged; storing never fails or delays the answer."""

    def __init__(self, app: Any, connect: Callable[[], Callable[[], Any] | None]) -> None:
        self.app = app
        self.connect = connect  # read on each request, so tests can swap the database

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope.get("type") != "http" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return
        messages, size = [], 0
        while True:  # the whole body (the rate limiter already capped it), replayed below
            message = await receive()
            messages.append(message)
            size += len(message.get("body", b""))
            if message["type"] != "http.request" or not message.get("more_body") or size > MAX_CONNECT_BODY:
                break
        headers = {name.decode("latin-1").lower(): value.decode("latin-1") for name, value in scope.get("headers", [])}
        body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.request")
        props = mcp_connect_props(body, headers) if b"initialize" in body else None

        async def replay() -> Any:
            return messages.pop(0) if messages else await receive()

        answer: dict[str, Any] = {}

        async def watch(message: Any) -> None:
            if message["type"] == "http.response.start":
                answer["status"] = message["status"]
                answer["session"] = next((value.decode("latin-1") for name, value in message.get("headers", [])
                                          if name.lower() == b"mcp-session-id"), None)
            await send(message)

        await self.app(scope, replay, watch if props is not None else send)
        if props is None or answer.get("status") != 200:
            return
        session = session_tag(answer.get("session"))
        if session is None:
            from .ratelimit import client_key  # ratelimit never imports usage

            address = client_key(scope, os.environ.get("CLOSE_KNIT_TRUST_PROXY") == "1")
            session = derived_session_tag(address, headers.get("user-agent")) if address != "unknown" else None
        import anyio

        await anyio.to_thread.run_sync(record, self.connect(), "mcp", "mcp_connect", props, session)


# ---- /go: counted click-outs to the portals ------------------------------------------------------------

def go_url(base: str, portal: str, *, outcode: str, market: str, max_price: int, min_bedrooms: int,
           source: str = "mcp", session: str | None = None, area: str | None = None,
           property_type: str = "any") -> str:
    """A portal search through Close Knit's /go, which counts the visit and redirects to go_target."""
    query = {"kind": "listings", "outcode": outcode.upper(), "market": market, "max_price": max_price,
             "beds": min_bedrooms, "from": source}
    if property_type != "any":
        query["type"] = property_type
    if area:
        query["area"] = area
    if session:
        query["s"] = session
    return f"{base.rstrip('/')}/go/{portal}?{urlencode(query)}"


def _int(value: str | None, low: int, high: int) -> int | None:
    try:
        number = int(value or "")
    except ValueError:
        return None
    return number if low <= number <= high else None


def go_target(portal: str, params: Mapping[str, str]) -> str | None:
    """The portal URL for a /go request, built from its parameters (never taken from them), or None."""
    from .home_search import home_listing_links, portal_links  # home_search builds go links with this module
    from .portal_zones import with_search_id, zone_target

    if params.get("kind") == "home":  # one home's postcode (the property page's "View listing photos")
        links = home_listing_links(params.get("postcode") or "") if portal in HOME_PORTALS else None
        return links[portal] if links else None
    outcode = (params.get("outcode") or "").upper()
    market = params.get("market") or "buy"
    zone = params.get("kind") == "zone"
    if portal not in GO_PORTALS or market not in ("buy", "rent") or not (zone or OUTCODE.match(outcode)):
        return None
    if params.get("kind") == "sold":
        return f"https://www.rightmove.co.uk/house-prices/{outcode.lower()}.html" if portal == "rightmove" else None
    max_price = _int(params.get("max_price"), 100, 100_000_000)
    beds = _int(params.get("beds"), 0, 10)
    if max_price is None or beds is None:
        return None
    home_type = params.get("type") if params.get("type") in ("house", "flat", "bungalow") else "any"
    target = zone_target(portal, market, params, max_price, beds) if zone else portal_links(
        outcode, market, max_price, beds, home_type).get(portal)
    # With the Close Knit extension installed, the link names the My match search it came from.
    return with_search_id(target, params.get("sid")) if target else None


def go_props(portal: str, params: Mapping[str, str]) -> dict[str, Any]:
    source = params.get("from")
    if portal.startswith("school-"):  # a school's Visit & links (school_links.py)
        return {"portal": portal, "kind": "school", "from": source if source in GO_SOURCES else None}
    kind = params.get("kind")
    return {"portal": portal, "kind": kind if kind in ("sold", "zone") else "listings",
            "shape": params.get("shape") if kind == "zone" and params.get("shape") in ("draw", "borough") else None,
            "from": source if source in GO_SOURCES else None, "market": params.get("market"),
            "outcode": (params.get("outcode") or "").upper() or None, "area": _clean_value(params.get("area"))}


# ---- Report ----------------------------------------------------------------------------------------------

REPORT_SQL: dict[str, str] = {
    "Active people (web, by anonymous id)": """
        SELECT count(DISTINCT visitor_id) FILTER (WHERE occurred_at >= now() - interval '1 day') AS dau,
               count(DISTINCT visitor_id) FILTER (WHERE occurred_at >= now() - interval '7 days') AS wau,
               count(DISTINCT visitor_id) AS mau,
               round(count(DISTINCT visitor_id) FILTER (WHERE occurred_at >= now() - interval '1 day')::numeric
                     / nullif(count(DISTINCT visitor_id), 0), 2) AS dau_per_mau,
               count(DISTINCT session_id) FILTER (WHERE visitor_id IS NULL) AS sessions_without_id
        FROM product_event WHERE channel = 'web' AND occurred_at >= now() - interval '30 days'""",
    "Daily active people, last 14 days": """
        SELECT occurred_at::date AS day, count(DISTINCT visitor_id) AS people, count(DISTINCT session_id) AS sessions,
               count(*) FILTER (WHERE name = 'page_view') AS page_views
        FROM product_event WHERE channel = 'web' AND occurred_at >= now() - interval '14 days'
        GROUP BY 1 ORDER BY 1""",
    "Engaged time per session (seconds, last 7 days)": """
        WITH per_session AS (
            SELECT session_id, sum((props->>'seconds')::numeric) AS seconds FROM product_event
            WHERE name = 'engagement' AND occurred_at >= now() - interval '7 days' GROUP BY 1)
        SELECT count(*) AS sessions, percentile_cont(0.5) WITHIN GROUP (ORDER BY seconds) AS median,
               percentile_cont(0.9) WITHIN GROUP (ORDER BY seconds) AS p90 FROM per_session""",
    "Funnel, people in the last 7 days": """
        WITH people AS (
            SELECT visitor_id,
                   bool_or(name = 'page_view') AS visited,
                   bool_or(name IN ('search', 'match_run')) AS searched,
                   bool_or(name = 'area_open' OR (name = 'page_view' AND props->>'path' ~ '^/(area|property|postcode)/')) AS found,
                   bool_or(name = 'portal_click') AS clicked_out,
                   bool_or(name IN ('portal_click', 'watch_open', 'brief_share')) AS acted
            FROM product_event WHERE channel = 'web' AND visitor_id IS NOT NULL
              AND occurred_at >= now() - interval '7 days' GROUP BY 1)
        SELECT count(*) FILTER (WHERE visited) AS visited, count(*) FILTER (WHERE searched) AS searched,
               count(*) FILTER (WHERE found) AS found, count(*) FILTER (WHERE clicked_out) AS clicked_out,
               count(*) FILTER (WHERE acted) AS acted_north_star FROM people""",
    "Click-outs to the portals, last 30 days (people or MCP sessions, not clicks)": """
        SELECT channel, props->>'portal' AS portal, props->>'kind' AS kind,
               count(DISTINCT coalesce(visitor_id::text, session_id, id::text)) AS people, count(*) AS clicks
        FROM product_event WHERE name = 'portal_click' AND occurred_at >= now() - interval '30 days'
        GROUP BY 1, 2, 3 ORDER BY people DESC""",
    "Top areas clicked out from, last 30 days": """
        SELECT coalesce(props->>'area', props->>'outcode') AS area, count(DISTINCT coalesce(visitor_id::text, session_id)) AS people
        FROM product_event WHERE name = 'portal_click' AND occurred_at >= now() - interval '30 days'
        GROUP BY 1 ORDER BY people DESC LIMIT 10""",
    "Weekly retention: share of each week's new people back in later weeks": """
        WITH firsts AS (
            SELECT visitor_id, date_trunc('week', min(occurred_at)) AS cohort FROM product_event
            WHERE channel = 'web' AND visitor_id IS NOT NULL GROUP BY 1),
        weeks AS (
            SELECT DISTINCT visitor_id, date_trunc('week', occurred_at) AS week FROM product_event
            WHERE channel = 'web' AND visitor_id IS NOT NULL)
        SELECT f.cohort::date AS cohort, count(DISTINCT f.visitor_id) AS new_people,
               round(100.0 * count(DISTINCT w.visitor_id) FILTER (WHERE w.week = f.cohort + interval '1 week')
                     / count(DISTINCT f.visitor_id)) AS w1_pct,
               round(100.0 * count(DISTINCT w.visitor_id) FILTER (WHERE w.week = f.cohort + interval '2 weeks')
                     / count(DISTINCT f.visitor_id)) AS w2_pct,
               round(100.0 * count(DISTINCT w.visitor_id) FILTER (WHERE w.week = f.cohort + interval '4 weeks')
                     / count(DISTINCT f.visitor_id)) AS w4_pct
        FROM firsts f JOIN weeks w USING (visitor_id)
        WHERE f.cohort >= now() - interval '12 weeks' GROUP BY 1 ORDER BY 1""",
    "Where people come from, last 30 days": """
        SELECT coalesce(props->>'source', 'direct') AS source, count(DISTINCT visitor_id) AS people, count(*) AS visits
        FROM product_event WHERE name = 'page_view' AND occurred_at >= now() - interval '30 days'
          AND (props->>'landing' = 'true' OR props ? 'source') GROUP BY 1 ORDER BY people DESC LIMIT 10""",
    "Countries people visit from, last 30 days (CLOSE_KNIT_VISITOR_COUNTRY)": """
        SELECT coalesce(props->>'country', 'unknown') AS country, count(DISTINCT coalesce(visitor_id::text, session_id)) AS people,
               count(*) AS page_views
        FROM product_event WHERE name = 'page_view' AND occurred_at >= now() - interval '30 days'
        GROUP BY 1 ORDER BY people DESC LIMIT 20""",
    "UK regions people visit from, last 30 days (CLOSE_KNIT_VISITOR_COUNTRY)": """
        SELECT coalesce(props->>'region', 'unknown') AS region, count(DISTINCT coalesce(visitor_id::text, session_id)) AS people,
               count(*) AS page_views
        FROM product_event WHERE name = 'page_view' AND props->>'country' = 'GB' AND occurred_at >= now() - interval '30 days'
        GROUP BY 1 ORDER BY people DESC""",
    "Search quality, last 30 days": """
        SELECT count(*) FILTER (WHERE name = 'search') AS chosen_results,
               count(*) FILTER (WHERE name = 'search_empty') AS searches_with_nothing,
               count(*) FILTER (WHERE name = 'match_run') AS area_matches,
               count(*) FILTER (WHERE name = 'match_run' AND (props->>'results')::int = 0) AS matches_with_nothing
        FROM product_event WHERE channel = 'web' AND occurred_at >= now() - interval '30 days'""",
    "Searches that found nothing, last 30 days": """
        SELECT props->>'query' AS query, count(*) AS times FROM product_event
        WHERE name = 'search_empty' AND occurred_at >= now() - interval '30 days'
        GROUP BY 1 ORDER BY times DESC LIMIT 15""",
    "MCP and agent API, last 30 days": """
        SELECT channel, props->>'tool' AS tool, count(*) AS calls, count(DISTINCT session_id) AS sessions,
               count(*) FILTER (WHERE (props->>'ok')::boolean IS FALSE) AS errors,
               count(*) FILTER (WHERE props->>'confidence' = 'none') AS empty,
               percentile_cont(0.95) WITHIN GROUP (ORDER BY (props->>'ms')::int) AS p95_ms
        FROM product_event WHERE name = 'tool_call' AND occurred_at >= now() - interval '30 days'
        GROUP BY 1, 2 ORDER BY calls DESC""",
    "Repeat calls and cache hits by tool, last 30 days": """
        SELECT channel, props->>'tool' AS tool, count(*) AS calls,
               round(100.0 * (count(*) - count(DISTINCT props->>'repeat')) / count(*), 1) AS repeat_pct,
               round(100.0 * count(*) FILTER (WHERE props->>'hit' = 'true')
                     / nullif(count(*) FILTER (WHERE props->>'hit' IS NOT NULL), 0), 1) AS hit_pct
        FROM product_event WHERE name = 'tool_call' AND props->>'repeat' IS NOT NULL
          AND occurred_at >= now() - interval '30 days'
        GROUP BY 1, 2 ORDER BY calls DESC""",
    "Errors followed by a success of the same tool in the same session, last 30 days": """
        WITH calls AS (
            SELECT props->>'tool' AS tool, (props->>'ok')::boolean AS ok,
                   bool_or((props->>'ok')::boolean) OVER (PARTITION BY session_id, props->>'tool' ORDER BY occurred_at, id
                       ROWS BETWEEN 1 FOLLOWING AND UNBOUNDED FOLLOWING) AS later_success
            FROM product_event WHERE name = 'tool_call' AND session_id IS NOT NULL
              AND occurred_at >= now() - interval '30 days')
        SELECT tool, count(*) FILTER (WHERE NOT ok) AS errors, count(*) FILTER (WHERE NOT ok AND later_success) AS recovered,
               round(100.0 * count(*) FILTER (WHERE NOT ok AND later_success)
                     / nullif(count(*) FILTER (WHERE NOT ok), 0), 1) AS recovered_pct
        FROM calls GROUP BY 1 HAVING count(*) FILTER (WHERE NOT ok) > 0 ORDER BY errors DESC""",
    "MCP clients, last 30 days": """
        SELECT coalesce(props->>'client', 'unknown') AS client, count(DISTINCT session_id) AS sessions, count(*) AS calls
        FROM product_event WHERE channel = 'mcp' AND name = 'tool_call' AND occurred_at >= now() - interval '30 days'
        GROUP BY 1 ORDER BY sessions DESC""",
    "MCP connects by client family, last 30 days (a connect may never call a tool)": """
        SELECT coalesce(props->>'family', 'other') AS family, count(*) AS connects, count(DISTINCT session_id) AS sessions
        FROM product_event WHERE name = 'mcp_connect' AND occurred_at >= now() - interval '30 days'
        GROUP BY 1 ORDER BY connects DESC""",
    "Visits from AI assistants and our MCP links, last 30 days": """
        SELECT props->>'source' AS source, count(DISTINCT coalesce(visitor_id::text, session_id)) AS people,
               count(*) AS visits
        FROM product_event WHERE name = 'page_view' AND props->>'source_group' = 'ai'
          AND occurred_at >= now() - interval '30 days' GROUP BY 1 ORDER BY people DESC""",
    "Client errors, last 7 days": """
        SELECT props->>'path' AS path, props->>'digest' AS digest, count(*) AS times FROM product_event
        WHERE name = 'client_error' AND occurred_at >= now() - interval '7 days' GROUP BY 1, 2 ORDER BY times DESC LIMIT 10""",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


LIVE_SQL = "coalesce(props->>'traffic', 'live') = ANY(%(traffic)s)"


def traffic_filtered(sql: str) -> str:
    """A report query narrowed to the asked traffic (live by default); a product_event read without it fails here."""
    sql = " ".join(sql.split()).replace("FROM product_event WHERE ", f"FROM product_event WHERE {LIVE_SQL} AND ")
    assert sql.count("FROM product_event") == sql.count(LIVE_SQL), f"product_event read without the traffic filter: {sql}"
    return sql


def report(connect: Callable[[], Any], traffic_kinds: tuple[str, ...] = ("live",)) -> list[tuple[str, list[dict]]]:
    """Every REPORT_SQL table over the given traffic: live people only unless asked."""
    with connect() as connection:
        return [(title, [dict(row) for row in connection.execute(traffic_filtered(sql), {"traffic": list(traffic_kinds)})])
                for title, sql in REPORT_SQL.items()]


def purge(connect: Callable[[], Any]) -> int:
    """Delete events past RETENTION_DAYS, after counting their days into usage_daily (rollups.before_purge)."""
    from . import rollups

    cutoff = _now() - timedelta(days=RETENTION_DAYS)
    with connect() as connection:
        rollups.before_purge(connection, "product_event", cutoff)
        return list(connection.execute(PURGE_SQL, (cutoff,)))[0]["purged"]


def _format_table(rows: list[dict]) -> str:
    if not rows:
        return "  (none)"
    columns = list(rows[0])
    cells = [[str(row[column]) if row[column] is not None else "-" for column in columns] for row in rows]
    widths = [max(len(column), *(len(line[index]) for line in cells)) for index, column in enumerate(columns)]
    lines = ["  " + "  ".join(column.ljust(width) for column, width in zip(columns, widths))]
    lines += ["  " + "  ".join(cell.ljust(width) for cell, width in zip(line, widths)) for line in cells]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m area_api.usage", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    reporting = commands.add_parser("report", help="active people, funnel, click-outs, retention, search and MCP use")
    reporting.add_argument("--traffic", type=parse_traffic, default=("live",),
                           help="live (default), team, tech, a comma-separated mix, or all")
    commands.add_parser("purge", help=f"delete events older than {RETENTION_DAYS} days")
    args = parser.parse_args(argv)

    from .repository import close_pool, evidence_connection

    try:
        if args.command == "purge":
            print(f"purged {purge(evidence_connection)}")
            return 0
        print(f"traffic: {', '.join(args.traffic)}")
        for title, rows in report(evidence_connection, args.traffic):
            print(f"\n{title}\n{_format_table(rows)}")
        return 0
    finally:
        close_pool()


if __name__ == "__main__":
    raise SystemExit(main())
