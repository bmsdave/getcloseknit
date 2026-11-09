"""Whole answers of read-only data tools, kept in this process's memory.

MCP is JSON-RPC over one POST /mcp and every reply echoes its call's id, so no HTTP cache can hold an answer: this one
sits around the tool's handler (tools.call_tool), with CLOSE_KNIT_ANSWER_CACHE=1 (the mcp service, one process).

An entry is the handler's answer for one (tool, canonical arguments, active release, day, flag state), so a data
release retires entries by itself. The day is there because answers hold dated things that no release changes: TfL
check links, this month's default period, an old tool's last day. What is per call is added after the handler, on a
copy, and stays per call: call ids, shape notes, links with the client family, usage events and rate limits.

Never kept: an error (it raises past this module), an empty answer, and an answer that went on without something it
should have had (a caller says so with `spoil()`: TfL gave no answer, a layer's query failed, time ran out before a
section or layer was read). An unloaded layer that reads as a normal state says nothing, so a query failing inside one
is kept until the day ends.

`seen` reports each call to the usage event: `repeat`, a short salted tag of (tool, arguments, release) with no day,
so repeats across days count too, and `hit` for the tools kept here. docs/product-analytics.md reads them.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import logging
import os
import threading
from collections import OrderedDict
from contextvars import ContextVar
from typing import Any, Callable, Hashable

from pydantic import BaseModel

from . import card_cache, feature_flags, live_tfl, release_store, usage

logger = logging.getLogger(__name__)

# Tools answering from the release alone, the same for everyone. Left out on purpose: get_commute (asks TfL each call,
# with today's disruption), get_listing_search_links (its /go links carry the session), send_feedback (writes),
# assess_listing, build_watch_spec, open_shared_search and evaluate_custom_criterion (add them when `repeat` shows it).
CACHED_TOOLS = frozenset({
    "describe_data", "get", "query", "get_places", "find_areas", "find_similar_areas", "match_areas", "search_places",
    "search_areas", "list_metrics", "list_custom_presets", "list_school_measures", "rank_schools",
    "rank_areas_by_metric", "get_area_metric", "get_area_overview", "get_area_evidence_pack", "get_home_prices",
    "get_address_history", "get_market_depth", "get_nearby_sales_summary", "get_flood_risk", "get_rent_levels",
})
# Free text from strangers has no business in a repeat tag, however one-way.
UNCOUNTED_TOOLS = frozenset({"send_feedback"})
MAX_ENTRIES = 2000
MAX_BYTES = 64 * 1024 * 1024
MAX_ANSWER_BYTES = 4 * 1024 * 1024


class Answers:
    """A bounded, thread-safe LRU of encoded answers, capped in entries and bytes."""

    def __init__(self, max_entries: int = MAX_ENTRIES, max_bytes: int = MAX_BYTES,
                 max_answer: int = MAX_ANSWER_BYTES) -> None:
        self.max_entries, self.max_bytes, self.max_answer = max_entries, max_bytes, max_answer
        self.bytes = 0
        self._items: OrderedDict[Hashable, bytes] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: Hashable) -> bytes | None:
        with self._lock:
            body = self._items.get(key)
            if body is not None:
                self._items.move_to_end(key)
            return body

    def put(self, key: Hashable, body: bytes) -> None:
        if len(body) > self.max_answer:
            return
        with self._lock:
            self.bytes += len(body) - len(self._items.get(key, b""))
            self._items[key] = body
            self._items.move_to_end(key)
            while len(self._items) > self.max_entries or self.bytes > self.max_bytes:
                self.bytes -= len(self._items.popitem(last=False)[1])

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self.bytes = 0


_answers = Answers()
# The running call's list; anything in it means the answer is not to be kept.
_spoiled: ContextVar[list[bool] | None] = ContextVar("close_knit_answer_spoiled", default=None)


def clear() -> None:
    _answers.clear()


def enabled() -> bool:
    return os.environ.get("CLOSE_KNIT_ANSWER_CACHE", "").strip() == "1"


def today() -> datetime.date:
    return datetime.date.today()


def spoil() -> None:
    """The running answer went on without something it should have had: give it, but do not keep it. Call it on the
    call's own thread: a pool's threads do not see the call's context."""
    spoiled = _spoiled.get()
    if spoiled is not None:
        spoiled.append(True)


def call_key(name: str, args: BaseModel, release: str) -> str:
    """One call's identity. Validated arguments are canonical (a near-miss shape and an old id read as the current
    ones); unset stays out because query treats it differently from a default it was given."""
    canonical = args.model_dump(mode="json", exclude_unset=True)
    text = json.dumps([name, release, canonical], sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def _keepable(answer: Any) -> bool:
    return isinstance(answer, dict) and answer.get("value", True) is not None and answer.get("confidence") != "none"


def _kept_run(key: Hashable, run: Callable[[], Any]) -> Any:
    spoiled: list[bool] = []
    token = _spoiled.set(spoiled)
    try:
        answer = run()
    finally:
        _spoiled.reset(token)
    if not spoiled and _keepable(answer):
        try:
            _answers.put(key, release_store.encode(answer))
        except Exception:  # noqa: BLE001 - a call must not fail because its answer could not be kept
            logger.warning("answer cache: answer not kept", exc_info=True)
    return answer


def through(name: str, context: Any, args: BaseModel, run: Callable[[], Any], seen: dict[str, Any] | None = None) -> Any:
    """`run()`'s answer, from memory when this call was answered before. Each hit is a fresh copy, so a caller may
    add to it."""
    if name in UNCOUNTED_TOOLS or (seen is None and not enabled()):
        return run()
    release = card_cache.release_id(context.reader)
    if not release:
        return run()
    key = call_key(name, args, release)
    report = seen if seen is not None else {}
    report["repeat"] = usage.repeat_tag(key)
    # The warm-up's offline find_areas holds modelled minutes where a person's call holds TfL's.
    if name not in CACHED_TOOLS or not enabled() or live_tfl.offline_now():
        return run()
    kept = (key, today(), feature_flags.preview())
    body = _answers.get(kept)
    report["hit"] = body is not None
    return release_store.decode(body) if body is not None else _kept_run(kept, run)
