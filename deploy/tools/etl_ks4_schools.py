"""DfE key stage 4 school-level results from explore-education-statistics, for the years Compare school performance
does not have (school_observation, migration 048; school_national_rank, migration 055).

Compare school and college performance (etl_school_performance.py, its mirror) stops at KS4 2024/25. DfE publishes
newer years in the Key stage 4 performance publication, data set "Performance tables schools data" (school level,
OGL v3.0; 2025/26 provisional on 15 October 2026). This loader takes one year of that data set (default: its newest),
puts each school's total row in the performance tables' columns (URN, LEA, RECTYPE, NFTYPE, ATT8SCR, PTL2BASICS_95,
PTL2BASICS_94, cohort TPUP; school_measures.KS4_EES_YEARS) and loads it with etl_school_performance's own code:
observations through the GIAS resolver and the England Attainment 8 rank. Progress 8 (not published for 2025/26) and
the EBacc average point score (not in this data set) stay on their latest published year. Then it stages one product
release with the new source, dropping an earlier version of the same year.

  fetch   the data set's CSV (gzip) and its version record -> ~/data/dfe-ks4-schools/<YYYY-MM>/
  load    <database-url> [YYYY/YY]

  .ae-venv/bin/python deploy/tools/etl_ks4_schools.py fetch
  .ae-venv/bin/python deploy/tools/etl_ks4_schools.py load postgresql://... [2025/26]
"""
from __future__ import annotations

import csv
import glob
import gzip
import json
import os
import sys
import urllib.request
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import etl_school_performance as perf  # noqa: E402
import school_history_common as common  # noqa: E402
from school_measures import KS4_EES_YEARS  # noqa: E402

DATA_SET = "19e39901-a96c-be76-b9c2-6af54ae076d2"  # Key stage 4 performance: Performance tables schools data
API = "https://api.education.gov.uk/statistics/v1/data-sets/" + DATA_SET
CSV_URL = API + "/csv"
PUBLICATION = "https://explore-education-statistics.service.gov.uk/find-statistics/key-stage-4-performance"
SOURCE_DIR = "dfe-ks4-schools"
ETL_VERSION = "close-knit-ks4-schools-1"
ATTRIBUTION = ("Department for Education, Key stage 4 performance {year} ({version}), performance tables schools "
               "data. Contains public sector information licensed under the Open Government Licence v3.0.")
CAVEATS = [
    "{version} figures, published {published}: DfE revises them in the spring.",
    "Attainment 8 and grade 5+ / 4+ in English and maths; Progress 8 is not published for {year} and the EBacc "
    "average point score is not in this data set, so both stay on their latest published year.",
    perf.SUPPRESSED_CAVEAT.replace("(SUPP: 5 or fewer pupils, NE: no entries, NA, NP, LOWCOV, SP, RE, NEW)",
                                   "(EES c as SUPP, z as NE, x as NP, low and u as LOWCOV)"),
    perf.PREDECESSOR_CAVEAT,
]
# explore-education-statistics symbols -> the performance tables' codes (perf.SUPPRESSED).
CODES = {"c": "SUPP", "z": "NE", "x": "NP", "low": "LOWCOV", "u": "LOWCOV", ":": "NA"}
# establishment_type_group -> the performance tables' NFTYPE (checked against KS4 2024/25: every school the two
# sources share has the same type, values and RECTYPE). A new group is an error, never guessed.
NFTYPES = {
    "Converter academies": "ACC", "Sponsored academies": "AC", "Free schools": "F", "Community school": "CY",
    "Voluntary aided school": "VA", "Voluntary controlled school": "VC", "Foundation school": "FD",
    "University technical college": "UTC", "Studio schools": "SS", "City technology college": "CTC",
    "Converter academies - special school": "ACCS", "Sponsored academies - special school": "ACS",
    "Free schools - special school": "FS", "Community special school": "CYS", "Foundation special school": "FDS",
    "Further education 14-16 colleges": "FESI", "Independent schools": "IND", "Independent special schools": "INDSS",
    "Non-maintained special schools": "NMSS",
}
SPECIAL = {"ACCS", "ACS", "FS", "CYS", "FDS", "INDSS", "NMSS"}
COLUMNS = {"ATT8SCR": "attainment8_average", "PTL2BASICS_95": "engmath_95_percent",
           "PTL2BASICS_94": "engmath_94_percent", "TPUP": "pupil_count"}


def academic_year(time_period: str) -> str:
    """'202526' -> '2025/26'."""
    if len(time_period) != 6 or not time_period.isdigit():
        raise ValueError(f"unreadable time_period {time_period!r}")
    return f"{time_period[:4]}/{time_period[4:]}"


def release_id(year: str, version: str) -> str:
    return f"src-dfe-ks4-schools-{year.replace('/', '-')}-{version.lower()}"


def cscp_value(raw: str) -> str:
    text = (raw or "").strip()
    return CODES.get(text.lower(), text)


def performance_rows(records, year: str) -> tuple[list[dict], str]:
    """One performance-tables row per school for `year` (its all-pupils row), and the year's version (Provisional,
    Revised, Final)."""
    period = year.replace("/", "")
    rows, versions, seen = [], set(), set()
    for record in records:
        if record["time_period"] != period or record["geographic_level"] != "School" \
                or record["breakdown_topic"] != "Total" or record["breakdown"] != "Total":
            continue
        urn = record["school_urn"].strip()
        if urn in seen:
            raise ValueError(f"two all-pupils rows for URN {urn} in {year}")
        seen.add(urn)
        group = record["establishment_type_group"].strip()
        if group not in NFTYPES:
            raise ValueError(f"unknown establishment_type_group {group!r} (URN {urn}): add it to NFTYPES")
        nftype = NFTYPES[group]
        versions.add(record["version"].strip())
        values = {column: cscp_value(record.get(field)) for column, field in COLUMNS.items()}
        if values["TPUP"] in ("0", "NE"):
            # No pupils at the end of KS4 (EES z): the performance tables publish nothing, not "no entries".
            values = {column: "0" if column == "TPUP" and values["TPUP"] == "0" else "" for column in COLUMNS}
        rows.append({"URN": urn, "LEA": record["old_la_code"].strip(), "SCHNAME": record["school_name"],
                     "NFTYPE": nftype, "RECTYPE": "2" if nftype in SPECIAL else "1", **values})
    if not rows:
        raise ValueError(f"no school rows for {year}")
    if len(versions) != 1:
        raise ValueError(f"{year} rows carry versions {sorted(versions)}, expected one")
    return rows, versions.pop()


def read_records(path: str):
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as handle:
        yield from csv.DictReader(handle)


def newest_year(path: str) -> str:
    return academic_year(max(record["time_period"] for record in read_records(path)))


def fetch(month: str | None = None) -> str:
    folder = common.raw_dir(SOURCE_DIR, month)
    request = urllib.request.Request(API, headers={"User-Agent": common.ETL_UA, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as response:
        record = json.load(response)
    version = record["latestVersion"]["version"]
    target = os.path.join(folder, f"ks4-schools-v{version}.csv.gz")
    digest = common.http_get(CSV_URL, target, headers={"Accept": "text/csv"})
    with open(target, "rb") as handle:
        if handle.read(2) != b"\x1f\x8b":
            raise SystemExit(f"{target}: not gzip; delete it and fetch again")
    with open(target.removesuffix(".csv.gz") + ".json", "w") as handle:
        json.dump(record, handle, indent=2)
    print(f"fetch: {os.path.basename(target)} {os.path.getsize(target):,} bytes sha256 {digest}, "
          f"periods {record['latestVersion']['timePeriods']}, published {record['latestVersion']['published']}")
    return target


def downloaded() -> tuple[str, dict]:
    files = sorted(glob.glob(os.path.join(common.DATA, SOURCE_DIR, "*", "ks4-schools-v*.csv.gz")))
    if not files:
        raise SystemExit(f"no ks4-schools-v*.csv.gz under {os.path.join(common.DATA, SOURCE_DIR)}: run fetch")
    with open(files[-1].removesuffix(".csv.gz") + ".json") as handle:
        return files[-1], json.load(handle)


def load(url: str, year: str | None = None) -> str:
    import psycopg
    from psycopg.rows import dict_row

    import stage_release

    path, record = downloaded()
    year = year or newest_year(path)
    if year not in KS4_EES_YEARS:
        raise SystemExit(f"{year} is not in school_measures.KS4_EES_YEARS {KS4_EES_YEARS}: add it there first "
                         "(the measures map their columns per year)")
    rows, version = performance_rows(read_records(path), year)
    release = release_id(year, version)
    published = record["latestVersion"]["published"][:10]
    with psycopg.connect(url, row_factory=dict_row) as conn, conn.cursor() as cur:
        resolver = common.load_resolver(cur)
        unmatched: list[tuple] = []
        observations, stats = perf.observations(rows, "KS4", year, resolver.resolve, unmatched)
        common.register_release(
            cur, release, CSV_URL, common.recorded_sha256(path), "OGL-3.0",
            ATTRIBUTION.format(year=year, version=version.lower()),
            [caveat.format(year=year, version=version, published=published) for caveat in CAVEATS],
            published, ETL_VERSION)
        cur.execute("DELETE FROM school_observation WHERE source_release_id = %s", (release,))
        with cur.copy("COPY school_observation (urn, observation_kind, academic_year, value, cohort_size, "
                      "source_release_id) FROM STDIN") as copy:
            for row in observations:
                copy.write_row((*row, release))
        ranks = perf.store_ranks(cur, rows, "KS4", year, resolver.resolve, release)
        os.makedirs(perf.LOGS, exist_ok=True)
        with open(os.path.join(perf.LOGS, f"performance-unmatched-{release}.csv"), "w", newline="") as handle:
            csv.writer(handle).writerows([("urn", "la", "type", "name"), *unmatched])
        line = (f"{release}: {len(observations)} observations from {len(rows)} school rows; "
                + ", ".join(f"{k} {v}" for k, v in sorted(stats.items())) + f"; {ranks}")
        print(line)
        with open(os.path.join(perf.LOGS, "performance-load.log"), "a") as log:
            log.write(f"{date.today()} {line}\n")
        prefix = release_id(year, "")
        earlier = tuple(row["source_release_id"] for row in cur.execute(
            """SELECT source_release_id FROM product_release_member
               WHERE release_id = (SELECT release_id FROM active_product_release)
                 AND starts_with(source_release_id, %s) AND source_release_id <> %s""", (prefix, release)))
        return stage_release.stage(cur, "ks4-schools", [release], replace=earlier)


def main(argv: list[str]) -> None:
    if len(argv) in (2, 3) and argv[1] == "fetch":
        fetch(argv[2] if len(argv) == 3 else None)
    elif len(argv) in (3, 4) and argv[1] == "load":
        load(argv[2], argv[3] if len(argv) == 4 else None)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
