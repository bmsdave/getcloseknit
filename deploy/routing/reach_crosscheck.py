"""Check the reach matrix against TfL's Journey Planner on random LSOA pairs that are not near a commute hub.

Pairs come from the reach matrix (a gzipped CSV of the shards, see below), split evenly across inner and outer London at both ends, with the destination beyond
commute.HUB_SNAP_KM of every hub: the pins the product answers with a straight line today. Each pair is compared twice
with TfL's fastest journey, by tfl_crosscheck's rule: the matrix's median, and the product's straight-line estimate
(personal_places.estimate_minutes), so the gain is measured. TfL answers are a check, never loaded.

The estimate's walk to the station is the nearest OSM station in an etl_station_access walking extract, on a straight
line stretched by the street factor: this script reads no database, so it is close to lsoa_station_walk, not equal.

    # in the r5 image, which has pyarrow:
    python -c "import glob, pandas; pandas.concat(map(pandas.read_parquet, glob.glob('SHARDS/*.parquet'))).to_csv('MATRIX.csv.gz', index=False)"
    # with the API's Python:
    PYTHONPATH=api python deploy/routing/reach_crosscheck.py MATRIX.csv.gz ORIGINS.csv HUBS.csv BOROUGHS.csv WALK.opl OUT_DIR

Rerun against packed matrices from cached TfL answers only (no network), errors in minutes and percent:

    PYTHONPATH=api python deploy/routing/reach_crosscheck.py packed --band weekday-am --pairs PAIRS.csv \
      --origins ORIGINS.csv --tfl-cache TFL_CACHE --packed tfl-only PACKED --packed all ALL_PACKED --out OUT_DIR
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import random
import re
import sys
from pathlib import Path

import tfl_crosscheck
from area_api import commute, personal_places

# London Government Act 1963 inner boroughs and the City.
INNER_BOROUGHS = {"E09000001", "E09000007", "E09000011", "E09000012", "E09000013", "E09000019", "E09000020",
                  "E09000022", "E09000023", "E09000028", "E09000030", "E09000032", "E09000033"}
STATION_NODE = re.compile(r"^n\d+ .*\bT(?:.*,)?railway=(?:station|halt|tram_stop)\b.* x(-?[\d.]+) y(-?[\d.]+)$")


def read_csv(path: Path) -> list[dict]:
    with open(path, newline="") as handle:
        return list(csv.DictReader(handle))


def stations(opl: Path) -> list[tuple[float, float]]:
    with open(opl, encoding="utf-8") as handle:
        return [(float(match[2]), float(match[1])) for match in map(STATION_NODE.match, handle) if match]


def station_walk(point: tuple[float, float], station_points: list[tuple[float, float]]) -> float | None:
    """Minutes to the nearest station, None past lsoa_station_walk's 20 minutes (the estimate's default then applies)."""
    km = min(personal_places.haversine_km(*point, *station) for station in station_points)
    minutes = personal_places.estimate_minutes(km, "walk")
    return minutes if minutes <= 20 else None


def whole(text: str) -> int | None:
    return int(float(text)) if text else None


def load_matrix(path: Path) -> dict[tuple[str, str], tuple]:
    with gzip.open(path, "rt", newline="") as handle:
        return {(row["from_id"], row["to_id"]): (whole(row["travel_time_p10"]), whole(row["travel_time_p50"]),
                                                 whole(row["travel_time_p90"])) for row in csv.DictReader(handle)}


def sample_pairs(matrix: dict, points: dict, hubs: list, inner: set, per_cell: int, seed: int) -> list[tuple[str, str]]:
    origins = sorted({source for source, _ in matrix})
    pins = sorted(area for area, point in points.items()
                  if min(personal_places.haversine_km(*point, *hub) for hub in hubs) > commute.HUB_SNAP_KM)
    rng = random.Random(seed)
    pairs = []
    for from_inner in (True, False):
        for to_inner in (True, False):
            sources = rng.sample([area for area in origins if (area in inner) == from_inner], per_cell)
            targets = rng.sample([area for area in pins if (area in inner) == to_inner], per_cell)
            pairs += zip(sources, targets)
    return pairs


def summary(rows: list[dict], field: str) -> dict:
    """Minute and percent errors of one column against TfL; no_trip counts pairs TfL can do and the column cannot."""
    compared = [row for row in rows if row["tfl"] is not None and row[field] is not None]
    no_trip = sum(row["tfl"] is not None and row[field] is None for row in rows)
    if not compared:
        return {"pairs": len(rows), "compared": 0, "no_trip": no_trip}
    stats = tfl_crosscheck.errors([(row[field], row["tfl"]) for row in compared])
    return {"pairs": len(rows), "no_trip": no_trip, **stats, "agree_share": stats["within_tolerance"]}


def read_packed(packed: Path, band: str) -> tuple[dict[str, int], bytes, int]:
    """order.txt's index of each LSOA and the band's bytes (docs/reach-map.md section 3, Byte encoding)."""
    order = (packed / "order.txt").read_text().split()
    return {area: index for index, area in enumerate(order)}, (packed / f"{band}.u8").read_bytes(), len(order)


def packed_minutes(index: dict[str, int], data: bytes, n: int, source: str, target: str, percentile: int = 1) -> int | None:
    """Minutes from source to target (percentile 0 p10, 1 p50, 2 p90); None past the cap, no trip or not in the order."""
    if source not in index or target not in index:
        return None
    value = data[index[target] * 3 * n + percentile * n + index[source]]
    return None if value == 255 else value


def packed_check(args: argparse.Namespace) -> dict:
    """Packed matrices at pairs already checked, against the TfL answers in a cache: never calls TfL."""
    points = {row["id"]: (float(row["lat"]), float(row["lon"])) for row in read_csv(args.origins)}
    pairs = [(row["from"], row["to"]) for row in read_csv(args.pairs) if row.get("band", args.band) == args.band]
    matrices = {name: read_packed(path, args.band) for name, path in args.packed}
    rows = []
    for source, target in pairs:
        payload = tfl_crosscheck.fetch(points[source], points[target], "transit", args.tfl_cache, offline=True)
        answer = tfl_crosscheck.fastest(payload)
        tfl, legs = answer if answer else (None, [])
        row = {"band": args.band, "from": source, "to": target, "tfl": tfl, "cached": payload is not None,
               "national_rail": bool(tfl_crosscheck.RAIL_MODES & set(legs)), "legs": "+".join(legs)}
        row.update({name: packed_minutes(*matrix, source, target) for name, matrix in matrices.items()})
        rows.append(row)
    args.out.mkdir(parents=True, exist_ok=True)
    with open(args.out / f"packed-crosscheck-{args.band}.csv", "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    report = {"band": args.band, "pairs_file": str(args.pairs), "tfl_cache": str(args.tfl_cache),
              "not_cached": sum(not row["cached"] for row in rows), "tfl_no_trip": sum(row["tfl"] is None for row in rows),
              "rule": "agree when |ours - TfL| <= max(5 min, 20%); pct = abs(ours - TfL) / TfL",
              **{name: summary(rows, name) for name in matrices}}
    (args.out / f"packed-crosscheck-{args.band}.json").write_text(json.dumps(report, indent=2))
    return report


def run(args: argparse.Namespace) -> dict:
    tfl_crosscheck.DATE, tfl_crosscheck.TIME = args.date, args.time
    points = {row["id"]: (float(row["lat"]), float(row["lon"])) for row in read_csv(args.origins)}
    hubs = [(float(row["latitude"]), float(row["longitude"])) for row in read_csv(args.hubs)]
    inner = {row["geography_id"] for row in read_csv(args.boroughs) if row["borough_code"] in INNER_BOROUGHS}
    station_points = stations(args.walk_opl)
    matrix = load_matrix(args.matrix)
    pairs = sample_pairs(matrix, points, hubs, inner, args.per_cell, args.seed)
    cache = args.out / "tfl-cache"
    cache.mkdir(parents=True, exist_ok=True)
    rows = []
    for source, target in pairs:
        answer = tfl_crosscheck.fastest(tfl_crosscheck.fetch(points[source], points[target], "transit", cache))
        km = personal_places.haversine_km(*points[source], *points[target])
        p10, p50, p90 = matrix[source, target]
        tfl, legs = answer if answer else (None, [])
        rows.append({"from": source, "to": target, "from_inner": source in inner, "to_inner": target in inner, "km": round(km, 1),
                     "p10": p10, "ours": p50, "p90": p90, "tfl": tfl,
                     "product": round(personal_places.estimate_minutes(km, "transit", station_walk(points[source], station_points)), 1),
                     "national_rail": bool(tfl_crosscheck.RAIL_MODES & set(legs)), "legs": "+".join(legs)})
    with open(args.out / "reach-crosscheck.csv", "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    groups = {"all": rows, "tfl-only": [row for row in rows if not row["national_rail"]],
              "with-national-rail": [row for row in rows if row["national_rail"]]}
    report = {"date": args.date, "time": args.time, "rule": "agree when |ours - TfL| <= max(5 min, 20%)",
              "reach": {name: summary(group, "ours") for name, group in groups.items()},
              "product": {name: summary(group, "product") for name, group in groups.items()}}
    (args.out / "reach-crosscheck.json").write_text(json.dumps(report, indent=2))
    return report


def packed_main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description=packed_check.__doc__)
    parser.add_argument("--packed", nargs=2, action="append", required=True, metavar=("NAME", "DIR"),
                        help="a packed matrix (order.txt and <band>.u8); repeat to compare several")
    parser.add_argument("--band", required=True)
    parser.add_argument("--pairs", type=Path, required=True, help="CSV with from and to (and band, if several)")
    parser.add_argument("--origins", type=Path, required=True)
    parser.add_argument("--tfl-cache", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    args.packed = [(name, Path(path)) for name, path in args.packed]
    print(json.dumps(packed_check(args), indent=2))


def main() -> None:
    if sys.argv[1:2] == ["packed"]:
        packed_main(sys.argv[2:])
        return
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for name in ("matrix", "origins", "hubs", "boroughs", "walk_opl", "out"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--per-cell", type=int, default=10, help="pairs in each inner/outer cell")
    parser.add_argument("--seed", type=int, default=20261013)
    parser.add_argument("--date", default=tfl_crosscheck.DATE, help="a Tuesday TfL can still plan, YYYYMMDD")
    parser.add_argument("--time", default=tfl_crosscheck.TIME)
    args = parser.parse_args()
    print(json.dumps(run(args), indent=2))


if __name__ == "__main__":
    main()
