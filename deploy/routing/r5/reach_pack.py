"""Pack the reach shards into one byte per origin, for the loader, which has no pyarrow (docs/reach-map.md).

Runs in the R5 image on the output of `commute_r5.py reach`:

    docker run --rm --entrypoint python -v ~/data/aework/reach:/reach -v ~/data/aework/commute:/work:ro \\
        -v ROUTING/r5:/app:ro area-explorer-r5:1.1.7 /app/reach_pack.py \\
        --origins /work/origins-lsoa.csv --full /reach/full --out /reach/packed

order.txt is the published LSOA order, ascending by byte value, shared by origins and destinations. <band>.u8 is
N x 3 x N raw bytes: destination d, percentile j (0 p10, 1 p50, 2 p90), origin o at d*3*N + j*N + o. 0-120 is minutes,
255 is over the cap or no trip found. A duplicate or missing pair fails the band, so a lost shard cannot pass as
unreachable. A pair outside --origins is left out and counted, which lets a pilot pack a square from its own origins.

An England tile (reach_tiles.py, docs/reach-map.md section 12) packs to the sparse rows of reach_rows.py instead:

    ... /app/reach_pack.py --tile /reach/england/tiles/gm-60 --order /reach/england/points-lsoa.csv --band weekday-am

reads <tile>/full/<band>/part-*.parquet and writes <tile>/packed/transit-all/<band>.rows. Every pair of the tile's
origins and destinations must be present exactly once, as for London.
"""
from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # reach_rows

UNREACHABLE = 255
CAP = 120  # R5 lets a few late trips run past max_time (up to 134 min); those read as over the cap
COLUMNS = ["from_id", "to_id", "travel_time_p10", "travel_time_p50", "travel_time_p90"]


def byte(minutes: int | None) -> int:
    return UNREACHABLE if minutes is None or minutes > CAP else minutes


def read_order(path: str) -> list[str]:
    with open(path, newline="") as lines:
        return sorted(row["id"] for row in csv.DictReader(lines))


def pack(order: list[str], batches) -> bytes:
    """One band's bytes from batches of (from ids, to ids, p10, p50, p90) columns, with None for no trip."""
    n = len(order)
    index = {id_: position for position, id_ in enumerate(order)}
    data, seen = bytearray(n * 3 * n), bytearray(n * n)
    left_out = 0
    for from_ids, to_ids, p10s, p50s, p90s in batches:
        for from_id, to_id, p10, p50, p90 in zip(from_ids, to_ids, p10s, p50s, p90s):
            origin, destination = index.get(from_id), index.get(to_id)
            if origin is None or destination is None:
                left_out += 1
                continue
            if seen[destination * n + origin]:
                raise ValueError(f"duplicate pair {from_id} -> {to_id}")
            seen[destination * n + origin] = 1
            at = destination * 3 * n + origin
            data[at], data[at + n], data[at + 2 * n] = byte(p10), byte(p50), byte(p90)
    missing = seen.count(0)
    if missing:
        at = seen.index(0)
        raise ValueError(f"{missing} of {n * n} pairs missing, first {order[at % n]} -> {order[at // n]}")
    if left_out:
        print(f"left out {left_out} pairs outside the order", flush=True)
    return bytes(data)


def pack_tile(order: list[str], origins: list[str], destinations: list[str], batches, out) -> dict:
    """Write one tile's sparse rows (reach_rows.py) from the R5 batches; fails on a duplicate, missing or stray pair."""
    import reach_rows

    index = {id_: position for position, id_ in enumerate(order)}
    tile_origin = {id_: position for position, id_ in enumerate(origins)}
    tile_destination = {id_: position for position, id_ in enumerate(destinations)}
    for id_ in (*origins, *destinations):
        if id_ not in index:
            raise ValueError(f"{id_} is not in the England order")
    seen = bytearray(len(origins) * len(destinations))
    listed: dict[int, list] = {}
    for from_ids, to_ids, p10s, p50s, p90s in batches:
        for from_id, to_id, p10, p50, p90 in zip(from_ids, to_ids, p10s, p50s, p90s):
            o, d = tile_origin.get(from_id), tile_destination.get(to_id)
            if o is None or d is None:
                raise ValueError(f"pair {from_id} -> {to_id} is outside the tile")
            at = o * len(destinations) + d
            if seen[at]:
                raise ValueError(f"duplicate pair {from_id} -> {to_id}")
            seen[at] = 1
            first = byte(p10)
            if first == UNREACHABLE:
                continue
            row = listed.setdefault(index[to_id], [[], bytearray(), bytearray(), bytearray()])
            row[0].append(index[from_id])
            row[1].append(first)
            row[2].append(byte(p50))
            row[3].append(byte(p90))
    missing = seen.count(0)
    if missing:
        at = seen.index(0)
        raise ValueError(f"{missing} of {len(seen)} pairs missing, first "
                         f"{origins[at // len(destinations)]} -> {destinations[at % len(destinations)]}")
    reach_rows.write_header(out, order)
    pairs = 0
    for destination in sorted(listed):
        indices, p10, p50, p90 = listed[destination]
        ranked = sorted(range(len(indices)), key=indices.__getitem__)
        reach_rows.write_row(out, destination, [indices[i] for i in ranked], bytes(p10[i] for i in ranked),
                             bytes(p50[i] for i in ranked), bytes(p90[i] for i in ranked))
        pairs += len(indices)
    return {"origins": len(origins), "destinations": len(destinations), "rows": len(listed), "pairsListed": pairs,
            "listedShare": round(pairs / len(seen), 4)}


def read_ids(path: str) -> list[str]:
    with open(path, newline="") as lines:
        return [row["id"] for row in csv.DictReader(lines)]


def read_shards(folder: str):
    import pyarrow.parquet

    paths = sorted(glob.glob(os.path.join(folder, "part-*.parquet")))
    if not paths:
        raise ValueError(f"no shards in {folder}")
    for path in paths:
        yield [column.to_pylist() for column in pyarrow.parquet.read_table(path, columns=COLUMNS).columns]


def write(path: str, data: bytes) -> None:
    with open(path + ".part", "wb") as out:
        out.write(data)
    os.replace(path + ".part", path)


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--origins", help="London: origins-lsoa.csv")
    parser.add_argument("--full", help="London: folder of <band>/part-*.parquet")
    parser.add_argument("--out", help="London: the packed folder")
    parser.add_argument("--tile", help="England: a reach_tiles.py folder, packed to sparse rows")
    parser.add_argument("--order", help="England: points-lsoa.csv, every England LSOA")
    parser.add_argument("--band", help="England: the band to pack")
    args = parser.parse_args(argv)
    if args.tile:
        if not (args.order and args.band):
            parser.error("--tile needs --order and --band")
        folder = os.path.join(args.tile, "packed", "transit-all")
        os.makedirs(folder, exist_ok=True)
        target = os.path.join(folder, f"{args.band}.rows")
        with open(target + ".part", "wb") as out:
            summary = pack_tile(read_order(args.order), sorted(read_ids(os.path.join(args.tile, "origins.csv"))),
                                sorted(read_ids(os.path.join(args.tile, "destinations.csv"))),
                                read_shards(os.path.join(args.tile, "full", args.band)), out)
        os.replace(target + ".part", target)
        print(json.dumps({"band": args.band, **summary, "bytes": os.path.getsize(target)}), flush=True)
        return
    if not (args.origins and args.full and args.out):
        parser.error("--origins, --full and --out are required")
    order = read_order(args.origins)
    bands = sorted(band.name for band in os.scandir(args.full) if band.is_dir())
    if not bands:
        raise SystemExit(f"no bands in {args.full}")
    os.makedirs(args.out, exist_ok=True)
    write(os.path.join(args.out, "order.txt"), "".join(f"{id_}\n" for id_ in order).encode())
    for band in bands:
        write(os.path.join(args.out, f"{band}.u8"), pack(order, read_shards(os.path.join(args.full, band))))
        print(f"{band}: {len(order)} x {len(order)} packed", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
