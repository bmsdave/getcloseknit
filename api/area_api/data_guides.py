"""The site's guide articles for agents: describe_data(kind: "guide") lists them, get(ids: ["guide:crime"]) reads them.

guides.json is generated from the articles the site renders (web/scripts/guides-json.tsx; a web test fails when it is
stale), so the text has one source and an agent reads what a person reads. A guide is the same in every release and
scope and reads no data, so it answers with the database down, and get's place in the answer cache covers it.
A section reads alone: guide:crime#how-we-calculate-it, so an answer's `how` (how.py) points at the part that explains it.
"""
from __future__ import annotations

import difflib
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import share_links
from .data_envelope import DataError, fit, wrap

SCHEMA_VERSION = "tool-guide.v1"
PREFIX = "guide:"
LIST_HINT = "describe_data(kind: 'guide') lists the guides"
READ_HINT = "get(ids: ['guide:crime']) reads one"
BUDGET = 30720


@lru_cache(maxsize=1)
def _guides() -> dict[str, dict]:
    with (Path(__file__).parent / "guides.json").open(encoding="utf-8") as handle:
        return {row["slug"]: row for row in json.load(handle)}


def known_slugs() -> set[str]:
    return set(_guides())


def page_url(slug: str) -> str:
    return f"{share_links.site_url()}{_guides()[slug]['path']}"


def is_guide(text: Any) -> bool:
    return isinstance(text, str) and text.strip().lower().startswith(PREFIX)


def _slug(text: str) -> str:
    return text.strip()[len(PREFIX):].partition("#")[0].strip().lower()


def _anchor(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


def sections(guide: dict) -> dict[str, str]:
    """Each `## ` part of a guide by its anchor: {"how-we-calculate-it": "## How we calculate it\n\n..."}."""
    parts = re.split(r"^(?=## )", guide["text"], flags=re.MULTILINE)[1:]
    return {_anchor(part.splitlines()[0][3:]): part.strip() for part in parts}


def article(text: str) -> dict:
    """The guide of a guide: id, or its one part with #section; not-found says which ids are near and where the list is."""
    slug = _slug(text)
    found = _guides().get(slug)
    if found is None:
        near = difflib.get_close_matches(slug, list(_guides()), n=3)
        raise DataError("not-found", id=text.strip(), didYouMean=[PREFIX + name for name in near], hint=LIST_HINT)
    anchor = text.partition("#")[2].strip().lower()
    if not anchor:
        return found
    parts = sections(found)
    if anchor not in parts:
        near = difflib.get_close_matches(anchor, list(parts), n=3)
        raise DataError("not-found", id=text.strip(), didYouMean=[f"{PREFIX}{slug}#{name}" for name in near],
                        hint=f"{READ_HINT} whole, with its sections")
    return {**found, "text": parts[anchor], "anchor": anchor}


def rows(query: str | None = None) -> list[dict]:
    """Each guide's id, title, group and one-line answer; any of the words, any case, in those or the article."""
    words = (query or "").lower().split()

    def matches(guide: dict) -> bool:
        text = " ".join((guide["slug"], guide["title"], guide["group"], guide["answer"], guide["text"])).lower()
        return not words or any(word in text for word in words)
    return [{"id": PREFIX + guide["slug"], "title": guide["title"], "group": guide["group"], "answer": guide["answer"]}
            for guide in _guides().values() if matches(guide)]


def _item(guide: dict) -> dict:
    site = share_links.site_url()
    anchor = guide.get("anchor")
    item = {"id": PREFIX + guide["slug"] + (f"#{anchor}" if anchor else ""), "name": guide["title"],
            "group": guide["group"], "answer": guide["answer"],
            "url": f"{site}{guide['path']}", "text": guide["text"].replace("](/", f"]({site}/")}
    if not anchor:
        item["sections"] = [f"{PREFIX}{guide['slug']}#{name}" for name in sections(guide)]
    return {**item, "metric": guide["metricId"]} if guide.get("metricId") else item


def read(ids: list[str], *, narrowed: bool = False) -> dict:
    """The answer to get(ids) when every id is a guide. As get: an unknown id among others is its own entry in errors."""
    found, failed = [], []
    for text in ids:
        try:
            found.append(article(text))
        except DataError as error:
            failed.append(error)
    if not found:
        raise failed[0]
    caveats = ["select and sections do not apply to a guide: it reads whole."] if narrowed else []
    if failed:
        caveats.append(f"Answered {len(found)} of {len(ids)} ids; not answered: "
                       + ", ".join(f"{error.fields['id']} ({error.code})" for error in failed) + ": see errors.")
    body = wrap({"items": [_item(guide) for guide in found]}, schema_version=SCHEMA_VERSION, caveats=caveats)
    if failed:
        body["errors"] = [error.payload() for error in failed]

    def drop_last_text(target: dict) -> bool:
        kept = [item for item in target["value"]["items"] if "text" in item]
        if len(kept) < 2:
            return False
        del kept[-1]["text"]
        return True
    # One caveat per cut would read the same: fit keeps them once.
    return fit(body, BUDGET, [("Guides left without text: read them in one call each.", drop_last_text)] * len(found))
