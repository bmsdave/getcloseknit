"""Building age (migration 139): how many homes were built in each era, per LSOA in coverage.

  VOA Council Tax: stock of properties (CTSOP4.1, OGL v3): homes on the valuation list by build period per LSOA,
  rounded to the nearest 10 ("-" is fewer than five, read as none). VOA's bins (before 1900, 1900-1918, 1919-1929,
  1930-1939, 1945-1954 ... single years, 2022-2024, unknown) are summed into six eras by their first year.

`load` replaces the covered LSOAs' rows of `area_build_period` (England by default, CLOSE_KNIT_ETL_COVERAGE=london
for London only; other LSOAs keep theirs), then rebuild_build_period() sums MSOAs and LADs and writes the
`build-age` map metric (the era with the most homes of known period); the new source release is staged and
activated, replacing earlier builds when the whole of England was reloaded.

  AE_WORK=~/data/aework/build-age python3 etl_build_age.py download
  AE_WORK=~/data/aework/build-age python3 etl_build_age.py load <database-url>

Needs psycopg for load; download and parsing are stdlib only.
"""
from __future__ import annotations

import csv
import hashlib
import io
import os
import re
import sys
import urllib.request
import zipfile
from collections.abc import Iterable
from typing import IO

import area_coverage as coverage

DATA = os.environ.get("AE_DATA", os.path.expanduser("~/data"))
WORK = os.environ.get("AE_WORK", os.path.join(DATA, "aework", "build-age"))
ETL_VERSION = "close-knit-build-age-1"
METRIC_ID = "build-age"
SOURCE_PREFIX = "src-voa-ctsop4"
FILE = "CTSOP4.1.zip"
URL = "https://assets.publishing.service.gov.uk/media/6a0ad479f7c2e79c33db907d/CTSOP4.1.zip"
PAGE = "https://www.gov.uk/government/statistics/council-tax-stock-of-properties-2025"
RELEASED = "2026-05-22"
# Columns of area_build_period, oldest era first; each era starts in the year after its name.
ERAS = ("pre_1900", "from_1900", "from_1919", "from_1945", "from_1973", "from_2000")
ERA_STARTS = (1900, 1919, 1945, 1973, 2000)  # a bin starting before 1900 is era 0, from 2000 era 5
ALL_BANDS = {"all", "all properties", "all bands", "total"}
ATTRIBUTION = ("Valuation Office Agency, Council Tax: stock of properties 2025. Contains public sector information "
               "licensed under the Open Government Licence v3.0.")
CAVEATS = [
    "Counts of homes on the valuation list at 31 March 2025 by the build period VOA records, rounded by VOA to "
    "the nearest 10; fewer than five read as none.",
    "One class for every home built before 1900: Georgian and Victorian homes are not told apart.",
    "A rebuilt or converted home can carry its later period; under 1% of homes have no period recorded.",
]


def path(name: str) -> str:
    return os.path.join(WORK, name)


def download() -> None:
    os.makedirs(WORK, exist_ok=True)
    target = path(FILE)
    if not os.path.exists(target):
        request = urllib.request.Request(URL, headers={"User-Agent": "close-knit-etl"})
        with urllib.request.urlopen(request, timeout=900) as response, open(target + ".tmp", "wb") as handle:
            while chunk := response.read(1 << 20):
                handle.write(chunk)
        os.replace(target + ".tmp", target)
    print(f"download: {FILE} {os.path.getsize(target) // 1024} KiB sha256 {sha256(target)}", flush=True)


def sha256(name: str) -> str:
    digest = hashlib.sha256()
    with open(name, "rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def _count(text: str | None) -> int:
    """A published count; "-" (fewer than five) and ".." (not applicable) are none."""
    text = (text or "").strip().replace(",", "")
    return 0 if text in ("-", "..", "") else int(text)


def era_of(column: str) -> int | None:
    """The era (0-5) a build-period column belongs to, by its first year; None for the unknown column.
    "bp_pre_1900" -> 0, "bp_1900_1918" -> 1, "bp_1930_1939" -> 2, "bp_2009" -> 5, "bp_unkw" -> None."""
    name = column.lower()
    if "pre" in name:
        return 0
    years = re.findall(r"(?<!\d)(\d{4})(?!\d)", name)
    if not years:
        if "unk" in name:
            return None
        raise ValueError(f"build period column without a year: {column}")
    return sum(int(years[0]) >= start for start in ERA_STARTS)


def period_columns(header: Iterable[str]) -> dict[str, int | None]:
    """{column: era or None (unknown)} for every build-period column (named bp_...)."""
    columns = {name: era_of(name) for name in header if name and name.lower().startswith("bp_")}
    if not any(era == 0 for era in columns.values()) or not any(era == 5 for era in columns.values()):
        raise SystemExit(f"no CTSOP4.1 build-period columns in the header: {list(header)}")
    return columns


def parse(lines: Iterable[str]) -> dict[str, tuple[int, ...]]:
    """{LSOA code: homes in the six eras, then unknown} from the CTSOP4.1 CSV.

    A table with a band column has a row per band: its all-bands row is used, or the bands summed when it has none."""
    reader = csv.DictReader(line.lstrip("﻿") for line in lines)
    columns = period_columns(reader.fieldnames or [])
    band_column = next((name for name in reader.fieldnames or [] if name.lower() == "band"), None)
    whole: dict[str, list[int]] = {}
    summed: dict[str, list[int]] = {}
    for row in reader:
        if row.get("geography") != "LSOA":
            continue
        counts = [0] * 7
        for column, era in columns.items():
            counts[6 if era is None else era] += _count(row[column])
        band = (row.get(band_column) or "").strip().lower() if band_column else "all"
        if band in ALL_BANDS:
            whole[row["ecode"]] = counts
        else:
            into = summed.setdefault(row["ecode"], [0] * 7)
            for i, homes in enumerate(counts):
                into[i] += homes
    return {code: tuple(whole.get(code) or summed[code]) for code in sorted(set(whole) | set(summed))}


def read_zip(source: str | IO[bytes]) -> tuple[dict[str, tuple[int, ...]], str]:
    """The LSOA rows and their period ("2025-03-01") from the CSV inside the zip (CTSOP4_1_YYYY_MM_DD.csv, as
    CTSOP1.1 names its own); a CSV without the date in its name is read as the March 2025 list."""
    with zipfile.ZipFile(source) as archive:
        tables = [name for name in archive.namelist() if re.search(r"CTSOP4[._]1[^/]*\.csv$", name, re.IGNORECASE)]
        if len(tables) != 1:
            raise SystemExit(f"expected one CTSOP4.1 CSV in the zip, found {tables or archive.namelist()}")
        dated = re.search(r"(\d{4})_(\d{2})_\d{2}\.csv$", tables[0])
        with archive.open(tables[0]) as handle:
            rows = parse(io.TextIOWrapper(handle, encoding="utf-8-sig"))
        return rows, f"{dated.group(1)}-{dated.group(2)}-01" if dated else "2025-03-01"


def covered_rows(rows: dict[str, tuple[int, ...]], known: set[str], period: str,
                 cov: coverage.Coverage | None = None) -> list[list]:
    """Table rows for the covered LSOAs in area_geography, with total = the six eras + unknown."""
    cov = cov or coverage.from_env()
    out = []
    for code in sorted(rows):
        geography_id = f"uk:lsoa:{code}"
        if geography_id in known and cov.contains_lad(coverage.lad_of_code(code)):
            out.append([geography_id, *rows[code], sum(rows[code]), period])
    return out


def load(url: str) -> None:
    import psycopg
    from psycopg.rows import dict_row

    import stage_release

    digest = sha256(path(FILE))
    rows, period = read_zip(path(FILE))
    with psycopg.connect(url, row_factory=dict_row) as conn, conn.cursor() as cur:
        cov = coverage.from_env()
        known = {row["id"] for row in cur.execute("SELECT id FROM area_geography WHERE kind = 'lsoa'")
                 if cov.contains_lad(coverage.lad_of_code(row["id"].rsplit(":", 1)[-1]))}
        table = covered_rows(rows, known, period, cov)
        missing = len(known) - len(table)
        print(f"load: {len(table)} {cov.name} LSOAs of {len(rows)} in the file; {missing} absent", flush=True)
        if missing > len(known) // 100:
            raise SystemExit(f"{missing} {cov.name} LSOAs have no CTSOP4.1 row: wrong file or geography vintage")

        source_id = f"{SOURCE_PREFIX}-{period[:4]}-{digest[:12]}-{cov.name}"
        cur.execute(
            """INSERT INTO source_release (id, source_url, retrieved_at, release_date, sha256, licence, attribution,
                 transformation_version, geography_vintage, validation_status, caveats)
               VALUES (%s, %s, now(), %s, %s, 'OGL-3.0', %s, %s, '2021', 'passed', %s) ON CONFLICT (id) DO NOTHING""",
            (source_id, PAGE, RELEASED, digest, ATTRIBUTION, ETL_VERSION, CAVEATS))
        # Only a whole-England load supersedes earlier builds; a London reload leaves the rest of England's rows
        # (and their release) in place.
        old = tuple(row["source_release_id"] for row in cur.execute(
            "SELECT DISTINCT source_release_id FROM area_build_period WHERE source_release_id <> %s", (source_id,))
        ) if cov.name == "england" else ()
        cur.execute("DELETE FROM area_build_period WHERE geography_id = ANY(%s)", (sorted(known),))
        with cur.copy("COPY area_build_period (geography_id, " + ", ".join(ERAS)
                      + ", unknown, total, period, source_release_id) FROM STDIN") as copy:
            for row in table:
                copy.write_row([*row, source_id])
        areas = cur.execute("SELECT rebuild_build_period(%s) AS n", (source_id,)).fetchone()["n"]
        stage_release.stage(cur, METRIC_ID, [source_id], replace=old)
        print(f"load: {source_id}: {areas} areas (LSOA, MSOA, LAD)")


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "download":
        download()
    elif len(sys.argv) == 3 and sys.argv[1] == "load":
        load(sys.argv[2])
    else:
        sys.exit(__doc__)
