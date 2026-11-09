"""Facts about other Close Knit calls that fit an answer, added to MCP answers as `alsoAvailable`.

The depth experiment (persona-runs, docs/research/mcp-depth-experiment.md) found that agents reach for a few core
calls and miss the rest; short facts after an answer halved their wrong-shape calls without changing the advice.
Each fact names a call the request did not use, in plain words: facts, never commands. At most MAX per answer.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping

from . import feature_flags

MAX = 3
Rule = tuple[Callable[[Mapping[str, Any]], bool], str]


def _missing(*names: str) -> Callable[[Mapping[str, Any]], bool]:
    return lambda args: not any(args.get(name) for name in names)


def _always(args: Mapping[str, Any]) -> bool:
    return True


def _later_page(args: Mapping[str, Any]) -> bool:
    page = args.get("page")
    return isinstance(page, int) and not isinstance(page, bool) and page > 1


def _pin_without_band(args: Mapping[str, Any]) -> bool:
    """Places arrive as PlaceInput from an MCP call and as dicts from other callers."""
    places = [place if isinstance(place, Mapping) else place.model_dump() for place in args.get("places") or ()]
    return feature_flags.reach_map() and any(
        place.get("latitude") is not None and not place.get("time_band") for place in places)


RULES: dict[str, tuple[Rule, ...]] = {
    "find_areas": (
        (_pin_without_band, "A place pinned in London takes time_band (weekday-day, weekday-pm, late-evening, "
                            "saturday) for trips outside the morning."),
        (_missing("custom"), "The person's own high-street criteria (independent cafés, nightlife, food variety; "
                             "describe_data(kind: \"custom\") lists them) can weigh this shortlist as "
                             "find_areas(custom=[{preset_id, importance}])."),
        (_missing("ranges"), "Any map layer (gigabit broadband, green share, noise, flood) can be a range here: "
                             "ranges=[{layer, scale: \"value\", min}], with must: true for a hard limit."),
        (_missing("liked_area_ids", "exclude_area_ids"), "Areas the person likes or rules out can be passed as "
                                                         "liked_area_ids / exclude_area_ids; find_similar_areas("
                                                         "area_id, cheaper: true) finds look-alikes for less."),
        (_always, "get(ids: [the 2-3 favourites]) compares them side by side in one call; get_commute gives "
                  "door-to-door minutes, line and changes to their places."),
    ),
    "query": (
        (_later_page, "filters (min/max, pct_min/pct_max, vs a reference, change over years, places inside) and "
                      "group_filters narrow the rows instead of paging."),
        (_missing("standouts"), "standouts: true adds the best rows from groups not on this page."),
        (_always, "get(ids) on a row reads its sections in full; its nav.up names the MSOA, local authority and "
                  "region for context."),
    ),
    "get": (
        (_missing("sections", "select"), "Sections by name (safety by type, noise, schools with Ofsted dates and "
                                         "admissions, market-by-type, hpi, flood, planning, nature, health) read "
                                         "one topic for every id in one call."),
    ),
    "get_places": (
        (_always, "query(filters=[{places: {category, min}}]) keeps only the areas with that many such places, "
                  "across a whole scope."),
    ),
    "search_places": (
        (_always, "A pinned place can be a find_areas place with mode and max_minutes (must: true for a hard "
                  "limit); the nearest of a kind uses category, brand, sport or top_school."),
    ),
    "describe_data": (
        (_always, "query(level, scope, sort: {metric}) ranks a whole scope by any metric listed here, with England "
                  "and region references in defs.refs."),
    ),
}


def facts(name: str, arguments: Mapping[str, Any]) -> list[str]:
    return [fact for applies, fact in RULES.get(name, ()) if applies(arguments)][:MAX]


def add(name: str, arguments: Mapping[str, Any], result: Any) -> Any:
    """`result` with its alsoAvailable facts; anything that is not a plain answer (an error result) is unchanged."""
    if not isinstance(result, dict) or result.get("isError") or "error" in result:
        return result
    found = facts(name, arguments)
    return {**result, "alsoAvailable": found} if found else result
