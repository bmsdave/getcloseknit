"""Cut every England LSOA into reach tiles of whole LADs (docs/reach-map.md section 15), for reach_tiles.py.

Within each region, the LADs are split in two along the longer side of their box at the LSOA-weighted median, again
and again, until a part holds at most --max origins. Compact parts keep each tile's crop (box plus buffer) small, so
R5's network fits its heap. Prints one line per tile, `name LAD...`, for the run script:

    python3 deploy/routing/r5/england_tiles.py points-lsoa.csv --max 2200 > tiles.txt
"""
from __future__ import annotations

import argparse
import csv
import math
from collections import defaultdict
from pathlib import Path


def lads_of(points: Path) -> dict[str, list[dict]]:
    """{region: [{lad, n, lat, lon}]}: each LAD's LSOA count and mean point."""
    grouped: dict[tuple[str, str], list[tuple[float, float]]] = defaultdict(list)
    with open(points, newline="") as lines:
        for row in csv.DictReader(lines):
            grouped[(row["region"], row["lad"])].append((float(row["lat"]), float(row["lon"])))
    out: dict[str, list[dict]] = defaultdict(list)
    for (region, lad), at in sorted(grouped.items()):
        out[region].append({"lad": lad, "n": len(at), "lat": sum(p[0] for p in at) / len(at),
                            "lon": sum(p[1] for p in at) / len(at)})
    return out


def split(lads: list[dict], most: int) -> list[list[dict]]:
    """Parts of at most `most` origins (a single larger LAD stays whole), cut along the longer side."""
    if sum(lad["n"] for lad in lads) <= most or len(lads) == 1:
        return [lads]
    mid_lat = sum(lad["lat"] for lad in lads) / len(lads)
    height = max(lad["lat"] for lad in lads) - min(lad["lat"] for lad in lads)
    width = (max(lad["lon"] for lad in lads) - min(lad["lon"] for lad in lads)) * math.cos(math.radians(mid_lat))
    key = "lat" if height >= width else "lon"
    ordered = sorted(lads, key=lambda lad: (lad[key], lad["lad"]))
    total, running, cut = sum(lad["n"] for lad in ordered), 0, 1
    for at, lad in enumerate(ordered):
        running += lad["n"]
        if running * 2 >= total:
            cut = max(1, min(len(ordered) - 1, at + 1))
            break
    return split(ordered[:cut], most) + split(ordered[cut:], most)


def plan(points: Path, most: int) -> list[tuple[str, list[str]]]:
    tiles = []
    for region, lads in sorted(lads_of(points).items()):
        code = region.split(":")[-1]
        for number, part in enumerate(split(lads, most), start=1):
            tiles.append((f"{code.lower()}-{number:02d}", [lad["lad"].split(":")[-1] for lad in part]))
    return tiles


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("points", type=Path)
    parser.add_argument("--max", type=int, default=2200)
    args = parser.parse_args()
    for name, lads in plan(args.points, args.max):
        print(name, *lads)


if __name__ == "__main__":
    main()
