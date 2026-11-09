"""Door-to-door commute minutes from the routing release (deploy/tools/etl_commute.py).

travel_time_matrix holds R5 minutes from every LSOA to each commute hub (weekday morning transit,
walking and cycling). A place pinned within HUB_SNAP_KM of a hub is reached through it: the hub's
minutes plus a walk from the hub to the place. Anything else stays a straight-line estimate
(personal_places). Lookups are cached per routing release, which only changes on activation.
One answer per area and place (commute_fact) is what find_areas scores and get_commute leads with; with
CLOSE_KNIT_LIVE_TFL on, get_commute and the short list check it with TfL's Journey Planner (live_tfl).
"""
from __future__ import annotations

import math
import threading
from typing import Any, Callable, Mapping
from urllib.parse import urlencode

from . import feature_flags, live_tfl, personal_places, reach, regions
from .scope import LONDON, current as current_scope

HUB_SNAP_KM = 1.5
MATRIX_MODES = ("transit", "walk", "cycle", "car")
# deploy/routing/r5/commute_r5.py MAX_MINUTES: pairs over it are stored unreachable (median null), not timed.
MATRIX_CAP_MINUTES = 120
AMENITY_RADIUS_M = 4000  # how far around the area a kind of place is looked for
NR_WALK_METRES = 1200  # ~15 min on foot, as gettingAround's walkMinutes (80 m a minute)
# The TfL timetable release models these modes; National Rail is not in it.
ROUTER_MODELLED_MODES = frozenset({"tube", "elizabeth-line", "dlr", "overground", "tram"})

ACTIVE_NETWORK_SQL = """-- evidence:commute-network
SELECT n.id, n.timetable_source_release_id
FROM route_network_release n
JOIN product_release_member member ON member.source_release_id = n.timetable_source_release_id
WHERE member.release_id = (SELECT release_id FROM active_product_release)
ORDER BY n.created_at DESC
LIMIT 1"""

HUBS_SQL = """-- evidence:commute-hubs
SELECT id, name, station_id, ST_Y(location) AS latitude, ST_X(location) AS longitude
FROM commute_hub WHERE network_release_id = %s ORDER BY id"""

HUB_MINUTES_SQL = """-- evidence:commute-hub-minutes
SELECT geography_id, median_minutes, p10_minutes, p90_minutes
FROM travel_time_matrix
WHERE network_release_id = %s AND destination_cell = %s AND mode = %s"""

ITINERARIES_SQL = """-- evidence:commute-itineraries
SELECT option, total_minutes, transfers, walking_minutes, legs, origin_geography_id
FROM commute_itinerary
WHERE network_release_id = %s AND hub_id = %s
  AND origin_geography_id = (SELECT parent_id FROM area_geography WHERE id = %s)
ORDER BY option"""

ROUTES_SQL = """-- evidence:commute-routes
SELECT mode, km, coordinates
FROM commute_route
WHERE network_release_id = %s AND hub_id = %s
  AND origin_geography_id = (SELECT parent_id FROM area_geography WHERE id = %s)"""

# Stations near each LSOA for the National Rail gap: areas whose stations within ~15 min
# walk are National Rail only get bus/TfL transit minutes that read slower than the railway.
NR_ONLY_SQL = """-- commute:national-rail-only
SELECT g.id AS geography_id, s.name, s.modes
FROM area_geography g
JOIN place_station s ON ST_DWithin(s.location::geography, ST_PointOnSurface(g.geometry)::geography, %s)
WHERE g.kind = 'lsoa'
ORDER BY g.id, ST_Distance(s.location::geography, ST_PointOnSurface(g.geometry)::geography)"""

# The nearest National Rail station to one area: the quick end of a straight-line estimate's range (round 2 M5).
NEAREST_RAIL_STATION_SQL = """-- commute:nearest-rail-station
WITH p AS (SELECT ST_PointOnSurface(geometry) AS g FROM area_geography WHERE id = %s)
SELECT s.name, ST_Distance(s.location::geography, p.g::geography) AS metres
FROM place_station s, p WHERE 'national-rail' = ANY(s.modes)
ORDER BY s.location <-> p.g LIMIT 1"""
WALK_METRES_PER_MINUTE = 80  # as gettingAround's walkMinutes

# Places of a kind around one area (the selected one): the nearest match by name, other brands, any of the kind.
# `closed` and `length` come from the place's raw OSM tags (place_poi, same id).
AREA_AMENITIES_SQL = """-- evidence:commute-area-amenities
WITH p AS (SELECT ST_PointOnSurface(geometry)::geography AS g FROM area_geography WHERE id = %s)
SELECT a.name, a.brand, a.sport, a.kind, ST_Distance(a.location::geography, p.g) AS metres,
  """ + personal_places.closed_sql("t") + """ AS closed, t.tags->>'length' AS length
FROM place_amenity a
CROSS JOIN p
LEFT JOIN place_poi t ON t.id = a.id
WHERE a.kind = ANY(%s) AND ST_DWithin(a.location::geography, p.g, %s)
  AND NOT """ + personal_places.wrong_kind_sql("a") + """
ORDER BY metres LIMIT 400"""
# Brand supermarkets and gyms around one area from the unified place table too (personal_places.UNIFIED_BRAND_POINTS_SQL's
# rules, UNIFIED_BRAND_CATEGORIES): a brand OSM files under another kind (Angel's M&S, a department store) or misses
# (PureGym London Seven Sisters) is still found by name. Parameters: area id, kind, radius, unified category.
AREA_UNIFIED_BRANDS_SQL = """-- evidence:commute-area-unified-brands
WITH p AS (SELECT ST_PointOnSurface(geometry)::geography AS g FROM area_geography WHERE id = %s)
SELECT q.name, q.tags->>'brand' AS brand, NULL AS sport, %s::text AS kind,
  ST_Distance(q.location::geography, p.g) AS metres, false AS closed, NULL AS length
FROM place q, p
WHERE ST_DWithin(q.location::geography, p.g, %s) AND """ + personal_places.unified_supermarket_sql("q", "%s") + """
ORDER BY metres LIMIT 200"""
# A venue's status and facilities are not in the data (round 2: Crystal Palace NSC's 50 m pool, closed since 2020).
VENUE_CATEGORIES = ("pool", "sports_club")
VENUE_CAVEAT = "status and pool length unknown, check with the operator"

AREA_SCHOOLS_SQL = """-- evidence:commute-area-schools
WITH p AS (SELECT ST_PointOnSurface(geometry) AS g FROM area_geography WHERE id = %s)
SELECT s.urn, s.name, ST_Distance(s.location::geography, p.g::geography) AS metres
FROM school s, p WHERE s.urn = ANY(%s) ORDER BY metres LIMIT 3"""

AREA_STEP_FREE_SQL = """-- evidence:commute-area-step-free
WITH p AS (SELECT ST_PointOnSurface(geometry)::geography AS g FROM area_geography WHERE id = %s)
SELECT s.name, ST_Distance(s.location::geography, p.g) AS metres
FROM place_station s, p WHERE s.step_free ORDER BY s.location::geography <-> p.g LIMIT 1"""

# The nearest park as My match scores it (personal_places.PARK_KINDS of at least PARK_MIN_HECTARES), and the nearest
# green space of any kind or size beside it (m6/m7).
AREA_PARK_SQL = """-- evidence:commute-area-park
WITH p AS (SELECT ST_PointOnSurface(geometry)::geography AS g FROM area_geography WHERE id = %s)
SELECT k.name, ST_Distance(k.geometry::geography, p.g) AS metres
FROM place_park k, p WHERE k.kind = ANY(%s) AND k.area_hectares >= %s
ORDER BY k.geometry::geography <-> p.g LIMIT 1"""

AREA_GREEN_SPACE_SQL = """-- evidence:commute-area-green-space
WITH p AS (SELECT ST_PointOnSurface(geometry)::geography AS g FROM area_geography WHERE id = %s)
SELECT k.name, ST_Distance(k.geometry::geography, p.g) AS metres
FROM place_park k, p ORDER BY k.geometry::geography <-> p.g LIMIT 1"""

# M2: an example route whose minutes are this far from the headline is not shown as the headline's journey.
ROUTE_GAP_MINUTES = 8
ROUTE_GAP_SHARE = 0.25

# Round 3 row 1: a routed minute is modelled, not a timetable answer. TfL's Journey Planner at 08:30 reads slower (no
# station access time, an uncalibrated median), so a modelled minute m is the range [m, m + margin of its route type].
# The margin is the 80th percentile of TfL minus modelled per route type (fit_margins), never under the start margin.
START_MARGIN = {"tube": 5, "overground": 10}
# PLAN.md row 1 (persona round 2, King's Cross at 08:30): (route type, modelled minutes, TfL Journey Planner minutes)
# for Old Street, Hoxton, Belsize Park and Stockwell. Re-fit with agents/golden_facts.json once it is recorded.
R2_JP_PAIRS = (("tube", 17, 26), ("overground", 19, 29), ("tube", 22, 33), ("tube", 24, 31))
COMMUTE_MARGIN = {
    "tube": 11, "overground": 10,  # max(START_MARGIN, fit_margins(R2_JP_PAIRS))
    "bus": 10,  # no golden pair yet: as the Overground
    # Estimates (no route): until the golden set has estimate pairs, a wide upper end.
    "rail-estimate": 15, "straight-line": 15,
    "area-matrix": reach.REACH_RANGE_MARGIN,
    # Street routes: the matrix range already spans the engines and the morning traffic.
    "walk": 0, "cycle": 0, "car": 0,
}
# Round 4 3e: the router approximates the Overground, Elizabeth line, DLR and tram by frequency and has no National Rail,
# so their routed minutes can read slower than TfL too (Highams Park East 47 vs 41, Greenwich & Deptford Creekside 32 vs
# 26): their range runs this far below. The six round-4 pairs in agents/golden_facts.json check it.
FREQ_LOW_MARGIN = 10
# The headline get_commute leads with: the range and "estimate" unless TfL measured it.
HEADLINE_BASIS = {"routed": "route model on TfL timetables", "street": "route model on streets",
                  "area-matrix": "route model between areas on TfL timetables",
                  "area-matrix-all": "route model between areas on published timetables",
                  "area-matrix-street": "route model between areas on streets",
                  "rail-estimate": "rail estimate; National Rail not modelled", "straight-line": "straight line"}
NR_ONLY_TRANSIT_LABEL = "bus/tube only; National Rail not modelled"
# Round 4 (tech-dev, m11): a walk or ride along a straight line is an estimate, never one exact figure. Streets stretch
# the line this many times (personal_places.DETOUR, 1.3, is the point): PureGym Seven Sisters read a "modelled" 12 min
# from 729 m, TfL walking ~10. A walk via the place's hub reaches down to walking straight there (Oval's PureGym read
# 54 min via a hub for ~1.1 km).
STREET_DETOUR_RANGE = (1.1, 1.6)
STREET_MODES = ("walk", "cycle")
ROUTED_SOURCE = "Close Knit route planner on TfL timetables (Powered by TfL Open Data)"
ALL_TRANSPORT_SOURCE = ("Close Knit route planner on published timetables (Powered by TfL Open Data; National Rail "
                        "timetables; Bus Open Data Service)")
STREET_SOURCE = "Close Knit street routes between area centres (OSRM on OpenStreetMap data, © OpenStreetMap contributors)"
ESTIMATE_SOURCE = "Close Knit straight-line estimate"


def fit_margins(pairs) -> dict[str, int]:
    """{route type: the 80th percentile (nearest rank) of TfL minus modelled minutes} over (route, modelled, tfl)."""
    gaps: dict[str, list[float]] = {}
    for route, modelled, measured in pairs:
        gaps.setdefault(route, []).append(measured - modelled)
    return {route: math.ceil(sorted(values)[math.ceil(0.8 * len(values)) - 1]) for route, values in gaps.items()}


def routed_range(value: int, kind: str, nr_mixed: bool, mode: str = "transit") -> list[int]:
    """A routed minute's range: up to its route type's margin, and FREQ_LOW_MARGIN below for transit on a
    frequency-approximated line (route type overground) or near a National Rail station."""
    low = value - FREQ_LOW_MARGIN if mode == "transit" and (kind == "overground" or nr_mixed) else value
    return [max(0, low), value + COMMUTE_MARGIN[kind]]


def street_range(minutes: float) -> list[int]:
    """[quick, slow] whole minutes of a straight-line walk or ride (personal_places.estimate_minutes, at DETOUR)
    when the streets stretch the line STREET_DETOUR_RANGE times."""
    return [whole_minutes(minutes * detour / personal_places.DETOUR) for detour in STREET_DETOUR_RANGE]


def street_estimate(minutes: float) -> dict:
    """A straight-line walk or ride's mode entry: whole minutes, the streets' range around them, marked estimate."""
    entry = mode_entry(minutes)
    low, high = street_range(minutes)
    return {**entry, "range": [min(low, entry["minutes"]), max(high, entry["minutes"])], "estimate": True}


def via_hub_range(value_range: list[int], origin: tuple[float, float] | None, target: Mapping[str, Any],
                  mode: str) -> list[int]:
    """A walk or ride routed via the place's hub: its low end no slower than going straight to the place (the hub can
    sit on the far side of it). Transit, car and an unknown origin keep their range."""
    if mode not in STREET_MODES or origin is None:
        return value_range
    km = personal_places.haversine_km(origin[0], origin[1], target["latitude"], target["longitude"])
    return [min(value_range[0], street_range(personal_places.estimate_minutes(km, mode))[0]), value_range[1]]


def headline_label(fact: Mapping[str, Any], mode: str) -> str:
    """"37-57 min, estimate (route model on TfL timetables)": a fact that is not measured, as a range."""
    low, high = fact["range"]
    minutes = f"{low}-{high}" if low != high else f"{fact['value']}"
    basis = "street" if fact["basis"] == "routed" and mode != "transit" else fact["basis"]
    return f"{minutes} min, estimate ({HEADLINE_BASIS[basis]})"


def route_type(stations) -> str:
    """The route type an area's transit minutes run on, from its stations within ~15 min walk: the tube, else the
    Overground, Elizabeth line, DLR or tram (frequency-approximated in the router), else a bus."""
    modes = {mode for station in stations for mode in station.get("modes") or ()}
    if "tube" in modes:
        return "tube"
    return "overground" if modes & ROUTER_MODELLED_MODES else "bus"

ALTERNATIVE_BRANDS = {"supermarket": ("M&S", "Waitrose", "Sainsbury's", "Tesco", "Lidl", "Aldi"),
                      "gym": ("PureGym", "The Gym Group", "Virgin Active", "Better")}

_CACHE: dict[tuple, Any] = {}
_LOCK = threading.Lock()


def clear_cache() -> None:
    with _LOCK:
        _CACHE.clear()


def _cached(key: tuple, load: Callable[[], Any]) -> Any:
    with _LOCK:
        if key in _CACHE:
            return _CACHE[key]
    value = load()
    with _LOCK:
        _CACHE[key] = value
    return value


def _optional(connection: Any, sql: str, params: tuple = ()) -> list[dict] | None:
    """Rows from a table a database may not have yet (routing is optional): None instead of an error.
    A savepoint, so the failure cannot poison the open transaction."""
    try:
        savepoint = getattr(connection, "transaction", None)
        if savepoint is not None:
            with savepoint():
                return [dict(row) for row in connection.execute(sql, params)]
        return [dict(row) for row in connection.execute(sql, params)]
    except Exception:  # noqa: BLE001 - a missing routing table is a normal state, not an error
        return None


def active_network(connection: Any) -> dict | None:
    """The routing release whose timetable is part of the active product release, if any."""
    rows = _optional(connection, ACTIVE_NETWORK_SQL)
    return rows[0] if rows else None


def national_rail_only(connection: Any, area_ids: set | None = None,
                       network_id: str | None = None) -> dict[str, list[str]]:
    """{area_id: [station names]} whose stations within ~15 min walk are National Rail only.

    The timetable router models TfL services only, so these areas' transit minutes are
    bus/TfL and read slower than the railway. The whole map is loaded once per routing
    release and filtered to `area_ids` here."""
    def load() -> dict[str, list[str]]:
        return {area_id: [station["name"] for station in stations]
                for area_id, stations in stations_near(connection, network_id).items()
                if stations and not any(set(station.get("modes") or ()) & ROUTER_MODELLED_MODES
                                        for station in stations)}
    whole = _cached((network_id, "nr-only"), load)
    if area_ids is None:
        return dict(whole)
    return {area_id: names for area_id, names in whole.items() if area_id in area_ids}


def national_rail_mixed(connection: Any, area_ids: set | None = None,
                        network_id: str | None = None) -> dict[str, list[str]]:
    """{area_id: [station names]} of the areas with TfL near them whose stations within ~15 min walk also run
    National Rail (Peckham Rye: Overground and Thameslink): their transit minutes miss the train too. Only the flag
    and caveat read this; the match model keeps national_rail_only."""
    def load() -> dict[str, list[str]]:
        only = national_rail_only(connection, network_id=network_id)
        return {area_id: [station["name"] for station in stations if "national-rail" in (station.get("modes") or ())]
                for area_id, stations in stations_near(connection, network_id).items()
                if area_id not in only and any("national-rail" in (station.get("modes") or ()) for station in stations)}
    whole = _cached((network_id, "nr-mixed"), load)
    if area_ids is None:
        return dict(whole)
    return {area_id: names for area_id, names in whole.items() if area_id in area_ids}


def stations_near(connection: Any, network_id: str | None) -> dict[str, list[dict]]:
    """{area_id: station rows within NR_WALK_METRES, nearest first}, loaded once per routing release."""
    def load() -> dict[str, list[dict]]:
        by_area: dict[str, list[dict]] = {}
        for row in _optional(connection, NR_ONLY_SQL, (NR_WALK_METRES,)) or []:
            by_area.setdefault(row["geography_id"], []).append(row)
        return by_area
    return _cached((network_id, "stations-near"), load)


def hubs(connection: Any, network_id: str) -> list[dict]:
    return _cached((network_id, "hubs"), lambda: [dict(row) for row in connection.execute(HUBS_SQL, (network_id,))])


def nearest_hub(hub_list: list[Mapping[str, Any]], latitude: float, longitude: float,
                within_km: float = HUB_SNAP_KM) -> tuple[dict, float] | None:
    best = None
    for hub in hub_list:
        km = personal_places.haversine_km(latitude, longitude, hub["latitude"], hub["longitude"])
        if best is None or km < best[1]:
            best = (dict(hub), km)
    return best if best and best[1] <= within_km else None


def hub_minutes(connection: Any, network_id: str, hub_id: str, mode: str) -> dict[str, dict]:
    def load() -> dict[str, dict]:
        return {row["geography_id"]: {"median": row["median_minutes"], "p10": row["p10_minutes"], "p90": row["p90_minutes"]}
                for row in connection.execute(HUB_MINUTES_SQL, (network_id, hub_id, mode))}
    return _cached((network_id, "minutes", hub_id, mode), load)


def place_snap_km(target: Mapping[str, Any]) -> float:
    """How far from a pinned point its hub may be: an airport (flights.airport_place) reaches further, to its station
    or terminal stop."""
    from . import flights

    return max(HUB_SNAP_KM, flights.AIRPORT_SNAP_KM) if target.get("_airport") else HUB_SNAP_KM


def place_last_leg(target: Mapping[str, Any], km: float, mode: str = "walk") -> float:
    """The last leg to a pinned point; none to an airport (its fixed time at the airport covers it)."""
    return 0.0 if target.get("_airport") else last_leg_minutes(km, mode)


def last_leg_minutes(km: float, mode: str = "walk") -> float:
    """The last stretch from the hub to the place: walked from the station, or ridden or driven on
    (a short urban hop at about cycling speed)."""
    return personal_places.estimate_minutes(km, "cycle" if mode in ("cycle", "car") else "walk")


def hub_options(connection: Any, network: Mapping[str, Any] | None, target: Mapping[str, Any],
                mode: str) -> list[tuple[dict, float, float, dict]]:
    """(hub, km, last leg, {area: minutes cell}) for every hub within the place's snap distance, nearest first."""
    if network is None:
        return []
    within = place_snap_km(target)
    found = [(dict(hub), personal_places.haversine_km(target["latitude"], target["longitude"], hub["latitude"],
                                                      hub["longitude"])) for hub in hubs(connection, network["id"])]
    return [(hub, km, place_last_leg(target, km, mode), hub_minutes(connection, network["id"], hub["id"], mode))
            for hub, km in sorted((pair for pair in found if pair[1] <= within), key=lambda pair: pair[1])]


def best_hub(options: list[tuple[dict, float, float, dict]], area_id: str) -> tuple[dict, float, float | None] | None:
    """(hub, km, minutes) of the hub an area reaches the place quickest through: its median plus the last leg, the
    smallest total of every hub within reach (East Village to Clifton St reads 48 via Liverpool Street, 49 via the
    nearer Shoreditch High Street). A hub over the matrix cap (minutes None) counts only when no hub is
    timed; None when no hub has a row for the area."""
    best = None
    for hub, km, extra, cells in options:
        cell = cells.get(area_id)
        if cell is None:
            continue
        total = None if cell["median"] is None else cell["median"] + extra
        if best is None or (total is not None and (best[2] is None or total < best[2])):
            best = (hub, km, total)
    return best


def area_hub(connection: Any, network: Mapping[str, Any] | None, target: Mapping[str, Any], mode: str,
             area_id: str) -> tuple[dict, float, float | None] | None:
    """The hub one area is routed through to a pinned point (best_hub, as routed_minutes picks it), else the nearest
    with no minutes; None with no hub within reach."""
    options = hub_options(connection, network, target, mode)
    if not options:
        return None
    return best_hub(options, area_id) or (options[0][0], options[0][1], None)


def routed_minutes(connection: Any, network: Mapping[str, Any], place: Mapping[str, Any]) -> tuple[dict[str, float], dict] | None:
    """Minutes from every LSOA to a pinned place: from the area matrix when reach.place_via takes the pin, else through
    the quickest hub within reach for each area (best_hub; None: over the cap), or None when it has no hub nearby.
    The hub returned is the nearest; `areaHubs` names the areas routed through another one."""
    target = place["target"]
    if target["kind"] != "point":
        return None
    via = reach.place_via(connection, network, place)
    if via is not None:
        return reach.minutes(via), via
    options = hub_options(connection, network, target, place["mode"])
    if not options:
        return None
    nearest, km, extra, _ = options[0]
    minutes, others = {}, {}
    for area in {area for *_, cells in options for area in cells}:
        hub, hub_km, total = best_hub(options, area)
        # None: over the matrix cap (stored unreachable), so the place is out of reach from that area.
        minutes[area] = total
        if hub["id"] != nearest["id"]:
            others[area] = {**hub, "lastLegMinutes": round(place_last_leg(target, hub_km, place["mode"]), 1),
                            "km": round(hub_km, 2)}
    return minutes, {**nearest, "lastLegMinutes": round(extra, 1), "km": round(km, 2),
                     **({"areaHubs": others} if others else {})}


def area_fact(area: Mapping[str, Any], place: Mapping[str, Any], hub: Mapping[str, Any] | None,
              routed: float | None, nr_only: bool, stations, day) -> dict | None:
    """The one door-to-door answer from an area's point row to a pinned place in the place's mode (round 3 row 4),
    as find_areas scores it (personal_places.place_rows) and get_commute leads with it: routed minutes through `hub`
    are modelled, with the range up to the route type's margin; a National Rail-only area's quicker rail estimate and
    a place with no hub are estimates. None when the hub has no minutes for the area (no row either)."""
    target = place["target"]
    mode = place["mode"]
    origin = (area["lat"], area["lon"])
    if hub is not None:
        destination = (hub["latitude"], hub["longitude"])
        if nr_only and mode == "transit":
            km = personal_places.haversine_km(*origin, target["latitude"], target["longitude"])
            rail = personal_places.rail_estimate_minutes(km, area["station_walk"])
            if routed is None or rail < routed:
                return _estimate_fact(rail, km, area, mode, "rail-estimate", destination, day)
        if routed is None:
            return None
        if hub.get("kind") == "area-matrix":
            return _matrix_fact(area, hub, day)
        kind = route_type(stations) if mode == "transit" else mode
        value = whole_minutes(routed)
        nr_mixed = any("national-rail" in (station.get("modes") or ()) for station in stations)
        # A walk or ride is checked to the place itself: the hub is only where the routing joins the streets.
        check = (target["latitude"], target["longitude"]) if mode in STREET_MODES else destination
        fact = {"value": value, "unit": "minutes",
                "range": via_hub_range(routed_range(value, kind, nr_mixed, mode), origin, target, mode),
                "quality": "modelled", "basis": "routed", "routeType": kind, "source": ROUTED_SOURCE,
                "verifyUrl": live_tfl.verify_url(origin, check, day, mode),
                "planUrl": live_tfl.plan_url(origin, destination, day)}
        return {**fact, "label": headline_label(fact, mode)}
    destination = (target["latitude"], target["longitude"])
    km = personal_places.haversine_km(*origin, *destination)
    return _estimate_fact(personal_places.estimate_minutes(km, mode, area["station_walk"]), km, area, mode,
                          "straight-line", destination, day)


def _matrix_fact(area: Mapping[str, Any], via: Mapping[str, Any], day) -> dict:
    """The area matrix's answer for one area: p50, the range the decision layer reads and the hour's spread beside it.
    The check goes to the pin's area point at the band's time, so the pin is never in it."""
    p10, p50, p90 = via["cells"][area["geography_id"]]
    origin, destination = (area["lat"], area["lon"]), (via["latitude"], via["longitude"])
    mode = via["mode"]
    street = mode in reach.STREET_MODES
    band = reach.DEFAULT_BAND if street else via["band"]
    depart, when = reach.BANDS[band]["verifyTime"], reach.band_day(day, band)
    fact = {"value": p50, "unit": "minutes", "quality": "modelled", "basis": "area-matrix",
            "routeType": mode if street else "area-matrix", "band": via["band"], "source": ROUTED_SOURCE,
            "range": street_range(p50) if street else reach.reach_range(p10, p90),
            **({} if street else {"spread": reach.spread(p10, p90)}),
            "verifyUrl": live_tfl.verify_url(origin, destination, when, mode, depart=depart) if street
            else live_tfl.verify_url(origin, destination, when, depart=depart),
            "planUrl": live_tfl.plan_url(origin, destination, when, depart)}
    if street or reach.covers_rail(via):
        fact["source"] = STREET_SOURCE if street else ALL_TRANSPORT_SOURCE
    fact["range"] = [min(fact["range"][0], p50), max(fact["range"][1], p50)]
    wording = "area-matrix-street" if street else "area-matrix-all" if reach.covers_rail(via) else "area-matrix"
    return {**fact, "label": headline_label({**fact, "basis": wording}, mode)}


def _estimate_fact(minutes: float, km: float, area: Mapping[str, Any], mode: str, basis: str,
                   destination: tuple[float, float], day) -> dict:
    """An estimate is a range, never one exact figure (round 3 row 3): by transit from a fast train (the walk to the
    area's station, a wait, the line at FAST_RAIL_KMH) up to the estimate plus its margin."""
    value = whole_minutes(minutes)
    low = high = value
    if mode == "transit":
        walk = area["station_walk"] if area["station_walk"] is not None else personal_places.DEFAULT_STATION_WALK
        low = min(value, whole_minutes(personal_places.fast_rail_minutes(km, walk)))
        high = value + COMMUTE_MARGIN[basis]
    elif mode in STREET_MODES:
        low, high = street_estimate(minutes)["range"]
    origin = (area["lat"], area["lon"])
    fact = {"value": value, "unit": "minutes", "range": [low, high], "quality": "estimate", "basis": basis,
            "routeType": basis, "source": ESTIMATE_SOURCE,
            "verifyUrl": live_tfl.verify_url(origin, destination, day, mode),
            "planUrl": live_tfl.plan_url(origin, destination, day)}
    return {**fact, "label": headline_label(fact, mode)}


def commute_fact(connection: Any, network: Mapping[str, Any] | None, release_id: str | None, area_id: str,
                 place: Mapping[str, Any], today=None) -> dict | None:
    """area_fact for one area and pinned place, from the cached routing lookups: what get_commute leads with and
    find_areas' row carries (`fact`). None for a kind of place, an unknown area or a hub with no minutes for it."""
    target = place["target"]
    area = personal_places.area_point(connection, release_id, area_id) if target["kind"] == "point" else None
    if area is None:
        return None
    nr_only = network is not None and area_id in national_rail_only(connection, {area_id}, network["id"])
    stations = stations_near(connection, network["id"]).get(area_id, ()) if network else ()
    day = live_tfl.journey_date(today)
    via = reach.place_via(connection, network, place)
    cell = via["cells"].get(area_id) if via else None
    if cell is not None:
        routed = None if cell[1] == reach.REACH_UNREACHABLE else cell[1]
        fact = area_fact(area, place, via, routed, nr_only and not reach.covers_rail(via), stations, day)
        # "No trip found" in a weak band says nothing about the trip: the straight line, as a place with no hub.
        return area_fact(area, place, None, None, False, (), day) if fact is None and via["weak"] else fact
    hub, _, routed = area_hub(connection, network, target, place["mode"], area_id) or (None, None, None)
    return area_fact(area, place, hub, routed, nr_only, stations, day)


def live_pair(connection: Any, network: Mapping[str, Any] | None, release_id: str | None, area_id: str,
              place: Mapping[str, Any], today=None) -> dict | None:
    """What live_tfl.measure checks for one area and a pinned transit place: the area's point, the hub its place
    snaps to, our own walk on from the hub, and the modelled fact to keep if the check fails. None when there is no
    hub to ask TfL about, or the area is outside London (the commuter belt waits on fixture proof, PLAN.md S5)."""
    if place["target"]["kind"] != "point" or place["mode"] != "transit" \
            or place.get("timeBand") not in (None, reach.DEFAULT_BAND):
        return None
    fact = commute_fact(connection, network, release_id, area_id, place, today)
    area = personal_places.area_point(connection, release_id, area_id)
    snapped = area_hub(connection, network, place["target"], "transit", area_id) if fact is not None else None
    if snapped is None or not inside_london(area["lat"], area["lon"]):
        return None
    hub, km, _ = snapped
    return {"areaId": area_id, "origin": (area["lat"], area["lon"]), "hub": hub, "lastLegMinutes": place_last_leg(place["target"], km),
            "fact": fact}


def _local_entry(place: Mapping[str, Any], metres: float, name: str | None) -> dict:
    # Straight-line minutes to the nearest of a kind: estimates, a walk or ride with the streets' range.
    minutes = {mode: personal_places.estimate_minutes(metres / 1000, mode) for mode in ("walk", "cycle", "car")}
    modes = {mode: street_estimate(value) if mode in STREET_MODES else {**mode_entry(value), "estimate": True}
             for mode, value in minutes.items()}
    return {"placeId": place["id"], "label": place["label"], "hub": None, "routes": [], "paths": {},
            "modes": modes, "nearest": {"name": name, "metres": round(metres)}}


def local_places(connection: Any, release_id: str, area_id: str, places: list[Mapping[str, Any]]) -> list[dict]:
    """For one area: each kind-of-place (a brand, a sport, a top-school rule) as the nearest match by name
    and straight-line minutes on foot, by bike and by car, plus what is close instead (other brands, any of the kind)."""
    out = []
    for place in places:
        target = place["target"]
        if target["kind"] == "school":
            ranked = personal_places.top_schools(connection, release_id, target["phase"], target.get("rankBy", "results"),
                                                 regions.area_regions_on(connection).get(area_id),
                                                 target.get("selective"), target.get("gender"))
            rank = {urn: index + 1 for index, (urn, _) in enumerate(ranked)}
            urns = [urn for urn, _ in ranked[:target["top"]]]
            rows = list(connection.execute(AREA_SCHOOLS_SQL, (area_id, urns))) if urns else []
            if rows:
                entry = _local_entry(place, rows[0]["metres"], rows[0]["name"])
                entry["nearest"]["rank"] = rank.get(rows[0]["urn"])
                entry["alternatives"] = [{"label": f"#{rank.get(row['urn'])} {row['name']}", "metres": round(row["metres"])} for row in rows[1:]]
                out.append(entry)
            continue
        if target["kind"] == "school-filter":
            urns = personal_places.filtered_schools(connection, release_id, target["filter"])
            rows = list(connection.execute(AREA_SCHOOLS_SQL, (area_id, urns))) if urns else []
            within = target.get("within")
            rows = [row for row in rows if within is None or row["metres"] <= within]
            if rows:
                entry = _local_entry(place, rows[0]["metres"], rows[0]["name"])
                entry["alternatives"] = [{"label": row["name"], "metres": round(row["metres"])} for row in rows[1:]]
                out.append(entry)
            continue
        if target["kind"] == "category" and target["category"] == "step_free_station":
            found = next(iter(connection.execute(AREA_STEP_FREE_SQL, (area_id,))), None)
            if found:
                out.append({**_local_entry(place, found["metres"], found["name"]), "alternatives": []})
            continue
        if target["kind"] == "category" and target["category"] == "park":
            # The nearest park by name (the edge of its outline, as My match scores it): Local places' "Park" row,
            # with the nearest green space of any size beside it.
            found = next(iter(connection.execute(AREA_PARK_SQL, (area_id, list(personal_places.PARK_KINDS),
                                                                 personal_places.PARK_MIN_HECTARES))), None)
            green = next(iter(connection.execute(AREA_GREEN_SPACE_SQL, (area_id,))), None)
            if found:
                out.append({**_local_entry(place, found["metres"], found["name"]), "alternatives": [],
                            "nearestGreenSpace": {"name": green["name"], "metres": round(green["metres"])} if green else None})
            continue
        if target["kind"] != "category":
            continue
        sport = (target.get("sport") or "").lower()
        rows = [row for row in connection.execute(AREA_AMENITIES_SQL, (
            area_id, list(personal_places.amenity_kinds(target["category"], sport)), AMENITY_RADIUS_M))
            if not row.get("closed")]
        patterns = personal_places.brand_patterns(target.get("brand"))
        unified = personal_places.UNIFIED_BRAND_CATEGORIES.get(target["category"])
        if unified and patterns and personal_places.unified_place_table(connection):
            rows = sorted(rows + list(connection.execute(AREA_UNIFIED_BRANDS_SQL, (
                area_id, target["category"], AMENITY_RADIUS_M, unified))), key=lambda row: row["metres"])

        def matches(row, brand_patterns=patterns) -> bool:
            # The same places My match measures to (personal_places.AMENITY_POINTS_SQL): any of the brands asked for,
            # and the sport by its tag or by its kind (a pool is swimming).
            text = [(row["brand"] or "").lower(), (row["name"] or "").lower()]
            if brand_patterns and not any(_like(value, pattern) for value in text for pattern in brand_patterns):
                return False
            return personal_places.sport_matches(row.get("kind"), row["sport"], sport)
        found = next((row for row in rows if matches(row)), None)
        if found is None:
            # Nothing of the kind within the radius: say how far was looked, not a bare null.
            out.append({"placeId": place["id"], "label": place["label"], "hub": None, "routes": [], "paths": {},
                        "modes": {}, "nearest": None, "alternatives": [], "searchedRadiusM": AMENITY_RADIUS_M})
            continue
        entry = _local_entry(place, found["metres"], found["name"] or found["brand"])
        alternatives = []
        if patterns or sport:
            if rows:
                alternatives.append({"label": f"Any {personal_places.CATEGORY_LABEL.get(target['category'], target['category'])}",
                                     "name": rows[0]["name"] or rows[0]["brand"], "metres": round(rows[0]["metres"])})
            for brand in ALTERNATIVE_BRANDS.get(target["category"], ()):
                other = personal_places.brand_patterns(brand)
                if patterns and set(other) <= set(patterns):
                    continue
                hit = next((row for row in rows if matches(row, other)), None)
                if hit:
                    alternatives.append({"label": brand, "name": hit["name"] or hit["brand"], "metres": round(hit["metres"])})
        entry["alternatives"] = sorted(alternatives, key=lambda item: item["metres"])[:3]
        if target["category"] in VENUE_CATEGORIES:
            entry.update(personal_places.venue_facts(found.get("length")))
        out.append(entry)
    return out


def _like(value: str, pattern: str) -> bool:
    """SQL LIKE with % only (the brand patterns): prefix, contains or exact."""
    parts = pattern.split("%")
    position = 0
    for index, part in enumerate(parts):
        if not part:
            continue
        found = value.find(part, position)
        if found < 0 or (index == 0 and found != 0):
            return False
        position = found + len(part)
    return pattern.endswith("%") or position == len(value)


def whole_minutes(value: float) -> int:
    """Whole minutes as My match's list shows the match's minutes: the tenths it scores with (personal_places
    place_rows), then rounded half up (JavaScript's Math.round), so the page and the row never differ by one."""
    return math.floor(round(value, 1) + 0.5)


def mode_entry(median: float, p10: float | None = None, p90: float | None = None, extra: float = 0.0) -> dict:
    """One mode's whole minutes with its range, every end rounded by whole_minutes and the range widened to
    the minutes if a percentile sits inside them, so range[0] <= minutes <= range[1] always holds."""
    minutes = whole_minutes(median + extra)
    low = whole_minutes((p10 if p10 is not None else median) + extra)
    high = whole_minutes((p90 if p90 is not None else median) + extra)
    return {"minutes": minutes, "range": [min(low, minutes), max(high, minutes)]}


def inside_london(latitude: float, longitude: float) -> bool:
    """Inside the Greater London box every pinned place must sit in (London's scope box): the routing
    covers London only (TfL timetables, also with CLOSE_KNIT_ENGLAND), so a pin beyond it gets no minutes
    rather than a straight-line guess."""
    return LONDON.contains(latitude, longitude)


def _outside_routing(connection: Any, release_id: str | None, area_id: str, place: Mapping[str, Any]) -> dict:
    """The place (or, in England, the area) is outside the London routing: the straight-line estimate in every mode
    (M5: long trips at a main-line speed, personal_places.estimate_minutes), marked estimate with the reason
    outside-routing; null minutes only when the area's point is unknown."""
    minutes = personal_places.estimated_minutes(connection, release_id, area_id, place)
    modes = {mode: ({"minutes": None, "range": None} if mode not in minutes
                    else street_estimate(minutes[mode]) if mode in STREET_MODES else mode_entry(minutes[mode]))
             for mode in MATRIX_MODES}
    if "transit" in minutes:
        modes["transit"] = _estimate_transit(connection, release_id, area_id, place["target"], minutes["transit"])
    return {"placeId": place["id"], "label": place["label"], "hub": None, "routes": [], "paths": {},
            "modes": modes, "estimate": bool(minutes), "reason": "outside-routing",
            **({"confidence": "low"} if minutes else {})}


def _estimate_transit(connection: Any, release_id: str | None, area_id: str, target: Mapping[str, Any],
                      minutes: float, rail: bool = False) -> dict:
    """A straight-line estimate's transit mode (round 2 M5): its minutes as before (the web match model's formula), a
    range from a fast train (personal_places.fast_rail_minutes, the walk to the nearest National Rail station) up to
    them, and what they are made of; never a single exact figure."""
    entry = {**mode_entry(minutes), "estimate": True}
    point = personal_places.area_point(connection, release_id, area_id)
    if point is None:
        return entry
    km = personal_places.haversine_km(point["lat"], point["lon"], target["latitude"], target["longitude"])
    station = (_optional(connection, NEAREST_RAIL_STATION_SQL, (area_id,)) or [None])[0]
    if station is not None:
        walk = station["metres"] / WALK_METRES_PER_MINUTE
    else:  # no National Rail station loaded: the area's own nearest station
        walk = point["station_walk"] if point["station_walk"] is not None else personal_places.DEFAULT_STATION_WALK
    low = whole_minutes(personal_places.fast_rail_minutes(km, walk))
    entry["range"] = [min(low, entry["minutes"]), entry["minutes"]]
    breakdown = personal_places.rail_breakdown if rail else personal_places.transit_breakdown
    entry["breakdown"] = breakdown(km, point["station_walk"])
    return entry


# Google Maps' own route to a place (a click-out, or its Embed API frame behind CLOSE_KNIT_GOOGLE_ROUTE_EMBED):
# its time, leaving now, never stored or ranked by. Our modes in Google's words.
GOOGLE_TRAVEL_MODES = {"transit": "transit", "car": "driving", "cycle": "bicycling", "walk": "walking"}
GOOGLE_DIRECTIONS_URL = "https://www.google.com/maps/dir/"
GOOGLE_EMBED_URL = "https://www.google.com/maps/embed/v1/directions"


def google_links(origin: Mapping[str, Any] | None, latitude: float, longitude: float, mode: str) -> dict:
    """From the area's routing point (ST_PointOnSurface, as the routing's origins) to the place in its own mode:
    googleMapsUrl always (None without the area's point), googleEmbedUrl only with the embed flag on and a key."""
    if origin is None:
        return {"googleMapsUrl": None, "googleEmbedUrl": None}
    ends = {"origin": f"{origin['lat']:.6f},{origin['lon']:.6f}", "destination": f"{latitude:.6f},{longitude:.6f}"}
    travel = GOOGLE_TRAVEL_MODES.get(mode, "transit")
    url = GOOGLE_DIRECTIONS_URL + "?" + urlencode({"api": 1, **ends, "travelmode": travel}, safe=",")
    key = feature_flags.google_embed_key()
    embed = GOOGLE_EMBED_URL + "?" + urlencode({"key": key, **ends, "mode": travel}, safe=",") if key else None
    return {"googleMapsUrl": url, "googleEmbedUrl": embed}


def mode_confidence(entry: Mapping[str, Any], mode: str) -> str:
    """How far to trust one mode's minutes: "approximate" for a straight-line estimate or a nearest-of-a-kind walk;
    otherwise transit is "timetable" (TfL's) and walking, cycling and driving are "routed" (along streets)."""
    if entry.get("estimate") or "nearest" in entry:
        return "approximate"
    return "timetable" if mode == "transit" else "routed"


def area_outside_routing(connection: Any, release_id: str | None, area_id: str) -> bool:
    """The area itself is outside the London routing (its point is outside the London box): only ever with
    CLOSE_KNIT_ENGLAND, as every London area's point is inside the box."""
    point = personal_places.area_point(connection, release_id, area_id)
    return point is not None and not inside_london(point["lat"], point["lon"])


def area_commute(connection: Any, network: Mapping[str, Any], area_id: str, places: list[Mapping[str, Any]],
                 release_id: str | None = None, fetch=None, today=None) -> list[dict]:
    """For one area: each pinned place by transit, walking, cycling and car (via its hub), with the typical
    transit routes from the area's neighbourhood (MSOA) when the release has itineraries. A place with no hub near
    it gets the straight-line estimate My match scores it with (`estimate: true`), given the product release.
    Each place leads with `fact` (commute_fact, the number find_areas scores); with CLOSE_KNIT_LIVE_TFL on, a transit
    place is checked with TfL's Journey Planner and its answer is the fact, the transit minutes and the route."""
    out = []
    area_outside = area_outside_routing(connection, release_id, area_id)
    nr_only = area_id in national_rail_only(connection, {area_id}, network["id"])
    origin = personal_places.area_point(connection, release_id, area_id)
    for place in places:
        target = place["target"]
        if target["kind"] == "any-of":
            out.append(_quickest_of(connection, network, area_id, place, release_id, fetch, today))
            continue
        if target["kind"] == "flight":
            from . import flights
            out.append(flights.area_entry(connection, network, area_id, place, release_id))
            continue
        if target["kind"] != "point":
            continue
        fact = {"fact": commute_fact(connection, network, release_id, area_id, place, today)}
        links = google_links(origin, target["latitude"], target["longitude"], place.get("mode", "transit"))
        # The matrix first: with CLOSE_KNIT_REACH_ENGLAND an area or a pin outside London can have routed minutes,
        # and the headline must match the fact read from the same cell (review: Piccadilly fact 19 vs transit 35).
        via = reach.place_via(connection, network, place)
        cell = via["cells"].get(area_id) if via else None
        if cell is not None:
            out.append({**_matrix_entry(connection, release_id, area_id, place, via, cell, nr_only), **fact, **links})
            continue
        if area_outside or not inside_london(target["latitude"], target["longitude"]):
            out.append({**_outside_routing(connection, release_id, area_id, place), **fact, **links})
            continue
        snapped = area_hub(connection, network, target, place.get("mode", "transit"), area_id)
        if snapped is None:
            out.append({**_estimated(connection, release_id, area_id, place), **fact, **links})
            continue
        hub, km, _ = snapped
        walk = place_last_leg(target, km)
        modes = {}
        for mode in MATRIX_MODES:
            value = hub_minutes(connection, network["id"], hub["id"], mode).get(area_id)
            if value is None:
                continue
            if value["median"] is None:
                # Over the matrix cap (stored unreachable): the mode stays, untimed, rather than vanishing.
                modes[mode] = {"minutes": None, "range": None, "capped": True, "capMinutes": MATRIX_CAP_MINUTES}
                continue
            modes[mode] = mode_entry(value["median"], value["p10"], value["p90"], place_last_leg(target, km, mode))
            modes[mode]["range"] = via_hub_range(modes[mode]["range"], origin and (origin["lat"], origin["lon"]),
                                                 target, mode)
        if nr_only:
            _add_rail(connection, release_id, area_id, target, modes)
        headline = (modes.get("transit") or {}).get("minutes")
        # No field lists a journey the matrix would not time.
        routes = [example_route(row, headline, area_id, walk, place["label"])
                  for row in connection.execute(ITINERARIES_SQL, (network["id"], hub["id"], area_id))
                  if row["total_minutes"] is None or row["total_minutes"] <= MATRIX_CAP_MINUTES]
        paths = {row["mode"]: {"km": row["km"], "coordinates": row["coordinates"]}
                 for row in _optional(connection, ROUTES_SQL, (network["id"], hub["id"], area_id)) or []}
        out.append({"placeId": place["id"], "label": place["label"],
                    "hub": {"id": hub["id"], "name": hub["name"], "walkFromHubMinutes": round(walk),
                            "location": [hub["longitude"], hub["latitude"]]},
                    "modes": modes, "routes": routes, "paths": paths, **fact, **links,
                    **_sanity_flags(connection, release_id, area_id, hub, modes)})
    if feature_flags.live_tfl():
        _measure_live(connection, network, release_id, area_id, places, out, fetch, today)
    return out


def _add_rail(connection: Any, release_id: str | None, area_id: str, target: Mapping[str, Any], modes: dict) -> None:
    """A National Rail-only area: the fact (the rail estimate when quicker) is the one headline; the bus/tube minutes
    say what they miss."""
    if "transit" in modes:
        modes["transit"]["label"] = NR_ONLY_TRANSIT_LABEL
    rail = _rail_estimate(connection, release_id, area_id, target)
    if rail is not None:
        modes["rail"] = _estimate_transit(connection, release_id, area_id, target, rail, rail=True)


def _matrix_entry(connection: Any, release_id: str | None, area_id: str, place: Mapping[str, Any],
                  via: Mapping[str, Any], cell: tuple[int, int, int], nr_only: bool) -> dict:
    """A pinned place the area matrix answers: transit from the matrix, the other modes the straight-line estimates of
    a place with no hub. A weak band's "no trip found" is that place's whole entry, with no minutes claimed."""
    estimated = _estimated(connection, release_id, area_id, place)
    p10, p50, p90 = cell
    if p50 == reach.REACH_UNREACHABLE and via["weak"]:
        return estimated
    mode = via["mode"]
    modes = {name: {**entry, "estimate": True} for name, entry in estimated["modes"].items() if name != mode}
    if p50 == reach.REACH_UNREACHABLE:
        modes[mode] = {"minutes": None, "range": None, "capped": True, "capMinutes": MATRIX_CAP_MINUTES}
    elif mode in reach.STREET_MODES:
        modes[mode] = {"minutes": p50, "range": street_range(p50)}
    else:
        modes[mode] = {"minutes": p50, "range": reach.reach_range(p10, p90)}
    if nr_only and mode == "transit" and not reach.covers_rail(via):
        _add_rail(connection, release_id, area_id, place["target"], modes)
    return {"placeId": place["id"], "label": place["label"], "hub": None, "routes": [], "paths": {}, "modes": modes,
            "basis": "area-matrix", "reach": {"pinLsoaId": via["id"], "band": via["band"], "km": via["km"],
                                              "weak": via["weak"], "matrix": via["matrix"],
                                              "matrixVersion": via["matrixVersion"],
                                              **({"exact": True} if via.get("exact") else {})}}


def _measure_live(connection: Any, network: Mapping[str, Any], release_id: str | None, area_id: str,
                  places: list[Mapping[str, Any]], out: list[dict], fetch, today) -> None:
    """Stage 2 for one area (CLOSE_KNIT_LIVE_TFL): each transit place with a hub asked of TfL's Journey Planner at
    once; a measured answer is the place's fact, its transit minutes and its one route (the JP journey, walked on from
    the hub to the place). A failed check keeps the modelled fact with live_tfl.FALLBACK_CAVEAT."""
    by_id = {place["id"]: place for place in places if place["target"]["kind"] == "point"}
    pending = [(entry, pair) for entry in out if entry.get("hub") and entry["placeId"] in by_id
               for pair in [live_pair(connection, network, release_id, area_id, by_id[entry["placeId"]], today)] if pair]
    facts = live_tfl.measure([pair for _, pair in pending], fetch=fetch, today=today)
    for (entry, pair), fact in zip(pending, facts):
        entry["fact"] = fact
        if fact["quality"] != "measured":
            continue
        entry["modes"]["transit"] = {**mode_entry(fact["value"], fact["range"][0]), "quality": "measured"}
        row = {"total_minutes": fact["hubMinutes"], "transfers": fact["changes"], "legs": fact["legs"],
               "walking_minutes": sum(leg["minutes"] for leg in fact["legs"] if leg["mode"] == "walk")}
        route = example_route(row, fact["value"], area_id, pair["lastLegMinutes"], entry["label"])
        entry["routes"] = [{**route, "origin": {"kind": "lsoa-point", "geographyId": area_id},
                            "source": "tfl-journey-planner"}]


def _rail_estimate(connection: Any, release_id: str | None, area_id: str, target: Mapping[str, Any]) -> float | None:
    """A National Rail-only area's rail estimate to a point (personal_places.rail_estimate_minutes, the minutes
    My match judges a must with), or None when the area's point is unknown."""
    point = personal_places.area_point(connection, release_id, area_id)
    if point is None:
        return None
    km = personal_places.haversine_km(point["lat"], point["lon"], target["latitude"], target["longitude"])
    return round(personal_places.rail_estimate_minutes(km, point["station_walk"]), 1)


def example_route(row: Mapping[str, Any], headline: float | None, area_id: str, last_leg: float = 0.0,
                  label: str | None = None) -> dict:
    """One typical route from the area's neighbourhood (MSOA) centre (M2): the time not spent on a leg is waiting,
    put on the first transit leg, so legs plus waitMinutes make totalMinutes. The route ends at the hub: `last_leg`
    minutes walked on to the place (`label`) are its last leg, so it adds up to the door-to-door minutes shown
    (`headline`, round 3 row 17). A route this far from them (over ROUTE_GAP_MINUTES and ROUTE_GAP_SHARE of them,
    either one) is not the headline's journey: it keeps its lines and its legs are empty (representative false)."""
    total = row["total_minutes"]
    legs = [dict(leg) for leg in row["legs"] or []]
    riding = sum(leg.get("minutes") or 0 for leg in legs)
    waiting = max(0, round(total - riding)) if total is not None else None
    if waiting is not None:
        gap = waiting - sum(leg.get("waitMinutes") or 0 for leg in legs)
        first = next((leg for leg in legs if leg.get("mode") not in (None, "walk", "WALK")), None)
        if first is not None and gap > 0:
            first["waitMinutes"] = (first.get("waitMinutes") or 0) + gap
    walking = row["walking_minutes"]
    walk_on = whole_minutes(last_leg)
    if walk_on > 0:
        legs.append({"mode": "walk", "to": label, "minutes": walk_on})
        total = total + walk_on if total is not None else None
        walking = walking + walk_on if walking is not None else None
    representative = True
    if headline is not None and total is not None:
        difference = abs(total - headline)
        representative = not (difference > ROUTE_GAP_MINUTES or difference > ROUTE_GAP_SHARE * headline)
    route = {"totalMinutes": total, "exampleTotalMinutes": total, "transfers": row["transfers"],
             "walkingMinutes": walking, "waitMinutes": waiting,
             "origin": {"kind": "msoa-centre", "geographyId": row.get("origin_geography_id")},
             "representative": representative}
    # The web client reads route.legs on every route (lib/commute.ts routeLine): an unrepresentative one keeps the
    # key, empty.
    route["legs"] = legs if representative else []
    if not representative:
        route["lines"] = [leg["line"] for leg in legs if leg.get("line")]
    return route


def _sanity_flags(connection: Any, release_id: str | None, area_id: str,
                  hub: Mapping[str, Any], modes: Mapping[str, Mapping[str, int]]) -> dict[str, bool]:
    """Implausible figures a reader should not trust at face value: a hub over 10 km from the area
    whose transit minutes read slower than cycling (the timetable misses the fast service)."""
    transit, cycle = modes.get("transit"), modes.get("cycle")
    if transit is None or cycle is None or transit["minutes"] is None or cycle["minutes"] is None \
            or transit["minutes"] <= cycle["minutes"]:
        return {}
    point = personal_places.area_point(connection, release_id, area_id)
    if point is None:
        return {}
    if personal_places.haversine_km(point["lat"], point["lon"], hub["latitude"], hub["longitude"]) > 10:
        return {"transitSlowerThanCycle": True}
    return {}


def _estimated(connection: Any, release_id: str | None, area_id: str, place: Mapping[str, Any]) -> dict:
    """No hub near the place: the match's straight-line minutes per mode (whole minutes, rounded half up as the list
    rounds the match's tenths), marked as an estimate; no modes without the product release."""
    minutes = personal_places.estimated_minutes(connection, release_id, area_id, place) if release_id else {}
    modes = {mode: street_estimate(value) if mode in STREET_MODES else mode_entry(value)
             for mode, value in minutes.items()}
    if "transit" in minutes:
        modes["transit"] = _estimate_transit(connection, release_id, area_id, place["target"], minutes["transit"])
    return {"placeId": place["id"], "label": place["label"], "hub": None, "modes": modes, "routes": [], "paths": {},
            **({"estimate": True, "confidence": "low"} if modes else {})}


def _quickest_of(connection: Any, network: Mapping[str, Any], area_id: str, place: Mapping[str, Any],
                 release_id: str | None = None, fetch=None, today=None) -> dict:
    """Near any of: each point routed as a pinned place; the one quickest in the place's own mode."""
    options = area_commute(connection, network, area_id, [
        {**place, "target": {"kind": "point", "latitude": lat, "longitude": lon}, "_anyOf": True}
        for lat, lon in place["target"]["points"]],
        release_id, fetch, today)
    reachable = [entry for entry in options if entry["modes"].get(place["mode"], {}).get("minutes") is not None]
    if reachable:
        return min(reachable, key=lambda entry: entry["modes"][place["mode"]]["minutes"])
    return next((entry for entry in options if "reason" not in entry), options[0])
