"""Walking, cycling and driving minutes between every pair of London LSOAs, for the reach matrix (docs/reach-map.md).

OSRM's table service (project-osrm v6, CH: MLD took 4 min a batch against seconds) on the London extract, one running server per profile, with the same
corrections as the commute release: walking at our 4.8 km/h, cycling divided by the ratio to observed Santander Cycles
rides (cycle_observed.py), driving with its first and last 5 km at the borough's observed morning speed
(combine_matrix.morning_minutes), all times CAR_DELAY_FACTOR. Writes <out>/<mode>/order.txt and any.u8, the layout of reach_pack: the three
percentiles hold the one time, because these modes have no timetable to spread over an hour.

    python3 deploy/routing/reach_street.py ORIGINS.csv LSOA_BOROUGH.csv OUT --ods DFT.ods --car URL --bike URL --foot URL

An England tile (deploy/routing/r5/reach_tiles.py, docs/reach-map.md section 12) routes its origins to its destinations
on OSRM servers built from the tile's cropped OSM, with each LAD's observed speed for the car's ends (its county's for
a district, else its region's: speed_area), and writes the sparse rows of reach_rows.py to <tile>/packed/<mode>/any.rows.
This path is stdlib only, the DfT sheet included:

    python3 deploy/routing/reach_street.py --tile TILE --points points-lsoa.csv --ods DFT.ods --counties LAD_CTYUA.csv \
        --car URL --bike URL --foot URL
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import urllib.request
from pathlib import Path
from typing import Callable, NamedTuple

import re
import sys
import time
import xml.etree.ElementTree as ElementTree
import zipfile

from combine_matrix import morning_minutes

sys.path.insert(0, str(Path(__file__).resolve().parent / "r5"))
import reach_rows  # noqa: E402

CAP = 120
UNREACHABLE = 255
OSRM_FOOT_KMH = 5.0  # foot.lua's walking_speed
WALKING_KMH = 4.8  # commute_r5.WALKING_KMH
OSRM_BIKE_RATIO = 1.37  # osrm_calibration in matrix-release-report.json: OSRM's times over observed rides
BATCH = 100
PROFILES = {"walk": "foot", "cycle": "bike", "car": "car"}
STREET_BAND = "any"
# OSRM's car profile drives at free flow with no junction or signal delay; Google's "typically" on 15 random England
# routes (08:30 Tuesday) read x1.5 its time. x1.2 on top of the morning ends: MAE 8.5 -> 6.6 min, median 18% -> 14%,
# within tolerance 9 -> 11 of 15, chosen on all 15 leave-one-out folds (docs/reach-map.md 15.5).
CAR_DELAY_FACTOR = 1.2
# LADs whose code changed after DfT's table was keyed (CGN0503d, 2025): the code DfT still lists.
RENAMED_LADS = {"E08000038": "E08000016", "E08000039": "E08000019", "E06000065": "E10000023", "E06000066": "E10000027"}


class Speeds(NamedTuple):
    mph: dict[str, float]  # borough code -> mph on local 'A' roads
    am_factor: float


def walk_minutes(seconds: float) -> float:
    return seconds / 60 * OSRM_FOOT_KMH / WALKING_KMH


def cycle_minutes(seconds: float) -> float:
    return seconds / 60 / OSRM_BIKE_RATIO


def car_minutes(seconds: float, metres: float, start_mph: float | None, end_mph: float | None, am_factor: float) -> float:
    return morning_minutes(seconds / 60, metres / 1000, start_mph, end_mph, am_factor) * CAR_DELAY_FACTOR


def speed_area(lad: str, region: str, counties: dict[str, str], mph: dict[str, float]) -> str | None:
    """The DfT area whose speed a LAD drives at: its own, its old code's, its county's (CGN0503d lists two-tier counties,
    not their districts), else its region's; None with none of them listed."""
    for code in (lad, RENAMED_LADS.get(lad), counties.get(lad), region):
        if code in mph:
            return code
    return None


def load_counties(path: Path | None) -> dict[str, str]:
    """{LAD: county or unitary} from ONS's ward/LAD/county lookup (LAD26CD, CTYUA26CD); {} without one."""
    if path is None:
        return {}
    with open(path, newline="", encoding="utf-8-sig") as lines:
        return {row["LAD26CD"]: row["CTYUA26CD"] for row in csv.DictReader(lines)}


def convert(mode: str, seconds: float | None, metres: float | None, start: str | None, end: str | None,
            speeds: Speeds) -> float | None:
    if seconds is None:
        return None
    if mode == "walk":
        return walk_minutes(seconds)
    if mode == "cycle":
        return cycle_minutes(seconds)
    return car_minutes(seconds, metres or 0, speeds.mph.get(start), speeds.mph.get(end), speeds.am_factor)


def byte(minutes: float | None) -> int:
    if minutes is None or round(minutes) > CAP:
        return UNREACHABLE
    return round(minutes)


def mode_bytes(mode: str, order: list[str], points: dict, boroughs: dict, speeds: Speeds, fetch: Callable,
               batch: int = BATCH) -> bytes:
    """N x 3 x N bytes: for destination d, the three percentiles, each one byte per origin."""
    n = len(order)
    cells = bytearray(n * n)  # destination * n + origin
    for first in range(0, n, batch):
        sources = order[first:first + batch]
        durations, distances = fetch(PROFILES[mode], sources, order)
        for s, origin in enumerate(sources):
            row, metres = durations[s], distances[s]
            start = boroughs.get(origin)
            for d, destination in enumerate(order):
                cells[d * n + first + s] = 0 if origin == destination else byte(
                    convert(mode, row[d], metres[d], start, boroughs.get(destination), speeds))
        print(f"{mode}: {min(first + batch, n)}/{n}", flush=True)
    return b"".join(bytes(cells[d * n:(d + 1) * n]) * 3 for d in range(n))


_ODS = {"table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
        "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
        "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0"}


def ods_sheet(path: Path, name: str) -> list[list[str]]:
    """One sheet's cells as text, read with the stdlib (an .ods is zipped XML); repeated cells capped at 200."""
    table, text, office = (f"{{{_ODS[key]}}}" for key in ("table", "text", "office"))
    with zipfile.ZipFile(path) as archive, archive.open("content.xml") as content:
        for _, element in ElementTree.iterparse(content):
            if element.tag != f"{table}table":
                continue
            if element.get(f"{table}name") != name:
                element.clear()
                continue
            rows = []
            for row in element.iter(f"{table}table-row"):
                cells: list[str] = []
                for cell in row:
                    value = cell.get(f"{office}value") or "".join(part.text or "" for part in cell.iter(f"{text}p"))
                    cells.extend([value] * min(int(cell.get(f"{table}number-columns-repeated", "1")), 200))
                rows.append(cells)
            return rows
    raise ValueError(f"{path}: no sheet {name}")


def _number(value: str) -> float | None:
    try:
        return float(value)
    except ValueError:
        return None


def england_speeds(ods: Path) -> Speeds:
    """Every local authority's 2025 mph on local 'A' roads (CGN0503d), and the morning-peak / all-day ratio of the last
    rolling month (CGN0503a): combine_matrix.dft_speeds without its London filter, and without pandas."""
    rows = ods_sheet(ods, "CGN0503d")
    header = next(row for row in rows if "ONS area code" in row)
    code, year = header.index("ONS area code"), next(i for i, cell in enumerate(header) if cell.startswith("2025"))
    mph = {row[code]: value for row in rows[rows.index(header) + 1:]
           if len(row) > year and re.fullmatch(r"E\d{8}", row[code]) and (value := _number(row[year]))}
    monthly = ods_sheet(ods, "CGN0503a")
    header = next(row for row in monthly if row and row[0] == "Month")
    peak = next(i for i, cell in enumerate(header) if cell.startswith("Weekday morning peak (Rolling"))
    allday = next(i for i, cell in enumerate(header) if cell.startswith("All day (Rolling"))
    last = [row for row in monthly[monthly.index(header) + 1:] if row and row[0] and _number(row[peak])][-1]
    return Speeds(mph, float(last[peak]) / float(last[allday]))


def tile_rows(mode: str, order: list[str], origins: list[str], destinations: list[str], lads: dict, speeds: Speeds,
              fetch: Callable, out, batch: int = BATCH) -> dict:
    """One tile's sparse rows for a street mode: each destination lists the tile's origins within the cap."""
    index = {id_: position for position, id_ in enumerate(order)}
    cells = [bytearray(len(origins)) for _ in destinations]  # destination -> origin -> byte
    started = time.monotonic()
    for first in range(0, len(origins), batch):
        sources = origins[first:first + batch]
        durations, distances = fetch(PROFILES[mode], sources, destinations)
        for s, origin in enumerate(sources):
            start = lads.get(origin)
            for d, destination in enumerate(destinations):
                cells[d][first + s] = 0 if origin == destination else byte(
                    convert(mode, durations[s][d], distances[s][d], start, lads.get(destination), speeds))
        print(f"{mode}: {min(first + batch, len(origins))}/{len(origins)}, {time.monotonic() - started:.0f}s", flush=True)
    reach_rows.write_header(out, order)
    rows = pairs = 0
    origin_index = [index[id_] for id_ in origins]
    for destination, values in zip(destinations, cells):
        listed = [o for o, value in enumerate(values) if value != UNREACHABLE]
        if not listed:
            continue
        column = bytes(values[o] for o in listed)
        reach_rows.write_row(out, index[destination], [origin_index[o] for o in listed], column, column, column)
        rows += 1
        pairs += len(listed)
    return {"mode": mode, "origins": len(origins), "destinations": len(destinations), "rows": rows,
            "pairsListed": pairs, "listedShare": round(pairs / (len(origins) * len(destinations)), 4),
            "seconds": round(time.monotonic() - started)}


def run_tile(tile: Path, points_csv: Path, ods: Path, urls: dict[str, str], modes: list[str],
             counties_csv: Path | None = None) -> None:
    with open(points_csv, newline="") as lines:
        points_rows = list(csv.DictReader(lines))
    points = {row["id"]: (float(row["lat"]), float(row["lon"])) for row in points_rows}
    speeds = england_speeds(ods)
    counties = load_counties(counties_csv)
    lads = {row["id"]: speed_area(row["lad"].removeprefix("uk:lad:"), row["region"].removeprefix("uk:region:"), counties,
                                  speeds.mph) for row in points_rows}
    order = sorted(points)

    def ids(name: str) -> list[str]:
        with open(tile / name, newline="") as lines:
            return sorted(row["id"] for row in csv.DictReader(lines))
    origins, destinations = ids("origins.csv"), ids("destinations.csv")
    if set(origins) - set(destinations):
        raise ValueError("every tile origin must also be a destination: OSRM's sources index into them")
    fetch = table_fetch(urls, points)
    for mode in modes:
        folder = tile / "packed" / mode
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{STREET_BAND}.rows"
        with open(f"{target}.part", "wb") as out:
            summary = tile_rows(mode, order, origins, destinations, lads, speeds, fetch, out)
        Path(f"{target}.part").replace(target)
        print(json.dumps({**summary, "bytes": target.stat().st_size}), flush=True)


def table_fetch(urls: dict[str, str], points: dict) -> Callable:
    def fetch(profile: str, sources: list[str], destinations: list[str]) -> tuple[list, list]:
        at = {id_: position for position, id_ in enumerate(destinations)}
        coords = ";".join(f"{points[id_][1]:.5f},{points[id_][0]:.5f}" for id_ in destinations)
        query = ";".join(str(at[id_]) for id_ in sources)
        request = f"{urls[profile]}/table/v1/driving/{coords}?annotations=duration,distance&sources={query}"
        with urllib.request.urlopen(request, timeout=1800) as response:
            payload = json.loads(response.read())
        if payload.get("code") != "Ok":
            raise RuntimeError(str(payload)[:300])
        return payload["durations"], payload["distances"]
    return fetch


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("origins", type=Path, nargs="?")
    parser.add_argument("boroughs", type=Path, nargs="?")
    parser.add_argument("out", type=Path, nargs="?")
    parser.add_argument("--tile", type=Path, help="England: a reach_tiles.py folder")
    parser.add_argument("--points", type=Path, help="England: points-lsoa.csv")
    parser.add_argument("--ods", type=Path, required=True, help="DfT congestion tables with CGN0503a and CGN0503d")
    parser.add_argument("--counties", type=Path, help="England: ONS ward/LAD/county lookup (LAD26CD, CTYUA26CD)")
    parser.add_argument("--car", required=True)
    parser.add_argument("--bike", required=True)
    parser.add_argument("--foot", required=True)
    parser.add_argument("--modes", nargs="+", default=list(PROFILES), choices=list(PROFILES))
    args = parser.parse_args()
    urls = {"car": args.car, "bike": args.bike, "foot": args.foot}
    if args.tile:
        if not args.points:
            parser.error("--tile needs --points")
        run_tile(args.tile, args.points, args.ods, urls, args.modes, args.counties)
        return
    if not (args.origins and args.boroughs and args.out):
        parser.error("origins, boroughs and out are required")
    from combine_matrix import dft_speeds

    with open(args.origins, newline="") as lines:
        rows = list(csv.DictReader(lines))
    points = {row["id"]: (float(row["lat"]), float(row["lon"])) for row in rows}
    order = sorted(points)
    with open(args.boroughs, newline="") as lines:
        boroughs = {row["geography_id"]: row["borough_code"] for row in csv.DictReader(lines)}
    speeds = Speeds(*dft_speeds(args.ods))
    fetch = table_fetch(urls, points)
    for mode in args.modes:
        folder = args.out / mode
        folder.mkdir(parents=True, exist_ok=True)
        data = mode_bytes(mode, order, points, boroughs, speeds, fetch)
        (folder / "order.txt").write_text("\n".join(order) + "\n")
        (folder / "any.u8").write_bytes(data)
        medians = [value for value in data[len(order):2 * len(order)] if value != UNREACHABLE]
        print(json.dumps({"mode": mode, "firstRowMedian": statistics.median(medians) if medians else None}), flush=True)


if __name__ == "__main__":
    main()
