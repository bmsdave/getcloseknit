"""Keep what a London journey can use from a national GTFS feed, for the all-transport reach matrix (docs/reach-map.md).

`rail` (National Rail, with the real Overground and Elizabeth line) and `bods` (Bus Open Data Service, a region's zip)
cover far more than R5 needs: a trip stays only if it stops inside BUFFER. From BODS, rail-like modes and rail
replacement go, and so does a bus that stops only at London's own 490 stops: TfL's timetables already carry it, and one
that leaves London stays because its stops outside are what TfL's feed may lack. Shapes go: R5 does not route on them.

    python3 deploy/routing/feed_trim.py IN.zip OUT.zip --source rail|bods

An England tile (docs/reach-map.md section 12) trims to its own crop with `--box south,north,west,east` and
`--source bods-england`: BODS's national feed carries trams, metros, buses, coaches and ferries everywhere outside
London, so only heavy rail (the rail feed's) and rail replacement go, and no London rule applies.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import zipfile
from pathlib import Path
from typing import Iterator

BUFFER = (51.22, 51.75, -0.60, 0.40)  # south, north, west, east: Greater London and about 10 km around it
LONDON_STOP_PREFIX = "490"  # NaPTAN's ATCO area for London bus stops
BODS_DROPPED_ROUTE_TYPES = {"0", "1", "2", "6"}  # tram, metro, rail, cable: TfL's feeds and the rail feed carry them
BODS_DROPPED_AGENCIES = {"Replacement Service"}
BUS = "3"
ENGLAND_DROPPED_ROUTE_TYPES = {"2"}  # heavy rail: the National Rail feed carries it
SOURCES = ("rail", "bods", "bods-england")
MAX_HOURS = "48"
TABLES = ("agency.txt", "stops.txt", "routes.txt", "trips.txt", "stop_times.txt", "calendar.txt", "calendar_dates.txt",
          "frequencies.txt", "feed_info.txt")


def rows(archive: zipfile.ZipFile, name: str) -> Iterator[dict]:
    with archive.open(name) as raw:
        yield from csv.DictReader(io.TextIOWrapper(raw, "utf-8-sig", newline=""))


def in_buffer(stop: dict, box: tuple[float, float, float, float] = BUFFER) -> bool:
    south, north, west, east = box
    try:
        return south <= float(stop["stop_lat"]) <= north and west <= float(stop["stop_lon"]) <= east
    except ValueError:
        return False


def write_filtered(archive: zipfile.ZipFile, out: zipfile.ZipFile, name: str, key: str | None, keep: set[str] | None,
                   changes: dict | None = None, collect: tuple[str, set] | None = None) -> int:
    """Copy one table, keeping rows whose key is in keep; collect names a column whose kept values go into the set.
    stop_times streams, so it never sits in memory; another table with no row left is not written, because R5 refuses
    an empty frequencies.txt with the whole feed."""
    with archive.open(name) as source_raw:
        reader = csv.reader(io.TextIOWrapper(source_raw, "utf-8-sig", newline=""))
        header = next(reader, None)
        if header is None:
            return 0
        at = header.index(key) if key else None
        replace = [(header.index(column), value) for column, value in (changes or {}).items() if column in header]
        gather = (header.index(collect[0]), collect[1]) if collect else None

        def kept() -> Iterator[list[str]]:
            for row in reader:
                if at is not None and row[at] not in keep:
                    continue
                for column, value in replace:
                    row[column] = value
                if gather:
                    gather[1].add(row[gather[0]])
                yield row
        rows_out = kept() if name == "stop_times.txt" else list(kept())
        if isinstance(rows_out, list) and not rows_out:
            return 0
        count = 0
        with out.open(name, "w", force_zip64=True) as raw, io.TextIOWrapper(raw, "utf-8", newline="") as text:
            writer = csv.writer(text, lineterminator="\n")
            writer.writerow(header)
            for row in rows_out:
                writer.writerow(row)
                count += 1
        return count


def bad_time(time: str) -> bool:
    """A stop time at or past 48:00:00: BODS has trips at 121:46:00, which R5 refuses (over 72 h) with the whole feed."""
    return len(time) > 8 or time[:2] >= MAX_HOURS


def stop_times(archive: zipfile.ZipFile) -> Iterator[tuple[str, str, bool]]:
    """(trip_id, stop_id, bad time) of every stop time; a plain reader, because England's table has about 100M rows."""
    with archive.open("stop_times.txt") as raw:
        reader = csv.reader(io.TextIOWrapper(raw, "utf-8-sig", newline=""))
        header = next(reader)
        trip, stop = header.index("trip_id"), header.index("stop_id")
        arrival, departure = header.index("arrival_time"), header.index("departure_time")
        for row in reader:
            yield row[trip], row[stop], bad_time(row[arrival]) or bad_time(row[departure])


def trip_keeps(archive: zipfile.ZipFile, source: str, box: tuple[float, float, float, float] = BUFFER
               ) -> tuple[set[str], int, int]:
    """The trip ids to keep, from one pass over stop_times, and how many trips came in."""
    buffered = {stop["stop_id"] for stop in rows(archive, "stops.txt") if in_buffer(stop, box)}
    routes = {route["route_id"]: route for route in rows(archive, "routes.txt")}
    agencies = {agency["agency_id"]: agency["agency_name"] for agency in rows(archive, "agency.txt")}
    touches: set[str] = set()
    leaves_london: set[str] = set()
    broken: set[str] = set()
    for trip_id, stop_id, bad in stop_times(archive):
        if bad:
            broken.add(trip_id)
        if stop_id in buffered:
            touches.add(trip_id)
        if source == "bods" and not stop_id.startswith(LONDON_STOP_PREFIX):
            leaves_london.add(trip_id)
    trips = list(rows(archive, "trips.txt"))
    kept = set()
    for trip in trips:
        if trip["trip_id"] not in touches or trip["trip_id"] in broken:
            continue
        route = routes[trip["route_id"]]
        if source == "bods":
            if route["route_type"] in BODS_DROPPED_ROUTE_TYPES:
                continue
            if agencies.get(route.get("agency_id", "")) in BODS_DROPPED_AGENCIES:
                continue
            if route["route_type"] == BUS and trip["trip_id"] not in leaves_london:
                continue
        if source == "bods-england":
            if route["route_type"] in ENGLAND_DROPPED_ROUTE_TYPES:
                continue
            if agencies.get(route.get("agency_id", "")) in BODS_DROPPED_AGENCIES:
                continue
        kept.add(trip["trip_id"])
    return kept, len(trips), len(broken)


def trim(origin: Path, target: Path, source: str, box: tuple[float, float, float, float] = BUFFER) -> dict:
    if source not in SOURCES:
        raise ValueError(f"unknown source {source!r}: {', '.join(SOURCES)}")
    with zipfile.ZipFile(origin) as archive, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
        trips, seen, broken = trip_keeps(archive, source, box)
        kept = [trip for trip in rows(archive, "trips.txt") if trip["trip_id"] in trips]
        route_ids = {trip["route_id"] for trip in kept}
        services = {trip["service_id"] for trip in kept}
        agency_ids = {route.get("agency_id", "") for route in rows(archive, "routes.txt") if route["route_id"] in route_ids}
        names = set(archive.namelist())
        stop_ids: set[str] = set()
        # stop_times first, so the one pass that writes it also names the stops to keep
        write_filtered(archive, out, "stop_times.txt", "trip_id", trips, collect=("stop_id", stop_ids))
        parents = {stop["parent_station"] for stop in rows(archive, "stops.txt")
                   if stop["stop_id"] in stop_ids and stop.get("parent_station")}
        keys = {"agency.txt": ("agency_id", agency_ids), "stops.txt": ("stop_id", stop_ids | parents),
                "routes.txt": ("route_id", route_ids), "trips.txt": ("trip_id", trips),
                "calendar.txt": ("service_id", services),
                "calendar_dates.txt": ("service_id", services), "frequencies.txt": ("trip_id", trips),
                "feed_info.txt": (None, None)}
        for name in TABLES:
            if name in names and name != "stop_times.txt":
                key, keep = keys[name]
                write_filtered(archive, out, name, key, keep, {"shape_id": ""} if name == "trips.txt" else None)
    return {"source": source, "tripsIn": seen, "tripsKept": len(trips), "tripsBadTimes": broken, "stops": len(stop_ids)}


def parse_box(text: str) -> tuple[float, float, float, float]:
    south, north, west, east = (float(value) for value in text.split(","))
    if not (south < north and west < east):
        raise ValueError(f"box {text}: expected south,north,west,east")
    return south, north, west, east


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("origin", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--source", required=True, choices=SOURCES)
    parser.add_argument("--box", type=parse_box, default=BUFFER, help="south,north,west,east (default London's)")
    args = parser.parse_args()
    print(json.dumps(trim(args.origin, args.target, args.source, args.box)))


if __name__ == "__main__":
    main()
