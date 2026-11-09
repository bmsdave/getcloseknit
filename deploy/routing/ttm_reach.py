"""England's reach rows from TTM 2023 instead of our own R5 run (docs/reach-map.md section 14).

TTM 2023 (Urban Big Data Centre, University of Glasgow; Verduzco Torres and McArthur; Open Government Licence v3;
https://zenodo.org/records/14778674) is an all-to-all LSOA travel time matrix for Great Britain, built with R5 like
ours: public transport departing 07:00-10:00 ("am") and 21:00-24:00 ("pm") as the 25th, 50th and 75th percentiles,
and walking (4.8 km/h). Its bicycle times read about 57% slower than Google Maps (2026-11-08 check), so they are not
used; it has no car.

This writes one tile, `ttm2023`, in the loader's layout (etl_reach.py load-england):

    <out>/tile.json                          {"name": "ttm2023", ...}
    <out>/origins.csv                        every England LSOA (all are computed)
    <out>/packed/transit-all/weekday-am.rows TTM am: p25, p50, p75 in the p10, p50, p90 bytes
    <out>/packed/transit-all/late-evening.rows TTM pm, the same
    <out>/packed/walk/any.rows               TTM walk p50 (in all three bytes)

TTM uses 2011 LSOAs and our order is 2021's. ONS's exact-fit lookup (CHGIND U, S, M, X) gives each 2021 LSOA its 2011
sources: unchanged and split areas have one, merged and irregular ones several. A 2021 pair takes the mean minutes of
its source pairs, kept when at least half of them have a time; its p50 and p75 only when every source pair has one
(TTM leaves a percentile empty past 150 minutes), else 255, so p25 <= p50 <= p75 holds after the mean. A split area's
parts share their parent's times. A pair
is listed when its first byte is within 120 minutes, as our own rows; 121-150 and TTM's empty percentiles become
255. Self-pairs are 0.

    python ttm_reach.py <ttm "LSOA records" dir> <ons lookup csv> <points-lsoa.csv> <out dir>

Needs duckdb and pyarrow (not the API's dependencies): run it where the R5 pack step runs, or in any venv with both.
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent / "r5"))
import reach_rows  # noqa: E402

TILE = "ttm2023"
CAP = reach_rows.CAP
UNREACHABLE = reach_rows.UNREACHABLE
# (TTM folder, TTM time_of_day or None, our mode, our band, TTM columns for our p10, p50, p90)
OUTPUTS = (("ttm_pt", "am", "transit-all", "weekday-am", ("travel_time_p25", "travel_time_p50", "travel_time_p75")),
           ("ttm_pt", "pm", "transit-all", "late-evening", ("travel_time_p25", "travel_time_p50", "travel_time_p75")),
           ("ttm_walk", None, "walk", "any", ("travel_time_p50",) * 3))


def read_order(points: Path) -> list[str]:
    with open(points, newline="") as lines:
        order = sorted(row["id"] for row in csv.DictReader(lines))
    if any(not entry.startswith("uk:lsoa:E") for entry in order):
        raise ValueError("the order holds an id that is not an England LSOA")
    return order


def sources(con: duckdb.DuckDBPyConnection, lookup: Path, order: list[str]) -> None:
    """Table src(idx, lsoa11, n): each order position's 2011 sources and how many it has."""
    ids = pa.table({"id": [entry.split(":")[-1] for entry in order], "idx": list(range(len(order)))})
    con.register("ord_ids", ids)
    con.execute("CREATE TEMP TABLE ord AS SELECT * FROM ord_ids")
    con.execute(f"""CREATE TEMP TABLE src AS
        SELECT o.idx, l.LSOA11CD lsoa11, count(*) OVER (PARTITION BY o.idx) n
        FROM ord o JOIN (SELECT DISTINCT LSOA11CD, LSOA21CD FROM read_csv_auto('{lookup}', header = true)) l
          ON l.LSOA21CD = o.id""")
    missing = con.execute("SELECT count(*) FROM ord WHERE idx NOT IN (SELECT idx FROM src)").fetchone()[0]
    if missing:
        raise ValueError(f"{missing} England LSOAs have no 2011 source in the lookup")


def convert(con: duckdb.DuckDBPyConnection, ttm: Path, folder: str, time_of_day: str | None,
            columns: tuple[str, str, str], out: Path) -> dict:
    """Writes one band's rows, ascending by destination then origin; returns its summary."""
    when = f"AND t.time_of_day = '{time_of_day}'" if time_of_day else ""
    low, mid, high = columns
    staged = out.with_suffix(".parquet")
    con.execute(f"""COPY (
        WITH pairs AS (
          SELECT so.idx o, sd.idx d, so.n * sd.n expected, avg(t.{low}) a, count(*) got,
                 CASE WHEN count(t.{mid}) = so.n * sd.n THEN avg(t.{mid}) END b,
                 CASE WHEN count(t.{high}) = so.n * sd.n THEN avg(t.{high}) END c
          FROM read_parquet('{ttm}/{folder}/*.parquet') t
          JOIN src so ON so.lsoa11 = t.from_id JOIN src sd ON sd.lsoa11 = t.to_id
          WHERE t.from_id LIKE 'E%' AND t.to_id LIKE 'E%' {when}
          GROUP BY 1, 2, 3),
        kept AS (
          SELECT o, d, round(a)::int a, round(b)::int b, round(c)::int c FROM pairs WHERE got * 2 >= expected AND o <> d
          UNION ALL SELECT idx, idx, 0, 0, 0 FROM ord)
        SELECT d::uinteger d, o::usmallint o, a::utinyint p10,
               (CASE WHEN b IS NULL OR b > {CAP} THEN {UNREACHABLE} ELSE b END)::utinyint p50,
               (CASE WHEN c IS NULL OR c > {CAP} THEN {UNREACHABLE} ELSE c END)::utinyint p90
        FROM kept WHERE a <= {CAP} ORDER BY d, o) TO '{staged}' (FORMAT parquet)""")
    pairs = 0
    with open(out, "wb") as sink:
        reach_rows.write_header(sink, ORDER)
        held: list = []
        for batch in pq.ParquetFile(staged).iter_batches(batch_size=4_000_000):
            held.append({name: batch.column(name).to_numpy() for name in ("d", "o", "p10", "p50", "p90")})
            pairs += _flush(sink, held, final=False)
        pairs += _flush(sink, held, final=True)
    staged.unlink()
    return {"pairs": pairs}


def _flush(sink, held: list, final: bool) -> int:
    """Writes every destination complete in `held` (all of them when final); keeps the last one's tail otherwise."""
    if not held:
        return 0
    parts = {name: np.concatenate([chunk[name] for chunk in held]) for name in held[0]}
    held.clear()
    d = parts["d"]
    if not len(d):
        return 0
    cut = len(d) if final else int(np.searchsorted(d, d[-1]))
    starts = np.flatnonzero(np.r_[True, d[1:cut] != d[:cut - 1]]) if cut else np.array([], dtype=int)
    ends = np.r_[starts[1:], cut]
    for start, end in zip(starts, ends):
        reach_rows.write_row(sink, int(d[start]), parts["o"][start:end].tolist(), parts["p10"][start:end].tobytes(),
                             parts["p50"][start:end].tobytes(), parts["p90"][start:end].tobytes())
    if cut < len(d):
        held.append({name: values[cut:] for name, values in parts.items()})
    return cut


ORDER: list[str] = []


def main(argv: list[str]) -> None:
    if len(argv) != 4:
        raise SystemExit(__doc__)
    ttm, lookup, points, out = (Path(arg) for arg in argv)
    ORDER[:] = read_order(points)
    out.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute("SET preserve_insertion_order = false")
    sources(con, lookup, ORDER)
    summary = {"name": TILE, "source": "TTM 2023, Urban Big Data Centre (doi 10.20394/mu6lw0x9), OGL v3",
               "origins": len(ORDER), "bands": {}}
    for folder, time_of_day, mode, band, columns in OUTPUTS:
        path = out / "packed" / mode / f"{band}.rows"
        path.parent.mkdir(parents=True, exist_ok=True)
        summary["bands"][f"{mode}/{band}"] = convert(con, ttm, folder, time_of_day, columns, path)
        print(json.dumps({mode: band, **summary["bands"][f"{mode}/{band}"]}), flush=True)
    with open(out / "origins.csv", "w", newline="") as sink:
        sink.write("id\n" + "".join(f"{entry}\n" for entry in ORDER))
    (out / "tile.json").write_text(json.dumps(summary, indent=1) + "\n")


if __name__ == "__main__":
    main(sys.argv[1:])
