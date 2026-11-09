#!/usr/bin/env python3
"""Compare the crawler ranges in api/area_api/crawler_ranges.py with each operator's published list.

  python3 -I deploy/tools/crawler_ranges_check.py [--timeout SECONDS]

Prints what differs. Exit 0: every list matches. Exit 1: a list changed. Exit 2: no change seen, but a source could not
be read, which says nothing about its list. It only warns: an operator's list moves our trust, so a person reads the
change and copies it in (crawler_ranges.py says how). Only the entries count: Google rewrites its stamp daily.
Run by deploy/tools/crawler-ranges-check.sh (daily, ship.sh installs it) and as a WARN in deploy/preflight.sh.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import runpy
import sys
import urllib.request
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

SOURCES = runpy.run_path(str(Path(__file__).resolve().parents[2] / "api" / "area_api" / "crawler_ranges.py"))["SOURCES"]
AGENT = "ck-crawler-ranges-check"
SAME, CHANGED, UNREADABLE = 0, 1, 2
Source = tuple[str, str, tuple[str, ...]]


def canonical(prefixes: Iterable[str]) -> set[str]:
    return {str(ipaddress.ip_network(prefix, strict=False)) for prefix in prefixes}


def published(body: bytes) -> set[str]:
    """The prefixes of a list file. ValueError for anything else: a challenge page is not an operator emptying its list."""
    rows = json.loads(body).get("prefixes")
    found = canonical(prefix for row in rows or [] for prefix in (row.get("ipv4Prefix"), row.get("ipv6Prefix")) if prefix)
    if not found:
        raise ValueError("no prefixes in the answer")
    return found


def difference(source: Source, read: Callable[[str], bytes]) -> tuple[int, list[str]]:
    name, url, held = source
    try:
        current = published(read(url))
    except (OSError, ValueError, AttributeError, TypeError) as error:
        return UNREADABLE, [f"UNREADABLE {name} {url}: {error}"]
    kept = canonical(held)
    added, gone = sorted(current - kept), sorted(kept - current)
    if not added and not gone:
        return SAME, []
    return CHANGED, [f"CHANGED {name} {url}: {len(added)} added, {len(gone)} gone",
                     *(f"  + {prefix}" for prefix in added), *(f"  - {prefix}" for prefix in gone)]


def check(sources: Iterable[Source], read: Callable[[str], bytes]) -> tuple[int, list[str]]:
    """(status, report lines): a change outranks a source that could not be read, and each is named as what it is."""
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda source: difference(source, read), sources))
    statuses = {status for status, _ in results}
    status = CHANGED if CHANGED in statuses else UNREADABLE if UNREADABLE in statuses else SAME
    return status, [row for _, rows in results for row in rows]


def fetch(timeout: float) -> Callable[[str], bytes]:
    def read(url: str) -> bytes:
        request = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "application/json"})
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            return answer.read()
    return read


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--timeout", type=float, default=20, help="seconds for each source")
    args = parser.parse_args(argv)
    status, report = check(SOURCES, fetch(args.timeout))
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    print(f"{now} crawler ranges: {len(SOURCES)} sources, " + ("no differences" if status == SAME else "see below"))
    for row in report:
        print(row)
    return status


if __name__ == "__main__":
    sys.exit(main())
