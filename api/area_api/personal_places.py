"""The household's own places as match evidence: one `place:<id>` row per LSOA and place.

A place is a pinned point (work, a gym, a particular school, friends) or the nearest of a kind
(any park, cafe, supermarket...). Minutes are estimates until the route planner lands: the
straight line from the area's representative point stretched by a detour factor, at a walking or
cycling speed; transit adds the walk to the area's nearest station and a wait to a fast in-vehicle
leg. Every row is `fallback` quality from ESTIMATE_RELEASE, so nothing reads as a timetable.
`matching._place_component` turns minutes into utility exactly as it does for a commute leg.

Routed rows are `observed`; a National Rail-only area takes the quicker of its routed minutes and a rail estimate
(`basis: rail-estimate`), and estimate rows say `basis: straight-line`, so a must applied to one reads unverified.
A pinned point's row also carries `fact` (commute.area_fact, round 3): the number get_commute leads with, `modelled`
with a range for routed minutes, `estimate` otherwise; `nationalRailMixed` marks a station that also runs trains.
Nearest places are measured on a grid in Python (nearest_grid) from the matching points, once per release for every
area the deployment covers; release_build's tier 0 stores the plain kinds and top-N school rules.
"""
from __future__ import annotations

import logging
import math
import re
import threading
from typing import Any, Callable, Iterable, Mapping

from . import answer_cache, nearest_grid
from .scope import Scope, current as current_scope

logger = logging.getLogger(__name__)

ESTIMATE_RELEASE = "estimate-straight-line-v1"
DETOUR = 1.3
# Car: a typical London weekday-morning road speed (DfT congestion statistics), no parking or charges.
SPEED_KMH = {"walk": 4.8, "cycle": 15.0, "car": 20.0}
TRANSIT_KMH = 30.0
TRANSIT_WAIT_MINUTES = 5.0
TRANSIT_DETOUR = 1.25
DEFAULT_STATION_WALK = 15.0  # an area with no station within 20 minutes' walk
# The quickest any door-to-door trip covers straight-line distance (intercity rail between stops): an area
# the hub's matrix does not hold (outside the routed network) is out only when even this misses the target.
FASTEST_KMH = 200.0
# Long trips (Eastbourne to Clapham Junction read 200+ minutes by the urban speed, ~85 by train): the first
# 15 km of the route run at the urban speed, the rest of the straight line at a main-line speed (rail and trunk roads
# run nearly straight), and a trip over 40 km changes once.
URBAN_ROUTE_KM = 15.0
LONG_KMH = {"transit": 75.0, "car": 60.0}
LONG_INTERCHANGE_KM = 40.0
LONG_INTERCHANGE_MINUTES = 10.0
# National Rail-only areas (no TfL service within ~15 min walk): the router misses the train, so a must is judged on
# a labelled rail estimate instead (B1): the walk to the station, a wait and a 40 km/h average along the line.
RAIL_KMH = 40.0
# A nearest place is looked for this far: beyond it a kind of place is "none near", not a long walk.
NEAREST_MAX_METRES = 60_000.0

CATEGORY_KINDS = {
    "cafe": ("cafe",), "supermarket": ("supermarket",), "convenience": ("convenience",), "gp": ("gp",),
    "pharmacy": ("pharmacy",), "pub": ("pub", "bar"), "restaurant": ("restaurant",),
    "gym": ("gym",), "pool": ("pool",), "sports_club": ("sports-club", "sports-centre"),
}
# A sport some kinds of place stand for whatever their sport tag says: a public pool is swimming.
SPORT_KINDS = {"swimming": ("pool",)}
# "Near a park": a park, common or nature reserve of at least 2 ha (m6/m7: a 0.3 ha shrubbery or a cricket
# club's ground is green space, not the park a household means).
PARK_KINDS = ("park", "common", "nature-reserve")
PARK_MIN_HECTARES = 2.0
# What release_build's tier 0 stores per release: every plain kind of place, and the top-N school rules people ask for.
PRECOMPUTED_CATEGORIES = (*CATEGORY_KINDS, "park", "step_free_station")
PRECOMPUTED_TOPS = (10, 20, 50, 100)
CATEGORY_LABEL = {"supermarket": "supermarket", "convenience": "corner shop", "cafe": "café", "gp": "GP",
                  "pharmacy": "pharmacy", "pub": "pub", "restaurant": "restaurant", "gym": "gym", "pool": "pool",
                  "sports_club": "sports club", "step_free_station": "step-free station"}
# What people say -> how OSM spells it (brand or name prefix). Anything else matches its own words.
BRAND_PATTERNS = {
    "m&s": ("m&s%", "marks%spencer%"), "marks and spencer": ("m&s%", "marks%spencer%"),
    "marks & spencer": ("m&s%", "marks%spencer%"), "waitrose": ("waitrose%", "little waitrose%"),
    "sainsbury's": ("sainsbury%",), "sainsburys": ("sainsbury%",), "tesco": ("tesco%",), "lidl": ("lidl%",),
    "aldi": ("aldi%",), "co-op": ("co-op%", "coop%", "the co-operative%"), "whole foods": ("whole foods%",),
    "puregym": ("puregym%", "pure gym%"), "pure gym": ("puregym%", "pure gym%"), "the gym group": ("the gym%",), "virgin active": ("virgin active%",),
    "david lloyd": ("david lloyd%",), "better": ("better%",), "nuffield health": ("nuffield%",),
    "third space": ("third space%",), "gymbox": ("gymbox%",),
}
# A kind's unified-table category for a brand's nearest (place, migration 034): OSM misses some branches the table has
# from Overture (round 3: PureGym London Seven Sisters).
UNIFIED_BRAND_CATEGORIES = {"supermarket": "supermarket", "gym": "fitness_centre"}
# Kind gp holds foot, teeth, physio, osteo, optician and aesthetics clinics by name (round 3: "Bognor Podiatry Clinic"
# as E01031453's GP); a "Medical & Dental Centre" is still a practice.
GP_WRONG_NAMES = "podiat|chiropod|dental|physio|osteo|optic|aesthetic"
GP_PRACTICE_NAMES = "medical (centre|&|and)"
# London-wide school rankings: the published share reaching the standard, latest year with a value.
MIN_SCHOOL_COHORT = 30  # a handful of pupils at 100% is not a top school
SCHOOL_MEASURES = {"secondary": "Grade 5+ in English and maths (%)",
                   "primary": "Expected standard in reading, writing and maths (%)"}
# The rule's optional rankBy "progress8" (secondaries): Progress 8 from the KS4 final tables, latest year.
PROGRESS8_MEASURE = "Progress 8"

# Where an area's places are measured from: its home-weighted point (area_home_point, migration 147: the mean of its
# homes) where it has one, else a point inside its shape. ST_PointOnSurface alone can sit at the far end of an area
# from its homes (m11: Tottenham Green West read 11.8 min to PureGym Seven Sisters, its homes ~10).
AREA_POINT_SQL = ("coalesce((SELECT h.location FROM area_home_point h WHERE h.geography_id = g.id), "
                  "ST_PointOnSurface(g.geometry))")
AREA_POINTS_SQL = f"""-- evidence:place-area-points
SELECT g.id AS geography_id, g.name, g.parent_id, ST_X({AREA_POINT_SQL}) AS lon, ST_Y({AREA_POINT_SQL}) AS lat,
  (SELECT min(w.median_minutes) FROM lsoa_station_walk w
   JOIN product_release_member member ON member.source_release_id = w.source_release_id
   WHERE member.release_id = (SELECT release_id FROM active_product_release)
     AND w.geography_id = g.id) AS station_walk
FROM area_geography g
WHERE g.kind = 'lsoa'"""


def closed_sql(alias: str) -> str:
    """True when a place's OSM tags (`alias`.tags) say it is closed: disused, abandoned, opening_hours=closed, a
    disused:/abandoned:/was: lifecycle prefix on its main tag, or an end_date already past (round 2: the loader drops
    disused=yes only)."""
    lifecycle = ", ".join(f"'{state}:{key}'" for state in ("disused", "abandoned", "was")
                          for key in ("leisure", "shop", "amenity", "healthcare"))
    return (f"coalesce({alias}.tags->>'disused' = 'yes' OR {alias}.tags->>'abandoned' = 'yes' "
            f"OR {alias}.tags->>'opening_hours' = 'closed' OR {alias}.tags ?| array[{lifecycle}] "
            f"OR {alias}.tags->>'end_date' <= to_char(current_date, 'YYYY-MM-DD'), false)")


def nhs_closed_sql(place_id: str) -> str:
    """True when the place (its unified id, an SQL expression) is in place_closed (migration 147): a surgery the NHS
    ODS lists as closed."""
    return f"EXISTS (SELECT 1 FROM place_closed c WHERE c.place_id = {place_id})"


def venue_facts(length: str | None) -> dict:
    """What the data says about a venue (a pool, a club, a sports centre): its pool length when OSM's `length` tag
    gives one (facilitiesVerified true), else facilitiesVerified false; never whether it is open."""
    match = re.match(r"\s*(\d+(?:\.\d+)?)\s*(m|metres?)?\s*$", length or "")
    if match is None:
        return {"facilitiesVerified": False, "poolLengthM": None}
    return {"facilitiesVerified": True, "poolLengthM": float(match[1]) if "." in match[1] else int(match[1])}


def wrong_gp_name(name: str | None) -> bool:
    """True when a kind-gp place's name says it is another clinic, as wrong_kind_sql reads it."""
    text = (name or "").lower()
    return bool(re.search(GP_WRONG_NAMES, text)) and not re.search(GP_PRACTICE_NAMES, text)


def wrong_kind_sql(alias: str) -> str:
    """True when a place_amenity row (`alias`) is not the kind it is filed under: a podiatry clinic as a GP."""
    name = f"lower(coalesce({alias}.name, ''))"
    return f"({alias}.kind = 'gp' AND {name} ~ '{GP_WRONG_NAMES}' AND {name} !~ '{GP_PRACTICE_NAMES}')"


# The places of a kind (and brand, and sport) once, by the kind and brand btree (place_amenity_kind_brand_idx); the
# nearest per area is measured in Python (nearest_grid). One KNN subquery per area walked the whole index with a
# brand or sport filter and timed out across England (B2). `closed` reads the place's raw OSM tags (place_poi, same id).
AMENITY_POINTS_SQL = """-- evidence:place-amenity-points
SELECT a.id, ST_X(a.location) AS lon, ST_Y(a.location) AS lat,
  (""" + closed_sql("t") + " OR " + nhs_closed_sql("'osm:' || a.id") + """) AS closed
FROM place_amenity a
LEFT JOIN place_poi t ON t.id = a.id
WHERE a.kind = ANY(%(kinds)s) AND NOT """ + wrong_kind_sql("a") + """
  AND (%(brands)s::text[] IS NULL OR lower(coalesce(a.brand, '')) LIKE ANY(%(brands)s)
       OR lower(coalesce(a.name, '')) LIKE ANY(%(brands)s))
  AND (%(sport)s::text IS NULL OR lower(coalesce(a.sport, '')) LIKE '%%' || %(sport)s || '%%'
       OR a.kind = ANY(%(sport_kinds)s))"""

# A supermarket brand also from the unified place table (migration 034; round 2 m11: OSM tags Angel's M&S as a
# department store). Below 0.6 a place rests on one weak source (custom_criteria.MIN_CONFIDENCE); a brand's
# bank or Travel Money counter is not a shop.
UNIFIED_TABLE_SQL = """-- evidence:place-unified-table
SELECT to_regclass('public.place') IS NOT NULL AS t"""


def unified_supermarket_sql(alias: str, category: str = "'supermarket'") -> str:
    """The unified table's open supermarkets (`alias` is the place table), or open places of another `category` (an SQL
    expression), for a brand's nearest."""
    return (f"{alias}.category = {category} AND {alias}.confidence >= 0.6\n"
            f"  AND lower(coalesce({alias}.name, '')) NOT LIKE '%%travel money%%'\n"
            f"  AND coalesce({alias}.tags->>'amenity', '') NOT IN ('bank', 'bureau_de_change')\n"
            f"  AND NOT {closed_sql(alias)} AND NOT {nhs_closed_sql(f'{alias}.id')}")


UNIFIED_BRAND_POINTS_SQL = """-- evidence:place-unified-brand-points
SELECT p.id, ST_X(p.location) AS lon, ST_Y(p.location) AS lat
FROM place p
WHERE """ + unified_supermarket_sql("p", "%(category)s") + """
  AND (lower(coalesce(p.tags->>'brand', '')) LIKE ANY(%(brands)s) OR lower(coalesce(p.name, '')) LIKE ANY(%(brands)s))"""

# Step-free stations (place_station.step_free, migration 028: TfL lift access, DLR, trams).
STEP_FREE_POINTS_SQL = """-- evidence:place-step-free-points
SELECT s.id, ST_X(s.location) AS lon, ST_Y(s.location) AS lat FROM place_station s WHERE s.step_free"""

# Each school's region: "top N" ranks the schools of the area's own region. school.region_code (migration 110,
# kept by a trigger) is point_rank_region(location); calling the function per row takes minutes across England.
SCHOOL_OBSERVATIONS_SQL = """-- evidence:place-school-observations
SELECT urn, attributes->'observations' AS observations, region_code
FROM school WHERE phase = %s"""

# The top schools' points (at most 9 regions x N): the nearest per area is measured in Python (nearest_grid).
SCHOOL_LOCATIONS_SQL = """-- evidence:place-school-locations
SELECT urn, ST_X(location) AS lon, ST_Y(location) AS lat FROM school WHERE urn = ANY(%s) AND location IS NOT NULL"""

# A filtered set can hold every school in London: the three nearest by the index (planar), then exact metres.
NEAREST_SCHOOL_SET_SQL = """-- evidence:place-nearest-school-set
WITH area AS (SELECT g.id, """ + AREA_POINT_SQL + """ AS point FROM area_geography g WHERE g.kind = 'lsoa'{scope})
SELECT area.id AS geography_id,
  (SELECT min(ST_Distance(near.location::geography, area.point::geography))
   FROM (SELECT s.location FROM school s WHERE s.urn = ANY(%s) AND s.location IS NOT NULL
         ORDER BY s.location <-> area.point LIMIT 3) near) AS metres
FROM area"""

# Parks keep polygon distances (the edge of the park, not its middle), in SQL.
NEAREST_PARK_SQL = """-- evidence:place-nearest-park
WITH area AS (SELECT g.id, (""" + AREA_POINT_SQL + """)::geography AS point
              FROM area_geography g WHERE g.kind = 'lsoa'{scope})
SELECT area.id AS geography_id,
  (SELECT ST_Distance(p.geometry::geography, area.point) FROM place_park p
   WHERE p.kind = ANY(%(kinds)s) AND p.area_hectares >= %(hectares)s
   ORDER BY p.geometry::geography <-> area.point LIMIT 1) AS metres
FROM area"""

# A cold nearest-place load runs once per release and worker, then _CACHE serves it. Across England it outgrew the
# 20 s request timeout (pool default; ~16 s parks, ~45 s pools on prod), so it never finished and never cached.
COLD_LOAD_TIMEOUT = "120s"

_CACHE: dict[tuple, Any] = {}
_LOCK = threading.Lock()


def clear_cache() -> None:
    with _LOCK:
        _CACHE.clear()


_LOADING: dict[tuple, threading.Lock] = {}


def _cold_load(connection: Any) -> None:
    """SET LOCAL the cold-load timeout for the rest of this transaction (only a cache miss gets here)."""
    connection.execute(f"SET LOCAL statement_timeout = '{COLD_LOAD_TIMEOUT}'")


def _cached(key: tuple, load: Callable[[], Any]) -> Any:
    """`load()` once per key: concurrent callers of a cold key wait for the one load instead of each running it
    (a cold England-wide load took ~7 s; several at once only queued on the database). A failed load keeps nothing."""
    with _LOCK:
        if key in _CACHE:
            return _CACHE[key]
        gate = _LOADING.setdefault(key, threading.Lock())
    with gate:
        with _LOCK:
            if key in _CACHE:
                return _CACHE[key]
        try:
            value = load()
        except BaseException:
            with _LOCK:
                _LOADING.pop(key, None)
            raise
        with _LOCK:
            _CACHE[key] = value
            _LOADING.pop(key, None)
        return value


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    rad = math.pi / 180
    d_lat = (lat2 - lat1) * rad
    d_lon = (lon2 - lon1) * rad
    a = math.sin(d_lat / 2) ** 2 + math.cos(lat1 * rad) * math.cos(lat2 * rad) * math.sin(d_lon / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def _ride_minutes(km: float, detour: float, urban_kmh: float, long_kmh: float) -> float:
    """Minutes on board for a straight line: the first URBAN_ROUTE_KM of the route (the line stretched by `detour`)
    at the urban speed, the rest of the straight line at the long-distance one."""
    urban_km = URBAN_ROUTE_KM / detour
    return (min(km, urban_km) * detour / urban_kmh + max(km - urban_km, 0.0) / long_kmh) * 60


def estimate_minutes(km: float, mode: str, station_walk: float | None = None) -> float:
    """Door-to-door minutes for a straight-line distance (an estimate, not a route). Up to 12 km (London's trips)
    transit is the urban formula; beyond it the long-distance speed takes over, plus a change beyond 40 km."""
    if mode == "car":
        return _ride_minutes(km, DETOUR, SPEED_KMH["car"], LONG_KMH["car"])
    if mode in SPEED_KMH:
        return km * DETOUR / SPEED_KMH[mode] * 60
    walk_out = station_walk if station_walk is not None else DEFAULT_STATION_WALK
    transit = (walk_out + TRANSIT_WAIT_MINUTES + _ride_minutes(km, TRANSIT_DETOUR, TRANSIT_KMH, LONG_KMH["transit"])
               + (LONG_INTERCHANGE_MINUTES if km > LONG_INTERCHANGE_KM else 0.0))
    # Short hops are walked: never slower than walking the whole way.
    return min(transit, km * DETOUR / SPEED_KMH["walk"] * 60)


def rail_estimate_minutes(km: float, station_walk: float | None = None) -> float:
    """A National Rail trip's door-to-door minutes for a straight line (B1, the router has no National Rail): the
    walk to the station, a wait and the line at RAIL_KMH; never slower than the long-distance transit estimate."""
    walk_out = station_walk if station_walk is not None else DEFAULT_STATION_WALK
    rail = walk_out + TRANSIT_WAIT_MINUTES + km * TRANSIT_DETOUR / RAIL_KMH * 60
    return min(rail, estimate_minutes(km, "transit", station_walk))


def transit_breakdown(km: float, station_walk: float | None = None) -> dict[str, float | None]:
    """What estimate_minutes' transit figure is made of: the walk to the station, the wait, the ride and the minutes
    allowed for a change on a trip over LONG_INTERCHANGE_KM. A straight line cannot know how many changes the trip
    has, so `changes` is null (round 3 row 3: "0 changes" was read as a direct train); a short hop estimate_minutes
    walks the whole way is all walk, with no change."""
    walk_out = station_walk if station_walk is not None else DEFAULT_STATION_WALK
    parts = {"walkToStation": walk_out, "wait": TRANSIT_WAIT_MINUTES,
             "onBoard": _ride_minutes(km, TRANSIT_DETOUR, TRANSIT_KMH, LONG_KMH["transit"])}
    if km > LONG_INTERCHANGE_KM:
        parts["change"] = LONG_INTERCHANGE_MINUTES
    walked = estimate_minutes(km, "walk")
    if walked < sum(parts.values()):
        return {"walkToStation": round(walked, 1), "wait": 0.0, "onBoard": 0.0, "changes": 0}
    return {**{key: round(value, 1) for key, value in parts.items()}, "changes": None}


def rail_breakdown(km: float, station_walk: float | None = None) -> dict[str, float | None]:
    """What rail_estimate_minutes is made of: the walk, the wait and the line at RAIL_KMH (changes unknown: null), or
    the transit estimate's parts when that one is quicker."""
    walk_out = station_walk if station_walk is not None else DEFAULT_STATION_WALK
    parts = {"walkToStation": walk_out, "wait": TRANSIT_WAIT_MINUTES, "onBoard": km * TRANSIT_DETOUR / RAIL_KMH * 60}
    if sum(parts.values()) > estimate_minutes(km, "transit", station_walk):
        return transit_breakdown(km, station_walk)
    return {**{key: round(value, 1) for key, value in parts.items()}, "changes": None}


# The quick end of a straight-line estimate's range (round 2 M5): a fast train, the walk to the nearest National Rail
# station, a wait and the line stretched by FAST_RAIL_DETOUR at FAST_RAIL_KMH, with no change.
FAST_RAIL_KMH = 80.0
FAST_RAIL_DETOUR = 1.2


def fast_rail_minutes(km: float, walk_to_station: float) -> float:
    return walk_to_station + TRANSIT_WAIT_MINUTES + km * FAST_RAIL_DETOUR / FAST_RAIL_KMH * 60


def _stored(connection: Any, release_id: str | None, key: tuple, load: Callable[[], Any]) -> Any:
    """`load()` kept in release_artifact for the release (built by release_build's tier 0 before a deploy's API
    starts), so a fresh worker reads it instead of running it; sent as built, so it survives deploys (the key's
    version names the format)."""
    from . import release_store

    if not release_id:
        return load()
    return release_store.cached(connection, release_id, key, load, payload=True)


def _admitted(connection: Any, rows: list[dict], served: Scope | None) -> list[dict]:
    """The rows of the areas inside `served`, by the area -> region map, when it is narrower than the deployment's
    scope (England's regions asked for); the rows as they are otherwise."""
    base = current_scope()
    if served is None or served.regions is None or served.regions == base.regions:
        return rows
    from . import regions

    region_map = regions.area_regions_on(connection)
    return [row for row in rows if served.admits(region_map, row["geography_id"])]


def area_points(connection: Any, release_id: str | None, served: Scope | None = None) -> list[dict]:
    """The point row (AREA_POINTS_SQL) of every LSOA the deployment covers (London, or England with
    CLOSE_KNIT_ENGLAND), or of the scope's LSOAs only: read once per release (stored, tier 0) and cut here."""
    base = current_scope()
    rows = _cached((release_id, "area-points", base.id), lambda: _stored(
        connection, release_id, ("place-area-points-v2", base.id),
        lambda: [dict(row) for row in connection.execute(base.rows(AREA_POINTS_SQL))]))
    return _admitted(connection, rows, served)


def area_point(connection: Any, release_id: str | None, area_id: str) -> Mapping[str, Any] | None:
    """One LSOA's point row (the cached area points), or None when the area is unknown."""
    rows = area_points(connection, release_id)
    return next((row for row in rows if row["geography_id"] == area_id), None)


def place_rows(connection: Any, release_id: str, places: Iterable[Mapping[str, Any]],
               scope: Scope | None = None) -> list[dict]:
    """`place:<id>` evidence rows for every LSOA in the scope (London with CLOSE_KNIT_ENGLAND off),
    one per place: routed through a commute hub when the routing release has one near the place (observed),
    otherwise a straight-line estimate. A place whose query hits the statement timeout gets no rows (logged), never a
    raw database error: find_areas reports it as not scored."""
    places = list(places)
    if not places:
        return []
    scope = scope or current_scope()
    rows = []
    for place in places:
        try:
            rows += _savepoint(connection, lambda place=place: _place_rows(connection, release_id, place, scope))
        except Exception as error:  # noqa: BLE001 - only a timeout is swallowed; anything else is raised
            if not timed_out(error):
                raise
            logger.warning("place-rows code=timeout place=%s target=%s", place.get("id"), place["target"].get("kind"))
            answer_cache.spoil()
    return rows


def timed_out(error: BaseException) -> bool:
    """A statement cancelled by statement_timeout (psycopg QueryCanceled, SQLSTATE 57014)."""
    return getattr(error, "sqlstate", None) == "57014" or type(error).__name__ == "QueryCanceled"


def _savepoint(connection: Any, run: Callable[[], Any]) -> Any:
    """`run()` inside a savepoint when the connection has them, so a cancelled statement leaves the request's
    transaction usable for the other places."""
    transaction = getattr(connection, "transaction", None)
    if transaction is None:
        return run()
    with transaction():
        return run()


def _place_rows(connection: Any, release_id: str, place: Mapping[str, Any], scope: Scope) -> list[dict]:
    from . import commute, live_tfl  # commute builds on this module; imported here to keep the import one-way

    target = place["target"]
    if target["kind"] == "any-of":
        return _best_of_rows(connection, release_id, place, scope)
    if target["kind"] == "flight":
        from . import flights
        return flights.place_rows(connection, release_id, place, scope)
    areas = area_points(connection, release_id, scope)
    factor_id = f"place:{place['id']}"
    network = commute.active_network(connection) if target["kind"] == "point" else None
    routed = commute.routed_minutes(connection, network, place) if network else None
    day = live_tfl.journey_date() if target["kind"] == "point" else None
    if routed is not None:
        minutes, hub = routed
        rail_known = commute.reach.covers_rail(hub)
        nr_only = set() if rail_known else commute.national_rail_only(connection, network_id=network["id"])
        # Round 3 row 2: a station that also runs National Rail (Peckham Rye, Harringay) misses its trains too.
        nr_mixed = commute.national_rail_mixed(connection, network_id=network["id"]) \
            if place["mode"] == "transit" and not rail_known else {}
        stations = commute.stations_near(connection, network["id"])
        rows = []
        for area in areas:
            area_id = area["geography_id"]
            value = minutes.get(area_id)
            capped = area_id in minutes and value is None  # over the matrix cap: out of reach
            via = (hub.get("areaHubs") or {}).get(area_id, hub)  # the quickest hub for this area (best_hub)
            # `quality` is the scoring contract's (observed: routed); the fact says modelled, with its range.
            row = {"geography_id": area_id, "name": area["name"], "factor_id": factor_id, "utility": None,
                   "unit": "minutes", "carrier_geography_id": area_id, "quality": "observed",
                   "source_release_id": network["timetable_source_release_id"], "via_hub": via["id"]}
            if area_id not in minutes and not (area_id in nr_only and place["mode"] == "transit"):
                # Outside the routed network: the fastest the place could be, which counts only to rule it out.
                km = haversine_km(area["lat"], area["lon"], target["latitude"], target["longitude"])
                rows.append({"geography_id": area_id, "name": area["name"], "factor_id": factor_id, "utility": None,
                             "unit": "minutes", "carrier_geography_id": area_id, "lowerBound": True,
                             "raw_value": round(km / FASTEST_KMH * 60, 1), "quality": "fallback",
                             "source_release_id": ESTIMATE_RELEASE})
                continue
            row["fact"] = commute.area_fact(area, place, via, value, area_id in nr_only, stations.get(area_id, ()),
                                            day)
            if row["fact"] is not None:  # the decision layer reads its margin's route type off the row
                row["routeType"] = row["fact"]["routeType"]
            if area_id in nr_mixed:
                row["nationalRailMixed"] = True
            if area_id in nr_only and place["mode"] == "transit":
                # The router has no National Rail (B1): the area is judged on the quicker of its TfL minutes and a
                # labelled rail estimate, so a must applies to a number instead of skipping the area. Walk, cycle and
                # car minutes are routed as they are: the train is not one of them.
                row["nationalRailNotModelled"] = True
                rail = rail_estimate_minutes(haversine_km(area["lat"], area["lon"], target["latitude"],
                                                          target["longitude"]), area["station_walk"])
                if value is None or rail < value:
                    value = rail
                    row.update(quality="fallback", source_release_id=ESTIMATE_RELEASE, nationalRailEstimate=True,
                               basis="rail-estimate")
            if value is not None:
                rows.append({**row, "raw_value": round(value, 1)})
            elif capped:
                rows.append({**row, "raw_value": commute.MATRIX_CAP_MINUTES, "capped": True})
        return rows
    if target["kind"] == "point":
        minutes = {area["geography_id"]: estimate_minutes(
            haversine_km(area["lat"], area["lon"], target["latitude"], target["longitude"]),
            place["mode"], area["station_walk"]) for area in areas}
    else:
        metres = _nearest(connection, release_id, target, scope)
        # The nearest of a kind is a local trip: walked, cycled or driven, never a transit journey.
        mode = place["mode"] if place["mode"] in ("cycle", "car") else "walk"
        minutes = {area_id: estimate_minutes(value / 1000, mode)
                   for area_id, value in metres.items() if value is not None}
    rows = []
    for area in areas:
        value = minutes.get(area["geography_id"])
        if value is None:
            continue
        row = {"geography_id": area["geography_id"], "name": area["name"], "factor_id": factor_id,
               "raw_value": round(value, 1), "utility": None, "unit": "minutes",
               "carrier_geography_id": area["geography_id"], "quality": "fallback",
               "source_release_id": ESTIMATE_RELEASE, "basis": "straight-line"}
        if day is not None:  # a pinned point: the same fact get_commute leads with
            row["fact"] = commute.area_fact(area, place, None, None, False, (), day)
        rows.append(row)
    return rows


def estimated_minutes(connection: Any, release_id: str, area_id: str, place: Mapping[str, Any]) -> dict[str, float]:
    """A pinned point with no commute hub near it, from one LSOA in every mode: the straight-line estimate place_rows
    scores the match with (the same area point and station walk, rounded the same way), so an area's page says the
    minutes its My match row says. Empty when the area or the point is unknown."""
    target = place["target"]
    if target["kind"] != "point":
        return {}
    areas = area_points(connection, release_id)
    area = next((row for row in areas if row["geography_id"] == area_id), None)
    if area is None:
        return {}
    km = haversine_km(area["lat"], area["lon"], target["latitude"], target["longitude"])
    return {mode: round(estimate_minutes(km, mode, area["station_walk"]), 1) for mode in ("transit", "walk", "cycle", "car")}


def _best_of_rows(connection: Any, release_id: str, place: Mapping[str, Any],
                  scope: Scope | None = None) -> list[dict]:
    """Near any of two or three points: each point as a pinned place (routed where it can be), and
    per area the quickest of them, so "either office" scores the closer one."""
    best: dict[str, dict] = {}
    for latitude, longitude in place["target"]["points"]:
        point = {**place, "target": {"kind": "point", "latitude": latitude, "longitude": longitude}, "_anyOf": True}
        for row in place_rows(connection, release_id, [point], scope):
            current = best.get(row["geography_id"])
            if current is None or row["raw_value"] < current["raw_value"]:
                best[row["geography_id"]] = row
    return list(best.values())


def _brand_parts(brand: str) -> list[str]:
    """"Waitrose or M&S" and "Waitrose, M&S" are either brand (M9); a known name with "and" in it stays whole."""
    key = " ".join(brand.lower().split())
    if key in BRAND_PATTERNS:
        return [key]
    return [part for part in re.split(r"\s*,\s*|\s+or\s+", key) if part]


def brand_patterns(brand: str | None) -> list[str] | None:
    """LIKE patterns for a brand as people say it (BRAND_PATTERNS, else its own words as a prefix); several brands
    give the union of theirs."""
    if not brand:
        return None
    patterns: list[str] = []
    for part in _brand_parts(brand):
        for pattern in BRAND_PATTERNS.get(part, (part.replace("%", "") + "%",)):
            if pattern not in patterns:
                patterns.append(pattern)
    return patterns or None


def amenity_kinds(category: str, sport: str | None = None) -> tuple[str, ...]:
    """The place_amenity kinds a category stands for, plus those its sport always is (a pool for swimming)."""
    return CATEGORY_KINDS[category] + SPORT_KINDS.get((sport or "").lower(), ())


def sport_matches(kind: str | None, sport_tag: str | None, sport: str | None) -> bool:
    """A place of the sport asked for: its sport tag names it, or its kind always is it (a pool is swimming)."""
    if not sport:
        return True
    sport = sport.lower()
    return sport in (sport_tag or "").lower() or kind in SPORT_KINDS.get(sport, ())


def scoped(sql: str, scope: Scope) -> str:
    """A nearest-place query over the LSOAs of the scope only: the KNN runs per area."""
    return sql.replace("{scope}", scope.sql_filter("g.id"))


def _nearest(connection: Any, release_id: str, target: Mapping[str, Any],
             scope: Scope | None = None) -> dict[str, float | None]:
    """Metres from every LSOA the deployment covers (the scope's are among them) to the nearest place matching the
    target (a kind, a brand, a sport, a school rule); None when none is within NEAREST_MAX_METRES. Computed once for
    England (stored per release, tier 0 builds the plain kinds) and read for any scope."""
    scope = scope or current_scope()
    if target["kind"] == "school":
        return _nearest_school(connection, release_id, target["phase"], target["top"], target.get("rankBy", "results"),
                               scope, target.get("selective"), target.get("gender"))
    if target["kind"] == "school-filter":
        return nearest_filtered_school(connection, release_id, target["filter"], target.get("within"), scope)
    base = current_scope()
    category, brand, sport = target["category"], target.get("brand"), target.get("sport")
    brand_key, sport_key = " ".join((brand or "").lower().split()), (sport or "").lower()

    def load() -> dict[str, float | None]:
        if category == "park":
            _cold_load(connection)
            return {row["geography_id"]: row["metres"] for row in connection.execute(
                scoped(NEAREST_PARK_SQL, base), {"kinds": list(PARK_KINDS), "hectares": PARK_MIN_HECTARES})}
        if category == "step_free_station":
            points = [dict(row) for row in connection.execute(STEP_FREE_POINTS_SQL)]
        else:
            points = [dict(row) for row in connection.execute(AMENITY_POINTS_SQL, {
                "kinds": list(amenity_kinds(category, sport)), "brands": brand_patterns(brand),
                "sport": sport_key or None, "sport_kinds": list(SPORT_KINDS.get(sport_key, ()))})
                if not row.get("closed")]
            if category in UNIFIED_BRAND_CATEGORIES and brand and unified_place_table(connection):
                points += [dict(row) for row in connection.execute(UNIFIED_BRAND_POINTS_SQL, {
                    "brands": brand_patterns(brand), "category": UNIFIED_BRAND_CATEGORIES[category]})]
        return nearest_grid.nearest_by_area(area_points(connection, release_id, base), points, NEAREST_MAX_METRES)
    # v2 (round 2): closed places dropped and supermarket brands from the unified table too. v3 (round 4): no clinic as
    # a GP, gym brands from the unified table too. v4: from each area's home-weighted point, no surgery the NHS closed.
    return _cached((release_id, "nearest", category, brand_key, sport_key, base.id), lambda: _stored(
        connection, release_id, ("place-nearest-v4", category, brand_key, sport_key, base.id), load))


def unified_place_table(connection: Any) -> bool:
    """True when the unified place table (migration 034) is loaded; a connection that cannot say reads without it."""
    try:
        rows = list(_savepoint(connection, lambda: list(connection.execute(UNIFIED_TABLE_SQL))))
    except Exception:  # noqa: BLE001 - to_regclass never fails on Postgres: only a stand-in connection gets here
        return False
    return bool(rows and isinstance(rows[0], Mapping) and rows[0].get("t"))


def _ranked_schools(connection: Any, release_id: str, phase: str, rank_by: str) -> list[tuple[str, float, str | None]]:
    """(urn, value, region) for every state school of a phase with a published value, best first."""
    measure = PROGRESS8_MEASURE if rank_by == "progress8" else SCHOOL_MEASURES[phase]

    def load() -> list[tuple[str, float, str | None]]:
        ranked = []
        for row in connection.execute(SCHOOL_OBSERVATIONS_SQL, (phase,)):
            values = [(obs.get("academicYear") or "", obs.get("value")) for obs in (row["observations"] or [])
                      if obs.get("measure") == measure and not obs.get("suppressed") and isinstance(obs.get("value"), (int, float))
                      and (obs.get("cohortSize") or 0) >= MIN_SCHOOL_COHORT]
            if values:
                ranked.append((row["urn"], max(values)[1], row.get("region_code")))
        return sorted(ranked, key=lambda item: -item[1])
    return _cached((release_id, "school-rank", phase, rank_by), lambda: _stored(
        connection, release_id, ("place-school-rank-v1", phase, rank_by), load))


def top_schools(connection: Any, release_id: str, phase: str, rank_by: str = "results", region: str | None = None,
                selective: bool | None = None, gender: str | None = None) -> list[tuple[str, float]]:
    """State schools of a phase ranked by the published share reaching the standard (best first), or by Progress 8
    for secondaries when the rule asks for it: those of one region (London's for London), or all of them (also
    when no school carries a region yet). The rule's selective and gender keep the map's own set, so its top N are
    the best N of those schools."""
    ranked = _ranked_schools(connection, release_id, phase, rank_by)
    regional = region is not None and any(school_region for _, _, school_region in ranked)
    kept = [(urn, value) for urn, value, school_region in ranked if not regional or school_region == region]
    if selective is None and gender is None:
        return kept
    from . import school_filter

    fits = {point["urn"] for point in school_points(connection, release_id)
            if (selective is None or bool(point.get("selective")) is selective)
            and (gender is None or school_filter.point_gender(point) == gender)}
    return [item for item in kept if item[0] in fits]


def school_points(connection: Any, release_id: str) -> list[dict]:
    """The map's school points (school-points.v1) in the call's scope, read once per release: built into
    release_artifact (release_build), so a fresh API worker reads them (~0.1 s) instead of the ~2.5-7 s query that
    made every cold ranking wait."""
    from . import release_store, schools

    scope_id = current_scope().id
    return _cached((release_id, "school-points", scope_id), lambda: release_store.cached(
        connection, release_id, ("school-points", scope_id),
        lambda: schools.load_points(connection, release_id)["schools"]))


def filtered_schools(connection: Any, release_id: str, filter_text: str) -> list[str]:
    """URNs of the schools the Schools filter v2 keeps (school_filter.py), the same set the map shows."""
    from . import school_filter

    return school_filter.school_set(school_points(connection, release_id), filter_text)


def nearest_filtered_school(connection: Any, release_id: str, filter_text: str,
                            within: float | None = None,
                            scope: Scope | None = None) -> dict[str, float | None]:
    """Metres from every LSOA to the nearest school the filter keeps; None beyond `within` metres (when set), so
    an area with no such school that near has no value (no data, never a far school passed off as near)."""
    urns = filtered_schools(connection, release_id, filter_text)

    def load() -> dict[str, float | None]:
        if not urns:
            return {}
        _cold_load(connection)
        return {row["geography_id"]: row["metres"]
                for row in connection.execute(scoped(NEAREST_SCHOOL_SET_SQL, scope), (urns,))}
    scope = scope or current_scope()
    metres = _cached((release_id, "nearest-school-filter", filter_text, scope), load)
    if within is None:
        return metres
    return {area: value if value is not None and value <= within else None for area, value in metres.items()}


def _nearest_school(connection: Any, release_id: str, phase: str, top: int, rank_by: str = "results",
                    scope: Scope | None = None, selective: bool | None = None,
                    gender: str | None = None) -> dict[str, float | None]:
    """Metres from each LSOA the deployment covers to the nearest of its region's top N schools (London's for a London
    area), measured on a grid of those schools (A4: per-area KNN took seconds cold). Schools without a region (before
    migration 103) rank as one list for every area. Computed once (tier 0 stores N 10, 20, 50 and 100 per phase)."""
    base = current_scope()

    def load() -> dict[str, float | None]:
        from . import regions

        ranked = _ranked_schools(connection, release_id, phase, rank_by)
        known = sorted({region for _, _, region in ranked if region})
        areas = area_points(connection, release_id, base)
        if not known:
            groups: dict[str | None, list[dict]] = {None: areas}
        else:
            region_map = regions.area_regions_on(connection)
            groups = {region: [] for region in (base.regions or known) if region in known}
            for area in areas:
                members = groups.get(region_map.get(area["geography_id"]))
                if members is not None:
                    members.append(area)
        tops = {region: [urn for urn, _ in top_schools(connection, release_id, phase, rank_by, region, selective,
                                                       gender)[:top]]
                for region in groups}
        wanted = sorted({urn for urns in tops.values() for urn in urns})
        located = {row["urn"]: dict(row) for row in connection.execute(SCHOOL_LOCATIONS_SQL, (wanted,))} if wanted else {}
        metres: dict[str, float | None] = {}
        for region, members in groups.items():
            points = [located[urn] for urn in tops[region] if urn in located]
            metres.update(nearest_grid.nearest_by_area(members, points, NEAREST_MAX_METRES))
        return metres
    rule = (phase, top, rank_by, base.id) + ((selective, gender) if selective is not None or gender else ())
    return _cached((release_id, "nearest-school", *rule), lambda: _stored(
        connection, release_id, ("place-nearest-school-v2", *rule), load))
