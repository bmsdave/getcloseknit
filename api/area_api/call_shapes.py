"""Call shapes assistants get wrong, read as the documented ones before validation.

Persona runs showed near-miss shapes: a priority's factor sent as `id`, a place's label as `name`, its point as
lat/lng, `sort` as a list, `limit` for page_size, must_haves as a list, more zones than find_areas takes. Each is
a synonym with one reading, or a cap that is safe to apply: it is rewritten to the documented form and said in the
answer's caveats (call_tool appends the notes), so nothing is read or dropped silently. A shape with two readings
(a priority with both id and factor) is left alone and fails validation as before.
"""
from __future__ import annotations

import copy
from typing import Any, Callable

from .matching import MAX_ZONES

Notes = list[str]

PLACE_SYNONYMS = (("name", "label"), ("lat", "latitude"), ("lng", "longitude"), ("lon", "longitude"))
# Place fields assistants send that the scoring cannot honour, with why; left out and named.
PLACE_UNSUPPORTED = {
    "max_changes": "places are scored on door-to-door minutes (max_minutes), not on changes; get_commute names "
                   "each route's lines and changes",
}
SORT_DIRECTION_SYNONYMS = ("order", "direction")
SORT_DIRECTIONS = {"asc": "asc", "ascending": "asc", "desc": "desc", "descending": "desc"}
LEVEL_SYNONYMS = {"region": "rgn", "regions": "rgn", "lsoas": "lsoa", "msoas": "msoa", "lads": "lad",
                  "local_authority": "lad", "local-authority": "lad", "la": "lad", "district": "lad",
                  "boroughs": "borough"}
LEVELS = ("lsoa", "msoa", "lad", "borough", "rgn")
# A filter's comparison as the bound it sets; min and max include the bound, which the note says.
COMPARISONS = {"<": "max", "<=": "max", "lt": "max", "lte": "max", ">": "min", ">=": "min", "gt": "min", "gte": "min"}
INCLUSIVE = "(min and max include the bound)"


def normalise(name: str, arguments: dict) -> tuple[dict, Notes]:
    """The arguments in their documented shape (a copy) and one sentence per rewrite."""
    shape = SHAPES.get(name)
    if shape is None:
        return arguments, []
    args, notes = copy.deepcopy(arguments), []
    shape(args, notes)
    return args, notes


def with_notes(answer: Any, notes: Notes) -> Any:
    """The answer with the notes after its own caveats."""
    if notes and isinstance(answer, dict):
        answer["caveats"] = [*answer.get("caveats", []), *notes]
    return answer


def _rename(item: dict, old: str, new: str, where: str) -> str | None:
    if old in item and new not in item:
        item[new] = item.pop(old)
        return f"{where}.{old} read as {new}"
    return None


def _priorities(args: dict, notes: Notes) -> None:
    for index, item in _dicts(args.get("priorities")):
        if note := _rename(item, "id", "factor", f"priorities[{index}]"):
            notes.append(f"{note}.")


def _places(args: dict, notes: Notes) -> None:
    for index, item in _dicts(args.get("places")):
        where = f"places[{index}]"
        renamed = [note for old, new in PLACE_SYNONYMS if (note := _rename(item, old, new, where))]
        if renamed:
            notes.append("; ".join(renamed) + ".")
        if "label" not in item:
            item["label"] = _place_label(item, index)
            notes.append(f"{where} had no label: named '{item['label']}'.")
        for key, why in PLACE_UNSUPPORTED.items():
            if key in item:
                notes.append(f"{where}.{key} ({item.pop(key)!r}) was not applied: {why}.")
        if "id" in item and _located(item):
            notes.append(f"{where}.id ({item.pop('id')!r}) was not used: a place is found by its "
                         "latitude/longitude, category or school.")


def _located(item: dict) -> bool:
    return any(item.get(key) is not None for key in ("latitude", "center", "any_of", "category", "top_school",
                                                     "school"))


def _place_label(item: dict, index: int) -> str:
    category = str(item.get("category") or "").replace("_", " ")
    if category and item.get("brand"):
        label = f"{item['brand']} {category}"
    elif category:
        label = f"Any {category}"
    elif item.get("top_school"):
        label = f"Top {item['top_school']} {item.get('school_phase') or 'secondary'} school"
    elif item.get("school"):
        label = "Matching school"
    else:
        label = f"Place {index + 1}"
    return label[:60]


def _zones(args: dict, notes: Notes) -> None:
    """Stations and local authorities together are at most MAX_ZONES: the first ones are searched (stations
    first, as the profile lists them), the rest named for a second call."""
    stations, boroughs = _list(args.get("near_stations")), _list(args.get("boroughs"))
    if len(stations) + len(boroughs) <= MAX_ZONES:
        return
    kept_stations = stations[:MAX_ZONES]
    kept_boroughs = boroughs[:MAX_ZONES - len(kept_stations)]
    left = stations[len(kept_stations):] + boroughs[len(kept_boroughs):]
    if "near_stations" in args:
        args["near_stations"] = kept_stations
    if "boroughs" in args:
        args["boroughs"] = kept_boroughs
    searched = [_zone_name(zone) for zone in kept_stations + kept_boroughs]
    notes.append(f"find_areas takes at most {MAX_ZONES} stations and local authorities together: searched "
                 f"{', '.join(searched)}; left out {', '.join(_zone_name(zone) for zone in left)}. Call again "
                 "with those, or pass regions for a wider search.")


def _zone_name(zone: Any) -> str:
    return str(zone.get("station_id")) if isinstance(zone, dict) else str(zone)


def _find_areas(args: dict, notes: Notes) -> None:
    _priorities(args, notes)
    _zones(args, notes)
    _places(args, notes)


def _query(args: dict, notes: Notes) -> None:
    level = args.get("level")
    if isinstance(level, str):
        read = LEVEL_SYNONYMS.get(level.strip().lower(), level.strip().lower())
        if read != level and read in LEVELS:
            args["level"] = read
            notes.append(f"level {level!r} read as {read!r}.")
    for sent, documented in (("metrics", "fields"), ("order_by", "sort")):
        if sent in args and documented not in args:
            args[documented] = args.pop(sent)
            notes.append(f"{sent} read as {documented}.")
    fields = args.get("fields")
    if isinstance(fields, str) and fields.strip():
        args["fields"] = [part.strip() for part in fields.split(",") if part.strip()]
        notes.append(f"fields takes a list: read as {args['fields']!r}.")
    if isinstance(args.get("filters"), dict):
        args["filters"] = [args["filters"]]
        notes.append("filters takes a list: the object read as [it].")
    for index, item in _dicts(args.get("filters")):
        _comparison(index, item, notes)
    sort = args.get("sort")
    if isinstance(sort, str) and sort.strip():
        args["sort"] = {"metric": sort.strip()}
        notes.append(f"sort takes an object: {sort!r} read as {{metric: {sort.strip()!r}}}.")
    elif isinstance(sort, list) and sort and all(isinstance(item, dict) for item in sort):
        args["sort"] = sort[0]
        if len(sort) == 1:
            keys = ", ".join(sort[0])
            notes.append(f"sort takes one object: [{{{keys}}}] read as {{{keys}}}.")
        else:
            rest = "; ".join(repr(item) for item in sort[1:])
            notes.append(f"sort takes one object: sorted by its first entry; not applied: {rest} (a query sorts "
                         "by one key; sort {standing: [metrics]} ranks on several).")
    if isinstance(args.get("sort"), dict):
        sort = args["sort"]
        for key in SORT_DIRECTION_SYNONYMS:
            if "dir" not in sort and str(sort.get(key)).lower() in SORT_DIRECTIONS:
                sort["dir"] = SORT_DIRECTIONS[str(sort.pop(key)).lower()]
                notes.append(f"sort.{key} read as dir.")
        sent = sort.get("dir")
        if isinstance(sent, str) and SORT_DIRECTIONS.get(sent.lower(), sent) != sent:
            sort["dir"] = SORT_DIRECTIONS[sent.lower()]
            notes.append(f"sort.dir {sent!r} read as {sort['dir']!r}.")
    if "limit" in args and "page_size" not in args:
        args["page_size"] = args.pop("limit")
        notes.append("limit read as page_size.")


def _comparison(index: int, item: dict, notes: Notes) -> None:
    """A filter sent as {op, value} or with lt/lte/gt/gte keys, as the min or max it sets. One with two readings
    (op '=', or lt beside max) is left to validation."""
    if "op" in item and "value" in item:
        bound = COMPARISONS.get(str(item["op"]).strip())
        if bound is None or bound in item:
            return
        op = item.pop("op")
        item[bound] = item.pop("value")
        notes.append(f"filters[{index}] {{op: {op!r}, value}} read as {bound} {INCLUSIVE}.")
        return
    keys = [key for key in ("lt", "lte", "gt", "gte") if key in item]
    bounds = [COMPARISONS[key] for key in keys]
    if not keys or len(set(bounds)) < len(bounds) or any(bound in item for bound in bounds):
        return
    for key, bound in zip(keys, bounds):
        item[bound] = item.pop(key)
    read = ", ".join(f"{key} read as {bound}" for key, bound in sorted(zip(keys, bounds), key=lambda pair: pair[1] != "min"))
    notes.append(f"filters[{index}] {read} {INCLUSIVE}.")


def _watch_spec(args: dict, notes: Notes) -> None:
    must = args.get("must_haves")
    if isinstance(must, list) and all(isinstance(item, str) for item in must):
        args["must_haves"] = "; ".join(item.strip() for item in must if item.strip())
        notes.append("must_haves takes one text: the list was joined with '; '.")


def _get(args: dict, notes: Notes) -> None:
    ids = args.get("ids")
    if isinstance(ids, str):
        args["ids"] = [ids]
        notes.append(f"ids takes a list: {ids!r} read as {[ids]!r}.")


def _dicts(value: Any) -> list[tuple[int, dict]]:
    """(index, item) for each object in a list argument; the index is the item's own, for the notes."""
    return [(index, item) for index, item in enumerate(_list(value)) if isinstance(item, dict)]


def _list(value: Any) -> list:
    return value if isinstance(value, list) else []


SHAPES: dict[str, Callable[[dict, Notes], None]] = {
    "find_areas": _find_areas,
    "get_commute": _places,
    "query": _query,
    "build_watch_spec": _watch_spec,
    "get": _get,
}
