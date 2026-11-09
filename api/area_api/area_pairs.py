"""The "<area> vs <area>" pairs (area-pairs.v1): neighbouring local authorities of the same region.

A pair shares a border or faces across water (migration 138, area_neighbour); never two councils of different
regions, and never every pair of a region (N² pages). Cut to the served scope: London's alone with
CLOSE_KNIT_ENGLAND off. Before migration 138 the list is empty, never an error.

The rows change only when new LADs are loaded, so they are read once and kept for PAIRS_TTL_SECONDS.
"""
from __future__ import annotations

import threading
import time
from typing import Any, Callable

from . import coverage
from .evidence import plain_place_name
from .scope import Scope

SCHEMA_VERSION = "area-pairs.v1"
PAIRS_TTL_SECONDS = 3600.0

PAIRS_SQL = """-- area-pairs:neighbours
SELECT n.a, ga.name AS a_name, n.b, gb.name AS b_name, n.region_id, n.across_water
FROM area_neighbour n
JOIN area_geography ga ON ga.id = n.a
JOIN area_geography gb ON gb.id = n.b
ORDER BY n.a, n.b"""

_lock = threading.Lock()
_cache: tuple[float, list[dict]] | None = None


def clear_cache() -> None:
    global _cache
    with _lock:
        _cache = None


def _read(connect: Callable[[], Any]) -> list[dict] | None:
    """Every stored pair; None without the table (before migration 138) or the database."""
    try:
        with connect() as connection:
            return list(connection.execute(PAIRS_SQL))
    except Exception:  # noqa: BLE001 - no area_neighbour yet is a normal state: no pairs
        return None


def _rows(connect: Callable[[], Any]) -> list[dict]:
    global _cache
    now = time.monotonic()
    with _lock:
        if _cache is not None and now - _cache[0] < PAIRS_TTL_SECONDS:
            return _cache[1]
    rows = _read(connect)
    if rows is not None:
        with _lock:
            _cache = (now, rows)
    return rows or []


def _side(area_id: str, name: str) -> dict:
    return {"id": area_id, "name": plain_place_name(name) or name}


def area_pairs(connect: Callable[[], Any], served: Scope) -> dict:
    """area-pairs.v1: each pair once (a < b by id) with both names as people say them and its region."""
    pairs = []
    for row in _rows(connect):
        code = row["region_id"].rsplit(":", 1)[-1]
        if served.regions is not None and code not in served.regions:
            continue
        pairs.append({
            "a": _side(row["a"], row["a_name"]), "b": _side(row["b"], row["b_name"]),
            "region": {"code": code, "name": coverage.REGIONS.get(code, code)},
            "acrossWater": bool(row["across_water"]),
        })
    return {"schemaVersion": SCHEMA_VERSION, "pairs": pairs}
