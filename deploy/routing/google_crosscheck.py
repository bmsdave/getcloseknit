"""Check the reach matrix against Google's Routes API (computeRoutes) on LSOA pairs, beside TfL where TfL is cached.

Validation only (DATA-LICENCES.md, "Google Maps Platform Routes API"): Google is a reference, never a source.
- Raw responses stay in a local cache outside the repo (default ~/.cache/close-knit/google-routes) and expire after
  30 days; every run deletes expired entries first. The per-route CSV holds Google minutes too, so OUT_DIR must also be
  outside the repo, and it goes with the cache.
- Nothing from Google is loaded into our database or used to fill a gap in a matrix. Only our error statistics (minutes
  and percent) go into the repo docs.
- Calls are capped by --max-calls (default 100); --dry-run prints the planned pairs, the calls and the estimated cost
  and needs no key. The key comes from GOOGLE_MAPS_API_KEY.

Each pair runs from the origin LSOA's point to the destination LSOA's point (origins-lsoa.csv), the same points as the
matrix and the TfL check. Transit and driving depart at the band's middle (Europe/London), on --date.

    python3 deploy/routing/google_crosscheck.py --mode transit --band weekday-am --date 2026-11-10 \\
      --packed ~/data/aework/reach/all-packed --origins ~/data/aework/commute/origins-lsoa.csv \\
      --pairs ~/data/aework/reach/pilot/accuracy/reach-crosscheck.csv --tfl-cache ~/data/aework/reach/pilot/accuracy/tfl-cache \\
      --out ~/data/aework/reach/google-check --dry-run
"""
from __future__ import annotations

import argparse
import csv
import datetime
import hashlib
import json
import os
import random
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "api"))  # reach_crosscheck imports area_api
import reach_crosscheck  # noqa: E402
import tfl_crosscheck  # noqa: E402

API = "https://routes.googleapis.com/directions/v2:computeRoutes"
REPO = Path(__file__).resolve().parents[2]
CACHE = Path.home() / ".cache" / "close-knit" / "google-routes"
CACHE_DAYS = 30
LONDON = ZoneInfo("Europe/London")
TRAVEL_MODES = {"transit": "TRANSIT", "walk": "WALK", "cycle": "BICYCLE", "car": "DRIVE"}
# The middle of each band's one-hour departure window (commute_r5.REACH_BANDS); street modes ('any') at 08:30.
BAND_CLOCK = {"weekday-am": "08:30", "weekday-day": "12:30", "weekday-pm": "18:00", "late-evening": "23:30",
              "saturday": "11:30", "any": "08:30"}
FIELD_MASK = "routes.duration,routes.distanceMeters,routes.legs.steps.travelMode,routes.legs.steps.transitDetails.transitLine.vehicle.type"
# USD per call, Google Maps Platform pricing read 2026-11-08, first 100,000 a month: Compute Routes Essentials $5 per
# 1,000, Pro $10 per 1,000 (traffic-aware driving). Monthly free calls (10,000 Essentials, 5,000 Pro) not subtracted.
PRICE = {"essentials": 0.005, "pro": 0.010}
RAIL_VEHICLES = {"RAIL", "HEAVY_RAIL", "COMMUTER_TRAIN", "HIGH_SPEED_TRAIN", "LONG_DISTANCE_TRAIN"}

Transport = Callable[[str, dict, dict], dict]


def inside_repo(path: Path) -> bool:
    return path.expanduser().resolve().is_relative_to(REPO)


def departure(date: str, band: str) -> str:
    """The band's departure as RFC 3339 UTC, as computeRoutes wants it."""
    local = datetime.datetime.fromisoformat(f"{date}T{BAND_CLOCK[band]}").replace(tzinfo=LONDON)
    return local.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sku(mode: str, traffic: bool) -> str:
    return "pro" if mode == "car" and traffic else "essentials"


def request_body(origin: tuple[float, float], target: tuple[float, float], mode: str, when: str, traffic: bool) -> dict:
    """computeRoutes body; departureTime only where Google uses it (transit, traffic-aware driving)."""
    body = {"origin": {"location": {"latLng": {"latitude": origin[0], "longitude": origin[1]}}},
            "destination": {"location": {"latLng": {"latitude": target[0], "longitude": target[1]}}},
            "travelMode": TRAVEL_MODES[mode], "languageCode": "en-GB", "units": "METRIC"}
    if mode == "transit":
        body["departureTime"] = when
    if mode == "car":
        body["routingPreference"] = "TRAFFIC_AWARE" if traffic else "TRAFFIC_UNAWARE"
        if traffic:
            body["departureTime"] = when
    return body


def cache_key(body: dict) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:32] + ".json"


def purge(cache: Path, now: float) -> int:
    """Delete cached responses and per-route CSVs (they hold Google's minutes) older than CACHE_DAYS; returns how
    many responses went."""
    gone = 0
    for path in cache.glob("*.json"):
        if now - json.loads(path.read_text()).get("fetched_at", 0) > CACHE_DAYS * 86400:
            path.unlink()
            gone += 1
    for path in cache.glob("google-*.csv"):
        if now - path.stat().st_mtime > CACHE_DAYS * 86400:
            path.unlink()
    return gone


def http_post(url: str, body: dict, headers: dict) -> dict:
    request = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            if error.code in (429, 500, 502, 503) and attempt < 2:
                time.sleep(5 * (attempt + 1))
                continue
            return {"error": error.code, "message": error.read().decode(errors="replace")[:500]}
    return {"error": "retries"}


def cached(body: dict, cache: Path) -> dict | None:
    """A cached answer, never a cached error: a bad key or a quota stop must not stand in for Google for 30 days."""
    path = cache / cache_key(body)
    response = json.loads(path.read_text())["response"] if path.exists() else None
    return None if response is None or "error" in response else response


def fetch(body: dict, cache: Path, key: str, transport: Transport, now: float) -> dict:
    headers = {"Content-Type": "application/json", "X-Goog-Api-Key": key, "X-Goog-FieldMask": FIELD_MASK}
    response = transport(API, body, headers)
    if "error" not in response:
        (cache / cache_key(body)).write_text(json.dumps({"fetched_at": now, "request": body, "response": response}))
    return response


def fastest(response: dict | None) -> tuple[float, list[str]] | None:
    """Minutes of Google's first route and its steps' modes (a transit step names its vehicle), or None."""
    routes = (response or {}).get("routes") or []
    if not routes or "duration" not in routes[0]:
        return None
    route = routes[0]
    steps = [step for leg in route.get("legs", []) for step in leg.get("steps", [])]
    modes = []
    for step in steps:
        mode = step.get("transitDetails", {}).get("transitLine", {}).get("vehicle", {}).get("type") or step.get("travelMode", "")
        if not modes or modes[-1] != mode:
            modes.append(mode)
    return float(route["duration"].rstrip("s")) / 60, modes


def plan_pairs(args: argparse.Namespace, index: dict[str, int], points: dict) -> list[tuple[str, str]]:
    if args.pairs:
        rows = reach_crosscheck.read_csv(args.pairs)
        pairs = [(row["from"], row["to"]) for row in rows if row.get("band", args.band) == args.band]
    else:
        areas = sorted(area for area in index if area in points)
        rng = random.Random(args.seed)
        pairs = [tuple(rng.sample(areas, 2)) for _ in range(args.sample)]
    return [(source, target) for source, target in pairs if source in points and target in points]


def within_cap(pairs: list, bodies: list[dict], cache: Path, max_calls: int) -> tuple[list, list[dict], int]:
    """Keep every pair already cached and the first max_calls that need a call."""
    kept, kept_bodies, calls = [], [], 0
    for pair, body in zip(pairs, bodies):
        if cached(body, cache) is None:
            if calls >= max_calls:
                continue
            calls += 1
        kept.append(pair)
        kept_bodies.append(body)
    return kept, kept_bodies, calls


def check_date(when: str, now: float) -> None:
    """computeRoutes plans from 7 days back to 100 days ahead."""
    days = (datetime.datetime.fromisoformat(when.replace("Z", "+00:00")).timestamp() - now) / 86400
    if not -7 <= days <= 100:
        raise SystemExit(f"departure {when} is {days:.0f} days from now: Google plans 7 days back to 100 days ahead")


def compare(rows: list[dict], field: str, reference: str) -> dict:
    both = [(row[field], row[reference]) for row in rows if row[field] is not None and row[reference] is not None]
    no_trip = sum(row[reference] is not None and row[field] is None for row in rows)
    return {"pairs": len(rows), "no_trip": no_trip, **tfl_crosscheck.errors(both)}


def run(args: argparse.Namespace, key: str | None, transport: Transport = http_post, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    for path in (args.cache, args.out):
        if inside_repo(path):
            raise SystemExit(f"{path} is inside the repo: Google responses must stay outside it")
    points = {row["id"]: (float(row["lat"]), float(row["lon"])) for row in reach_crosscheck.read_csv(args.origins)}
    index, data, n = reach_crosscheck.read_packed(args.packed, args.band)
    when = departure(args.date, args.band)
    traffic = args.drive_traffic == "aware"
    args.cache.mkdir(parents=True, exist_ok=True)
    expired = purge(args.cache, now)
    pairs = plan_pairs(args, index, points)
    bodies = [request_body(points[source], points[target], args.mode, when, traffic) for source, target in pairs]
    pairs, bodies, calls = within_cap(pairs, bodies, args.cache, args.max_calls)
    timed = args.mode == "transit" or (args.mode == "car" and traffic)
    if timed and calls:
        check_date(when, now)
    cost = round(calls * PRICE[sku(args.mode, traffic)], 2)
    plan = {"mode": args.mode, "band": args.band, "departure_utc": when if timed else None,
            "pairs": len(pairs), "calls": calls, "cached": len(pairs) - calls, "expired_purged": expired,
            "sku": sku(args.mode, traffic), "estimated_cost_usd": cost}
    print(json.dumps(plan), file=sys.stderr)
    if args.dry_run:
        for source, target in pairs:
            print(f"{source} -> {target}", file=sys.stderr)
        return {"dry_run": True, **plan}
    if not pairs:
        raise SystemExit("no pairs to check")
    if calls and not key:
        raise SystemExit("GOOGLE_MAPS_API_KEY is not set: export it, or use --dry-run to see the plan and cost")
    tfl_mode = {"transit": "transit", "cycle": "cycle"}.get(args.mode)
    rows = []
    for (source, target), body in zip(pairs, bodies):
        response = cached(body, args.cache)
        if response is None:
            response = fetch(body, args.cache, key, transport, now)
            time.sleep(args.pause)
        google = fastest(response)
        tfl = None
        if args.tfl_cache and tfl_mode:
            answer = tfl_crosscheck.fastest(tfl_crosscheck.fetch(points[source], points[target], tfl_mode, args.tfl_cache, offline=True))
            tfl = answer[0] if answer else None
        rows.append({"mode": args.mode, "band": args.band, "from": source, "to": target,
                     "ours": reach_crosscheck.packed_minutes(index, data, n, source, target),
                     "google": round(google[0], 1) if google else None, "tfl": tfl,
                     "google_error": response.get("error") if isinstance(response, dict) else None,
                     "google_rail": bool(google and RAIL_VEHICLES & set(google[1])),
                     "google_steps": "+".join(google[1]) if google else ""})
    args.out.mkdir(parents=True, exist_ok=True)
    stem = f"google-{args.mode}-{args.band}"
    # Per route the CSV holds Google's minutes, so it lives in the purged cache, not in --out (DATA-LICENCES.md).
    with open(args.cache / f"{stem}.csv", "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    report = {**plan, "date": args.date, "rule": "agree when |ours - ref| <= max(5 min, 20%); pct = abs(ours - ref) / ref",
              "google_no_route": sum(row["google"] is None for row in rows),
              "ours_vs_google": compare(rows, "ours", "google"),
              "ours_vs_google_rail": compare([row for row in rows if row["google_rail"]], "ours", "google"),
              "ours_vs_google_no_rail": compare([row for row in rows if not row["google_rail"]], "ours", "google")}
    if any(row["tfl"] is not None for row in rows):
        with_tfl = [row for row in rows if row["tfl"] is not None]
        report.update({"tfl_vs_google": compare(with_tfl, "tfl", "google"), "ours_vs_tfl": compare(with_tfl, "ours", "tfl")})
    (args.out / f"{stem}.json").write_text(json.dumps(report, indent=2))
    return report


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    result.add_argument("--mode", choices=sorted(TRAVEL_MODES), default="transit")
    result.add_argument("--band", choices=sorted(BAND_CLOCK), default="weekday-am", help="'any' for walk, cycle and car")
    result.add_argument("--date", required=True, help="YYYY-MM-DD, a Tuesday or a Saturday to match the band; "
                                                      "Google plans 7 days back to 100 days ahead")
    result.add_argument("--packed", type=Path, required=True, help="order.txt and <band>.u8")
    result.add_argument("--origins", type=Path, required=True, help="id,lat,lon for every LSOA")
    result.add_argument("--pairs", type=Path, help="CSV with from and to (and band); default a random sample")
    result.add_argument("--sample", type=int, default=100)
    result.add_argument("--seed", type=int, default=20261108)
    result.add_argument("--tfl-cache", type=Path, help="TfL answers to compare too, read from the cache only")
    result.add_argument("--drive-traffic", choices=("aware", "unaware"), default="aware",
                        help="aware: typical traffic at the departure (Pro SKU)")
    result.add_argument("--max-calls", type=int, default=100)
    result.add_argument("--pause", type=float, default=0.2, help="seconds between calls")
    result.add_argument("--cache", type=Path, default=CACHE)
    result.add_argument("--out", type=Path, required=True)
    result.add_argument("--dry-run", action="store_true")
    return result


def main() -> None:
    args = parser().parse_args()
    args.cache, args.out = args.cache.expanduser(), args.out.expanduser()
    print(json.dumps(run(args, os.environ.get("GOOGLE_MAPS_API_KEY")), indent=2))


if __name__ == "__main__":
    main()
