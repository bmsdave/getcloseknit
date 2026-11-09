"""query's download (§7.7): the normalised query as link text, and an answer's rows as CSV with the notice.

The route (GET /api/v2/query.csv?q=…) is W3's: it decodes `q`, runs data_query with up to 50,000 rows and a 20 s
timeout and returns `csv_text`. A query holds no personal data, so the link may sit in an answer as it is.
"""
from __future__ import annotations

import base64
import csv
import io
import json
from datetime import date
from typing import Any, Mapping

from . import share_links

MAX_LINK_BYTES = 2048
CSV_ROWS = 50_000
CSV_TIMEOUT_MS = 20_000
_PAGING = ("page", "page_size", "release")


def normalise(query: Mapping[str, Any]) -> dict:
    """The query without its page, nulls left out, keys sorted: one text for one question."""
    return {key: query[key] for key in sorted(query) if key not in _PAGING and query[key] not in (None, [], {})}


def encode(query: Mapping[str, Any]) -> str:
    text = json.dumps(normalise(query), separators=(",", ":"), sort_keys=True, ensure_ascii=False)
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def decode(text: str) -> dict:
    return json.loads(base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)))


def download_url(query: Mapping[str, Any]) -> str | None:
    """The CSV link for people and code agents; None when the query text is over 2 KB (the answer says so)."""
    encoded = encode(query)
    if len(encoded) > MAX_LINK_BYTES:
        return None
    return f"{share_links.site_url()}/api/v2/query.csv?q={encoded}"


def notice(sources: list[Mapping[str, Any]], today: str) -> str:
    """'#' lines ahead of the header: what this is and every source release it reads, as downloads.notice does."""
    named = "; ".join(f"{source.get('name')} ({source.get('release')})" for source in sources)
    lines = [f"Close Knit query export, {today}. Figures as on getcloseknit.com for the release named below.",
             f"Sources: {named}",
             "Keep the source attribution with any copy, under each source's licence. Place counts are from "
             "OpenStreetMap, © OpenStreetMap contributors, under ODbL 1.0.",
             "Ratings are deciles 1-10 within the query's scope, 10 the better end."]
    return "".join(f"# {line}\n" for line in lines)


def csv_text(answer: Mapping[str, Any], today: str | None = None) -> str:
    """The answer's items as CSV: rank, id, name, fit, then each fact's value and rating."""
    items = answer["value"]["items"]
    keys = list(dict.fromkeys(key for item in items for key in item.get("f", {})))
    out = io.StringIO()
    out.write(notice(answer.get("sources", []), today or date.today().isoformat()))
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["rank", "id", "name", "fit"] + [column for key in keys for column in (key, f"{key}_rating")])
    for item in items:
        facts = item.get("f", {})
        cells = []
        for key in keys:
            fact = facts.get(key) or []
            cells += [fact[0] if fact else "", fact[1] if len(fact) > 1 else ""]
        writer.writerow([item.get("rank", ""), item["id"], item.get("name", ""), item.get("fit", "")] + cells)
    return out.getvalue()
