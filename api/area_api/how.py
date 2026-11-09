"""How an answer was made, on the answer itself: agents that get numbers without the rules for reading them build
misleading searches, and a guide they have to find on their own is rarely read.

`how` holds `line`, one short sentence, `read`, the get calls that explain this answer's figures (for: the fields each
one covers), and `url`, the page for people. `note`, the longer text, comes the first time a method appears in a
conversation. A note is the guide's own text, so it has one source with the site; only what no guide explains is
written here.

Attached after the answer cache, on a new dict: it is per conversation and never kept. A session tag from an address
(usage.DERIVED_SESSION_PREFIX) is everyone behind it, not one conversation, so without a real session there is no
note: the line and the calls still say where to read. Nothing here may fail a call.
"""
from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Mapping

from . import data_catalogue, data_guides, usage
from .toolspec import ToolContext

logger = logging.getLogger(__name__)

HOW_SECTION = "how-we-calculate-it"
ADMISSIONS = "guide:schools-101#admissions-catchment-and-the-last-distance-offered"
LINE_CAP = 120
NOTE_CAP = 400
MAX_READS = 3
MAX_SEEN = 50_000


def guide_id(slug: str) -> str:
    return f"{data_guides.PREFIX}{slug}#{HOW_SECTION}"


def _guide_note(slug: str) -> str:
    """The guide's calculation as far as whole lines fit the cap."""
    lines = data_guides.sections(data_guides.article(data_guides.PREFIX + slug))[HOW_SECTION].splitlines()[1:]
    note = ""
    for line in (line.removeprefix("- ").strip() for line in lines):
        if line and len(note) + len(line) + 1 > NOTE_CAP:
            break
        note = f"{note} {line}".strip()
    return note


@dataclass(frozen=True)
class Method:
    guide: str
    line: str
    written_note: str | None = None  # only where no guide explains it

    def call_id(self) -> str:
        return guide_id(self.guide)

    def note(self) -> str:
        return self.written_note or _guide_note(self.guide)


MINUTES_NOTE = ("Transit minutes are door-to-door from our route planner on TfL timetables, weekday 08:00-09:00. On a "
                "measured row TfL's Journey Planner goes to the commute hub and the walk on is our estimate, so "
                "quote its range. National Rail is not fully modelled, so a row that depends on it is an estimate. "
                "Nearest-of-a-kind minutes can be straight-line estimates, and each row says which.")
FIGURES_LINE = "Each figure's method is in the guide calls below."
MATCH_LINE = "Order follows rankBasis; score is a weighted geometric mean of the fits, so a fit of 0 makes it 0."

METHODS: dict[str, Method] = {
    "find_areas": Method("your-match", MATCH_LINE),
    "find_similar_areas": Method("your-match", "How areas are matched and compared is in the guide call below."),
    "match_areas": Method("your-match", MATCH_LINE),
    "assess_listing": Method("typical-price", "Compares the listing with same-type sales nearby; never a valuation."),
    "get_commute": Method("getting-around", "Minutes are door-to-door at the morning peak; check confidence and flags.",
                          MINUTES_NOTE),
    "get_places": Method("getting-around", "Minutes are walked by street where we can, else straight-line and marked.",
                         MINUTES_NOTE),
    "get": Method("reading-the-map", FIGURES_LINE),
    "query": Method("reading-the-map", FIGURES_LINE),
}
NO_FIGURES = frozenset({"build_watch_spec", "describe_data", "get_listing_search_links", "open_shared_search",
                        "search_places", "send_feedback"})

SECTION_GUIDES = {
    "profile": "reading-the-map", "pack": "reading-the-map", "market-by-type": "typical-price",
    "market": "typical-price", "recent-sales": "sold-prices", "nearby-sales": "local-market", "history": "sold-prices",
    "schools": "schools", "school": "schools", "noise": "noise", "nature": "nature", "people": "people-and-homes",
    "homes": "people-and-homes", "places": "getting-around", "civic": "local-government", "flood": "flood",
    "property": "energy-rating", "home": "energy-rating", "safety": "crime", "hpi": "price-trend", "rents": "home-cost",
    "rent-trend": "home-cost", "council-tax": "local-government", "planning-trends": "planning",
    "layers": "reading-the-map",
}
NO_GUIDE_SECTIONS = frozenset({"future-transport", "similar", "trail", "inside", "sector", "place", "card", "build-age",
                               "health", "kids", "standouts", "pipeline", "short-lets", "ownership", "mobile",
                               "location", "hmo"})

_seen: OrderedDict[tuple[str, str], None] = OrderedDict()
_lock = threading.Lock()


def reset() -> None:
    with _lock:
        _seen.clear()


def _first_use(session: str | None, method: str) -> bool:
    if not session or session.startswith(usage.DERIVED_SESSION_PREFIX):
        return False
    key = (session, method)
    with _lock:
        if key in _seen:
            return False
        _seen[key] = None
        while len(_seen) > MAX_SEEN:
            _seen.popitem(last=False)
    return True


def _sections(args: Mapping[str, Any]) -> list[str]:
    asked = args.get("sections")
    return asked if isinstance(asked, list) else []


def _criteria(args: Mapping[str, Any]) -> list[str]:
    """The metric-like ids a find_areas call ranked or limited on, as the caller sent them."""
    rows = [*(args.get("priorities") or []), *(args.get("ranges") or [])]
    found = [row.get("factor") or row.get("layer") for row in rows if isinstance(row, Mapping)]
    return [key for key in found if isinstance(key, str)]


def _metric_guides(context: ToolContext, keys: list[str]) -> dict[str, list[str]]:
    """Guide slug -> the metric ids of this answer it explains."""
    if not keys:
        return {}
    try:
        metrics = {row["id"]: row for row in context.reader.list_metrics(cancel=context.cancel)["metrics"]}
    except Exception:  # noqa: BLE001 - `how` is a help: the answer stands without it
        logger.warning("how: metric catalogue unavailable", exc_info=True)
        return {}
    found: dict[str, list[str]] = {}
    for key in keys:
        metric = metrics.get(key.split(".")[0])
        if metric is not None:
            found.setdefault(data_catalogue.theme_of(metric), []).append(key)
    return found


def _read(fields: list[str], guide: str) -> dict:
    return {"for": fields[:4], "call": {"tool": "get", "args": {"ids": [guide]}}}


def _reads(name: str, context: ToolContext, args: Mapping[str, Any], answer: Mapping[str, Any], method: Method) -> list[dict]:
    wanted: dict[str, list[str]] = {method.guide: [name]} if name not in ("get", "query") else {}
    if name == "find_areas":
        for slug, fields in _metric_guides(context, _criteria(args)).items():
            wanted.setdefault(slug, []).extend(fields)
        if args.get("places"):
            wanted.setdefault("getting-around", []).append("places")
    if name in ("get", "query"):
        for section in _sections(args):
            if section in SECTION_GUIDES:
                wanted.setdefault(SECTION_GUIDES[section], []).append(section)
        wanted.update(_metric_guides(context, list(answer.get("defs") or {})))
    known = data_guides.known_slugs()
    rows = [_read(fields, guide_id(slug)) for slug, fields in wanted.items() if slug in known]
    if name == "find_areas" and any(isinstance(place, Mapping) and place.get("top_school")
                                    for place in args.get("places") or []):
        rows.insert(1, _read(["top_school"], ADMISSIONS))  # nearness gives no place at a selective school
    return rows[:MAX_READS] or [_read([name], method.call_id())]


def attach(name: str, context: ToolContext, args: Mapping[str, Any], answer: Any) -> Any:
    """The answer with its `how`; a tool with no figures, a guide read or a non-dict answer as it came. MCP only:
    /api/v2/tools answers stay as their contract says."""
    method = METHODS.get(name)
    if method is None or not isinstance(answer, dict) or answer.get("schemaVersion") == data_guides.SCHEMA_VERSION:
        return answer
    try:
        return {**answer, "how": _how(name, context, args, answer, method)}
    except Exception:  # noqa: BLE001 - `how` is a help: the answer stands without it
        logger.warning("how: no block for %s", name, exc_info=True)
        return answer


def _how(name: str, context: ToolContext, args: Mapping[str, Any], answer: Mapping[str, Any], method: Method) -> dict:
    reads = _reads(name, context, args, answer, method)
    how: dict[str, Any] = {"line": method.line, "read": reads}
    slug = reads[0]["call"]["args"]["ids"][0].removeprefix(data_guides.PREFIX).partition("#")[0]
    how["url"] = data_guides.page_url(slug)
    if _first_use(context.session, name if name not in ("get", "query") else f"{name}:{slug}"):
        how["note"] = method.written_note or _guide_note(slug)
    return how
