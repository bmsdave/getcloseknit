#!/usr/bin/env python3
"""Fill the page cache without hurting the site (docs/edge-cache.md). Standard library only; run on the server from
deploy/, as the user that runs docker:

    python3 tools/warm-cache.py --tier key          text pages, every local authority and what the rankings link to
    python3 tools/warm-cache.py --tier all          everything, in the order below: about 9 GB and several days
    python3 tools/warm-cache.py --groups area,school    what these data groups hold (tools/edge_versions.py starts this)
    python3 tools/warm-cache.py --tier all --dry-run    how many URLs each tier has

Rendering is what costs, so a page in the cache (X-Cache: HIT) costs nothing and the next URL follows at once. After a
render it rests as long as the render took, and it waits out a slow site or a loaded host. It asks nginx on the loopback
port with the team key: as a run named ck-warm the API does not limit it (it has its own brake here), and the key never
reaches Caddy's access log. Stopped at any point, the next run picks up where it was. Home pages (1.28M, 107 GB) are
never warmed. A fill (--tier all or one tier) stops a tier once it has written its zone's size. A key or group run does
not: nginx evicts, so they always go through.
"""
from __future__ import annotations

import argparse
import fcntl
import gzip
import hashlib
import html
import http.client
import json
import math
import os
import re
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from statistics import median
from typing import Callable, Iterable, NamedTuple

import edge_versions

DEPLOY = Path(__file__).resolve().parents[1]
STATE_DIR = DEPLOY / "edge-cache"
BASE = os.environ.get("CLOSE_KNIT_WARM_URL", "http://127.0.0.1:4181")
AGENT = "ck-warm"
TIMEOUT = 120
MAX_WORKERS = 2

# Given a render, rest this many times as long as it took: the site stays at least half idle for this run.
REST = 1.0
MIN_REST = 0.05
SLOW_SECONDS = 4.0
# Over this and three times the median: pages differ tenfold in cost, so the factor alone calls an ordinary one slow.
SLOW_FACTOR = 3
SLOW_FACTOR_FLOOR = 1.0
RECENT = 50
FIRST_BACK_OFF = 30.0
MAX_BACK_OFF = 600.0
MAX_FAILURES = 20
MAX_LOAD_PER_CPU = 0.6
LOAD_WAIT = 30.0
MIN_FREE_BYTES = 10 * 10**9
# nginx.conf's max_size of each zone. It evicts at the limit, so a fill stops when it has itself written that much: more
# would only push out what it wrote. What bots or an older version left in the zone does not count, as eviction takes that.
ZONES = {"pages": 7 * 2**30, "data": 3 * 2**30}
FULL_SHARE = 0.97
TIER_ZONES = {"key": "pages", "layers": "data", "tiles": "data", "pages": "pages", "postcodes": "pages"}
CHECK_DISK_EVERY = 60.0
SAVE_EVERY = 200
REPORT_EVERY = 300.0

# The London map's tile layers at the zooms each asks for (web/src/lib/map-*.ts, a test keeps them equal). Greater
# London's box: lib/london-scale-fixture.ts LONDON_BBOX.
LONDON_BOX = (-0.52, 51.28, 0.34, 51.70)
TILE_LAYERS = (("places", 14, 16, "pbf"), ("canopy", 8, 14, "png"), ("street-trees", 12, 15, "pbf"),
               ("green-streets", 13, 15, "pbf"), ("cycle-lanes", 11, 16, "pbf"), ("collisions", 10, 16, "pbf"),
               ("planning-controls", 10, 14, "pbf"))
# lib/map-coverage.ts LONDON_REGION: the piece the map paints first for a layer.
LONDON_CHUNK = "E12000007"

LOC = re.compile(r"<loc>\s*https?://[^/]+([^<\s]*)\s*</loc>")
DEEP_PAGE = re.compile(r"^/(area/(lsoa|msoa)|school|sector|postcode|property)/")
AREA_PAGE = re.compile(r"^/area/(lad|msoa|lsoa)/[^/]+$")
LINKED_PAGE = re.compile(r'href="(/(?:area/(?:lad|msoa|lsoa)/[^/"?#]+|school/[^/"?#]+))"')


class Answer(NamedTuple):
    status: int
    cache: str
    seconds: float
    body: bytes = b""
    size: int = 0


def read_env(path: Path) -> dict[str, str]:
    """deploy/.env; values stay in this process."""
    values = {}
    for line in path.read_text().splitlines() if path.exists() else []:
        name, separator, value = line.partition("=")
        if separator and not name.lstrip().startswith("#"):
            values[name.strip()] = value.strip().strip("'\"")
    return values


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect names the public origin, where the team key would land in Caddy's log. Its target has its own URL."""

    def redirect_request(self, *args, **kwargs):
        return None


class Site:
    """One GET against nginx, as a visitor's request looks once Caddy has passed it on."""

    def __init__(self, base: str, domain: str, team_key: str):
        self.base = base
        self.headers = {"Host": domain, "User-Agent": AGENT, "Accept-Encoding": "gzip", "X-Forwarded-Proto": "https",
                        "X-Close-Knit-Team-Key": team_key, "X-Close-Knit-Team-User": AGENT}
        self.opener = urllib.request.build_opener(NoRedirect)

    def get(self, path: str) -> Answer:
        request = urllib.request.Request(self.base + path, headers=self.headers)
        began = time.monotonic()
        try:
            with self.opener.open(request, timeout=TIMEOUT) as response:
                body = response.read()
                return Answer(response.status, response.headers.get("X-Cache", ""), time.monotonic() - began,
                              gzip.decompress(body) if response.headers.get("Content-Encoding") == "gzip" else body,
                              len(body))
        except urllib.error.HTTPError as error:
            error.read()
            return Answer(error.code, error.headers.get("X-Cache", ""), time.monotonic() - began)
        except (OSError, http.client.HTTPException):
            return Answer(0, "", time.monotonic() - began)


class Brake:
    """Decides when the next request may go and when the run must stop. Everything it reads is passed in, so a test
    can drive it without a clock or a host."""

    def __init__(self, sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
                 load: Callable[[], float] = lambda: os.getloadavg()[0] / (os.cpu_count() or 1),
                 free_bytes: Callable[[], int] = lambda: shutil.disk_usage("/").free):
        self.sleep, self.clock, self.load, self.free_bytes = sleep, clock, load, free_bytes
        self.stopped = ""
        self.back_off = 0.0
        self.failures = 0
        self.recent: list[float] = []
        self.lock = threading.Lock()
        self.next_disk = 0.0

    def stop(self, reason: str) -> None:
        self.stopped = self.stopped or reason

    def check_room(self) -> None:
        """A full disk would stop the database."""
        now = self.clock()
        if now >= self.next_disk:
            self.next_disk = now + CHECK_DISK_EVERY
            free = self.free_bytes()
            if free < MIN_FREE_BYTES:
                self.stop(f"the disk has {free / 1e9:.1f} GB free")

    def before(self) -> bool:
        """False once the run must stop."""
        with self.lock:
            self.check_room()
            while not self.stopped and self.load() > MAX_LOAD_PER_CPU:
                self.sleep(LOAD_WAIT)
                self.check_room()
        return not self.stopped

    def after(self, answer: Answer) -> None:
        with self.lock:
            failed = answer.status == 0 or answer.status == 429 or answer.status >= 500
            self.failures = self.failures + 1 if failed else 0
            if self.failures >= MAX_FAILURES:
                self.stop(f"{self.failures} failures in a row, the last a {answer.status}")
                return
            if answer.cache == "HIT" and not failed:
                return
            slow = answer.seconds > SLOW_SECONDS or (len(self.recent) >= RECENT // 2 and answer.seconds > SLOW_FACTOR_FLOOR
                                                     and answer.seconds > SLOW_FACTOR * median(self.recent))
            if failed or slow:
                self.back_off = min(MAX_BACK_OFF, self.back_off * 2 or FIRST_BACK_OFF)
            else:
                self.back_off = 0.0
                self.recent = (self.recent + [answer.seconds])[-RECENT:]
            rest = self.back_off or max(MIN_REST, answer.seconds * REST)
        self.sleep(rest)


def sitemap_paths(xml: bytes) -> list[str]:
    return [html.unescape(path) or "/" for path in LOC.findall(xml.decode("utf-8", "replace"))]


def tile_range(zoom: int, west: float, south: float, east: float, north: float) -> tuple[int, int, int, int]:
    """(left, top, right, bottom) of the Web Mercator tiles that cover a box."""
    size = 2**zoom

    def row(latitude: float) -> int:
        radians = math.radians(latitude)
        return int((1 - math.asinh(math.tan(radians)) / math.pi) / 2 * size)

    return int((west + 180) / 360 * size), row(north), int((east + 180) / 360 * size), row(south)


def tile_paths() -> list[str]:
    paths = []
    for layer, low, high, extension in TILE_LAYERS:
        for zoom in range(low, high + 1):
            left, top, right, bottom = tile_range(zoom, *LONDON_BOX)
            paths += [f"/api/v1/tiles/{layer}/{zoom}/{x}/{y}.{extension}"
                      for x in range(left, right + 1) for y in range(top, bottom + 1)]
    return paths


def value_pack_paths(catalogue: dict) -> list[str]:
    """The URL the map paints a layer from first (lib/map-coverage.ts layerPackPath), each metric's latest period."""
    release = catalogue["productReleaseId"]
    paths = []
    for metric in catalogue["metrics"]:
        period = metric.get("defaultPeriod") or (metric.get("periods") or [None])[-1]
        if period:
            paths.append(f"/api/v1/value-packs/{metric['id']}/{period}?mode=real&release={release}"
                         f"&chunk={LONDON_CHUNK}&format=compact&v={release}")
    return paths


class Lists:
    """The URLs of each tier, read from the site's own sitemaps and catalogue so they follow what it publishes."""

    def __init__(self, read: Callable[[str], bytes]):
        self.read = read
        self.held: dict[str, list[str]] = {}

    def sitemap(self, path: str) -> list[str]:
        if path not in self.held:
            self.held[path] = sitemap_paths(self.read(path))
        return self.held[path]

    def shards(self, prefix: str) -> list[str]:
        return [path for path in self.sitemap("/sitemap-index.xml") if path.startswith(prefix)]

    def regions(self) -> list[str]:
        """Every English region's area pages, and sectors.xml's, London's being in the main sitemap."""
        return [path for shard in self.shards("/area/sitemap/") for path in self.sitemap(shard)]

    def key(self) -> list[str]:
        main = self.sitemap("/sitemap.xml")
        rankings = [path for path in main if path.startswith("/rankings/")]
        linked = []
        for path in rankings:
            linked += LINKED_PAGE.findall(self.read(path).decode("utf-8", "replace"))
        councils = [path for path in [*main, *self.regions()] if path.startswith("/area/lad/")]
        return list(dict.fromkeys([*(path for path in main if not DEEP_PAGE.match(path)), *councils, *linked]))

    def layers(self) -> list[str]:
        return value_pack_paths(json.loads(self.read("/api/v1/metrics")))

    def tiles(self) -> list[str]:
        return tile_paths()

    def pages(self) -> list[str]:
        everywhere = [*self.sitemap("/sitemap.xml"), *self.regions()]
        areas = [path for path in everywhere if AREA_PAGE.match(path) or path.startswith("/sector/")]
        schools = [path for path in everywhere if path.startswith("/school/")]
        return list(dict.fromkeys([*areas, *schools]))

    def postcodes(self) -> list[str]:
        """Each sector's shard lists London's postcodes, their home lists and the homes, which are left out."""
        return [path for shard in self.shards("/postcode/sitemap/") for path in self.sitemap(shard)
                if path.startswith("/postcode/")]


TIERS = ("key", "layers", "tiles", "pages", "postcodes")
# Which data groups a tier's URLs fall in, so a group run lists only tiers that can hold it: listing reads sitemaps.
TIER_GROUPS = {"key": {"area", "school", edge_versions.OTHER}, "layers": {"value-packs"},
               "tiles": {f"tile-{layer}" for layer, *_ in TILE_LAYERS}, "pages": {"area", "school"}, "postcodes": {"postcode"}}


def tiers_of(groups: set[str]) -> list[str]:
    return [tier for tier in TIERS if groups & TIER_GROUPS[tier]]


def in_groups(path: str, groups: set[str]) -> bool:
    return edge_versions.group_of(path.split("?", 1)[0]) in groups


def versions_stamp() -> str:
    """What makes a saved place meaningless: after a bump or a deploy every URL has to be asked again."""
    digest = hashlib.sha256()
    for path in (edge_versions.ROUTE_MAP, edge_versions.DATA_MAP):
        digest.update(path.read_bytes() if path.exists() else b"")
    return digest.hexdigest()[:12]


class Place:
    """How far a run got, in a file, so a stopped run resumes. Counts, not URLs: nothing here needs to be exact, as a
    URL asked twice is a HIT that costs nothing."""

    def __init__(self, path: Path, stamp: str):
        self.path = path
        self.stamp = stamp
        saved = json.loads(path.read_text()) if path.exists() else {}
        same = saved.get("stamp") == stamp
        self.done: dict[str, int] = saved.get("done", {}) if same else {}
        self.written: dict[str, int] = saved.get("written", {}) if same else {}

    def count(self, zone: str, answer: Answer) -> None:
        """Only a 200 is stored, and a HIT was stored before."""
        if answer.status == 200 and answer.cache != "HIT":
            self.written[zone] = self.written.get(zone, 0) + answer.size

    def full(self, zone: str) -> bool:
        return self.written.get(zone, 0) >= ZONES[zone] * FULL_SHARE

    def save(self) -> None:
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"stamp": self.stamp, "done": self.done, "written": self.written}))
        temporary.replace(self.path)

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)


def walk(site: Site, brake: Brake, tier: str, paths: list[str], place: Place, workers: int = 1,
         log: Callable[[str], None] = print, fill: bool = False) -> None:
    """Ask for each URL, on one or two threads, until the list ends, the brake stops the run or a fill fills its zone."""
    start = place.done.get(tier, 0)
    if start >= len(paths):
        return
    next_index = iter(range(start, len(paths)))
    lock = threading.Lock()
    tally = {"hits": 0, "rendered": 0, "failed": 0, "seconds": 0.0, "asked": 0}
    reported = [time.monotonic()]
    zone = TIER_ZONES[tier]

    def worker() -> None:
        while brake.before() and not (fill and place.full(zone)):
            with lock:
                index = next(next_index, None)
            if index is None:
                return
            answer = site.get(paths[index])
            brake.after(answer)
            with lock:
                tally["asked"] += 1
                tally["hits"] += answer.cache == "HIT"
                tally["failed"] += answer.status == 0 or answer.status >= 400
                if answer.cache != "HIT":
                    tally["rendered"] += 1
                    tally["seconds"] += answer.seconds
                place.done[tier] = max(place.done.get(tier, 0), index + 1)
                place.count(zone, answer)
                if tally["asked"] % SAVE_EVERY == 0:
                    place.save()
                if time.monotonic() - reported[0] > REPORT_EVERY:
                    reported[0] = time.monotonic()
                    report(tier, index + 1, len(paths), tally, log)

    threads = [threading.Thread(target=worker) for _ in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    place.save()
    report(tier, place.done.get(tier, 0), len(paths), tally, log)


def report(tier: str, index: int, total: int, tally: dict, log: Callable[[str], None]) -> None:
    mean = tally["seconds"] / tally["rendered"] if tally["rendered"] else 0
    log(f"warm-cache: {tier} {index}/{total}: {tally['hits']} hits, {tally['rendered']} rendered "
        f"(mean {mean * 1000:.0f} ms), {tally['failed']} failed")


def run(site: Site, brake: Brake, lists: Lists, tiers: Iterable[str], groups: set[str] | None, place: Place,
        workers: int = 1, log: Callable[[str], None] = print, fill: bool = False) -> int:
    for tier in tiers:
        if not brake.before():
            break
        paths = getattr(lists, tier)()
        if groups is not None:
            paths = [path for path in paths if in_groups(path, groups)]
        if not (fill and place.full(TIER_ZONES[tier])):
            walk(site, brake, tier, paths, place, workers, log, fill)
        if brake.stopped:
            break
    if brake.stopped:
        log(f"warm-cache: stopped: {brake.stopped}. The next run picks up here.")
        return 1
    full = [zone for zone in ZONES if fill and place.full(zone)]
    if full:
        place.save()
        log(f"warm-cache: stopped: the {' and '.join(full)} zone is full.")
        return 1
    place.clear()
    log("warm-cache: done")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tier", choices=(*TIERS, "all"), default="key")
    parser.add_argument("--groups", help="only these data groups, comma separated, from every tier")
    parser.add_argument("--workers", type=int, default=1, help=f"at most {MAX_WORKERS}")
    parser.add_argument("--dry-run", action="store_true", help="count the URLs and stop")
    args = parser.parse_args(argv)
    # Its output goes to a file, which would otherwise show nothing for hours.
    sys.stdout.reconfigure(line_buffering=True)

    env = read_env(DEPLOY / ".env")
    if not env.get("CLOSE_KNIT_TEAM_KEY"):
        print("warm-cache: CLOSE_KNIT_TEAM_KEY is not set: the limiter would stop this run", file=sys.stderr)
        return 2
    site = Site(BASE, env.get("CLOSE_KNIT_DOMAIN", "localhost"), env["CLOSE_KNIT_TEAM_KEY"])
    groups = set(args.groups.split(",")) if args.groups else None
    tiers = tiers_of(groups) if groups is not None else TIERS if args.tier == "all" else (args.tier,)
    name = "groups" if groups is not None else args.tier
    brake = Brake()

    def read(path: str) -> bytes:
        brake.before()
        answer = site.get(path)
        brake.after(answer)
        if answer.status != 200:
            raise SystemExit(f"warm-cache: {path} answered {answer.status}")
        return answer.body

    lists = Lists(read)
    if args.dry_run:
        for tier in tiers:
            paths = getattr(lists, tier)()
            print(f"{tier}: {sum(in_groups(path, groups) for path in paths) if groups is not None else len(paths)} URLs")
        return 0

    with open(STATE_DIR / f"warm-{name}.lock", "w") as lock:
        # A second bump's groups wait their turn; a second run of a tier adds nothing to the one under way.
        try:
            fcntl.flock(lock, fcntl.LOCK_EX if groups is not None else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"warm-cache: a {name} run is already going")
            return 0
        place = Place(STATE_DIR / f"warm-{name}.json", versions_stamp())
        print(f"warm-cache: {name} run starts")
        fill = groups is None and args.tier != "key"
        return run(site, brake, lists, tiers, groups, place, min(args.workers, MAX_WORKERS), fill=fill)


if __name__ == "__main__":
    raise SystemExit(main())
