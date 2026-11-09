"""Cut England into reach tiles: a tile's origins, the box its network is cropped to, and the destinations inside it.

The England reach matrix (docs/reach-map.md section 12) cannot route on one network: Docker has 16 GB. Each tile routes
its own origins (a region, or a list of LADs) on OSM and GTFS cropped to the origins' box plus --buffer-km, to every
England LSOA inside that crop. A pair (o, d) is computed once, in o's tile, and only when d lies in that crop: further
pairs read as not computed, which the sparse rows store as absent, like a trip over the cap.

    python3 deploy/routing/r5/reach_tiles.py POINTS.csv OUT --name gm --lads E08000001 ... E08000010 --buffer-km 60

POINTS.csv is `etl_reach.py points` (id, lat, lon, lad, region). OUT gets origins.csv, destinations.csv and tile.json,
which holds the boxes as south, north, west, east and the osmium and feed_trim arguments.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path

KM_PER_DEGREE_LAT = 111.32


def read_points(path: Path) -> list[dict]:
    with open(path, newline="") as lines:
        return [{**row, "lat": float(row["lat"]), "lon": float(row["lon"])} for row in csv.DictReader(lines)]


def box_of(points: list[dict]) -> tuple[float, float, float, float]:
    lats, lons = [point["lat"] for point in points], [point["lon"] for point in points]
    return min(lats), max(lats), min(lons), max(lons)


def grow(box: tuple[float, float, float, float], km: float) -> tuple[float, float, float, float]:
    """The box with km added on every side; longitude degrees are narrowed at the box's widest latitude."""
    south, north, west, east = box
    lat = km / KM_PER_DEGREE_LAT
    lon = km / (KM_PER_DEGREE_LAT * math.cos(math.radians(max(abs(south), abs(north)))))
    return round(south - lat, 4), round(north + lat, 4), round(west - lon, 4), round(east + lon, 4)


def inside(point: dict, box: tuple[float, float, float, float]) -> bool:
    south, north, west, east = box
    return south <= point["lat"] <= north and west <= point["lon"] <= east


def plan(points: list[dict], name: str, buffer_km: float, lads: list[str] | None = None,
         region: str | None = None) -> dict:
    lad_ids = {lad if lad.startswith("uk:lad:") else f"uk:lad:{lad}" for lad in lads or []}
    region_id = region if not region or region.startswith("uk:region:") else f"uk:region:{region}"
    origins = [point for point in points if point["lad"] in lad_ids or point["region"] == region_id]
    if not origins:
        raise ValueError(f"tile {name}: no LSOAs for lads={sorted(lad_ids)} region={region_id}")
    box = box_of(origins)
    crop = grow(box, buffer_km)
    destinations = [point for point in points if inside(point, crop)]
    south, north, west, east = crop
    return {"name": name, "bufferKm": buffer_km, "origins": len(origins), "destinations": len(destinations),
            "box": [round(value, 4) for value in box], "crop": list(crop),
            "osmiumBbox": f"{west},{south},{east},{north}", "trimBox": f"{south},{north},{west},{east}",
            "_origins": origins, "_destinations": destinations}


def write_points(path: Path, points: list[dict]) -> None:
    with open(path, "w", newline="") as lines:
        writer = csv.writer(lines, lineterminator="\n")
        writer.writerow(["id", "lat", "lon"])
        for point in sorted(points, key=lambda point: point["id"]):
            writer.writerow([point["id"], point["lat"], point["lon"]])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("points", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--name", required=True)
    parser.add_argument("--lads", nargs="*", help="LAD codes whose LSOAs are the tile's origins")
    parser.add_argument("--region", help="or a region code, e.g. E12000002")
    parser.add_argument("--buffer-km", type=float, default=60.0)
    args = parser.parse_args()
    tile = plan(read_points(args.points), args.name, args.buffer_km, args.lads, args.region)
    args.out.mkdir(parents=True, exist_ok=True)
    write_points(args.out / "origins.csv", tile.pop("_origins"))
    write_points(args.out / "destinations.csv", tile.pop("_destinations"))
    (args.out / "tile.json").write_text(json.dumps(tile, indent=1) + "\n")
    print(json.dumps(tile))


if __name__ == "__main__":
    main()
