"""nav of a `get` item (docs/architecture/mcp-data-api.md §9): up, inside, nearby, act; at most 3 each.

An entry is {id, name} (an area above or inside) or {call: {tool, args}, label} (where to go next). Calls are
suggestions the agent may make, never commands to the user.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from . import area_pages, coverage, evidence
from .data_ids import Named

CAP = 3
UP_KINDS = {"lsoa": ("msoa", "lad"), "msoa": ("lad",), "lad": ()}
CHILD = {"rgn": "lad", "lad": "msoa", "msoa": "lsoa"}


def _call(tool: str, label: str, **args: Any) -> dict:
    return {"call": {"tool": tool, "args": args}, "label": label}


def _trail_up(reader: Any, area_id: str, cancel: Callable[[], bool] | None, include_self: bool) -> list[dict]:
    """The areas above one area, nearest first, then its region: from the trail route (area_pages.trail)."""
    try:
        trail = area_pages.trail(reader, area_id, cancel=cancel)
    except evidence.EvidenceError:
        return []
    rows = [row for row in reversed(trail.get("areas", [])) if include_self or row["geographyId"] != area_id]
    up = [{"id": row["geographyId"], "name": row.get("displayName") or row.get("name")} for row in rows]
    region = trail.get("region") or {}
    if region.get("code"):
        up.append({"id": f"uk:rgn:{region['code']}", "name": region.get("name") or coverage.region_name(region["code"])})
    return up


def up(reader: Any, named: Named, cancel: Callable[[], bool] | None = None) -> list[dict]:
    kind = named.ref.kind
    if kind in UP_KINDS:
        return _trail_up(reader, named.area_id, cancel, include_self=False)[:CAP]
    if kind in ("pc", "uprn", "school", "place") and named.area_id:
        return _trail_up(reader, named.area_id, cancel, include_self=True)[:CAP]
    return []


def inside(named: Named, children: dict | None = None) -> list[dict]:
    """What is inside: up to 2 named child areas and the call that lists all; an LSOA's places and schools."""
    kind, public_id = named.ref.kind, named.ref.public_id
    if kind in CHILD:
        rows = [{"id": row["id"], "name": row["name"]} for row in (children or {}).get("areas", [])[:CAP - 1]]
        count = (children or {}).get("count")
        label = f"all {count} {CHILD[kind].upper()}s inside" if count is not None else f"the {CHILD[kind].upper()}s inside"
        return [*rows, _call("query", label, level=CHILD[kind], scope=public_id)][:CAP]
    if kind == "lsoa":
        return [_call("get_places", "places inside", area=public_id),
                _call("get", "schools nearby", ids=[public_id], sections=["schools"])]
    if kind == "pc":
        return [_call("get", "homes in this postcode", ids=[public_id], sections=["homes"])]
    return []


def nearby(named: Named, above: list[dict]) -> list[dict]:
    """Similar areas, and the item's ranking among its kind inside the area above it (its LAD, a LAD's region)."""
    kind, public_id = named.ref.kind, named.ref.public_id
    scope = next((row["id"] for row in above if row["id"].startswith(("uk:lad:", "uk:rgn:"))), None)
    ranking = [_call("query", "its ranking", level=kind, scope=scope)] if scope and kind in ("lsoa", "msoa", "lad") else []
    if kind in ("lsoa", "msoa"):
        return [_call("get", "similar areas", ids=[public_id], sections=["similar"]), *ranking]
    if kind == "lad":
        return ranking
    if kind in ("pc", "uprn", "place", "school") and named.area_id:
        return [_call("get_places", "places near it", near=public_id)]
    return []


def act(named: Named, ids: list[str]) -> list[dict]:
    kind, public_id = named.ref.kind, named.ref.public_id
    entries = [_call("get", "compare these", ids=ids)] if len(ids) > 1 else []
    # The helpers take an LSOA (theirs is the home search's id): the agent adds the price or the places.
    lsoa = public_id if kind == "lsoa" else named.area_id if kind in ("pc", "uprn", "place") else None
    if lsoa:
        entries.append(_call("get_listing_search_links", "homes for sale or rent (add max_price)", area_ids=[lsoa]))
        entries.append(_call("get_commute", "door-to-door times (add places)", area_id=lsoa))
        entries.append(_call("build_watch_spec", "watch new listings (add name, max_price)", area_ids=[lsoa]))
    return entries[:CAP]


def nav(reader: Any, named: Named, ids: list[str], children: dict | None = None,
        cancel: Callable[[], bool] | None = None) -> dict:
    above = up(reader, named, cancel)
    out = {"up": above, "inside": inside(named, children), "nearby": nearby(named, above), "act": act(named, ids)}
    return {relation: entries for relation, entries in out.items() if entries}
