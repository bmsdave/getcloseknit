"""Old tool names as 30-day aliases of the data API calls (docs/architecture/mcp-data-api.md §11).

Until SUNSET an old tool answers as before, plus `moved: {to: {tool, args}, until}` and one caveat; its listing keeps
its old schema with the one-line description "Moved: use <call>. Answers until <date>." From SUNSET on it answers the
`moved` error with the new call and no data. find_similar_areas and match_areas are not aliases yet: their new call,
find_areas(like:), does not exist.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Callable

from .data_envelope import DataError

# The day the data API deploys; the aliases answer for ALIAS_DAYS after it. usage counts calls per alias name.
DEPLOY_DATE = date(2026, 10, 31)
ALIAS_DAYS = 30
SUNSET = (DEPLOY_DATE + timedelta(days=ALIAS_DAYS)).isoformat()
UPRN = "uprn:<the home's UPRN>"


def _ids(args: Any, *names: str) -> list[str]:
    for name in names:
        value = getattr(args, name, None)
        if value:
            return list(value) if isinstance(value, list) else [str(value)]
    return []


def _home(args: Any) -> list[str]:
    ref = str(getattr(args, "property_ref", "") or "")
    return [f"uprn:{ref}"] if ref.isdigit() else [UPRN]


def _flood(args: Any) -> list[str]:
    if getattr(args, "uprn", None):
        return [f"uprn:{args.uprn}"]
    if getattr(args, "postcode", None):
        return [f"pc:{args.postcode}"]
    return _ids(args, "area_id")


def _rank(args: Any) -> dict:
    out = {"saved": f"metric:{args.metric_id}"}
    if getattr(args, "region", None):
        out["scope"] = args.region
    return out


def _custom(args: Any) -> dict:
    if getattr(args, "preset_id", None):
        return {"saved": f"custom:{args.preset_id}"}
    return {"filters": [{"custom": "<criterion>"}]}


def _with(base: dict, **extra: Any) -> dict:
    return {**base, **{key: value for key, value in extra.items() if value}}


# old name -> (new tool, the call in words for the description, the old call's arguments -> the new call's)
MOVES: dict[str, tuple[str, str, Callable[[Any], dict]]] = {
    "get_area_overview": ("get", "get([id])", lambda a: {"ids": _ids(a, "area_id")}),
    "get_area_evidence_pack": ("get", 'get([id], sections: ["pack"])',
                               lambda a: {"ids": _ids(a, "area_id"), "sections": ["pack"]}),
    "get_area_metric": ("get", 'get([id], select: ["layers.<metric>"])',
                        lambda a: _with({"ids": _ids(a, "area_id"), "select": [f"layers.{a.metric_id}"]},
                                        period=getattr(a, "period", None))),
    "get_flood_risk": ("get", 'get([pc | uprn | id], select: ["flood"])',
                       lambda a: {"ids": _flood(a), "select": ["flood"]}),
    "get_rent_levels": ("get", 'get([id], select: ["rents"])',
                        lambda a: {"ids": _ids(a, "area_ids"), "select": ["rents"]}),
    "get_market_depth": ("get", 'get([id], select: ["market"])',
                         lambda a: {"ids": _ids(a, "area_id"), "select": ["market"]}),
    "get_nearby_sales_summary": ("get", 'get(["uprn:…"], select: ["nearby-sales"])',
                                 lambda a: {"ids": [UPRN], "select": ["nearby-sales"]}),
    "get_home_prices": ("get", 'get(["uprn:…"])', lambda a: {"ids": _home(a)}),
    "get_address_history": ("get", 'get(["uprn:…"], select: ["history"])',
                            lambda a: {"ids": [UPRN], "select": ["history"]}),
    "rank_areas_by_metric": ("query", 'query(saved: "metric:<id>")', _rank),
    "rank_schools": ("query", 'query(kind: "school")', lambda a: {"kind": "school"}),
    "list_metrics": ("describe_data", "describe_data()", lambda a: {}),
    "list_school_measures": ("describe_data", 'describe_data(kind: "school")', lambda a: {"kind": "school"}),
    "evaluate_custom_criterion": ("query", 'query(saved: "custom:<preset>")', _custom),
    "list_custom_presets": ("describe_data", 'describe_data(kind: "custom")', lambda a: {"kind": "custom"}),
    "search_areas": ("search_places", "search_places(q)", lambda a: {"q": getattr(a, "q", "")}),
}


def today() -> str:
    return date.today().isoformat()


def description(name: str) -> str:
    return f"Moved: use {MOVES[name][1]}. Answers until {SUNSET}."


def move(name: str, args: Any) -> dict:
    tool, _, build = MOVES[name]
    return {"tool": tool, "args": build(args)}


def call(name: str, args: Any, handler: Callable[[], dict]) -> dict:
    """The old answer with `moved` and a caveat before SUNSET; the `moved` error, with no data, from SUNSET on."""
    to = move(name, args)
    if today() >= SUNSET:
        raise DataError("moved", to=to)
    result = handler()
    if not isinstance(result, dict):
        return result
    caveat = f"{name} has moved to {to['tool']} and answers until {SUNSET}; call {MOVES[name][1]} instead."
    return {**result, "moved": {"to": to, "until": SUNSET},
            "caveats": [*(result.get("caveats") or []), caveat]}  # the old caveats keep their order
