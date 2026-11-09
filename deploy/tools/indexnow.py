"""Tell search engines (Bing, Yandex, Seznam, Naver via IndexNow) that the site's pages changed: after each data
release goes live (release_guard.finish), or by hand.

    python3 deploy/tools/indexnow.py [--dry-run]     ping the site's new and changed pages now

The key is CLOSE_KNIT_INDEXNOW_KEY (deploy/.env, 8-128 letters, digits or dashes); the web container serves it at
/indexnow-key.txt, which proves the host is ours. Unset, nothing is sent. The pages are the <loc>s of every sitemap
CLOSE_KNIT_PUBLIC_URL/sitemap-index.xml lists on that host (the fixed pages, areas of every region, sectors, pairs,
schools, homes), with the index and those sitemaps themselves. The reads are our own traffic (X-Close-Knit-Team: 1),
one every READ_GAP_SECONDS: each home sitemap reads the API on one address's default budget (120 a minute), and
~1,140 of them at full speed met a 429 at the 426th. A sitemap that cannot be read is skipped (its pages go next time);
any other failure is printed, never raised: a release that went live stays live.

A page goes when it is new (not sent before: CLOSE_KNIT_INDEXNOW_SEEN, default deploy/.indexnow-urls, lists every
URL sent) or changed (its lastmod, the day its release was cut, is on or after the last send's day); the sitemaps
always go. Every data page's lastmod is its release's day, so after a release nearly every page sent before counts as
changed: at most MAX_CHANGED of those go (the first in sitemap order: fixed pages and areas), then the new ones, at
most MAX_TOTAL URLs a send in requests of MAX_URLS, so the rest are still new next time and every page is sent in
turn. At most once per MIN_INTERVAL: a second release the same day sends nothing. The time of the last send is kept
in CLOSE_KNIT_INDEXNOW_STAMP (default deploy/.indexnow-sent).
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

KEY_ENV = "CLOSE_KNIT_INDEXNOW_KEY"
STAMP_ENV = "CLOSE_KNIT_INDEXNOW_STAMP"
DEFAULT_STAMP = Path(__file__).resolve().parents[1] / ".indexnow-sent"
SEEN_ENV = "CLOSE_KNIT_INDEXNOW_SEEN"
DEFAULT_SEEN = Path(__file__).resolve().parents[1] / ".indexnow-urls"
INDEX_PATH = "/sitemap-index.xml"
KEY_PATH = "/indexnow-key.txt"
ENDPOINT = "https://api.indexnow.org/indexnow"
MAX_URLS = 10_000  # IndexNow's limit for one request
MAX_TOTAL = 100_000  # a send's URLs, so a first send of every home spreads over a few days
MAX_CHANGED = 10_000  # pages sent before that a send repeats (module docstring)
READ_GAP_SECONDS = 1.0  # between sitemap reads: below one address's 120 API reads a minute
MIN_INTERVAL = timedelta(hours=24)
KEY_PATTERN = re.compile(r"^[A-Za-z0-9-]{8,128}$")
LOC = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>")
ENTRY = re.compile(r"<(?:url|sitemap)>(.*?)</(?:url|sitemap)>", re.DOTALL)
LASTMOD = re.compile(r"<lastmod>\s*(\d{4}-\d{2}-\d{2})")
TEAM_HEADERS = {"X-Close-Knit-Team": "1", "User-Agent": "ck-indexnow"}
_sleep = time.sleep


def sitemap_urls(xml: str, host: str) -> list[str]:
    """The sitemap's page URLs on `host`, in order, each once (&amp; unescaped), at most MAX_URLS."""
    seen: dict[str, None] = {}
    for loc in LOC.findall(xml):
        url = loc.replace("&amp;", "&")
        if urlsplit(url).netloc == host:
            seen.setdefault(url)
    return list(seen)[:MAX_URLS]


def entries(xml: str, host: str) -> dict[str, str | None]:
    """A sitemap's (or index's) URLs on `host` -> their lastmod day (None without one), in order, each once."""
    found: dict[str, str | None] = {}
    for entry in ENTRY.findall(xml):
        loc, lastmod = LOC.search(entry), LASTMOD.search(entry)
        url = loc.group(1).replace("&amp;", "&") if loc else ""
        if loc and urlsplit(url).netloc == host and url not in found:
            found[url] = lastmod.group(1) if lastmod else None
    return found


def changed_urls(base: str, get, seen: set[str], since: str | None) -> tuple[list[str], list[str]]:
    """(the index and its sitemaps, at most MAX_CHANGED changed pages (lastmod on or after the day `since`), then the
    new ones (not in `seen`; every page when there was no send), at most MAX_TOTAL; the sitemaps that could not be
    read, as their errors). A sitemap read waits READ_GAP_SECONDS first."""
    host = urlsplit(base).netloc
    index = f"{base}{INDEX_PATH}"
    sitemaps = entries(get(index), host)
    changed: dict[str, None] = {}
    new: dict[str, None] = {}
    failed = []
    for sitemap in sitemaps:
        _sleep(READ_GAP_SECONDS)
        try:
            pages = entries(get(sitemap), host)
        except Exception as error:  # noqa: BLE001 - one sitemap's failure leaves the others' pages to send
            failed.append(str(error))
            continue
        for url, lastmod in pages.items():
            if since is None or url not in seen:
                new.setdefault(url)
            elif lastmod is not None and lastmod >= since and len(changed) < MAX_CHANGED:
                changed.setdefault(url)
    return list(dict.fromkeys([index, *sitemaps, *changed, *new]))[:MAX_TOTAL], failed


def payload(base: str, key: str, urls: list[str]) -> dict:
    return {"host": urlsplit(base).netloc, "key": key, "keyLocation": f"{base}{KEY_PATH}", "urlList": urls}


def last_sent(stamp: Path) -> datetime | None:
    """When the last ping went out; None when never, or the stamp is unreadable."""
    try:
        sent_at = datetime.fromisoformat(stamp.read_text().strip())
    except (OSError, ValueError):
        return None
    return sent_at if sent_at.tzinfo else None


def _get(url: str) -> str:
    with urllib.request.urlopen(urllib.request.Request(url, headers=TEAM_HEADERS), timeout=120) as response:
        return response.read().decode("utf-8")


def _post(body: dict) -> int:
    request = urllib.request.Request(ENDPOINT, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json; charset=utf-8",
                                              "User-Agent": "ck-indexnow"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.status


def ping(environ=os.environ, get=_get, post=_post, dry_run: bool = False, now: datetime | None = None) -> int:
    """Ping IndexNow with the new and changed pages; the number of URLs sent (0 when skipped or failed)."""
    key = environ.get(KEY_ENV, "").strip()
    base = environ.get("CLOSE_KNIT_PUBLIC_URL", "").strip().rstrip("/")
    if not key or not base:
        print(f"indexnow: skipped ({KEY_ENV} or CLOSE_KNIT_PUBLIC_URL unset)")
        return 0
    if not KEY_PATTERN.match(key):
        print(f"indexnow: skipped ({KEY_ENV} must be 8-128 letters, digits or dashes)")
        return 0
    now = now or datetime.now(timezone.utc)
    stamp = Path(environ.get(STAMP_ENV) or DEFAULT_STAMP)
    sent_at = last_sent(stamp)
    if sent_at is not None and now - sent_at < MIN_INTERVAL:
        print(f"indexnow: skipped (last sent {sent_at.isoformat(timespec='minutes')}, at most once per 24 h)")
        return 0
    seen_file = Path(environ.get(SEEN_ENV) or DEFAULT_SEEN)
    try:
        seen = set(seen_file.read_text().split())
    except OSError:
        seen = set()
    try:
        urls, failed = changed_urls(base, get, seen, sent_at.date().isoformat() if sent_at and seen else None)
        if failed:
            print(f"indexnow: {len(failed)} sitemap{'s' * (len(failed) > 1)} could not be read ({failed[0]}); "
                  "their pages go next time")
        if len(urls) <= 1:
            print("indexnow: skipped (the sitemap index listed no sitemaps)")
            return 0
        if dry_run:
            print(f"indexnow: would send {len(urls)} URLs to {ENDPOINT}")
            return len(urls)
        statuses = [post(payload(base, key, urls[start:start + MAX_URLS])) for start in range(0, len(urls), MAX_URLS)]
    except Exception as error:  # noqa: BLE001 - a ping never fails the release
        print(f"indexnow: not sent ({error})")
        return 0
    print(f"indexnow: sent {len(urls)} URLs in {len(statuses)} requests ({', '.join(map(str, statuses))})")
    try:
        seen_file.write_text("".join(f"{url}\n" for url in sorted(seen | set(urls))))
        stamp.write_text(now.isoformat() + "\n")
    except OSError as error:
        print(f"indexnow: could not keep this send ({error}); the next release sends again")
    return len(urls)


if __name__ == "__main__":
    ping(dry_run="--dry-run" in sys.argv)
