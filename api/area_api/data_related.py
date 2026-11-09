"""Related facts for `get` (docs/architecture/mcp-data-api.md §9): what the user did not ask for and should know.

At most 3 per answer, about the asked areas: a standouts tile in its region's best or worst tenth (rating 10 or 1)
whose key the answer does not already hold, in a fixed priority. Facts in plain words, never commands or advice, and
never about people (the tiles hold no Census or people metric; PEOPLE guards the list anyway).
"""
from __future__ import annotations

from typing import Any, Callable, Mapping

from . import answer_cache, data_ids, data_sections
from .data_envelope import rating
from .data_ids import Named
from .toolspec import ToolContext

MAX = 3
MAX_ITEMS = 3  # areas read for related facts: one standouts call each
# Safety, schools, flood, noise, price, green first (§9), then the rest of the tiles.
PRIORITY = ("safety", "schools", "flood", "noise", "price", "nature", "air", "station-walk", "gp", "cycling",
            "food-hygiene")
PEOPLE = frozenset({"people", "census", "ethnicity", "religion", "deprivation", "income", "social-renting"})


def builder(context: ToolContext, args: Any) -> Callable[[dict], list] | None:
    """The `related` callback for data_get.get: only when the call picked paths or sections (a summary already holds
    every standouts tile, so there is nothing it did not ask for)."""
    if not args.select and not args.sections:
        return None
    return lambda body: related(context, body)


def related(context: ToolContext, body: dict) -> list[dict]:
    held = _keys(body.get("value"))
    out: list[dict] = []
    for item in body.get("value", {}).get("items", [])[:MAX_ITEMS]:
        ref = data_ids.parse(item["id"])
        if ref.kind not in data_ids.AREA_KINDS:
            continue
        try:
            payload = data_sections.run("standouts", context.reader, Named(ref, item.get("name") or ref.public_id,
                                                                           ref.key), context.cancel)
        except Exception:  # noqa: BLE001 - related facts are extra: a failed read leaves them out
            answer_cache.spoil()
            continue
        for tile in _ranked(payload.get("tiles") or []):
            if tile["id"] in held or tile.get("section") in held or tile["id"] in PEOPLE:
                continue
            out.append({"key": tile["id"], "id": item["id"],
                        "fact": words(tile, (payload.get("rankScope") or {}).get("name"))})
            body.setdefault("defs", {}).setdefault(tile["id"], _def(tile))
            held.add(tile["id"])
            if len(out) >= MAX:
                return out
    return out


def words(tile: Mapping[str, Any], scope_name: str | None) -> str:
    """'Safety: better than 9 in 10 London areas (very low crime)'."""
    standing = tile["standing"]
    where = f"{scope_name} areas" if scope_name else "areas in its region"
    if standing >= 50:
        text = f"{tile['label']}: better than {min(9, int(standing // 10))} in 10 {where}"
    else:
        text = f"{tile['label']}: worse than {min(9, int((100 - standing) // 10))} in 10 {where}"
    return f"{text} ({tile['display']})" if tile.get("display") else text


def _ranked(tiles: list[dict]) -> list[dict]:
    extreme = [tile for tile in tiles if tile.get("available") is not False and rating(tile.get("standing")) in (1, 10)]
    order = {tile_id: index for index, tile_id in enumerate(PRIORITY)}
    return sorted(extreme, key=lambda tile: order.get(tile["id"], len(order)))


def _def(tile: Mapping[str, Any]) -> dict:
    return {key: value for key, value in (("what", tile.get("label")), ("period", tile.get("period")),
                                          ("better", "high standing")) if value}


def _keys(value: Any) -> set[str]:
    """Every key and dotted-path head in the answer's value: what it already says."""
    found: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            found.add(str(key))
            found.add(str(key).split(".")[0])
            found |= _keys(item)
    elif isinstance(value, list):
        for item in value:
            found |= _keys(item)
    return found
