"""Offline commute job: travel times from every London LSOA to the commute hubs (R5 via r5py).

Runs in the close-knit-r5 image on the ETL machine; deploy/tools/etl_commute.py loads the
output into travel_time_matrix. Transit is a typical weekday morning: departures spread over an
hour from DEPARTURE, reported as the 10th/50th/90th percentile of door-to-door minutes; walking
and cycling are on the OpenStreetMap network.

    docker run --rm -v WORK:/work -v OSM:/osm:ro -v ROUTING:/app:ro close-knit-r5:1.1.7 \\
        matrix --osm /osm/greater-london-latest.osm.pbf --gtfs gtfs/a.zip gtfs/b.zip \\
        --origins origins-lsoa.csv --hubs hubs.csv --out matrix.csv  # → matrix-<mode>.csv

`reach` is the all-to-all transit matrix behind the reach map: every LSOA to every LSOA, one band at a time. Rows are
minutes from from_id to to_id, so a pin's column reads "where can I live to reach this pin". A rerun skips finished shards:

    ... reach --osm ... --gtfs ... --origins origins-lsoa.csv --band weekday-am --out reach/full  # → full/<band>/part-*.parquet

An England tile (reach_tiles.py) routes its origins to every LSOA in its crop: `--origins tile/origins.csv
--destinations tile/destinations.csv`, on the tile's cropped OSM and trimmed feeds.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import os
import sys
import time

import geopandas
import pandas
import shapely

DEPARTURE = datetime.datetime(2026, 10, 13, 8, 0)  # a Tuesday inside every feed's calendar
WINDOW = datetime.timedelta(minutes=60)
MAX_MINUTES = 120
# DfT Journey Time Statistics and personal_places (80 m a minute) walk at 4.8 km/h; r5py's default is 3.6, which
# made every walk and every transit trip's ends ~1.3x slower (DfT JTS 2019 calibration, 2026-10-30).
WALKING_KMH = 4.8
PERCENTILES = [10, 50, 90]
# Observed: weekday-morning Santander Cycles rides (classic bikes, dock pairs >= 2 km) average
# 16.2 km/h on the street route (deploy/routing/cycle_observed.py); r5py defaults to 12.
CYCLING_KMH = 16.0
# The reach matrix's one-hour departure windows, on dates inside every feed's calendar.
REACH_BANDS = {
    "weekday-am": DEPARTURE,
    "weekday-day": datetime.datetime(2026, 10, 13, 12, 0),
    "weekday-pm": datetime.datetime(2026, 10, 13, 17, 30),
    "late-evening": datetime.datetime(2026, 10, 13, 23, 0),
    "saturday": datetime.datetime(2026, 10, 17, 11, 0),
}


def band_departure(band: str, weekday: str | None, saturday: str | None) -> datetime.datetime:
    """The band's window, moved to the given dates: the all-transport feeds start after the TfL-only dates."""
    default = REACH_BANDS[band]
    day = saturday if band == "saturday" else weekday
    return datetime.datetime.combine(datetime.date.fromisoformat(day), default.time()) if day else default


def points(path: str, id_column: str) -> geopandas.GeoDataFrame:
    frame = pandas.read_csv(path)
    return geopandas.GeoDataFrame(
        {"id": frame[id_column]},
        geometry=[shapely.Point(lon, lat) for lat, lon in zip(frame["lat" if "lat" in frame else "latitude"],
                                                              frame["lon" if "lon" in frame else "longitude"])],
        crs="EPSG:4326")


def matrix(args: argparse.Namespace) -> None:
    """One file per mode, written as soon as that mode is done: walking and cycling need no timetable,
    so they run on the street network alone (`--gtfs` omitted), which keeps memory far lower."""
    import r5py

    network = r5py.TransportNetwork(args.osm, args.gtfs or [])
    origins = points(args.origins, "id")
    hubs = points(args.hubs, "hub_id")
    modes = {
        "transit": [r5py.TransportMode.TRANSIT, r5py.TransportMode.WALK],
        "walk": [r5py.TransportMode.WALK],
        "cycle": [r5py.TransportMode.BICYCLE],
        "car": [r5py.TransportMode.CAR],  # free-flow on OSM speed limits: a cross-check for OSRM, not a result
    }
    for mode, transport in modes.items():
        if mode not in args.modes:
            continue
        print(f"{mode}: {len(origins)} origins x {len(hubs)} hubs", flush=True)
        result = r5py.TravelTimeMatrix(
            network, origins=origins, destinations=hubs, departure=DEPARTURE,
            departure_time_window=WINDOW if mode == "transit" else datetime.timedelta(minutes=5),
            percentiles=PERCENTILES, transport_modes=transport, max_time=datetime.timedelta(minutes=MAX_MINUTES),
            speed_walking=WALKING_KMH, speed_cycling=CYCLING_KMH, max_bicycle_traffic_stress=args.cycle_lts)
        result = pandas.DataFrame(result).rename(columns={"from_id": "geography_id", "to_id": "hub_id"})
        result["mode"] = mode
        out = args.out.replace(".csv", f"-{mode}.csv")
        result.to_csv(out, index=False)
        print(f"wrote {len(result)} rows to {out}", flush=True)


def itineraries(args: argparse.Namespace) -> None:
    """Typical transit itineraries (legs with route, stops, minutes and shape) from MSOA centres to
    the hubs, one file per hub so a long run can resume: hubs already written are skipped."""
    import r5py

    network = r5py.TransportNetwork(args.osm, args.gtfs)
    origins = points(args.origins, "id")
    hubs = points(args.hubs, "hub_id")
    for index in range(len(hubs)):
        hub = hubs.iloc[[index]]
        out = args.out.replace(".csv", f"-{hub['id'].iloc[0]}.csv")
        if os.path.exists(out):
            continue
        print(f"itineraries: {len(origins)} origins -> {hub['id'].iloc[0]}", flush=True)
        # One departure (not a window) and at most three rides: the typical route to draw, not every option.
        result = r5py.DetailedItineraries(
            network, origins=origins, destinations=hub, departure=DEPARTURE + datetime.timedelta(minutes=30),
            max_public_transport_rides=3,
            transport_modes=[r5py.TransportMode.TRANSIT, r5py.TransportMode.WALK], force_all_to_all=True,
            max_time=datetime.timedelta(minutes=MAX_MINUTES))
        frame = pandas.DataFrame(result)
        frame["geometry"] = [geometry.simplify(0.0001).wkt if geometry is not None else None for geometry in frame["geometry"]]
        frame.to_csv(out + ".part", index=False)
        os.replace(out + ".part", out)
        print(f"wrote {len(frame)} legs to {out}", flush=True)


def reach(args: argparse.Namespace) -> None:
    """Transit minutes from each origin in a slice to all of --origins. One parquet shard per --chunk origins, swapped
    in only when complete, so a crash loses one chunk; --sample picks a fixed random subset for a pilot."""
    import r5py

    destinations = points(args.destinations or args.origins, "id")
    tile = points(args.origins, "id") if args.destinations else destinations
    origins = tile.sample(args.sample, random_state=args.seed).sort_index() if args.sample else tile
    folder = os.path.join(args.out, args.band)
    os.makedirs(folder, exist_ok=True)
    stop = min(args.stop or len(origins), len(origins))
    shards = {first: os.path.join(folder, f"part-{first:05d}-{min(first + args.chunk, stop) - 1:05d}.parquet")
              for first in range(args.start, stop, args.chunk)}
    todo = {first: out for first, out in shards.items() if not os.path.exists(out)}
    print(f"reach {args.band}: {len(shards)} shards in {args.start}:{stop}, {len(todo)} to do", flush=True)
    if not todo:
        return
    network = r5py.TransportNetwork(args.osm, args.gtfs)
    departure = band_departure(args.band, args.weekday, args.saturday)
    print(f"reach {args.band}: departures from {departure:%Y-%m-%d %H:%M}", flush=True)

    def shard(first: int, out: str) -> None:
        started = time.monotonic()
        result = r5py.TravelTimeMatrix(
            network, origins=origins.iloc[first:first + args.chunk], destinations=destinations,
            departure=departure, departure_time_window=WINDOW, percentiles=PERCENTILES,
            transport_modes=[r5py.TransportMode.TRANSIT, r5py.TransportMode.WALK],
            max_time=datetime.timedelta(minutes=MAX_MINUTES), speed_walking=WALKING_KMH)
        frame = pandas.DataFrame(result)
        minutes = [f"travel_time_p{percentile}" for percentile in PERCENTILES]
        frame[minutes] = frame[minutes].astype("UInt8")  # the cap is 120; null is out of reach
        frame.to_parquet(out + ".part", compression="zstd", index=False)
        os.replace(out + ".part", out)
        print(f"{os.path.basename(out)}: {len(frame)} rows, {frame[minutes[1]].isna().mean():.3f} unreachable, "
              f"{time.monotonic() - started:.1f}s, {os.path.getsize(out)} bytes", flush=True)

    # r5py routes a matrix's origins one by one on one core, so the cores come from running shards side by side.
    # On Docker's 10 CPUs 5 workers took 59 s for 200 origins, 10 took 63-70 s, one took 166 s (pilot, 2026-11-07).
    with concurrent.futures.ThreadPoolExecutor(args.workers) as pool:
        for finished in [pool.submit(shard, first, out) for first, out in todo.items()]:
            finished.result()


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["matrix", "itineraries", "reach"])
    parser.add_argument("--osm", required=True)
    parser.add_argument("--gtfs", nargs="*", default=[])
    parser.add_argument("--cycle-lts", type=int, default=4, choices=[1, 2, 3, 4],
                        help="highest level of traffic stress a cyclist accepts (r5py default 3 avoids main roads)")
    parser.add_argument("--modes", nargs="+", default=["transit", "walk", "cycle"], choices=["transit", "walk", "cycle", "car"])
    parser.add_argument("--origins", required=True)
    parser.add_argument("--hubs", help="matrix and itineraries only")
    parser.add_argument("--out", required=True, help="a file, or for reach a folder")
    parser.add_argument("--band", choices=REACH_BANDS, default="weekday-am", help="reach: departure window")
    parser.add_argument("--weekday", help="reach: YYYY-MM-DD in place of the bands' Tuesday")
    parser.add_argument("--saturday", help="reach: YYYY-MM-DD in place of the bands' Saturday")
    parser.add_argument("--start", type=int, default=0, help="reach: first origin of the slice, an index into the origin list")
    parser.add_argument("--stop", type=int, help="reach: origin to stop before (default all)")
    parser.add_argument("--chunk", type=int, default=40, help="reach: origins per shard; keep it across reruns")
    parser.add_argument("--workers", type=int, default=5, help="reach: shards routed at once")
    parser.add_argument("--destinations", help="reach: an England tile's destinations.csv (default --origins)")
    parser.add_argument("--sample", type=int, help="reach: only this many random origins")
    parser.add_argument("--seed", type=int, default=20261013, help="reach: fixes --sample")
    args, rest = parser.parse_known_args(argv)
    if args.command != "reach" and not args.hubs:
        parser.error("--hubs is required")
    sys.argv = [sys.argv[0], *rest]  # r5py reads its own options (e.g. --max-memory) from argv
    {"matrix": matrix, "itineraries": itineraries, "reach": reach}[args.command](args)


if __name__ == "__main__":
    main(sys.argv[1:])
