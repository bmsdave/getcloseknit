"""Freshness: is each key source in the active release the publisher's latest?

For every key source this reads the publisher's latest published period (their page or API) and the period our
active product release holds (its product_release_member ids), and reports the lag in the source's own periods
(months, academic years, Ofcom reports). One period behind is reported as "behind"; more than --max-lag (default 1)
is "stale" and fails the run (exit 1). A publisher that cannot be read, or a source the release does not hold, is
"unknown": reported, and a failure only with --strict.

    python3 deploy/tools/freshness.py <database-url>                 read the active release from a database
    python3 deploy/tools/freshness.py --members -  < members.txt     member ids one per line (prod: a read-only psql)
    python3 deploy/tools/freshness.py <db> --only hpi ks4 --json out.json --strict

Publishers (no Close Knit traffic, so no team header): HM Land Registry's UK HPI full-file bucket, GOV.UK's content
API (Price Paid downloads, Ofsted's monthly management information), ONS's dataset JSON (Price Index of Private
Rents), DfE's explore-education-statistics API (school-level KS2, KS4 and 16 to 18 data sets), data.police.uk
(crime-last-updated) and Ofcom's Connected Nations pages. Stdlib only; a database URL needs psycopg.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from datetime import date, datetime

UA = "close-knit-freshness (+https://getcloseknit.com)"
TIMEOUT = 30
HPI_FILE = "https://publicdata.landregistry.gov.uk/market-trend-data/house-price-index-data/UK-HPI-full-file-{month}.csv"
GOVUK = "https://www.gov.uk/api/content/government/statistical-data-sets/"
PPD_PAGE = GOVUK + "price-paid-data-downloads"
OFSTED_PAGE = GOVUK + "monthly-management-information-ofsteds-school-inspections-outcomes"
PIPR_PAGE = ("https://www.ons.gov.uk/economy/inflationandpriceindices/datasets/"
             "priceindexofprivaterentsukmonthlypricestatistics/data")
EES_DATA_SETS = "https://api.education.gov.uk/statistics/v1/publications/{publication}/data-sets?page={page}&pageSize=20"
# DfE publications (explore-education-statistics ids): the school-level data sets inside them.
EES_PUBLICATIONS = {
    "ks2": "8b7474f9-5870-4ecc-7557-08da5f64dcf1",   # Key stage 2 attainment
    "ks4": "c8756008-ed50-4632-9b96-01b5ca002a43",   # Key stage 4 performance
    "ks5": "3f3a66ec-5777-42ee-b427-8102a14ce0c5",   # 16 to 19 performance (16-18 results)
}
POLICE_LAST_UPDATED = "https://data.police.uk/api/crime-last-updated"
OFCOM_PAGE = "https://www.ofcom.org.uk/phones-and-broadband/coverage-and-speeds/"
# Ofcom's two Connected Nations reports a year, in order: the spring update (January data), then the annual report.
OFCOM_REPORTS = (("spring", "connected-nations-update-spring-{year}"), ("annual", "connected-nations-{year}"))


@dataclass(frozen=True)
class Period:
    """A source period: `label` as people read it, `ordinal` counts the source's own periods (months since year 0,
    academic years by their start year, Ofcom reports two a year), so a lag is a subtraction."""
    label: str
    ordinal: int


def month(year: int, number: int) -> Period:
    return Period(f"{year:04d}-{number:02d}", year * 12 + number - 1)


def academic_year(start: int) -> Period:
    return Period(f"{start}/{(start + 1) % 100:02d}", start)


def ofcom_report(year: int, kind: str) -> Period:
    return Period(f"{year}-{kind}", year * 2 + [name for name, _ in OFCOM_REPORTS].index(kind))


MONTHS = {name: number for number, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def month_named(text: str, year: str) -> Period:
    """'September' / 'Sep' / 'Sept' and '2026' -> 2026-09."""
    return month(int(year), MONTHS[text.strip().lower()[:3]])


# --- our side: the period each source has in the active release -----------------------------------------------

def _months(pattern: str):
    def read(ids):
        found = [month(int(m[1]), int(m[2])) for m in (re.fullmatch(pattern, i) for i in ids) if m]
        return max(found, key=lambda p: p.ordinal) if found else None
    return read


def _years(pattern: str):
    def read(ids):
        found = [academic_year(int(m[1])) for m in (re.fullmatch(pattern, i) for i in ids) if m]
        return max(found, key=lambda p: p.ordinal) if found else None
    return read


def ours_pipr(ids) -> Period | None:
    """The older of the two PIPR tables, as the publisher's release month: borough_rent (src-ons-pipr-<release
    month>) and the rent trend (src-ons-pipr-series-<data month>, published the month after)."""
    release = _months(r"src-ons-pipr-(\d{4})-(\d{2})(?:-.*)?")(ids)
    series = _months(r"src-ons-pipr-series-(\d{4})-(\d{2})(?:-.*)?")(ids)
    if series:
        year, number = divmod(series.ordinal + 1, 12)
        series = month(year, number + 1)
    held = [p for p in (release, series) if p]
    return min(held, key=lambda p: p.ordinal) if held else None


def ours_ofcom(ids) -> Period | None:
    """The older of broadband and mobile: src-ofcom-(connected-nations|mobile)-<year>-<spring|annual>[-...]."""
    held = {}
    for item in ids:
        m = re.fullmatch(r"src-ofcom-(connected-nations|mobile)-(\d{4})-(spring|annual)(?:-.*)?", item)
        if m:
            period = ofcom_report(int(m[2]), m[3])
            held[m[1]] = max(held.get(m[1], period), period, key=lambda p: p.ordinal)
    return min(held.values(), key=lambda p: p.ordinal) if held else None


# --- the publisher's side --------------------------------------------------------------------------------------

def fetch(url: str, method: str = "GET") -> tuple[int, str]:
    """(HTTP status, body text); a 4xx/5xx is a status, not an exception."""
    request = urllib.request.Request(url, method=method, headers={"User-Agent": UA, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return response.status, response.read().decode("utf-8", "replace") if method == "GET" else ""
    except urllib.error.HTTPError as error:
        return error.code, ""


def publisher_hpi(get=fetch, today: date | None = None) -> Period:
    """The newest month whose UK HPI full file is in HM Land Registry's bucket (this month and up to six back)."""
    today = today or date.today()
    ordinal = today.year * 12 + today.month - 1
    for back in range(7):
        year, number = divmod(ordinal - back, 12)
        candidate = month(year, number + 1)
        if get(HPI_FILE.format(month=candidate.label), "HEAD")[0] == 200:
            return candidate
    raise LookupError("no UK HPI full file for this month or the six before")


def publisher_price_paid(get=fetch, today: date | None = None) -> Period:
    """GOV.UK's Price Paid downloads page: its '<Month> <year> data (current month)' heading."""
    body = json.loads(get(PPD_PAGE)[1])["details"]["body"]
    found = re.findall(r"([A-Z][a-z]+) (\d{4}) data \(current month\)", body)
    if not found:
        raise LookupError("no 'data (current month)' heading on the Price Paid page")
    return max((month_named(*item) for item in found), key=lambda p: p.ordinal)


def publisher_pipr(get=fetch, today: date | None = None) -> Period:
    """ONS's PIPR dataset page (JSON): its latest release month."""
    released = json.loads(get(PIPR_PAGE)[1])["description"]["releaseDate"]
    day = datetime.fromisoformat(released.replace("Z", "+00:00"))
    # ONS stamps 07:00 UK time as 23:00Z the day before.
    day = day.date() if day.hour < 12 else date.fromordinal(day.date().toordinal() + 1)
    return month(day.year, day.month)


def publisher_school_level(key: str):
    """The newest academic year of a school-level data set in the DfE publication (explore-education-statistics)."""
    def read(get=fetch, today: date | None = None) -> Period:
        best, page, pages = None, 1, 1
        while page <= pages:
            data = json.loads(get(EES_DATA_SETS.format(publication=EES_PUBLICATIONS[key], page=page))[1])
            pages = data.get("paging", {}).get("totalPages", 1)
            for item in data.get("results", []):
                latest = item.get("latestVersion") or {}
                end = (latest.get("timePeriods") or {}).get("end", "")
                m = re.fullmatch(r"(\d{4})/\d{2}", end)
                if m and "School" in (latest.get("geographicLevels") or []):
                    year = academic_year(int(m[1]))
                    best = year if best is None or year.ordinal > best.ordinal else best
            page += 1
        if best is None:
            raise LookupError(f"no school-level data set in DfE publication {EES_PUBLICATIONS[key]}")
        return best
    return read


def publisher_ofsted(get=fetch, today: date | None = None) -> Period:
    """GOV.UK's Ofsted monthly management information: the newest 'year to date published by <day> <month> <year>'."""
    data = json.loads(get(OFSTED_PAGE)[1])
    titles = [item.get("title", "") for item in data["details"].get("attachments", [])]
    found = [m.groups() for m in (re.search(r"year to date published by \d{1,2} ([A-Za-z]+)\s+(\d{4})", t)
                                  for t in titles) if m]
    if not found:
        raise LookupError("no 'year to date published by' file on the Ofsted management information page")
    return max((month_named(*item) for item in found), key=lambda p: p.ordinal)


def publisher_police(get=fetch, today: date | None = None) -> Period:
    """data.police.uk's crime-last-updated: the newest month of street-level crime."""
    m = re.fullmatch(r"(\d{4})-(\d{2})-\d{2}", json.loads(get(POLICE_LAST_UPDATED)[1])["date"])
    return month(int(m[1]), int(m[2]))


def publisher_ofcom(get=fetch, today: date | None = None) -> Period:
    """The newest Connected Nations report whose page answers 200 (this year's and last year's spring and annual)."""
    today = today or date.today()
    for year in (today.year, today.year - 1):
        for kind, slug in reversed(OFCOM_REPORTS):
            if get(OFCOM_PAGE + slug.format(year=year))[0] == 200:
                return ofcom_report(year, kind)
    raise LookupError("no Connected Nations report page for this year or last")


@dataclass(frozen=True)
class Source:
    key: str
    name: str
    unit: str          # what one period is
    ours: object       # member ids -> Period | None
    publisher: object  # (get, today) -> Period
    load: str          # what loads a newer period


SOURCES = (
    Source("hpi", "UK House Price Index (HM Land Registry, ONS)", "month",
           _months(r"src-hmlr-uk-hpi-(\d{4})-(\d{2})(?:-.*)?"), publisher_hpi, "etl.py run --step prices.hpi"),
    Source("price-paid", "HM Land Registry Price Paid", "month",
           _months(r"src-hmlr-pp-(?:complete|sales)-(\d{4})-(\d{2})(?:-.*)?"), publisher_price_paid,
           "etl.py refresh prices (ETL_PRICE_END, AE_PPM_END; RELEASE-CHECKLIST.md 'Monthly Price Paid refresh')"),
    Source("pipr", "ONS Price Index of Private Rents", "month", ours_pipr, publisher_pipr,
           "etl.py run --step prices.rents --step prices.rent-trend (new workbook URL in area_analytics/rents.py)"),
    Source("ks2", "DfE key stage 2, school level", "academic year",
           _years(r"src-dfe-(?:cscp-ks2|ks2-schools)-(\d{4})-\d{2}(?:-.*)?"), publisher_school_level("ks2"),
           "no loader for an EES-only KS2 year yet (etl_ks4_schools.py is the pattern)"),
    Source("ks4", "DfE key stage 4, school level", "academic year",
           _years(r"src-dfe-(?:cscp-ks4|ks4-schools)-(\d{4})-\d{2}(?:-.*)?"), publisher_school_level("ks4"),
           "etl.py run --step schools.ks4-schools"),
    Source("ks5", "DfE 16 to 18 results, school level", "academic year",
           _years(r"src-dfe-(?:cscp-ks5|ks5-schools)-(\d{4})-\d{2}(?:-.*)?"), publisher_school_level("ks5"),
           "no loader for an EES-only 16-18 year yet (etl_ks4_schools.py is the pattern)"),
    Source("ofsted", "Ofsted state-funded schools management information", "month",
           _months(r"src-ofsted-mi-ytd-(\d{4})-(\d{2})-\d{2}"), publisher_ofsted,
           "add the file to etl_ofsted_history.SOURCES, then etl.py run --step schools.ofsted"),
    Source("police", "police.uk street-level crime", "month",
           _months(r"src-police-uk-crime-12m-\d{4}-\d{2}-(\d{4})-(\d{2})(?:-.*)?"), publisher_police,
           "ETL_CRIME_END=<month> etl.py run --step crime.window --step crime.release"),
    Source("ofcom", "Ofcom Connected Nations", "report", ours_ofcom, publisher_ofcom,
           "new report URLs in etl_home.py and etl_mobile.py, then etl.py run --step civic.broadband --step civic.mobile"),
)
BY_KEY = {source.key: source for source in SOURCES}


@dataclass
class Row:
    key: str
    name: str
    ours: str | None
    publisher: str | None
    lag: int | None
    unit: str
    status: str        # current | behind | stale | unknown
    detail: str
    load: str


def assess(source: Source, ids, max_lag: int = 1, get=fetch, today: date | None = None) -> Row:
    ours = source.ours(ids)
    try:
        latest, detail = source.publisher(get, today), ""
    except Exception as error:  # noqa: BLE001 - one unreadable publisher is reported, the rest go on
        latest, detail = None, f"publisher not read: {type(error).__name__}: {error}"
    if ours is None:
        detail = detail or "the active release holds no source of this kind"
    lag = None if ours is None or latest is None else max(0, latest.ordinal - ours.ordinal)
    status = "unknown" if lag is None else "current" if lag == 0 else "behind" if lag <= max_lag else "stale"
    if lag:
        detail = f"{lag} {source.unit}{'s' if lag > 1 else ''} behind the publisher"
    return Row(source.key, source.name, ours and ours.label, latest and latest.label, lag, source.unit, status,
               detail, source.load)


def report(ids, keys=(), max_lag: int = 1, strict: bool = False, get=fetch,
           today: date | None = None) -> tuple[list[Row], bool]:
    """(one row per source, whether the run fails)."""
    rows = [assess(BY_KEY[key], ids, max_lag, get, today) for key in (keys or BY_KEY)]
    failed = any(row.status == "stale" or (strict and row.status == "unknown") for row in rows)
    return rows, failed


ACTIVE_MEMBERS_SQL = """SELECT source_release_id FROM product_release_member
WHERE release_id = (SELECT release_id FROM active_product_release) ORDER BY 1"""


def active_members(url: str) -> list[str]:
    import psycopg

    with psycopg.connect(url) as conn:
        conn.read_only = True
        return [row[0] for row in conn.execute(ACTIVE_MEMBERS_SQL)]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("database_url", nargs="?", help="the database whose active release is checked")
    parser.add_argument("--members", help="read the active release's member ids from this file ('-' = stdin)")
    parser.add_argument("--only", nargs="+", choices=sorted(BY_KEY), default=[], help="sources to check")
    parser.add_argument("--max-lag", type=int, default=1, help="periods behind that still pass (default 1)")
    parser.add_argument("--strict", action="store_true", help="an unknown source fails too")
    parser.add_argument("--json", help="write the rows here as JSON")
    args = parser.parse_args(argv)
    if bool(args.database_url) == bool(args.members):
        parser.error("give a database URL or --members, not both")
    if args.members:
        text = sys.stdin.read() if args.members == "-" else open(args.members).read()
        ids = [line.strip() for line in text.splitlines() if line.strip().startswith("src-")]
    else:
        ids = active_members(args.database_url)
    rows, failed = report(ids, args.only, args.max_lag, args.strict)
    for row in rows:
        print(f"{row.status.upper():8} {row.key:11} ours {row.ours or '-':12} publisher {row.publisher or '-':12} "
              f"{row.detail}" + (f"; load: {row.load}" if row.lag else ""))
    if args.json:
        with open(args.json, "w") as handle:
            json.dump({"maxLag": args.max_lag, "failed": failed, "rows": [asdict(row) for row in rows]}, handle,
                      indent=2)
    print(f"freshness: {sum(r.status == 'current' for r in rows)} current, {sum(r.status == 'behind' for r in rows)} "
          f"behind, {sum(r.status == 'stale' for r in rows)} stale, {sum(r.status == 'unknown' for r in rows)} unknown"
          f" (max lag {args.max_lag}){'; FAIL' if failed else ''}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
