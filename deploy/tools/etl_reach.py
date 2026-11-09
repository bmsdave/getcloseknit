"""The reach map's LSOA x LSOA transit minutes, on the active routing release (docs/reach-map.md section 3).

The R5 run and the pack step are offline (deploy/routing/README.md); this loads their packed folder, order.txt and
<band>.u8, into reach_matrix. It stages no product release. Every check runs before anything is written, then each band
is replaced in one transaction, because the published order is the destinations of a band and holds only if a band is
loaded whole.

  python3 etl_reach.py load <database-url> <packed-folder> [--band <id>] [--mode transit-all|walk|cycle|car]
  python3 etl_reach.py points <database-url> <out.csv>   # every England LSOA's point, for the England tiles
  python3 etl_reach.py load-england <database-url> <points.csv> <tile>... --mode transit-all|walk|cycle|car --band <id>

load-england merges the tiles' sparse rows (deploy/routing/r5/reach_rows.py) of one mode and band into reach_sparse,
replacing that matrix whole (docs/reach-map.md section 12).
"""
from __future__ import annotations

import argparse
import array
import csv
import hashlib
import heapq
import json
import re
import sys
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "routing" / "r5"))
import reach_rows  # noqa: E402
from etl_commute import active_network_id  # noqa: E402

CAP = 120
UNREACHABLE = 255
# Pilot of 2026-11-07, 20 origins: 0.936, 0.949, 0.948, 0.627, 0.848. Saturday and late evening under-report.
REACHABLE_FLOOR = {"weekday-am": 0.85, "weekday-day": 0.85, "weekday-pm": 0.85, "late-evening": 0.55, "saturday": 0.75}
BANDS = tuple(REACHABLE_FLOOR)
STREET_BAND = "any"
# All-transport pilot of 2026-11-07, 20 origins: 0.986, 0.793 and 0.981 for the morning, late evening and Saturday.
# Street modes, full runs of 2026-11-07, share within 120 min: walk 0.153, cycle 0.899, car 1.000.
FLOORS = {"transit": REACHABLE_FLOOR,
          "transit-all": {**dict.fromkeys(BANDS, 0.90), "late-evening": 0.70},
          "walk": {STREET_BAND: 0.12}, "cycle": {STREET_BAND: 0.85}, "car": {STREET_BAND: 0.95}}
# Sanity gate: weekday-am p50 between these two (pilot: 15). Coverage holds both in a full London order.
SANITY_ORIGIN, SANITY_DESTINATION = "uk:lsoa:E01002723", "uk:lsoa:E01000001"
SANITY_BOUNDS = (8, 30)
LSOA_ID = re.compile(r"uk:lsoa:E\d{8}")
_VALID = bytes([*range(CAP + 1), UNREACHABLE])
LONDON_SQL = """SELECT g.id FROM area_geography g JOIN area_region r ON r.area_id = g.id
                WHERE g.kind = 'lsoa' AND r.region_code = 'E12000007'"""


# The point each LSOA routes from: the same ST_PointOnSurface as London's origins-lsoa.csv, with its LAD and region.
POINTS_SQL = """SELECT g.id, ST_Y(p.point) AS lat, ST_X(p.point) AS lon,
                       m.parent_id AS lad, g.region_id AS region
                FROM area_geography g JOIN area_geography m ON m.id = g.parent_id,
                     LATERAL (SELECT ST_PointOnSurface(g.geometry) AS point) p
                WHERE g.kind = 'lsoa' ORDER BY g.id COLLATE "C" """


def write_points(cur, out: Path) -> int:
    rows = list(cur.execute(POINTS_SQL))
    with open(out, "w", newline="") as lines:
        writer = csv.writer(lines, lineterminator="\n")
        writer.writerow(["id", "lat", "lon", "lad", "region"])
        for row in rows:
            writer.writerow([row["id"], row["lat"], row["lon"], row["lad"], row["region"]])
    return len(rows)


def order_hash(order: list[str]) -> str:
    return hashlib.sha256("\n".join(order).encode()).hexdigest()[:12]


def check_order(order: list[str]) -> None:
    for id_ in order:
        if not LSOA_ID.fullmatch(id_):
            raise ValueError(f"order: {id_} is not an LSOA id")
    if any(first >= second for first, second in zip(order, order[1:])):
        raise ValueError("order: not strictly ascending")


def check_coverage(order: list[str], london: set[str]) -> None:
    outside, missing = sorted(set(order) - london), sorted(london - set(order))
    if outside or missing:
        raise ValueError(f"coverage: {len(outside)} ids outside London {outside[:3]}, "
                         f"{len(missing)} London LSOAs missing {missing[:3]}")


def check_band(order: list[str], band: str, data: bytes, mode: str = "transit") -> dict:
    """Every blocking check on one band's file; the band's summary."""
    n = len(order)
    if len(data) != n * 3 * n:
        raise ValueError(f"{band}: {len(data)} bytes, expected {n * 3 * n}")
    if data.translate(None, _VALID):
        raise ValueError(f"{band}: invalid minutes, bytes in {CAP + 1}-{UNREACHABLE - 1}")
    for destination in range(n):
        at = destination * 3 * n
        p10s, p50s, p90s = data[at:at + n], data[at + n:at + 2 * n], data[at + 2 * n:at + 3 * n]
        if any(p10 > p50 or p50 > p90 for p10, p50, p90 in zip(p10s, p50s, p90s)):
            raise ValueError(f"{band}: p10 <= p50 <= p90 broken for destination {order[destination]}")
        if p50s[destination] != 0:
            raise ValueError(f"{band}: self-pair of {order[destination]} is {p50s[destination]}, not 0")
    medians = b"".join(data[d * 3 * n + n:d * 3 * n + 2 * n] for d in range(n))
    counts = [medians.count(minutes) for minutes in range(CAP + 1)]
    reachable = sum(counts)
    share = reachable / n ** 2
    if share < FLOORS[mode][band]:
        raise ValueError(f"{band}: reachable share {share:.3f} under {FLOORS[mode][band]}")
    if band == "weekday-am":
        check_sanity(order, medians)
    return {"mode": mode, "band": band, "destinations": n, "matrixVersion": hashlib.sha256(data).hexdigest()[:12],
            "reachableShare": round(share, 3), "medianMinutes": _median(counts, reachable)}


def check_sanity(order: list[str], medians: bytes) -> None:
    if SANITY_ORIGIN not in order or SANITY_DESTINATION not in order:
        print(f"sanity pair {SANITY_ORIGIN} -> {SANITY_DESTINATION} not in this order: not checked", file=sys.stderr)
        return
    minutes = medians[order.index(SANITY_DESTINATION) * len(order) + order.index(SANITY_ORIGIN)]
    if not SANITY_BOUNDS[0] <= minutes <= SANITY_BOUNDS[1]:
        raise ValueError(f"sanity: {SANITY_ORIGIN} -> {SANITY_DESTINATION} is {minutes} min, "
                         f"outside {SANITY_BOUNDS[0]}-{SANITY_BOUNDS[1]}")


def _median(counts: list[int], total: int) -> int | None:
    """The median of minutes given as a count per minute (the lower middle), None with nothing to count."""
    running = 0
    for minutes, count in enumerate(counts):
        running += count
        if running * 2 >= total and total:
            return minutes
    return None


def band_rows(order: list[str], data: bytes):
    """(destination, p10, p50, p90), each one byte per origin."""
    n = len(order)
    for destination, id_ in enumerate(order):
        at = destination * 3 * n
        yield id_, data[at:at + n], data[at + n:at + 2 * n], data[at + 2 * n:at + 3 * n]


def _check_other_bands(cur, network: str, loading: list[str], order: list[str], mode: str = "transit") -> None:
    """A row set left in place must share the order, since a release has one."""
    held = [(row["mode"], row["band"]) for row in cur.execute(
        "SELECT DISTINCT mode, band FROM reach_matrix WHERE network_release_id = %s", (network,))]
    for other_mode, band in sorted(set(held) - {(mode, name) for name in loading}):
        theirs = [row["destination_geography_id"] for row in cur.execute(
            """SELECT destination_geography_id FROM reach_matrix WHERE network_release_id = %s AND mode = %s AND band = %s
               ORDER BY destination_geography_id COLLATE "C" """, (network, other_mode, band))]
        if theirs != order:
            raise ValueError(f"order differs from the loaded band {band}: {order_hash(order)}, {order_hash(theirs)}")


def _write_band(cur, network: str, band: str, version: str, order: list[str], data: bytes,
                mode: str = "transit") -> None:
    cur.execute("DELETE FROM reach_matrix WHERE network_release_id = %s AND mode = %s AND band = %s",
                (network, mode, band))
    with cur.copy("COPY reach_matrix (network_release_id, mode, band, destination_geography_id, matrix_version, "
                  "p10, p50, p90) FROM STDIN") as copy:
        for id_, p10s, p50s, p90s in band_rows(order, data):
            copy.write_row((network, mode, band, id_, version, p10s, p50s, p90s))


def load_bands(conn, folder: Path, band: str | None = None, mode: str = "transit") -> None:
    """Conn has dict rows. Checks everything, then replaces each band with a file in the folder."""
    folder = Path(folder)
    with conn.cursor() as cur:
        network = active_network_id(cur)
        order = (folder / "order.txt").read_text().splitlines()
        check_order(order)
        check_coverage(order, {row["id"] for row in cur.execute(LONDON_SQL)})
        bands = [band] if band else [name for name in FLOORS[mode] if (folder / f"{name}.u8").exists()]
        if not bands:
            raise ValueError(f"no band files in {folder}")
        files = {name: (folder / f"{name}.u8").read_bytes() for name in bands}
        summaries = [check_band(order, name, data, mode) for name, data in files.items()]
        _check_other_bands(cur, network, bands, order, mode)
        for summary in summaries:
            with conn.transaction():
                _write_band(cur, network, summary["band"], summary["matrixVersion"], order, files[summary["band"]], mode)
            print(json.dumps(summary), flush=True)
    print(f"reach_matrix: {mode}, {len(bands)} bands, orderHash {order_hash(order)}, on {network}", file=sys.stderr)


ENGLAND = "england"
ENGLAND_SQL = "SELECT id FROM area_geography WHERE kind = 'lsoa'"
STREET_MODES = ("walk", "cycle", "car")
ENGLAND_MODES = ("transit-all", *STREET_MODES)
# Sanity gates per tile, checked when both ends are computed: (origin, destination, low, high) on p50.
# Greater Manchester pilot of 2026-11-08: Piccadilly to Stockport centre.
ENGLAND_SANITY = {("transit-all", "weekday-am"): [("uk:lsoa:E01033661", "uk:lsoa:E01033947", 10, 45)],
                  ("car", "any"): [("uk:lsoa:E01033661", "uk:lsoa:E01033947", 8, 40)]}


class Tile(NamedTuple):
    name: str
    folder: Path
    origins: list[str]


def read_tile(folder: Path) -> Tile:
    folder = Path(folder)
    meta = json.loads((folder / "tile.json").read_text())
    with open(folder / "origins.csv", newline="") as lines:
        return Tile(meta["name"], folder, [row["id"] for row in csv.DictReader(lines)])


def computed_bits(order: list[str], tiles: list[Tile]) -> tuple[bytearray, set[int]]:
    """The bitmap of computed origins, most significant bit first, and the same as a set; tiles must not overlap."""
    index = {id_: position for position, id_ in enumerate(order)}
    computed: set[int] = set()
    for tile in tiles:
        positions = set()
        for id_ in tile.origins:
            if id_ not in index:
                raise ValueError(f"tile {tile.name}: origin {id_} is not in the England order")
            positions.add(index[id_])
        if positions & computed:
            raise ValueError(f"tile {tile.name}: {len(positions & computed)} origins already in another tile")
        computed |= positions
    bits = bytearray((len(order) + 7) // 8)
    for position in computed:
        bits[position >> 3] |= 0x80 >> (position & 7)
    return bits, computed


def merged_rows(order: list[str], tiles: list[Tile], mode: str, band: str):
    """Each destination's row across the tiles, origins ascending: reach_rows.Row."""
    files = []
    for tile in tiles:
        path = tile.folder / "packed" / mode / f"{band}.rows"
        source = open(path, "rb")
        files.append(source)
        hashed, n = reach_rows.read_header(source)
        if (hashed, n) != (order_hash(order), len(order)):
            raise ValueError(f"{path}: order {hashed} of {n}, expected {order_hash(order)} of {len(order)}")
    try:
        streams = [((row.destination, at, row) for row in reach_rows.read_rows(source)) for at, source in enumerate(files)]
        current, parts = None, []
        for destination, _, row in heapq.merge(*streams, key=lambda item: item[:2]):
            if destination != current and parts:
                yield _join(parts)
                parts = []
            current = destination
            parts.append(row)
        if parts:
            yield _join(parts)
    finally:
        for source in files:
            source.close()


def _join(parts: list) -> reach_rows.Row:
    if len(parts) == 1:
        return parts[0]
    origins = [origin for part in parts for origin in part.origins]
    ranked = sorted(range(len(origins)), key=origins.__getitem__)
    values = [b"".join(getattr(part, name) for part in parts) for name in ("p10", "p50", "p90")]
    return reach_rows.Row(parts[0].destination, array.array("H", [origins[i] for i in ranked]),
                          *(bytes(column[i] for i in ranked) for column in values))


def check_sparse_row(order: list[str], computed: set[int], row: reach_rows.Row, previous: int) -> None:
    where = f"destination {order[row.destination] if row.destination < len(order) else row.destination}"
    if not previous < row.destination < len(order):
        raise ValueError(f"{where}: destinations not ascending or outside the order")
    origins = row.origins
    if any(first >= second for first, second in zip(origins, origins[1:])):
        raise ValueError(f"{where}: origins not strictly ascending")
    stray = [origin for origin in origins if origin not in computed]
    if stray:
        raise ValueError(f"{where}: {len(stray)} origins outside the tiles, first {stray[0]}")
    for column in (row.p10, row.p50, row.p90):
        if column.translate(None, _VALID):
            raise ValueError(f"{where}: invalid minutes, bytes in {CAP + 1}-{UNREACHABLE - 1}")
    if UNREACHABLE in row.p10:
        raise ValueError(f"{where}: a listed pair has no p10")
    if any(p10 > p50 or p50 > p90 for p10, p50, p90 in zip(row.p10, row.p50, row.p90)):
        raise ValueError(f"{where}: p10 <= p50 <= p90 broken")
    if row.destination in computed:
        at = _find(origins, row.destination)
        if at is None or row.p50[at] != 0:
            raise ValueError(f"{where}: self-pair is not 0")


def _find(origins: array.array, origin: int) -> int | None:
    import bisect

    at = bisect.bisect_left(origins, origin)
    return at if at < len(origins) and origins[at] == origin else None


def check_england(order: list[str], tiles: list[Tile], mode: str, band: str) -> dict:
    """Every blocking check over the merged rows, streamed; the matrix's summary and version."""
    _, computed = computed_bits(order, tiles)
    digest, previous, rows, pairs = hashlib.sha256(), -1, 0, 0
    counts = [0] * (CAP + 1)
    found: dict[tuple[int, int], int] = {}
    gates = [(order.index(o), order.index(d), low, high, o, d) for o, d, low, high in
             ENGLAND_SANITY.get((mode, band), []) if o in order and d in order]
    gates = [gate for gate in gates if gate[0] in computed]
    for row in merged_rows(order, tiles, mode, band):
        check_sparse_row(order, computed, row, previous)
        previous = row.destination
        digest.update(row.destination.to_bytes(4, "little") + row.origins.tobytes() + row.p10 + row.p50 + row.p90)
        rows += 1
        pairs += len(row.origins)
        for minutes in row.p50:
            if minutes <= CAP:
                counts[minutes] += 1
        for origin, destination, *_ in gates:
            if destination == row.destination and (at := _find(row.origins, origin)) is not None:
                found[(origin, destination)] = row.p50[at]
    for origin, destination, low, high, origin_id, destination_id in gates:
        minutes = found.get((origin, destination), UNREACHABLE)
        if not low <= minutes <= high:
            raise ValueError(f"sanity: {origin_id} -> {destination_id} is {minutes} min, outside {low}-{high}")
    if not rows:
        raise ValueError(f"{mode} {band}: no rows in {[tile.name for tile in tiles]}")
    reachable = sum(counts)
    return {"coverage": ENGLAND, "mode": mode, "band": band, "tiles": [tile.name for tile in tiles],
            "originsComputed": len(computed), "destinations": rows, "pairsListed": pairs,
            "pairsWithinCap": reachable, "medianMinutes": _median(counts, reachable),
            "matrixVersion": digest.hexdigest()[:12], "sanity": {f"{order[o]}->{order[d]}": v for (o, d), v in found.items()}}


def _write_england(cur, network: str, order: list[str], tiles: list[Tile], mode: str, band: str, summary: dict) -> None:
    held = list(cur.execute("SELECT order_hash FROM reach_order WHERE network_release_id = %s AND coverage = %s",
                            (network, ENGLAND)))
    if held and held[0]["order_hash"] != order_hash(order):
        raise ValueError(f"order {order_hash(order)} differs from the loaded England order {held[0]['order_hash']}")
    if not held:
        cur.execute("INSERT INTO reach_order (network_release_id, coverage, order_hash, ids) VALUES (%s, %s, %s, %s)",
                    (network, ENGLAND, order_hash(order), order))
    cur.execute("DELETE FROM reach_sparse_band WHERE network_release_id = %s AND coverage = %s AND mode = %s AND band = %s",
                (network, ENGLAND, mode, band))
    bits, _ = computed_bits(order, tiles)
    cur.execute("""INSERT INTO reach_sparse_band (network_release_id, coverage, mode, band, matrix_version, tiles, computed)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (network, ENGLAND, mode, band, summary["matrixVersion"], summary["tiles"], bytes(bits)))
    street = mode in STREET_MODES
    with cur.copy("COPY reach_sparse (network_release_id, coverage, mode, band, destination_geography_id, origins, "
                  "p10, p50, p90) FROM STDIN") as copy:
        for row in merged_rows(order, tiles, mode, band):
            copy.write_row((network, ENGLAND, mode, band, order[row.destination], row.origins.tobytes(),
                            None if street else row.p10, row.p50, None if street else row.p90))


def load_england(conn, points: Path, tile_folders: list[Path], mode: str, band: str) -> dict:
    """Conn has dict rows. Checks the merged tiles, then replaces the England matrix of this mode and band."""
    if (mode in STREET_MODES) != (band == STREET_BAND):
        raise ValueError(f"{mode} is loaded under band {STREET_BAND if mode in STREET_MODES else 'a time band'}")
    with open(points, newline="") as lines:
        order = sorted(row["id"] for row in csv.DictReader(lines))
    check_order(order)
    tiles = [read_tile(folder) for folder in tile_folders]
    with conn.cursor() as cur:
        network = active_network_id(cur)
        england = {row["id"] for row in cur.execute(ENGLAND_SQL)}
        if set(order) != england:
            raise ValueError(f"coverage: {len(set(order) - england)} ids outside England's LSOAs, "
                             f"{len(england - set(order))} England LSOAs missing")
        summary = check_england(order, tiles, mode, band)
        with conn.transaction():
            _write_england(cur, network, order, tiles, mode, band, summary)
    print(json.dumps(summary), flush=True)
    return summary


def main(argv: list[str]) -> None:
    import psycopg
    from psycopg.rows import dict_row

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["load", "points", "load-england"])
    parser.add_argument("database_url")
    parser.add_argument("folder", type=Path, help="load: the packed folder; points: the CSV to write; "
                                                  "load-england: points-lsoa.csv")
    parser.add_argument("tiles", type=Path, nargs="*", help="load-england: reach_tiles.py folders")
    parser.add_argument("--band", choices=[*BANDS, STREET_BAND])
    parser.add_argument("--mode", choices=list(FLOORS), default="transit")
    args = parser.parse_args(argv)
    if args.command == "load-england" and (not args.tiles or not args.band or args.mode not in ENGLAND_MODES):
        parser.error(f"load-england needs tiles, --band and --mode in {', '.join(ENGLAND_MODES)}")
    with psycopg.connect(args.database_url, row_factory=dict_row, autocommit=True) as conn:
        if args.command == "points":
            with conn.cursor() as cur:
                print(f"{write_points(cur, args.folder)} LSOA points to {args.folder}", file=sys.stderr)
            return
        if args.command == "load-england":
            load_england(conn, args.folder, args.tiles, args.mode, args.band)
            return
        load_bands(conn, args.folder, args.band, args.mode)


if __name__ == "__main__":
    main(sys.argv[1:])
