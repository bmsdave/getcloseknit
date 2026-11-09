"""Direct flights from English airports into `airport`, `airport_route` (migration 146; docs/flights-2026-10/plan.md).

A route counts as direct over a 12-month window when at least MIN_MONTHS of its months carried MONTH_PAX passengers
or more (both directions, about a weekly return flight); fewer than ALL_YEAR such months is seasonal. Airports come
from OurAirports (public domain). Routes come from Eurostat avia_par_<cc> (CC BY 4.0, EU/EEA destinations, months to
2024-12) by default; with --caa from twelve CAA Table 12.1 monthly CSVs (CAA copyright: loaded only for the
CLOSE_KNIT_FLIGHTS_CAA flag, served only when it is on).

  download   <dir>                          OurAirports airports.csv + every avia_par_<cc>.json into <dir>
  routes     <dir> [--caa <csv>...]         dry run: print the routes per English airport (no database)
  caa-names  <dir> <caa csv>... <out.csv>   draft deploy/flights/caa_airport_iata.csv from OurAirports (check by hand)
  load       <db url> <dir> [--caa <csv>...] [--force]
                                            upsert airports, load the routes as a new source release, make it the
                                            source's active one. Fails when routes drop under GUARD_SHARE of the
                                            active release (--force to accept) or a CAA name has no IATA code.

  python3 etl_flights.py download ~/data/flights
  python3 etl_flights.py load "$DATABASE_URL" ~/data/flights
  python3 etl_flights.py load "$DATABASE_URL" ~/data/flights --caa ~/data/flights/caa/2025-09.csv ... 2026-08.csv
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import sys
import unicodedata
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

OURAIRPORTS_URL = "https://davidmegginson.github.io/ourairports-data/airports.csv"
EUROSTAT_URL = ("https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/avia_par_{cc}"
                "?format=JSON&lang=EN&freq=M&unit=PAS&tra_meas=PAS_CRD&sinceTimePeriod={since}")
EUROSTAT_SINCE = "2023-01"
# Every EU/EEA/candidate country Eurostat publishes avia_par for (a missing one is skipped on download).
EUROSTAT_COUNTRIES = ("at", "be", "bg", "ch", "cy", "cz", "de", "dk", "ee", "el", "es", "fi", "fr", "hr", "hu", "ie",
                      "is", "it", "lt", "lu", "lv", "me", "mk", "mt", "nl", "no", "pl", "pt", "ro", "rs", "se", "si",
                      "sk", "tr")
ETL_VERSION = "close-knit-flights-1"
MONTH_PAX = 1200  # a month counts at >= 1,200 passengers: about a weekly return flight of ~150 seats
MIN_MONTHS = 3    # a direct route: 3+ counted months in 12 (one-off charters and business jets drop out)
ALL_YEAR = 10     # all year: 10+ counted months; fewer is seasonal
GUARD_SHARE = 0.8
NOT_AN_AIRPORT = "-"  # caa_airport_iata.csv: a CAA name that is no airline destination (oil rigs, an air base)
NAMES_CSV = Path(__file__).resolve().parent.parent / "flights" / "caa_airport_iata.csv"
# CAA UK_airport names of English airports (plan section 5). Other UK airports are outside England's network.
CAA_UK_NAMES = {
    "GATWICK": "LGW", "HEATHROW": "LHR", "STANSTED": "STN", "MANCHESTER": "MAN", "BIRMINGHAM": "BHX", "LUTON": "LTN",
    "BRISTOL": "BRS", "NEWCASTLE": "NCL", "LEEDS BRADFORD": "LBA", "LIVERPOOL (JOHN LENNON)": "LPL",
    "EAST MIDLANDS INTERNATIONAL": "EMA", "BOURNEMOUTH": "BOH", "LONDON CITY": "LCY", "SOUTHEND": "SEN",
    "EXETER": "EXT", "NORWICH": "NWI", "SOUTHAMPTON": "SOU", "NEWQUAY": "NQY", "TEESSIDE INTERNATIONAL AIRPORT": "MME",
    "HUMBERSIDE": "HUY", "DONCASTER SHEFFIELD": "DSA", "CARLISLE": "CAX", "BLACKPOOL": "BLK",
}
ATTRIBUTION = {
    "ourairports": "Airport data: OurAirports (public domain).",
    "eurostat": "Source: Eurostat (avia_par_*), CC BY 4.0; aggregated by Close Knit.",
    "caa": "Source: UK Civil Aviation Authority, UK airport data.",
}
LICENCE = {"ourairports": "Public-Domain", "eurostat": "CC-BY-4.0", "caa": "CAA-copyright-approval-required"}
CAVEATS = {
    "eurostat": ["Routes to EU/EEA airports only, from Eurostat's monthly passenger counts: past traffic, not a timetable.",
                 "A route counts with 3+ months of 1,200+ passengers in the 12 months."],
    "caa": ["From CAA passenger counts for the last 12 published months: past traffic, not a timetable.",
            "A route counts with 3+ months of 1,200+ passengers in the 12 months."],
}


@dataclass
class Airport:
    iata: str
    icao: str | None
    name: str
    municipality: str | None
    iso_country: str
    iso_region: str | None
    latitude: float
    longitude: float
    ourairports_id: int | None
    scheduled: bool
    kind: str


@dataclass
class Route:
    uk: str
    foreign: str
    monthly: dict[date, int] = field(default_factory=dict)
    scheduled: int | None = None
    charter: int | None = None


# ---- airports --------------------------------------------------------------------------------------------

def read_airports(path: str | Path) -> dict[str, Airport]:
    """OurAirports rows with an IATA code, by IATA (a large or medium airport wins a shared code)."""
    out: dict[str, Airport] = {}
    rank = {"large_airport": 0, "medium_airport": 1, "small_airport": 2}
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            iata = (row.get("iata_code") or "").strip().upper()
            if len(iata) != 3 or not iata.isalnum() or row.get("type") == "closed":
                continue
            airport = Airport(
                iata=iata, icao=(row.get("icao_code") or row.get("gps_code") or row.get("ident") or "").strip() or None,
                name=row["name"].strip(), municipality=(row.get("municipality") or "").strip() or None,
                iso_country=row["iso_country"].strip(), iso_region=(row.get("iso_region") or "").strip() or None,
                latitude=float(row["latitude_deg"]), longitude=float(row["longitude_deg"]),
                ourairports_id=int(row["id"]) if row.get("id", "").isdigit() else None,
                scheduled=row.get("scheduled_service") == "yes", kind=row.get("type") or "")
            current = out.get(iata)
            if current is None or (rank.get(airport.kind, 9), not airport.scheduled) < (rank.get(current.kind, 9), not current.scheduled):
                out[iata] = airport
    return out


def by_icao(airports: dict[str, Airport]) -> dict[str, Airport]:
    return {airport.icao: airport for airport in airports.values() if airport.icao}


def is_english(airport: Airport) -> bool:
    return airport.iso_region == "GB-ENG"


# ---- Eurostat --------------------------------------------------------------------------------------------

def eurostat_months(path: str | Path) -> dict[tuple[str, str], dict[date, int]]:
    """{(reporting ICAO, partner ICAO): {month: passengers}} for one avia_par_<cc> JSON-stat file, UK partners only."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    ids, sizes = data["id"], data["size"]
    labels = []
    for dim in ids:
        index = data["dimension"][dim]["category"]["index"]
        labels.append({pos: code for code, pos in index.items()} if isinstance(index, dict)
                      else dict(enumerate(index)))
    strides = [1] * len(sizes)
    for i in range(len(sizes) - 2, -1, -1):
        strides[i] = strides[i + 1] * sizes[i + 1]
    pair_dim, time_dim = ids.index("airp_pr"), ids.index("time")
    out: dict[tuple[str, str], dict[date, int]] = {}
    for key, value in (data.get("value") or {}).items():
        if value is None:
            continue
        flat = int(key)
        positions = [(flat // strides[i]) % sizes[i] for i in range(len(sizes))]
        pair = labels[pair_dim][positions[pair_dim]]  # ES_LEPA_UK_EGKK
        parts = pair.split("_")
        if len(parts) != 4 or parts[2] != "UK":
            continue
        period = labels[time_dim][positions[time_dim]]  # 2024-08
        month = date(int(period[:4]), int(period[5:7]), 1)
        out.setdefault((parts[1], parts[3]), {})[month] = int(value)
    return out


def eurostat_routes(directory: str | Path, airports: dict[str, Airport]) -> tuple[list[Route], list[str]]:
    """Routes between English airports and EU/EEA ones from every avia_par_*.json in the directory, and notes
    (unknown ICAO codes)."""
    icao = by_icao(airports)
    routes: dict[tuple[str, str], Route] = {}
    notes: set[str] = set()
    for path in sorted(Path(directory).glob("avia_par_*.json")):
        for (reporting, partner), months in eurostat_months(path).items():
            uk, foreign = icao.get(partner), icao.get(reporting)
            if uk is None or foreign is None:
                notes.add(f"unknown ICAO {partner if uk is None else reporting} ({path.name})")
                continue
            if not is_english(uk):
                continue
            route = routes.setdefault((uk.iata, foreign.iata), Route(uk.iata, foreign.iata))
            for month, pax in months.items():
                route.monthly[month] = route.monthly.get(month, 0) + pax
    return list(routes.values()), sorted(notes)


# ---- CAA -------------------------------------------------------------------------------------------------

def read_caa_names(path: str | Path = NAMES_CSV) -> dict[str, str]:
    with open(path, newline="", encoding="utf-8") as handle:
        return {row["caa_name"].strip().upper(): row["iata"].strip().upper() for row in csv.DictReader(handle)}


def caa_rows(path: str | Path):
    """(month, UK name, foreign name, total, scheduled, charter) from one Table 12.1 monthly CSV."""
    with open(path, newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            period = row["this_period"].strip()
            yield (date(int(period[:4]), int(period[4:6]), 1), row["UK_airport"].strip().upper(),
                   row["foreign_airport"].strip().upper(), int(float(row["total_pax_this_period"] or 0)),
                   int(float(row["total_pax_scheduled_this_period"] or 0)), int(float(row["total_pax_charter_this_period"] or 0)))


def caa_routes(paths: list[str], names: dict[str, str]) -> list[Route]:
    """Routes from English airports, every month of the files summed. A foreign name with no IATA code fails."""
    routes: dict[tuple[str, str], Route] = {}
    unknown: set[str] = set()
    for path in paths:
        for month, uk_name, foreign_name, total, scheduled, charter in caa_rows(path):
            uk = CAA_UK_NAMES.get(uk_name)
            if uk is None:
                continue
            foreign = names.get(foreign_name)
            if foreign == NOT_AN_AIRPORT:
                continue
            if not foreign:
                unknown.add(foreign_name)
                continue
            route = routes.setdefault((uk, foreign), Route(uk, foreign, scheduled=0, charter=0))
            route.monthly[month] = route.monthly.get(month, 0) + total
            route.scheduled += scheduled
            route.charter += charter
    if unknown:
        raise ValueError(f"{len(unknown)} CAA airport names have no IATA code in {NAMES_CSV.name}: "
                         + ", ".join(sorted(unknown)[:20]))
    return list(routes.values())


def _plain(text: str | None) -> str:
    """Upper case without accents or punctuation: "Málaga-Costa del Sol" -> "MALAGA COSTA DEL SOL"."""
    folded = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().upper()
    return " ".join("".join(ch if ch.isalnum() else " " for ch in folded).split())


def draft_caa_names(airports: dict[str, Airport], paths: list[str],
                    countries: dict[str, str] | None = None) -> list[tuple[str, str]]:
    """(CAA name, IATA or "") for every foreign name in the files: the scheduled airport whose name or municipality
    is the CAA name (in the CAA country when that narrows it, a large airport over a medium one). The blanks are for
    a person to fill in; a blank fails the CAA load."""
    named: dict[str, str] = {}
    for path in paths:
        with open(path, newline="", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                named[row["foreign_airport"].strip().upper()] = row.get("foreign_country", "").strip().upper()
    scheduled = [a for a in airports.values() if a.scheduled and a.kind in ("large_airport", "medium_airport")]
    country_names = {code: _plain(name) for code, name in (countries or {}).items()}
    out = []
    for name, country in sorted(named.items()):
        plain = _plain(name.split("(")[0])
        hits = [a for a in scheduled if _plain(a.name) in (_plain(name), plain, f"{plain} AIRPORT", f"{plain} INTERNATIONAL AIRPORT")
                or _plain(a.municipality) == plain]
        first = _plain(country).split(" ")[0] if country else ""
        local = [a for a in hits if first and first in country_names.get(a.iso_country, "")]
        hits = local or hits
        large = [a for a in hits if a.kind == "large_airport"]
        hits = large if len(large) == 1 else hits
        out.append((name, hits[0].iata if len({a.iata for a in hits}) == 1 else ""))
    return out


def read_countries(path: str | Path) -> dict[str, str]:
    if not Path(path).exists():
        return {}
    with open(path, newline="", encoding="utf-8") as handle:
        return {row["code"]: row["name"] for row in csv.DictReader(handle)}


# ---- direct routes ---------------------------------------------------------------------------------------

def window(routes: list[Route]) -> tuple[date, date]:
    """The 12 months ending with the latest month any route has."""
    end = max(month for route in routes for month in route.monthly)
    index = end.year * 12 + end.month - 1 - 11
    return date(index // 12, index % 12 + 1, 1), end


def window_months(start: date) -> list[date]:
    return [date(start.year + (start.month - 1 + i) // 12, (start.month - 1 + i) % 12 + 1, 1) for i in range(12)]


def direct(routes: list[Route], start: date, end: date) -> list[dict]:
    """The routes that count over the window, with their calendar-month mask and flags."""
    months = window_months(start)
    out = []
    for route in routes:
        counted = [route.monthly.get(month, 0) >= MONTH_PAX for month in months]
        flown = sum(counted)
        if flown < MIN_MONTHS:
            continue
        mask = 0
        for month, hit in zip(months, counted):
            if hit:
                mask |= 1 << (month.month - 1)
        total = sum(route.monthly.get(month, 0) for month in months)
        out.append({
            "uk_iata": route.uk, "foreign_iata": route.foreign, "period_start": start, "period_end": end,
            "pax_12m": total, "pax_scheduled_12m": route.scheduled, "pax_charter_12m": route.charter,
            "months_flown": mask, "seasonal": flown < ALL_YEAR,
            "maybe_ended": not any(counted[9:]) and sum(counted[:9]) >= 7,
        })
    return sorted(out, key=lambda row: (row["uk_iata"], row["foreign_iata"]))


def build(directory: str | Path, caa: list[str] | None = None) -> tuple[str, list[dict], dict[str, Airport], list[str]]:
    """(source, direct routes, airports, notes) from the downloaded files."""
    airports = read_airports(Path(directory) / "airports.csv")
    if caa:
        source, routes, notes = "caa", caa_routes(caa, read_caa_names()), []
    else:
        source, (routes, notes) = "eurostat", eurostat_routes(directory, airports)
    if not routes:
        raise ValueError(f"no {source} routes from English airports")
    start, end = window(routes)
    return source, direct(routes, start, end), airports, notes


def months_text(mask: int) -> str:
    names = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    return "".join(names[i][0] if mask >> i & 1 else "." for i in range(12))


# ---- stages ----------------------------------------------------------------------------------------------

def fetch(url: str, path: Path) -> bool:
    request = urllib.request.Request(url, headers={"User-Agent": "close-knit-etl"})
    try:
        with urllib.request.urlopen(request, timeout=300) as response, open(path, "wb") as out:
            out.write(response.read())
        return True
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return False
        raise


def stage_download(directory: str) -> None:
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    fetch(OURAIRPORTS_URL, folder / "airports.csv")
    fetch(OURAIRPORTS_URL.replace("airports.csv", "countries.csv"), folder / "countries.csv")
    got = [cc for cc in EUROSTAT_COUNTRIES
           if fetch(EUROSTAT_URL.format(cc=cc, since=EUROSTAT_SINCE), folder / f"avia_par_{cc}.json")]
    print(f"download: airports.csv + avia_par for {len(got)} countries ({', '.join(got)}) -> {folder}")


def stage_routes(directory: str, caa: list[str] | None) -> None:
    source, rows, airports, notes = build(directory, caa)
    print(f"{source}: {len(rows)} direct routes, {rows[0]['period_start']:%Y-%m}..{rows[0]['period_end']:%Y-%m}")
    by_uk: dict[str, list[dict]] = {}
    for row in rows:
        by_uk.setdefault(row["uk_iata"], []).append(row)
    for uk, items in sorted(by_uk.items(), key=lambda kv: -len(kv[1])):
        print(f"  {uk} {airports[uk].name}: {len(items)} routes, {sum(r['seasonal'] for r in items)} seasonal")
    for note in notes[:10]:
        print(f"  note: {note}")


def sha256_files(paths: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in sorted(paths):
        digest.update(path.read_bytes())
    return digest.hexdigest()


def stage_load(url: str, directory: str, caa: list[str] | None, force: bool) -> None:
    import psycopg

    source, rows, airports, _ = build(directory, caa)
    folder = Path(directory)
    end = rows[0]["period_end"]
    route_files = [Path(p) for p in caa] if caa else sorted(folder.glob("avia_par_*.json"))
    release_id = f"src-{'caa-route' if caa else 'eurostat-avia-par'}-{end:%Y-%m}"
    airports_id = f"src-ourairports-{date.fromtimestamp(os.path.getmtime(folder / 'airports.csv')):%Y-%m-%d}"
    countries = read_countries(folder / "countries.csv")
    needed = {row["uk_iata"] for row in rows} | {row["foreign_iata"] for row in rows}
    with psycopg.connect(url) as conn, conn.cursor() as cur:
        active = cur.execute("""SELECT count(*) FROM airport_route r JOIN airport_route_active a
                                  ON a.source_release_id = r.source_release_id WHERE a.source = %s""", (source,)).fetchone()[0]
        if active and len(rows) < GUARD_SHARE * active and not force:
            raise SystemExit(f"guard: {len(rows)} {source} routes < {GUARD_SHARE:.0%} of the active {active} (--force to accept)")
        for sid, kind, path_list, released in ((airports_id, "ourairports", [folder / "airports.csv"], date.today()),
                                               (release_id, source, route_files, end)):
            cur.execute(
                """INSERT INTO source_release (id, source_url, retrieved_at, release_date, sha256, licence, attribution,
                     transformation_version, geography_vintage, validation_status, caveats)
                   VALUES (%s, %s, now(), %s, %s, %s, %s, %s, 'airport', 'passed', %s) ON CONFLICT (id) DO NOTHING""",
                (sid, OURAIRPORTS_URL if kind == "ourairports" else
                 (EUROSTAT_URL.split("?")[0] if kind == "eurostat" else "https://www.caa.co.uk/data-and-analysis/uk-aviation-market/airports/uk-airport-data/"),
                 released, sha256_files(path_list), LICENCE[kind], ATTRIBUTION[kind], ETL_VERSION, CAVEATS.get(kind, [])))
        cur.executemany(
            """INSERT INTO airport (iata, icao, name, municipality, iso_country, country_name, iso_region, latitude,
                 longitude, ourairports_id, source_release_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (iata) DO UPDATE SET icao = EXCLUDED.icao, name = EXCLUDED.name,
                 municipality = EXCLUDED.municipality, iso_country = EXCLUDED.iso_country,
                 country_name = EXCLUDED.country_name, iso_region = EXCLUDED.iso_region,
                 latitude = EXCLUDED.latitude, longitude = EXCLUDED.longitude, ourairports_id = EXCLUDED.ourairports_id,
                 source_release_id = EXCLUDED.source_release_id""",
            [(a.iata, a.icao, a.name, a.municipality, a.iso_country, countries.get(a.iso_country), a.iso_region,
              a.latitude, a.longitude,
              a.ourairports_id, airports_id) for a in airports.values() if a.iata in needed or is_english(a)])
        cur.execute("DELETE FROM airport_route WHERE source_release_id = %s", (release_id,))
        cur.executemany(
            """INSERT INTO airport_route (source_release_id, uk_iata, foreign_iata, period_start, period_end, pax_12m,
                 pax_scheduled_12m, pax_charter_12m, months_flown, seasonal, maybe_ended, source)
               VALUES (%(sid)s, %(uk_iata)s, %(foreign_iata)s, %(period_start)s, %(period_end)s, %(pax_12m)s,
                 %(pax_scheduled_12m)s, %(pax_charter_12m)s, %(months_flown)s, %(seasonal)s, %(maybe_ended)s, %(source)s)""",
            [{**row, "sid": release_id, "source": source} for row in rows])
        cur.execute("""INSERT INTO airport_route_active (source, source_release_id) VALUES (%s, %s)
                       ON CONFLICT (source) DO UPDATE SET source_release_id = EXCLUDED.source_release_id, loaded_at = now()""",
                    (source, release_id))
        print(f"load: {len(rows)} {source} routes as {release_id} (was {active}), {len(needed)} airports")


def main(argv: list[str]) -> None:
    stage = argv[1] if len(argv) > 1 else ""
    caa = argv[argv.index("--caa") + 1:] if "--caa" in argv else None
    if caa is not None:
        caa = [p for p in caa if p != "--force"]
    if stage == "download" and len(argv) == 3:
        stage_download(argv[2])
    elif stage == "routes" and len(argv) >= 3:
        stage_routes(argv[2], caa)
    elif stage == "caa-names" and len(argv) >= 5:
        airports = read_airports(Path(argv[2]) / "airports.csv")
        # Codes already in the file (filled by hand) win over the draft.
        known = read_caa_names(argv[-1]) if Path(argv[-1]).exists() else {}
        drafted = [(name, known.get(name) or code) for name, code in
                   draft_caa_names(airports, argv[3:-1], read_countries(Path(argv[2]) / "countries.csv"))]
        drafted += sorted((name, code) for name, code in known.items() if name not in {n for n, _ in drafted})
        with open(argv[-1], "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(("caa_name", "iata"))
            writer.writerows(drafted)
        print(f"caa-names: {len(drafted)} names, {sum(1 for _, code in drafted if not code)} without a code -> {argv[-1]}")
    elif stage == "load" and len(argv) >= 4:
        stage_load(argv[2], argv[3], caa, "--force" in argv)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
