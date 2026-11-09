"""Home works and refusals (migration 140): householder planning decisions per area and year.

  MHCLG PS2 (Live tables on planning application statistics, OGL v3): householder decisions, granted and refused per
  local planning authority and quarter, every English council since 1979. Read per LAD and calendar year.
  GLA Planning London Datahub (guest search API, OGL v3 per the GLA): London's householder applications by decision
  date; only the year, whether it was refused, the kinds of works its description names (migration 143) and the
  site's centroid are kept, never a reference, address, description or name.

`load` replaces the covered LADs' PS2 rows of `area_planning_year`, puts the datahub decisions into
planning_trend_stage (London coverage only), and rebuild_planning_trends() counts them into London LSOAs and MSOAs,
empties the stage and writes the `planning-home-works` and `planning-refusal-rate` map metrics over the last three
full years. Before it, rebuild_planning_kinds() counts the stage's kinds of works into area_planning_kind_year;
after it, rebuild_planning_renovation() writes the `planning-renovation` score (approval with conservation areas,
Article 4 and listed buildings). The new source releases are staged and activated.

  AE_WORK=~/data/aework/planning-trends python3 etl_planning_trends.py download
  AE_WORK=~/data/aework/planning-trends python3 etl_planning_trends.py load <database-url>

PS2's file moves every quarter: download reads the current CSV link from PS2_PAGE; AE_PS2_URL overrides it.
Needs psycopg for load; download and parsing are stdlib only.
"""
from __future__ import annotations

import csv
import datetime
import gzip
import hashlib
import json
import os
import re
import sys
import urllib.request
from collections.abc import Callable, Iterable, Iterator

import area_coverage as coverage

DATA = os.environ.get("AE_DATA", os.path.expanduser("~/data"))
WORK = os.environ.get("AE_WORK", os.path.join(DATA, "aework", "planning-trends"))
ETL_VERSION = "close-knit-planning-trends-1"
LABEL = "planning-trends"
PS2_FILE = "ps2.csv"
PS2_PAGE = "https://www.gov.uk/government/statistical-data-sets/live-tables-on-planning-application-statistics"
# The full PS2 table's CSV on PS2_PAGE (not CPS2, not the last four quarters); its address changes every quarter.
PS2_LINK = re.compile(r'href="(https://assets\.publishing\.service\.gov\.uk/media/[0-9a-f]+/'
                      r'PS2_data_-_open_data_table__(\d{6})_\.csv)"')
PS2_DECIDED = "Total decisions; (other) householder developments (all)"
PS2_REFUSED = "Total refused; (other) householder developments (all)"
PLD_FILE = "pld-householder-decisions.jsonl.gz"
PLD_SEARCH = "https://planningdata.london.gov.uk/api-guest/applications/_search"
PLD_PAGE = "https://www.london.gov.uk/programmes-strategies/planning/digital-planning/planning-london-datahub"
PLD_HEADERS = {"Content-Type": "application/json", "User-Agent": "close-knit-etl",
               "X-API-AllowRequest": "be2rmRnt&"}  # the guest key the GLA publishes in its API document
PLD_FIRST = datetime.date(2019, 1, 1)  # the datahub holds every borough's applications from 2019
PAGE_LIMIT = 10_000
WINDOW_YEARS = 3
# Decisions as boroughs write them; anything else (withdrawn, closed, declined, lapsed) is not a decision.
GRANTED = {"approved", "approve", "cond", "split decision", "gra", "granted"}
REFUSED = {"refused", "ref", "minref", "refuse", "refusal"}

PS2_ATTRIBUTION = ("Ministry of Housing, Communities and Local Government, Live tables on planning application "
                   "statistics (PS2). Contains public sector information licensed under the Open Government Licence v3.0.")
PS2_CAVEATS = [
    "Householder developments decided (granted or refused) per local planning authority and quarter, summed by "
    "calendar year; a council formed mid-year reports fewer quarters.",
    "National park and development corporation decisions are not their councils': homes there are undercounted.",
]
PLD_ATTRIBUTION = "Planning London Datahub, Greater London Authority, licensed under the Open Government Licence v3.0."
PLD_CAVEATS = [
    "Householder applications by decision date and site centroid; no reference, address or description is kept.",
    "Boroughs feed the datahub with varying completeness: a borough-year under 70% of its PS2 count is not used.",
]


def path(name: str) -> str:
    return os.path.join(WORK, name)


def sha256(name: str) -> str:
    digest = hashlib.sha256()
    with open(name, "rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


# ---- PS2 ---------------------------------------------------------------------------------------
def _int(text: str | None) -> int | None:
    text = (text or "").strip().replace(",", "")
    return int(text) if text.isdigit() else None


def parse_ps2(lines: Iterable[str]) -> dict[tuple[str, int], list[int]]:
    """{(LAD code, year): [decided, refused, quarters]} from the PS2 CSV (two title rows, then a header).
    Older codes are read as the council's current LAD by name; national parks, development corporations and
    quarters with ".." are left out."""
    rows = csv.reader(lines)
    header: list[str] = []
    for row in rows:
        if row and row[0].strip().lstrip("﻿") == "Region":
            header = row
            break
    if PS2_DECIDED not in header or PS2_REFUSED not in header:
        raise SystemExit(f"PS2 header without householder decisions: {header[:6]}")
    at = {name: header.index(name) for name in ("LPANM", "LPACD", "Quarter", PS2_DECIDED, PS2_REFUSED)}
    sums: dict[tuple[str, int], list[int]] = {}
    quarters: dict[tuple[str, int], set[str]] = {}
    for row in rows:
        if len(row) < len(header):
            continue
        decided, refused = _int(row[at[PS2_DECIDED]]), _int(row[at[PS2_REFUSED]])
        quarter = row[at["Quarter"]].strip()
        year = _int(quarter[:4])
        lad = coverage.current_lad(row[at["LPACD"]].strip(), row[at["LPANM"]].strip())
        if decided is None or refused is None or year is None or lad is None or refused > decided:
            continue
        into = sums.setdefault((lad, year), [0, 0])
        into[0] += decided
        into[1] += refused
        quarters.setdefault((lad, year), set()).add(quarter)
    return {key: [*sums[key], min(4, len(quarters[key]))] for key in sums}


def last_full_year(rows: dict[tuple[str, int], list[int]]) -> int:
    """The latest year most councils reported all four quarters of."""
    full: dict[int, int] = {}
    for (_, year), (_, _, quarters) in rows.items():
        full[year] = full.get(year, 0) + (quarters == 4)
    most = max(full.values())
    return max(year for year, count in full.items() if count >= most * 0.9)


# ---- Planning London Datahub -------------------------------------------------------------------
def outcome(decision: str | None) -> bool | None:
    """True for refused, False for granted, None for anything that is not a decision."""
    text = (decision or "").strip().lower()
    if text in REFUSED:
        return True
    if text in GRANTED:
        return False
    return None


# Kinds of works (migration 143), read from the description at download time; the description itself is never
# written. An application naming several works counts under each; one naming none of these has no kind.
WORKS_KINDS = (
    ("loft", r"\bloft|dormer|mansard|roof ?(?:extension|conversion|terrace|alteration|light|space|infill)|rooflight|"
             r"hip[- ]to[- ]gable|(?:rais|increas)\w* (?:of )?(?:the )?(?:main )?(?:roof|ridge)|additional (?:storey|floor)"),
    ("rear", r"\brear\b(?![^.;]{0,25}(?:roof|dormer|hip|gable|mansard|loft))[^.;]{0,40}\b(?:extension|infill|addition|conservatory)|"
             r"(?:storey|level|ground floor|wrap[- ]?a?[- ]?round|conservatory|infill)[^.;]{0,40}\brear\b|"
             r"extension[^.;]{0,30}\b(?:to|at|on) (?:the )?rear|side[- ]return|wrap[- ]?a?[- ]?round|conservatory|orangery"),
    ("side", r"\bside\b[^.;]{0,40}\b(?:extension|infill|addition)|(?:storey|level|ground floor|infill)[^.;]{0,40}\bside\b|"
             r"extension[^.;]{0,30}\b(?:to|at|on) (?:the )?side|side[- ]return|wrap[- ]?a?[- ]?round"),
    ("basement", r"basement|cellar|lower ground floor|excavat"),
    ("outbuilding", r"out-?building|garden (?:room|studio|office|building|structure)|summer ?house|\bsheds?\b|"
                    r"\bcabin|annex|detached garage|car ?port"),
    ("front", r"porch|\bfront\b(?![^.;]{0,25}(?:roof|dormer|hip|gable|mansard|loft))[^.;]{0,40}\b(?:extension|addition|bay)|canopy"),
    ("windows", r"\bwindows?\b|\bdoors?\b|glazing|bi-?fold|fenestration"),  # only when no larger work is named
)
_KIND_PATTERNS = tuple((kind, re.compile(pattern, re.I)) for kind, pattern in WORKS_KINDS)


def works_kinds(description: str | None) -> list[str]:
    """The kinds of works an application's description names, in WORKS_KINDS order; [] for none of them."""
    text = description or ""
    found = [kind for kind, pattern in _KIND_PATTERNS if pattern.search(text)]
    # New windows come with most extensions: "windows" is the application whose works are windows and doors alone.
    return found if found == ["windows"] else [kind for kind in found if kind != "windows"]


def pld_query(start: datetime.date, stop: datetime.date) -> dict:
    """Householder applications decided in [start, stop), with only the fields we keep."""
    return {
        "size": PAGE_LIMIT, "track_total_hits": True, "_source": ["decision", "decision_date", "centroid", "description"],
        "sort": [{"_doc": "asc"}],
        "query": {"bool": {"filter": [
            {"prefix": {"application_type_full.raw": "Householder"}},
            {"range": {"decision_date": {"gte": start.strftime("%d/%m/%Y"), "lt": stop.strftime("%d/%m/%Y"),
                                         "format": "dd/MM/yyyy"}}}]}},
    }


def pld_record(source: dict) -> dict | None:
    """{"year", "refused", "lat", "lon", "kinds"} for a decided application with a usable centroid, else None.
    The description is read for its kinds of works only and never kept."""
    refused = outcome(source.get("decision"))
    centroid = source.get("centroid") or {}
    try:
        year = datetime.datetime.strptime(source.get("decision_date") or "", "%d/%m/%Y").year
        lat, lon = float(centroid["lat"]), float(centroid["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    # Some boroughs publish the grid origin for a missing location: far outside London.
    if refused is None or not (51.2 <= lat <= 51.8 and -0.6 <= lon <= 0.4):
        return None
    return {"year": year, "refused": refused, "lat": round(lat, 6), "lon": round(lon, 6),
            "kinds": works_kinds(source.get("description"))}


def weeks(start: datetime.date, end: datetime.date) -> Iterator[tuple[datetime.date, datetime.date]]:
    day = start
    while day <= end:
        yield day, min(day + datetime.timedelta(days=7), end + datetime.timedelta(days=1))
        day += datetime.timedelta(days=7)


def _post(body: dict) -> dict:
    request = urllib.request.Request(PLD_SEARCH, data=json.dumps(body).encode(), method="POST", headers=PLD_HEADERS)
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.load(response)


def ps2_csv_url(html: str) -> str | None:
    """The newest full PS2 CSV linked from PS2_PAGE's HTML (by the table's YYYYMM), or None."""
    links = {month: url for url, month in PS2_LINK.findall(html)}
    return links[max(links)] if links else None


def ps2_url(fetch: Callable[[str], str] | None = None) -> str:
    """AE_PS2_URL when set, else the CSV PS2_PAGE links to now."""
    if os.environ.get("AE_PS2_URL"):
        return os.environ["AE_PS2_URL"]
    url = ps2_csv_url((fetch or _get_text)(PS2_PAGE))
    if not url:
        raise SystemExit(f"no PS2 CSV link on {PS2_PAGE}: set AE_PS2_URL to the full table's CSV")
    return url


def _get_text(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "close-knit-etl"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read().decode("utf-8", "replace")


def download(today: datetime.date | None = None) -> None:
    os.makedirs(WORK, exist_ok=True)
    if not os.path.exists(path(PS2_FILE)):
        url = ps2_url()
        print(f"download: PS2 from {url}", flush=True)
        request = urllib.request.Request(url, headers={"User-Agent": "close-knit-etl"})
        with urllib.request.urlopen(request, timeout=900) as response, open(path(PS2_FILE) + ".tmp", "wb") as out:
            while chunk := response.read(1 << 20):
                out.write(chunk)
        os.replace(path(PS2_FILE) + ".tmp", path(PS2_FILE))
    print(f"download: {PS2_FILE} {os.path.getsize(path(PS2_FILE)) // 1024} KiB", flush=True)
    end = today or datetime.date.today()
    kept = 0
    with gzip.open(path(PLD_FILE) + ".part", "wt") as out:
        out.write(json.dumps({"from": PLD_FIRST.isoformat(), "to": end.isoformat()}) + "\n")
        for low, high in weeks(PLD_FIRST, end):
            payload = _post(pld_query(low, high))
            if payload["hits"]["total"]["value"] >= PAGE_LIMIT:
                raise SystemExit(f"datahub: over {PAGE_LIMIT} decisions in the week from {low}; split the week")
            for hit in payload["hits"]["hits"]:
                record = pld_record(hit.get("_source") or {})
                if record:
                    out.write(json.dumps(record) + "\n")
                    kept += 1
    os.replace(path(PLD_FILE) + ".part", path(PLD_FILE))
    print(f"download: {kept} London householder decisions from {PLD_FIRST} to {end}", flush=True)


def read_pld(name: str) -> tuple[dict, list[dict]]:
    with gzip.open(name, "rt") as handle:
        header = json.loads(handle.readline())
        return header, [json.loads(line) for line in handle if line.strip()]


# ---- load --------------------------------------------------------------------------------------
def ps2_table(rows: dict[tuple[str, int], list[int]], known: set[str],
              cov: coverage.Coverage) -> list[tuple[str, int, int, int, int]]:
    """(LAD id, year, decided, refused, quarters) for the covered LADs in area_geography."""
    out = []
    for (code, year), (decided, refused, quarters) in sorted(rows.items()):
        lad_id = coverage.borough_id(code)
        if lad_id in known and cov.contains_lad(code):
            out.append((lad_id, year, decided, refused, quarters))
    return out


def _release(cur, source_id: str, page: str, released: str, digest: str, attribution: str, caveats: list[str]) -> None:
    cur.execute(
        """INSERT INTO source_release (id, source_url, retrieved_at, release_date, sha256, licence, attribution,
             transformation_version, geography_vintage, validation_status, caveats)
           VALUES (%s, %s, now(), %s, %s, 'OGL-3.0', %s, %s, '2021', 'passed', %s) ON CONFLICT (id) DO NOTHING""",
        (source_id, page, released, digest, attribution, ETL_VERSION, caveats))


def load(url: str) -> None:
    import psycopg
    from psycopg.rows import dict_row

    import stage_release

    with open(path(PS2_FILE), encoding="latin-1", newline="") as handle:
        ps2 = parse_ps2(handle)
    last = last_full_year(ps2)
    first = last - WINDOW_YEARS + 1
    cov = coverage.from_env()
    london = cov.contains_region(coverage.LONDON_REGION)
    header, decisions = read_pld(path(PLD_FILE)) if london else ({}, [])
    with psycopg.connect(url, row_factory=dict_row) as conn, conn.cursor() as cur:
        known = {row["id"] for row in cur.execute("SELECT id FROM area_geography WHERE kind = 'lad'")}
        table = ps2_table(ps2, known, cov)
        lads = {row[0] for row in table}
        missing = {coverage.borough_id(code) for code in cov.lad_codes} & known - lads
        print(f"load: PS2 {len(table)} LAD-years for {len(lads)} {cov.name} LADs, window {first}-{last}; "
              f"{len(missing)} LADs absent", flush=True)
        if len(missing) > len(lads) // 20:
            raise SystemExit(f"{len(missing)} {cov.name} LADs have no PS2 rows: wrong file or codes")

        ps2_digest = sha256(path(PS2_FILE))
        ps2_id = f"src-mhclg-ps2-{last}-{ps2_digest[:12]}"
        _release(cur, ps2_id, PS2_PAGE, f"{last + 1}-01-01", ps2_digest, PS2_ATTRIBUTION, PS2_CAVEATS)
        sources = [ps2_id]
        pld_id = None
        if london:
            pld_digest = sha256(path(PLD_FILE))
            pld_id = f"src-pld-householder-decisions-{pld_digest[:12]}"
            _release(cur, pld_id, PLD_PAGE, header["to"], pld_digest, PLD_ATTRIBUTION, PLD_CAVEATS)
            sources.append(pld_id)
        old = tuple(row["source_release_id"] for row in cur.execute(
            "SELECT DISTINCT source_release_id FROM area_planning_year WHERE source_release_id <> ALL(%s)",
            (sources,))) if cov.name == "england" else ()

        cur.execute("DELETE FROM area_planning_year WHERE geography_id = ANY(%s) AND source = 'ps2'",
                    (sorted(lad_id for lad_id in known if cov.contains_lad(lad_id.rsplit(":", 1)[-1])),))
        with cur.copy("COPY area_planning_year (geography_id, year, decided, refused, quarters, source, "
                      "source_release_id) FROM STDIN") as copy:
            for row in table:
                copy.write_row([*row, "ps2", ps2_id])
        cur.execute("TRUNCATE planning_trend_stage")
        with cur.copy("COPY planning_trend_stage (year, refused, lat, lon, kinds) FROM STDIN") as copy:
            for record in decisions:
                copy.write_row((record["year"], record["refused"], record["lat"], record["lon"],
                                record.get("kinds", [])))
        # Kinds of works first (migration 143): rebuild_planning_trends empties the stage.
        kinds = cur.execute("SELECT rebuild_planning_kinds(%s) AS n", (pld_id,)).fetchone()["n"] if pld_id else 0
        values = cur.execute("SELECT rebuild_planning_trends(%s, %s, %s, %s) AS n",
                             (ps2_id, pld_id, first, last)).fetchone()["n"]
        shares = cur.execute(
            """SELECT g.name, round(avg(p.datahub_share)::numeric, 2) AS share FROM area_planning_year p
               JOIN area_geography g ON g.id = p.geography_id
               WHERE p.datahub_share IS NOT NULL AND p.year BETWEEN %s AND %s
               GROUP BY g.name HAVING min(p.datahub_share) < 0.7 ORDER BY g.name""", (first, last)).fetchall()
        if shares:
            print("load: London boroughs read from PS2 (datahub under 70% in a window year): "
                  + ", ".join(f"{row['name']} {row['share']}" for row in shares), flush=True)
        renovation = cur.execute("SELECT rebuild_planning_renovation(%s, %s, %s) AS n",
                                 (ps2_id, first, last)).fetchone()["n"]
        stage_release.stage(cur, LABEL, sources, replace=old)
        print(f"load: {len(decisions)} datahub decisions, {kinds} kind rows, {values} metric values, "
              f"{renovation} renovation values ({', '.join(sources)})")


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "download":
        download()
    elif len(sys.argv) == 3 and sys.argv[1] == "load":
        load(sys.argv[2])
    else:
        sys.exit(__doc__)
