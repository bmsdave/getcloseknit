#!/usr/bin/env python3
"""The page cache's hit rate from Caddy's access log on stdin: see tools/cache-report.sh, which feeds it."""
from __future__ import annotations

import json
import re
import sys
import time
from collections import Counter, defaultdict
from typing import Iterable

import edge_versions

SERVED = frozenset({"HIT", "STALE", "UPDATING"})
RSC = re.compile(r"[?&]_rsc=")
# The kind of page, without its address: each dynamic segment by what it is.
PAGE_TYPES = (
    (r"^/_next/", "app files"), (r"^/api/v1/tiles/", "tiles"), (r"^/api/v1/value-packs/", "value packs"),
    (r"^/api/", "other API"), (r"^/$", "home"), (r"^/area/lsoa/[^/]+$", "LSOA"), (r"^/area/msoa/[^/]+$", "MSOA"),
    (r"^/area/lad/[^/]+$", "local authority"), (r"^/area/", "other area page"), (r"^/sector/", "sector"),
    (r"^/school/", "school"), (r"^/postcode/[^/]+/homes$", "home list"), (r"^/postcode/", "postcode"),
    (r"^/property/", "property"), (r"^/rankings", "rankings"), (r"\.[a-zA-Z0-9]+$", "file"),
)


def page_type(uri: str) -> str:
    return next((name for pattern, name in PAGE_TYPES if re.search(pattern, uri)), "other page")


def tally(lines: Iterable[str], since: float) -> dict[str, dict[str, Counter]]:
    """{"group" | "page type": {name: Counter of X-Cache values}}, for GETs that passed nginx after `since`."""
    tables: dict[str, dict[str, Counter]] = {"group": defaultdict(Counter), "page type": defaultdict(Counter)}
    for line in lines:
        try:
            entry = json.loads(line)
            state = entry["resp_headers"]["X-Cache"][0]
            if float(entry["ts"]) < since or entry["request"]["method"] != "GET":
                continue
            uri = entry["request"]["uri"]
        except (ValueError, KeyError, IndexError, TypeError):
            continue
        path = uri.split("?", 1)[0]
        tables["group"][edge_versions.group_of(path)][state] += 1
        tables["page type"][page_type(path) + (" (navigation)" if RSC.search(uri) else "")][state] += 1
    return tables


def render(tables: dict[str, dict[str, Counter]]) -> str:
    lines = []
    for title, rows in tables.items():
        lines.append(f"{title:<28}{'requests':>10}{'hit rate':>10}{'HIT':>9}{'STALE+':>8}{'MISS':>9}{'BYPASS':>8}")
        for name, states in sorted(rows.items(), key=lambda row: -sum(row[1].values())):
            total = sum(states.values())
            served = sum(states[state] for state in SERVED)
            lines.append(f"{name:<28}{total:>10}{served / total:>10.1%}{states['HIT']:>9}"
                         f"{served - states['HIT']:>8}{states['MISS']:>9}{states['BYPASS']:>8}")
        lines.append("")
    return "\n".join(lines).rstrip()


def main(argv: list[str]) -> int:
    hours = float(argv[1]) if len(argv) > 1 else 24
    print(f"Hit rate, the last {hours:g} hours:")
    print(render(tally(sys.stdin, time.time() - hours * 3600)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
