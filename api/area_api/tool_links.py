"""Links from every agent answer back to the website, and the MCP tag on them.

An answer about an area, a postcode, a home, a school or a ranking carries `links` beside the envelope:
`page` is the site page that shows those figures, `methodology` the guide article on how they are made
(METRIC_GUIDE follows web/src/lib/guide-routes.ts; a test keeps them equal). The server's instructions ask
agents to link the page a figure came from (guidance.py).

Over MCP every site link an answer holds also carries utm_source=mcp and utm_medium=<client family>, so a visit
from an assistant's answer is counted by client. The family is one of CLIENT_FAMILIES, never the name the
client gave itself. /go click-outs and API addresses are left as they are: /go counts its own clicks.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Mapping
from urllib.parse import quote

from . import civic, share_links

CLIENT_FAMILIES = ("claude", "chatgpt", "cursor", "claude-code", "vscode", "other")
# First match wins: claude-code before claude.
_FAMILY_PATTERNS = (
    ("claude-code", re.compile(r"^claude[-_ ]?code", re.IGNORECASE)),
    ("claude", re.compile(r"^(claude|anthropic)", re.IGNORECASE)),
    ("chatgpt", re.compile(r"chatgpt|openai", re.IGNORECASE)),
    ("cursor", re.compile(r"cursor", re.IGNORECASE)),
    ("vscode", re.compile(r"visual studio code|vs ?code|copilot", re.IGNORECASE)),
)
UTM_SOURCE = "mcp"
# Site paths that are not pages a reader lands on.
UNTAGGED_PATHS = ("/go/", "/go?", "/api/", "/mcp")

METRIC_GUIDE = {
    "price-per-square-metre": "price-per-m2", "stock-value-per-square-metre": "stock-value", "crime": "crime",
    "deprivation": "deprivation", "income": "income", "social-renting": "social-renting",
    "station-access": "getting-around", "food-hygiene": "getting-around", "noise": "noise",
    "road-collisions": "crime", "air-no2": "clean-air", "typical-price": "typical-price",
    "typical-price-flat": "typical-price", "typical-price-terraced": "typical-price",
    "typical-price-semi": "typical-price", "typical-price-detached": "typical-price",
    "rent-change-1y": "home-cost", "rent-change-5y": "home-cost", "council-tax-band-mean": "local-government",
    "personal-match": "your-match", "hpi-change-5y": "local-market", "hpi-change-10y": "local-market",
    "pipeline-homes-per-1000": "planning", "ownership-company-share": "local-market",
    "ownership-overseas-share": "local-market", "short-lets-per-1000": "local-market",
    "mobile-4g-indoor": "people-and-homes", "mobile-5g-outdoor": "people-and-homes",
    "future-station-distance": "getting-around", "hmo-per-1000": "people-and-homes",
    "typical-rent": "home-cost", "typical-rent-1-bed": "home-cost", "typical-rent-3-bed": "home-cost",
    "flood-risk": "flood", "good-schools-nearby": "schools", "good-schools-nearby-secondary": "schools",
    "student-share": "people-and-homes", "supermarket-walk": "getting-around", "gp-walk": "getting-around",
    "broadband-gigabit": "people-and-homes", "build-age": "people-and-homes",
    "planning-home-works": "people-and-homes", "planning-refusal-rate": "people-and-homes",
    "planning-renovation": "people-and-homes",
}
# The guide article behind each tool's figures; the metric tools read METRIC_GUIDE instead.
TOOL_GUIDE = {
    "get_address_history": "sold-prices", "get_home_prices": "sold-prices", "get_nearby_sales_summary": "sold-prices",
    "get_market_depth": "local-market", "get_area_evidence_pack": "reading-the-map",
    "get_area_overview": "reading-the-map", "match_areas": "your-match", "find_areas": "your-match",
    "open_shared_search": "your-match", "find_similar_areas": "your-match", "evaluate_custom_criterion": "your-match",
    "get_commute": "getting-around", "get_flood_risk": "flood", "get_rent_levels": "home-cost",
    "assess_listing": "typical-price", "rank_schools": "schools",
}


def client_family(client: str | None) -> str:
    """The MCP client's family from its initialize name ("claude-ai" -> claude); "other" for anything else."""
    for family, pattern in _FAMILY_PATTERNS:
        if client and pattern.search(client):
            return family
    return "other"


def tag(value: Any, medium: str, origin: str | None = None) -> Any:
    """`value` with utm_source=mcp&utm_medium=<medium> on every site link in it (a copy; strings, lists and
    dicts are walked). Links that already name a utm_source keep theirs."""
    origin = origin or share_links.site_url()
    if isinstance(value, str):
        return _tag_url(value, medium, origin)
    if isinstance(value, dict):
        return {key: tag(item, medium, origin) for key, item in value.items()}
    if isinstance(value, list):
        return [tag(item, medium, origin) for item in value]
    return value


def _tag_url(url: str, medium: str, origin: str) -> str:
    rest = url[len(origin):] if url.startswith(origin) else None
    if rest is None or (rest and rest[0] not in "/?#") or rest.startswith(UNTAGGED_PATHS):
        return url
    base, hash_mark, fragment = url.partition("#")
    if "utm_source=" in base:
        return url
    separator = "&" if "?" in base else ("/?" if base == origin else "?")
    return f"{base}{separator}utm_source={UTM_SOURCE}&utm_medium={quote(medium)}{hash_mark}{fragment}"


def with_links(name: str, args: Any, result: Any) -> Any:
    """The answer with links {page, methodology} when the tool has a page for it; otherwise unchanged."""
    if not isinstance(result, dict) or "value" not in result or result.get("value") is None:
        return result
    value = result["value"]
    resolve = PAGES.get(name)
    page = resolve(args, value if isinstance(value, Mapping) else {}) if resolve else None
    guide = _guide(name, args)
    if page is None and guide is None:
        return result
    return {**result, "links": {"page": page, "methodology": guide}}


def _guide(name: str, args: Any) -> str | None:
    metric = getattr(args, "metric_id", None) if name in ("get_area_metric", "rank_areas_by_metric") else None
    slug = METRIC_GUIDE.get(metric) if metric else TOOL_GUIDE.get(name)
    if metric and slug is None:
        return f"{share_links.site_url()}/guide"
    return f"{share_links.site_url()}/guide/{slug}" if slug else None


def _area(args: Any, value: Mapping[str, Any]) -> str | None:
    return share_links.area_url(args.area_id) if getattr(args, "area_id", None) else None


def _flood(args: Any, value: Mapping[str, Any]) -> str | None:
    uprn = getattr(args, "uprn", None)
    return f"{share_links.site_url()}/property/{uprn}" if uprn and str(uprn).isdigit() else _area(args, value)


def _pack(args: Any, value: Mapping[str, Any]) -> str | None:
    return share_links.pack_url(args.area_id)


def _layer(args: Any, value: Mapping[str, Any]) -> str:
    return f"{share_links.site_url()}/?layer={quote(args.metric_id, safe='')}"


def _rents(args: Any, value: Mapping[str, Any]) -> str:
    ids = args.area_ids
    return share_links.area_url(ids[0]) if len(ids) == 1 else f"{share_links.site_url()}/?layer=typical-rent"


def _search(args: Any, value: Mapping[str, Any]) -> str | None:
    return value.get("briefUrl") or value.get("mapUrl")


def _home(args: Any, value: Mapping[str, Any]) -> str | None:
    uprn = value.get("uprn")
    if uprn and str(uprn).isdigit():
        return f"{share_links.site_url()}/property/{uprn}"
    return postcode_url(value.get("postcode"))


def _listing(args: Any, value: Mapping[str, Any]) -> str | None:
    return postcode_url(args.postcode)


def _schools(args: Any, value: Mapping[str, Any]) -> str:
    return f"{share_links.site_url()}/schools/rank"


def postcode_url(postcode: str | None) -> str | None:
    """The /postcode page of a postcode in any spelling ("e16an" -> /postcode/E1-6AN); None if it is not one."""
    normal = civic.normalise_postcode(postcode or "")
    return f"{share_links.site_url()}/postcode/{normal.replace(' ', '-')}" if normal else None


PAGES: dict[str, Callable[[Any, Mapping[str, Any]], str | None]] = {
    "get_area_metric": _area, "get_market_depth": _area, "get_area_overview": _area, "get_flood_risk": _flood,
    "find_similar_areas": _area, "get_commute": _area, "get_area_evidence_pack": _pack,
    "rank_areas_by_metric": _layer, "get_rent_levels": _rents,
    "find_areas": _search, "open_shared_search": _search, "match_areas": _search,
    "evaluate_custom_criterion": _search,
    "get_address_history": _home, "get_home_prices": _home, "assess_listing": _listing,
    "rank_schools": _schools,
}
