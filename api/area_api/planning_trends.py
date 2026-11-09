"""Home works and refusals (migration 140): householder planning decisions per area and year, the area's rate of
home works per 1,000 homes and its refusal share over the last three full years, the comparison beside each and the
area card's two lines, written here so the site and assistants say the same thing. Migration 143 adds the approval
rate by kind of works (London, from the datahub) and the Renovation score with its three parts.

LADs: MHCLG PS2 (every English council). London LSOAs and MSOAs: the GLA Planning London Datahub, counted into areas
by site centroid; a year the borough's datahub feed holds under 70% of its PS2 count is shown as missing, and a
neighbourhood without enough decisions reads its MSOA's or council's figure (as the map does). Counts only: no
application, address or applicant is stored.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from . import envelope, evidence, schools

SCHEMA_VERSION = "area-planning-trends.v1"
WORKS_METRIC = "planning-home-works"
REFUSAL_METRIC = "planning-refusal-rate"
WINDOW_YEARS = 3
MIN_WORKS = 10      # decisions in the window for an area's own home-works rate (as migration 140)
MIN_REFUSALS = 30   # for its own refusal share
MIN_HOMES = 50
COMPLETE_SHARE = 0.7
FIRST_YEAR = 2019   # the datahub's first full year; PS2 bars start here too, so every chart reads the same
RENOVATION_METRIC = "planning-renovation"
MIN_KIND = 20       # decisions of a kind in the window for an area's own approval rate; else its MSOA's, borough's
# Kinds of works (migration 143, deploy/tools/etl_planning_trends.py WORKS_KINDS), in the card's order.
KINDS = (
    ("loft", "Loft & roof"), ("rear", "Rear extension"), ("side", "Side extension"), ("basement", "Basement"),
    ("outbuilding", "Outbuilding"), ("front", "Front & porch"), ("windows", "Windows & doors"),
)
# The Renovation score's weights (migration 143): approval, land free of controls, few listed buildings.
WEIGHTS = (0.6, 0.3, 0.1)
CAVEATS = [
    "Householder applications only (extensions, lofts, alterations to a house), counted in the year the council "
    "decided them; withdrawn and undetermined applications are left out.",
    "Home works per 1,000 homes on the VOA valuation list. An area with under 10 decisions shows its MSOA's or "
    "council's rate; a refusal share needs 30.",
    "London neighbourhoods from the Planning London Datahub by site centroid; a year a borough's feed holds under 70% "
    "of what it reported to MHCLG is left out. Elsewhere the council's own PS2 count.",
    "Kinds of works (London only) are read from each application's description by keywords; one naming several "
    "works counts under each, and Windows & doors is an application for those alone. An area with under 20 "
    "decisions of a kind shows its MSOA's or borough's rate.",
    "Renovation, 0-100: 60% the share of householder applications granted, 30% the share of land outside "
    "conservation areas and householder Article 4 directions, 10% few listed buildings (per 100 homes). A score, "
    "not a forecast for one home.",
]

AREA_SQL = """-- evidence:planning-trends-area
SELECT g.id, g.kind::text AS kind, g.name, p.id AS parent_id, p.kind::text AS parent_kind, p.parent_id AS grandparent_id,
       r.region_code, r.region_name
FROM area_geography g
LEFT JOIN area_geography p ON p.id = g.parent_id
LEFT JOIN area_region r ON r.area_id = g.id
WHERE g.id = %s"""

ROWS_SQL = """-- evidence:planning-trends-rows
SELECT t.geography_id, t.year, t.decided, t.refused, t.quarters, t.source, t.datahub_share, t.source_release_id,
       g.name
FROM area_planning_year t JOIN area_geography g ON g.id = t.geography_id
WHERE t.geography_id = ANY(%s) ORDER BY t.year"""

HOMES_SQL = """-- evidence:planning-trends-homes
SELECT geography_id, total FROM area_build_period WHERE geography_id = ANY(%s)"""

WINDOW_SQL = """-- evidence:planning-trends-window
SELECT d.definition->>'freshness' AS last_year FROM metric_definition d WHERE d.id = 'planning-home-works'"""

REGION_SQL = """-- evidence:planning-trends-region
WITH w AS (
    SELECT p.geography_id, sum(p.decided) AS decided, sum(p.refused) AS refused, sum(p.quarters) / 4.0 AS span
    FROM area_planning_year p JOIN area_region r ON r.area_id = p.geography_id
    WHERE p.source = 'ps2' AND p.year BETWEEN %s AND %s AND r.region_code = %s
    GROUP BY p.geography_id
)
SELECT sum(w.decided) AS decided, sum(w.refused) AS refused, sum(h.total * w.span) AS home_years
FROM w JOIN area_build_period h ON h.geography_id = w.geography_id"""

KINDS_SQL = """-- evidence:planning-trends-kinds
SELECT geography_id, kind, year, decided, refused, source_release_id
FROM area_planning_kind_year WHERE geography_id = ANY(%s)"""

# London's approval by kind over the window: the boroughs' sums in the years their feed is complete.
REGION_KINDS_SQL = """-- evidence:planning-trends-region-kinds
SELECT k.kind, sum(k.decided) AS decided, sum(k.refused) AS refused
FROM area_planning_kind_year k
JOIN area_geography g ON g.id = k.geography_id AND g.kind = 'lad'
JOIN area_planning_year p ON p.geography_id = k.geography_id AND p.year = k.year AND p.source = 'ps2'
WHERE k.year BETWEEN %s AND %s AND p.datahub_share >= 0.7
GROUP BY k.kind"""

RESTRICTION_SQL = """-- evidence:planning-trends-restriction
SELECT r.area_m2, r.conservation_m2, r.article4_m2, r.restricted_m2,
       r.listed_grade_i + r.listed_grade_ii_star + r.listed_grade_ii AS listed,
       r.article4_release_id, r.listed_release_id, r.conservation_release_id
FROM area_restriction r WHERE r.geography_id = %s"""

RENOVATION_SQL = """-- evidence:planning-trends-renovation
SELECT v.value, v.region_percentile FROM metric_value v
WHERE v.metric_id = 'planning-renovation' AND v.geography_id = %s ORDER BY v.period DESC LIMIT 1"""

SOURCES_SQL = """-- evidence:planning-trends-sources
SELECT s.id, s.source_url, s.licence, s.attribution FROM source_release s WHERE s.id = ANY(%s) ORDER BY s.id"""


def works_rate(decided: int, years: float, homes: int | None) -> float | None:
    """Decisions a year per 1,000 homes, one decimal; None without enough homes or years."""
    if not homes or homes < MIN_HOMES or years <= 0:
        return None
    return round(decided / years / homes * 1000, 1)


def refusal_share(refused: int, decided: int) -> float | None:
    return round(100 * refused / decided, 1) if decided else None


def works_line(rate: float, compare: str | None, compare_rate: float | None, where: str | None = None) -> str:
    """"9.4 a year per 1,000 homes · London 7.0"; `where` names the area a fallback figure is from."""
    words = f"{rate:.1f} a year per 1,000 homes" + (f" in {where}" if where else "")
    return f"{words} · {compare} {compare_rate:.1f}" if compare and compare_rate is not None else words


def refusal_line(share: float, decided: int, compare: str | None, compare_share: float | None,
                 where: str | None = None) -> str:
    """"21% of 112 · Islington 10%", or "12% of 123 in Barnet 001 · Barnet 16%" for a fallback."""
    words = f"{round(share)}% of {decided:,}" + (f" in {where}" if where else "")
    return f"{words} · {compare} {round(compare_share)}%" if compare and compare_share is not None else words


def kind_line(approval: float, decided: int, where: str | None = None) -> str:
    """"78% approved · 112 decided", or "… in Islington 012" for a fallback."""
    return f"{round(approval)}% approved · {decided:,} decided" + (f" in {where}" if where else "")


def renovation_score(approval: float, restricted: float, listed_per_100: float) -> int:
    """0-100, higher is easier: the weighted parts as migration 143 (each 0-100)."""
    free, few_listed = 100 - restricted, 100 - min(100.0, listed_per_100)
    return round(WEIGHTS[0] * approval + WEIGHTS[1] * free + WEIGHTS[2] * few_listed)


def renovation_line(score: int, approval: float, restricted: float, listed: int) -> str:
    """"68/100 · 84% approved · 41% conservation or Article 4 · 12 listed"."""
    return (f"{score}/100 · {round(approval)}% approved · {round(restricted)}% conservation or Article 4 · "
            f"{listed:,} listed")


def _optional(connection: Any, sql: str, params: tuple) -> list:
    """Rows of a read from a later migration (143), [] when its table is not there yet; a savepoint keeps the
    failure from poisoning the transaction."""
    try:
        savepoint = getattr(connection, "transaction", None)
        if savepoint is not None:
            with savepoint():
                return list(connection.execute(sql, params))
        return list(connection.execute(sql, params))
    except Exception:  # noqa: BLE001 - not migrated yet is a normal state
        return []


def _kinds(connection: Any, levels: list[str], years: set[int], names: Mapping[str, str], area_id: str,
           window: tuple[int, int]) -> list[dict]:
    """Approval by kind of works over the usable years: each kind from the first level with MIN_KIND decisions,
    London's beside it."""
    rows = [row for row in _optional(connection, KINDS_SQL, (levels,)) if row.get("year") in years]
    london = {row["kind"]: round(100 * (int(row["decided"]) - int(row["refused"])) / int(row["decided"]), 1)
              for row in _optional(connection, REGION_KINDS_SQL, window)
              if row.get("kind") and row.get("decided")}
    sums: dict[tuple[str, str], list[int]] = {}
    for row in rows:
        into = sums.setdefault((row["geography_id"], row["kind"]), [0, 0])
        into[0] += row["decided"]
        into[1] += row["refused"]
    out = []
    for kind, label in KINDS:
        for level in levels:
            decided, refused = sums.get((level, kind), (0, 0))
            if decided >= MIN_KIND:
                approval = round(100 * (decided - refused) / decided, 1)
                fallback = level != area_id
                out.append({"kind": kind, "label": label, "approval": approval, "decided": decided,
                            "granted": decided - refused, "carrierId": level,
                            "quality": "fallback" if fallback else "observed",
                            "where": names.get(level) if fallback else None,
                            "compare": {"label": "London", "value": london.get(kind)},
                            "line": kind_line(approval, decided, names.get(level) if fallback else None)})
                break
    return out


def _renovation(connection: Any, area_id: str, refusals: Mapping[str, Any] | None,
                homes: int | None) -> tuple[dict | None, list[str]]:
    """The Renovation block and its releases: the score from the refusal share, the area's own restricted land and
    listed buildings; None without all three."""
    restriction = next(iter(_optional(connection, RESTRICTION_SQL, (area_id,))), None)
    if not refusals or not restriction or not homes or homes < MIN_HOMES or not restriction.get("area_m2"):
        return None, []
    area = float(restriction["area_m2"])
    approval = 100 - float(refusals["value"])
    restricted = 100 * float(restriction["restricted_m2"]) / area
    listed = int(restriction["listed"])
    score = renovation_score(approval, restricted, 100 * listed / homes)
    stored = next(iter(_optional(connection, RENOVATION_SQL, (area_id,))), None)
    releases = [restriction[key] for key in ("conservation_release_id", "article4_release_id", "listed_release_id")
                if restriction.get(key)]
    return {
        "value": score, "regionPercentile": stored["region_percentile"] if stored else None,
        "approval": round(approval, 1), "restrictedShare": round(restricted / 100, 3),
        "conservationShare": round(float(restriction["conservation_m2"]) / area, 3),
        "article4Share": round(float(restriction["article4_m2"]) / area, 3),
        "listed": listed, "homes": homes, "decided": refusals["decided"], "quality": refusals["quality"],
        "carrierId": refusals["carrierId"],
        "line": renovation_line(score, approval, restricted, listed),
    }, releases


def _level(rows: list[Mapping[str, Any]], years: set[int]) -> dict:
    """Decided and refused over the given years; years spanned by the quarters reported (a council's) or counted."""
    window = [row for row in rows if row["year"] in years]
    return {"decided": sum(row["decided"] for row in window), "refused": sum(row["refused"] for row in window),
            "years": sum(row["quarters"] for row in window) / 4}


def planning_trends_value(connection: Any, area_id: str) -> dict | None:
    """The planning-trends block for one area, or None when migration 140 is not applied or nothing is loaded.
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
    area = next(iter(connection.execute(AREA_SQL, (area_id,))), None)
    window = next(iter(connection.execute(WINDOW_SQL)), None)
    if not area or not window or not window["last_year"]:
        return None
    last = int(window["last_year"])
    first = last - WINDOW_YEARS + 1
    kind = area["kind"]
    msoa_id = area["parent_id"] if kind == "lsoa" else area_id if kind == "msoa" else None
    lad_id = area_id if kind == "lad" else area["parent_id"] if kind == "msoa" else area["grandparent_id"]
    chain = [area_id] + [level for level in (msoa_id, lad_id) if level and level != area_id]
    rows = list(connection.execute(ROWS_SQL, (chain,)))
    by_area: dict[str, list[Mapping[str, Any]]] = {}
    for row in rows:
        by_area.setdefault(row["geography_id"], []).append(row)
    lad_rows = [row for row in by_area.get(lad_id or "", []) if row["source"] == "ps2"]
    if not lad_rows:
        return None
    homes = {row["geography_id"]: row["total"] for row in connection.execute(HOMES_SQL, (chain,))}
    lad_name = lad_rows[0]["name"]
    share = {row["year"]: row["datahub_share"] for row in lad_rows}
    window = set(range(first, last + 1))
    # The borough-years the datahub covers; with two or more, a London neighbourhood uses them alone (as the map).
    usable = {year for year in window if (share.get(year) or 0) >= COMPLETE_SHARE}
    datahub = kind != "lad" and len(usable) >= 2 and any(row["source"] == "pld" for row in by_area.get(msoa_id or "", []))

    # The area's own level first, then its MSOA, then its council: the first with enough decisions.
    levels = list(dict.fromkeys(level for level in (area_id, msoa_id) if level and datahub)) + [lad_id]
    works = refusals = None
    for level in levels:
        figures = _level(by_area.get(level, []), window if level == lad_id else usable)
        years = figures["years"] if level == lad_id else len(usable)
        if works is None and figures["decided"] >= MIN_WORKS:
            rate = works_rate(figures["decided"], years, homes.get(level))
            if rate is not None:
                works = {"value": rate, "decided": figures["decided"], "carrierId": level,
                         "quality": "observed" if level == area_id else "fallback"}
        if refusals is None and figures["decided"] >= MIN_REFUSALS:
            refusals = {"value": refusal_share(figures["refused"], figures["decided"]), "decided": figures["decided"],
                        "carrierId": level, "quality": "observed" if level == area_id else "fallback"}

    # The bars: the area's own counts by year (its council's outside the datahub), None where the feed is short.
    own = {row["year"]: row for row in by_area.get(area_id if datahub else lad_id, [])}
    bars = []
    for year in range(FIRST_YEAR, last + 1):
        row = own.get(year)
        complete = not datahub or (share.get(year) or 0) >= COMPLETE_SHARE
        bars.append({"year": year, "decided": (row["decided"] if row else 0) if complete else None,
                     "refused": (row["refused"] if row else 0) if complete else None,
                     "quarters": row["quarters"] if row else 4})

    # Beside each figure: the council for a neighbourhood's refusals, the region for home works and a council.
    region = next(iter(connection.execute(REGION_SQL, (first, last, area["region_code"]))), None) \
        if area["region_code"] else None
    region_rate = round(float(region["decided"]) / float(region["home_years"]) * 1000, 1) \
        if region and region["decided"] and region["home_years"] else None
    region_share = refusal_share(int(region["refused"]), int(region["decided"])) if region and region["decided"] else None
    region_label = area["region_name"]
    lad_figures = _level(lad_rows, window)
    refusal_compare = (lad_name, refusal_share(lad_figures["refused"], lad_figures["decided"])) \
        if kind != "lad" and refusals and refusals["carrierId"] != lad_id else (region_label, region_share)
    names = {row["geography_id"]: row["name"] for row in rows}
    if works:
        works["compare"] = {"label": region_label, "value": region_rate}
        works["line"] = works_line(works["value"], region_label, region_rate,
                                   names.get(works["carrierId"]) if works["quality"] == "fallback" else None)
    if refusals:
        refusals["compare"] = {"label": refusal_compare[0], "value": refusal_compare[1]}
        refusals["line"] = refusal_line(refusals["value"], refusals["decided"], *refusal_compare,
                                        names.get(refusals["carrierId"]) if refusals["quality"] == "fallback" else None)

    # By kind of works: London neighbourhoods and boroughs the datahub covers, over the usable years.
    kind_levels = list(dict.fromkeys(level for level in (area_id, msoa_id, lad_id) if level))
    kinds = _kinds(connection, kind_levels, usable, names, area_id, (first, last)) \
        if len(usable) >= 2 and (datahub or (kind == "lad" and area["region_code"] == "E12000007")) else None
    renovation, restriction_releases = _renovation(connection, area_id, refusals, homes.get(area_id))

    # Planning releases first (the evidence rows cite the first), then the conservation, Article 4 and listed ones.
    planning = sorted({row["source_release_id"] for row in rows})
    releases = planning + sorted(set(restriction_releases) - set(planning))
    return {
        "geographyId": area_id,
        "window": {"first": first, "last": last},
        "source": "datahub" if datahub else "ps2",
        "homeWorks": works,
        "refusals": refusals,
        "kinds": kinds,
        "renovation": renovation,
        "years": bars,
        "sourceVersions": releases,
    }


CONTROL_MIN_ZOOM = 10
CONTROL_READY_SQL = """-- evidence:planning-control-tiles-ready
SELECT to_regproc('public.planning_control_tile') IS NOT NULL AS t"""
CONTROL_TILE_SQL = """-- evidence:planning-control-tile
SELECT planning_control_tile(%s, %s, %s) AS tile"""


def planning_control_tile(reader: evidence.EvidenceReader, z: int, x: int, y: int,
                          cancel: Callable[[], bool] | None = None) -> bytes:
    """Conservation areas and householder Article 4 directions as outlines with their names (migration 143), drawn
    over the Renovation layer; empty below zoom 10 and before the migration."""
    evidence._check_cancelled(cancel)
    if not 0 <= z <= 22 or not 0 <= x < 2 ** z or not 0 <= y < 2 ** z:
        raise evidence.MalformedQuery(f"tile out of range: {z}/{x}/{y}")
    if z < CONTROL_MIN_ZOOM:
        return b""
    with reader._connect() as connection:
        evidence._active_release(connection, cancel)
        if not list(connection.execute(CONTROL_READY_SQL))[0]["t"]:
            return b""
        rows = list(connection.execute(CONTROL_TILE_SQL, (z, x, y)))
        return bytes(rows[0]["tile"] or b"") if rows else b""


def area_planning_trends(reader: evidence.EvidenceReader, area_id: str,
                         cancel: Callable[[], bool] | None = None) -> dict:
    """area-planning-trends.v1 for one LSOA, MSOA or LAD; value is null before the decisions are loaded."""
    evidence._check_cancelled(cancel)
    if not schools.AREA_PATTERN.match(area_id or ""):
        raise evidence.MalformedQuery(f"invalid area id: {area_id}")
    with reader._connect() as connection:
        release_id = evidence._active_release(connection, cancel)
        if not list(connection.execute(schools.AREA_EXISTS_SQL, (area_id,))):
            raise evidence.AreaNotFound(f"unknown area: {area_id}")
        value = planning_trends_value(connection, area_id)
        sources: list[Mapping[str, Any]] = [
            {"release": row["id"], "sourceUrl": row["source_url"], "licence": row["licence"],
             "attribution": row["attribution"]}
            for row in connection.execute(SOURCES_SQL, (value["sourceVersions"],))] if value else []
    rows = []
    for metric_id, key in ((WORKS_METRIC, "homeWorks"), (REFUSAL_METRIC, "refusals"), (RENOVATION_METRIC, "renovation")):
        figure = value[key] if value else None
        if figure:
            rows.append({"kind": "metric-observation", "geographyId": area_id, "metricId": metric_id,
                         "period": str(value["window"]["last"]), "value": figure["value"], "quality": figure["quality"],
                         "sampleCount": figure["decided"], "carrierGeographyId": figure["carrierId"],
                         "sourceVersion": value["sourceVersions"][0]})
    observed = any(row["quality"] == "observed" for row in rows)
    confidence = "high" if observed else "medium" if rows else "none"
    return envelope.wrap(value, schema_version=SCHEMA_VERSION, release_id=release_id, confidence=confidence,
                         evidence=rows, sources=sources, caveats=CAVEATS)
