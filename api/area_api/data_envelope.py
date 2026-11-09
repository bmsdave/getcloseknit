"""The compact envelope of the MCP data API tools (docs/architecture/mcp-data-api.md §2, §10).

{schemaVersion, value, defs, nav?, related, page?, total?, next?, truncated, withheld?, sources, caveats}: compact
JSON, nulls left out (a flag-withheld key keeps its null), `defs` once per answer, one source row per release.
Errors are DataError(code, **fields); W3's registration turns one into an MCP error result.
"""
from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping
from typing import Any


# The size an answer costs: compact JSON (separators without spaces), as the budgets in §10 are measured.
SEPARATORS = (",", ":")


class DataError(ValueError):
    """A data tool's refusal: `body` is the compact JSON answer ({"error": code, ...fields}); `payload()` is the same
    answer with null fields left out, the form MCP and REST send."""

    def __init__(self, code: str, **fields: Any) -> None:
        self.code = code
        self.body = {"error": code, **fields}
        self.fields = {key: value for key, value in fields.items() if value is not None}
        super().__init__(json.dumps(self.body, separators=SEPARATORS, ensure_ascii=False, default=str))

    def payload(self) -> dict:
        return {"error": self.code, **self.fields}

    @property
    def status(self) -> int:
        return 404 if self.code == "not-found" else 400


def size(payload: Any) -> int:
    """Bytes of the payload as compact JSON, the measure every budget (§10) uses."""
    return len(json.dumps(payload, separators=(",", ":"), ensure_ascii=False, default=str).encode())


def rating(standing: Any) -> int | None:
    """A 0-100 standing (better end high) as a decile 1-10; None without one."""
    if not isinstance(standing, (int, float)) or isinstance(standing, bool):
        return None
    return max(1, min(10, int(standing // 10) + 1))


def fact(value: Any, rating_: int | None = None, quality: str | None = None) -> list:
    """A fact in the find_areas shape: [value, rating?, quality?], trailing nulls left out."""
    row = [value, rating_, quality]
    while len(row) > 1 and row[-1] is None:
        row.pop()
    return row


def source(release: str, metrics: Mapping[str, Any]) -> dict | None:
    """One source row for a source release, from the metric catalogue: {name, url, release}."""
    for metric in metrics.get("metrics", []):
        provenance = metric.get("provenance") or {}
        if provenance.get("release") == release:
            return compact({"name": provenance.get("sourceName"), "url": provenance.get("sourceUrl"),
                            "release": release})
    return None


def sources(releases: Iterable[str], metrics: Mapping[str, Any]) -> list[dict]:
    rows = (source(release, metrics) for release in dict.fromkeys(release for release in releases if release))
    return [row for row in rows if row]


def compact(value: Any, keep_null: Callable[[str], bool] = lambda key: False) -> Any:
    """Nulls, empty lists and empty dicts left out, recursively; `keep_null(key)` keeps a withheld key's null."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            item = compact(item, keep_null)
            if item is None or item == [] or item == {}:
                if item is None and keep_null(key):
                    out[key] = None
                continue
            out[key] = item
        return out
    if isinstance(value, list):
        return [compact(item, keep_null) for item in value]
    return value


def wrap(value: Any, *, schema_version: str, defs: Mapping[str, dict] | None = None, related: list | None = None,
         page: list[int] | None = None, total: int | None = None, next_: dict | None = None,
         truncated: bool = False, withheld: Iterable[str] = (), sources_: list[dict] | None = None,
         caveats: Iterable[str] = ()) -> dict:
    """The envelope. The caller passes only the defs its value uses."""
    body: dict[str, Any] = {"schemaVersion": schema_version, "value": value, "defs": dict(defs or {}),
                            "related": list(related or [])}
    if page is not None:
        body["page"] = page
    if total is not None:
        body["total"] = total
    if next_:
        body["next"] = next_
    body["truncated"] = truncated
    if held := sorted(set(withheld)):
        body["withheld"] = held
    body["sources"] = list(sources_ or [])
    body["caveats"] = list(dict.fromkeys(caveats))
    return body


def fit(body: dict, budget: int, cuts: Iterable[tuple[str, Callable[[dict], bool]]]) -> dict:
    """Apply `cuts` in order until the body is within `budget` bytes. Each cut changes the body in place and says
    whether it removed anything; a cut that did sets truncated and adds its caveat (what was cut, how to get it)."""
    for caveat, cut in cuts:
        if size(body) <= budget:
            break
        if cut(body):
            body["truncated"] = True
            body["caveats"] = list(dict.fromkeys([*body["caveats"], caveat]))
    return body
