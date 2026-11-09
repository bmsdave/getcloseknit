"""Section payloads as facts, and the select paths into them (docs/architecture/mcp-data-api.md §6).

A section's payload (the web route's body) reads as a flat map of plain dotted paths: `rate`, `trend.changePercent`,
`types` (a list). Tile lists (standouts, layers) read as one fact per tile id, [value, rating]: `layers.air-no2`.
No indexes, wildcards, functions or filters: a path through a list maps over its items and keeps each item's id and
name. An unknown path is DataError unknown-field with didYouMean (difflib, cutoff 0.6, at most 3) and the valid paths.
"""
from __future__ import annotations

import difflib
from collections.abc import Mapping
from typing import Any

from .data_envelope import DataError, fact, rating

# Envelope and provenance keys of the web payloads: the data envelope carries them once (sources, caveats, withheld).
META = frozenset({
    "schemaVersion", "productReleaseId", "geographyId", "areaId", "withheld", "caveats", "source", "sources",
    "sourceVersion", "legend", "provenance", "checksum", "disclaimer", "salesDisclaimer", "rankScope", "attribution",
    "licence", "sourceUrls", "sourceUrl", "missingObservations", "observations", "previousNames", "criteria",
    "methodology", "methodologyPath", "notes", "latitude", "longitude", "location", "center", "bounds", "links",
    "confidence", "evidence", "dataMode",
})
ID_KEYS = ("id", "schoolId", "geographyId", "addressId", "urn", "uprn", "code", "slug")
NAME_KEYS = ("name", "displayName", "displayAddress", "title", "label", "category")
HOISTED = frozenset({"tiles", "layers"})
HEADLINE_FACTS = 12  # a section without declared headline paths shows its first 12 facts
HEADLINE_ITEMS, FULL_ITEMS = 3, 20
SERIES_YEARS = 10
DID_YOU_MEAN, VALID_SHOWN = 3, 40


def public_id(value: Any) -> Any:
    """Stored ids in their public form: uk:school:1 -> school:1, uk:region:E12… -> uk:rgn:E12…, uk:borough: -> lad."""
    if not isinstance(value, str):
        return value
    if value.startswith("uk:school:"):
        return "school:" + value[10:]
    if value.startswith("uk:region:"):
        return "uk:rgn:" + value[10:]
    if value.startswith("uk:borough:"):
        return "uk:lad:" + value[11:]
    return value


def is_tiles(items: Any) -> bool:
    """A list of rating tiles (standouts.tile_dict): one fact per tile id."""
    return (isinstance(items, list) and bool(items) and
            all(isinstance(item, dict) and "id" in item and "standing" in item and "display" in item for item in items))


def is_series(items: Any) -> bool:
    """A list of dated points (a trend, a by-year table): shown with detail full only."""
    return (isinstance(items, list) and bool(items) and
            all(isinstance(item, dict) and ("period" in item or "year" in item) for item in items) and
            not any(key in items[0] for key in ("id", "schoolId", "urn", "addressId")))


def tile_fact(tile: Mapping[str, Any]) -> list:
    """A tile as [value, rating]: the rating is the decile of its standing (better end high); neutral: none."""
    return fact(tile.get("value"), rating(tile.get("standing")))


def _last_years(points: list[dict]) -> list[dict]:
    years = sorted({str(point.get("year") or point.get("period") or "")[:4] for point in points})[-SERIES_YEARS:]
    return [point for point in points if str(point.get("year") or point.get("period") or "")[:4] in years]


def _item(item: Any, full: bool, keep_null: bool) -> Any:
    """A list item: its id (public form) and name first, then its own facts (one level)."""
    if not isinstance(item, dict):
        return item
    out: dict[str, Any] = {}
    for key in ID_KEYS:
        if item.get(key) is not None:
            out["id"] = public_id(item[key])
            break
    for key in NAME_KEYS:
        if isinstance(item.get(key), str):
            out["name"] = item[key]
            break
    out.update({path: value for path, value in flatten(item, full=full, keep_null=keep_null, depth=1).items()
                if path not in out and path not in ID_KEYS and path not in NAME_KEYS})
    return out


def flatten(payload: Mapping[str, Any], full: bool = True, keep_null: bool = False, depth: int = 3,
            prefix: str = "") -> dict[str, Any]:
    """The payload's facts by dotted path. Tile lists become {tile id: [value, rating]}; other lists of objects keep
    their items (id and name first), at most 3 (20 with full), a cut list with `<path>.total` beside it; dated series
    only with full (last 10 years)."""
    out: dict[str, Any] = {}
    for key, value in payload.items():
        if key in META:
            continue
        path = f"{prefix}{key}"
        if isinstance(value, dict):
            if depth > 0:
                out.update(flatten(value, full, keep_null, depth - 1, f"{path}."))
        elif is_tiles(value):
            # A section's own tile list (standouts tiles, layers layers) reads as one fact per tile at the top:
            # layers.air-no2, standouts.safety.
            base = "" if not prefix and key in HOISTED else f"{path}."
            out.update({f"{base}{tile['id']}": tile_fact(tile) for tile in value})
        elif isinstance(value, list):
            if is_series(value):
                if full:
                    out[path] = [_item(point, full, keep_null) for point in _last_years(value)]
                continue
            if not value:
                continue
            cap = FULL_ITEMS if full else HEADLINE_ITEMS
            out[path] = [_item(item, full, keep_null) for item in value[:cap]]
            if len(value) > cap:  # a cut list says how long it is (r5: a postcode's 31 homes read as 3)
                out[f"{path}.total"] = len(value)
        elif value is not None or keep_null:
            out[path] = value
    return out


def unwrap(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    """An evidence-envelope payload (market, pack: {value, confidence, evidence}) reads as its value."""
    value = payload.get("value")
    return value if isinstance(value, dict) and "evidence" in payload else payload


def headline(payload: Mapping[str, Any], paths: tuple[str, ...] = (), keep_null: bool = False) -> dict[str, Any]:
    """A section's headline facts: its declared paths (those present), else its first 12 facts without series."""
    facts = flatten(unwrap(payload), full=False, keep_null=keep_null)
    if paths:
        tiles = {tile["id"] for key in HOISTED if key in paths and is_tiles(payload.get(key)) for tile in payload[key]}
        return {path: value for path, value in facts.items()
                if path in paths or path.split(".", 1)[0] in paths or path in tiles}
    return dict(list(facts.items())[:HEADLINE_FACTS])


def pick(section: str, payload: Mapping[str, Any], rest: str, keep_null: bool = False) -> dict[str, Any]:
    """The facts under one path of a section (`rest` is the path after the section name). A path through a list maps
    over its items. Unknown: DataError unknown-field with didYouMean and the valid paths."""
    facts = flatten(unwrap(payload), full=True, keep_null=keep_null)
    if rest in facts:
        return {rest: facts[rest]}
    below = {path: value for path, value in facts.items() if path.startswith(rest + ".")}
    if below:
        return below
    for path, value in facts.items():  # a path through a list: schools.name maps over the schools
        if rest.startswith(path + ".") and isinstance(value, list) and value and isinstance(value[0], dict):
            key = rest[len(path) + 1:]
            if any(key in item for item in value):
                return {rest: [{k: item[k] for k in ("id", "name", key) if k in item} for item in value]}
    raise unknown_field(f"{section}.{rest}", [f"{section}.{path}" for path in paths_of(facts)])


def paths_of(facts: Mapping[str, Any]) -> list[str]:
    """Every selectable path of a flattened section: its facts, plus each list item's keys under the list's path."""
    paths = list(facts)
    for path, value in facts.items():
        if isinstance(value, list) and value and isinstance(value[0], dict):
            paths.extend(f"{path}.{key}" for key in value[0] if key != "id")
    return list(dict.fromkeys(paths))


def unknown_field(field: str, valid: list[str], listed_by: str | None = None, rest: str = "") -> DataError:
    """`valid` in full when short (it teaches the next call), else `listed_by` (the call that lists them all).
    `rest` is the path after an unknown section: each suggestion is the whole path with the section corrected."""
    suggestions = difflib.get_close_matches(field, valid, n=DID_YOU_MEAN, cutoff=0.6)
    shown: Any = valid if len(valid) <= VALID_SHOWN else (listed_by or valid[:VALID_SHOWN])
    tail = f".{rest}" if rest else ""
    return DataError("unknown-field", field=field + tail, didYouMean=[match + tail for match in suggestions],
                     valid=shown)


def split(path: Any) -> tuple[str, str]:
    """A select path as (section, rest); rest is "" for a section alone. Lower-case section, no spaces."""
    if not isinstance(path, str) or not path.strip() or " " in path.strip() or any(c in path for c in "[]*()=<>"):
        raise DataError("unknown-field", field=str(path), didYouMean=[],
                        valid="plain dotted paths such as safety.rate or layers.air-no2")
    section, _, rest = path.strip().partition(".")
    return section.lower(), rest
