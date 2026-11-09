"""When an area's homes were built (migration 139): homes in six eras, the era most were built in and its share,
and the area card's line ("Mostly Georgian & Victorian (before 1900) · 62%"), written here so the site and
assistants say the same thing.

VOA Council Tax: stock of properties (CTSOP4.1) per LSOA; MSOAs and LADs are sums of their LSOAs. Counts of homes
on the valuation list, never one home's build period (a home's own EPC age band waits on CLOSE_KNIT_EPC_PER_HOME).
VOA has one class before 1900, so Georgian and Victorian homes are never told apart.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from . import envelope, evidence, schools

SCHEMA_VERSION = "area-build-age.v1"
METRIC_ID = "build-age"
# (id, name, years, column), oldest first; the map metric's value is the position + 1.
ERAS = (
    ("victorian", "Georgian & Victorian", "before 1900", "pre_1900"),
    ("edwardian", "Edwardian", "1900–1918", "from_1900"),
    ("interwar", "Interwar", "1919–1939", "from_1919"),
    ("postwar", "Postwar", "1945–1972", "from_1945"),
    ("late-20th", "Late 20th century", "1973–1999", "from_1973"),
    ("modern", "Modern", "2000 onwards", "from_2000"),
)
MIN_HOMES = 50  # fewer homes of known period than this: no era (as the map metric)
MOSTLY = 0.5    # the largest era's share from which an area reads "Mostly", else "Mixed"
CAVEATS = [
    "Homes on the VOA valuation list at 31 March 2025 by the build period VOA records, rounded by VOA to the "
    "nearest 10; shares are of homes with a known period.",
    "One class for every home built before 1900: Georgian and Victorian homes are not told apart.",
    "A rebuilt or converted home can carry its later period.",
]

PERIODS_SQL = """-- evidence:build-age-periods
SELECT t.* FROM area_build_period t WHERE t.geography_id = %s"""

SOURCES_SQL = """-- evidence:build-age-sources
SELECT s.id, s.source_url, s.licence, s.attribution FROM source_release s WHERE s.id = ANY(%s) ORDER BY s.id"""


def card_line(name: str, years: str, share: float) -> str:
    """"Mostly Interwar (1919–1939) · 62%", or "Mixed, most Interwar (1919–1939) · 38%" under half."""
    lead = "Mostly" if share >= MOSTLY else "Mixed, most"
    return f"{lead} {name} ({years}) · {round(share * 100)}%"


def build_age_value(connection: Any, area_id: str) -> dict | None:
    """The build-age block for one area, or None when migration 139 is not applied or nothing is loaded.
    A savepoint keeps a missing table from poisoning the caller's transaction."""
    try:
        savepoint = getattr(connection, "transaction", None)
        if savepoint is not None:
            with savepoint():
                return _value(connection, area_id)
        return _value(connection, area_id)
    except Exception:  # noqa: BLE001 - an unloaded layer is a normal state, not an error
        return None


def _value(connection: Any, area_id: str) -> dict | None:
    rows = list(connection.execute(PERIODS_SQL, (area_id,)))
    if not rows or not rows[0]["total"]:
        return None
    row = rows[0]
    counts = [int(row[era[3]]) for era in ERAS]
    dated = sum(counts)
    eras = [{"id": era_id, "label": name, "years": years, "homes": homes,
             "share": round(homes / dated, 4) if dated else None}
            for (era_id, name, years, _), homes in zip(ERAS, counts)]
    dominant = None
    if dated >= MIN_HOMES:
        top = counts.index(max(counts))  # a tie names the older era, as the map does
        share = counts[top] / dated
        dominant = {"id": ERAS[top][0], "label": ERAS[top][1], "years": ERAS[top][2], "era": top + 1,
                    "share": round(share, 4), "mostly": share >= MOSTLY}
    return {
        "geographyId": area_id,
        "period": str(row["period"])[:7],
        "homes": int(row["total"]),
        "datedHomes": dated,
        "unknownHomes": int(row["unknown"]),
        "eras": eras,
        "dominant": dominant,
        "line": card_line(dominant["label"], dominant["years"], dominant["share"]) if dominant else None,
        "sourceVersions": [row["source_release_id"]],
    }


def area_build_age(reader: evidence.EvidenceReader, area_id: str, cancel: Callable[[], bool] | None = None) -> dict:
    """area-build-age.v1 for one LSOA, MSOA or LAD; value is null before the build periods are loaded."""
    evidence._check_cancelled(cancel)
    if not schools.AREA_PATTERN.match(area_id or ""):
        raise evidence.MalformedQuery(f"invalid area id: {area_id}")
    with reader._connect() as connection:
        release_id = evidence._active_release(connection, cancel)
        if not list(connection.execute(schools.AREA_EXISTS_SQL, (area_id,))):
            raise evidence.AreaNotFound(f"unknown area: {area_id}")
        value = build_age_value(connection, area_id)
        sources: list[Mapping[str, Any]] = [
            {"release": row["id"], "sourceUrl": row["source_url"], "licence": row["licence"],
             "attribution": row["attribution"]}
            for row in connection.execute(SOURCES_SQL, (value["sourceVersions"],))] if value else []
    observed = value is not None and value["dominant"] is not None
    rows = [{"kind": "metric-observation", "geographyId": area_id, "metricId": METRIC_ID, "period": value["period"],
             "value": value["dominant"]["era"] if observed else None,
             "quality": "observed" if observed else "suppressed", "sampleCount": value["datedHomes"],
             "sourceVersion": value["sourceVersions"][0]}] if value else []
    return envelope.wrap(value, schema_version=SCHEMA_VERSION, release_id=release_id,
                         confidence="high" if observed else "none", evidence=rows, sources=sources, caveats=CAVEATS)
