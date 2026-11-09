"""Direct flights from English airports: My match's "Flights to" place (docs/flights-2026-10/plan.md).

A place `{"kind": "flight", "destination": "PMI"}` is near the English airports with a direct route there
(airport_route, migration 146, deploy/tools/etl_flights.py). Its minutes are the ground leg only: from the area
to the quickest such airport, routed like a pinned place (commute hubs; airports may become hubs of their own
later) and capped at two hours like every place. The limit the household sets is minutes to the airport; the
door-to-destination line adds a fixed AIRPORT_MINUTES at the airport and the flight time from the great-circle
distance (BLOCK_BASE_MINUTES + BLOCK_MINUTES_PER_KM x km), never part of the score.

Routes: CAA Table 12.1 when CLOSE_KNIT_FLIGHTS_CAA is on and a CAA release is loaded; otherwise Eurostat's avia_par
(EU/EEA destinations, an older period), and every answer names its routeSource and period. Passenger counts are
never served: only whether a route counts, its months and its flags.
"""
from __future__ import annotations

import math
import threading
import unicodedata
from typing import Any, Mapping

from . import feature_flags

AIRPORT_MINUTES = 120        # check-in, security, boarding and out at the other end (fixed: the owner's decision)
BLOCK_BASE_MINUTES = 40      # taxi, climb and descent
BLOCK_MINUTES_PER_KM = 0.075  # ~800 km/h in the air
EARTH_KM = 6371.0
# An airport is reached through the nearest commute hub this far from its reference point (its station or a bus
# stop at the terminal); the airport's own time covers the walk from there to the gate.
AIRPORT_SNAP_KM = 4.0
SEARCH_LIMIT = 8
MONTH_NAMES = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
ATTRIBUTION = {
    "caa": "Source: UK Civil Aviation Authority, UK airport data.",
    "eurostat": "Source: Eurostat (avia_par_*), CC BY 4.0; aggregated by Close Knit.",
}
AIRPORTS_ATTRIBUTION = "Airport data: OurAirports (public domain)."

ACTIVE_SQL = """-- evidence:flight-releases
SELECT source, source_release_id FROM airport_route_active ORDER BY source"""
ROUTES_SQL = """-- evidence:flight-routes
SELECT uk_iata, foreign_iata, period_start, period_end, months_flown, seasonal, maybe_ended, pax_12m, pax_charter_12m
FROM airport_route WHERE source_release_id = %s"""
AIRPORTS_SQL = """-- evidence:flight-airports
SELECT iata, name, municipality, iso_country, country_name, latitude, longitude FROM airport"""

_CACHE: dict[tuple, dict] = {}
_LOCK = threading.Lock()


def clear_cache() -> None:
    with _LOCK:
        _CACHE.clear()


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    rad = math.pi / 180
    a = (math.sin((lat2 - lat1) * rad / 2) ** 2
         + math.cos(lat1 * rad) * math.cos(lat2 * rad) * math.sin((lon2 - lon1) * rad / 2) ** 2)
    return 2 * EARTH_KM * math.asin(math.sqrt(a))


def block_minutes(km: float) -> float:
    """Gate to gate from the great-circle distance (LGW-PMI 1,309 km: 138 min)."""
    return BLOCK_BASE_MINUTES + BLOCK_MINUTES_PER_KM * km


def round5(minutes: float) -> int:
    return 5 * math.floor(minutes / 5 + 0.5)


def door_minutes(ground: float, flight: float) -> int:
    """Door to destination, rounded to 5: the ground leg, the airport's fixed time, the flight."""
    return round5(ground + AIRPORT_MINUTES + flight)


def months(mask: int) -> list[int]:
    """Calendar months (1-12) of a months_flown mask (bit 0 = January)."""
    return [month + 1 for month in range(12) if mask >> month & 1]


def months_label(numbers: list[int]) -> str:
    """'all year', or the counted months as runs: [5..10] -> 'May–Oct', [11, 12, 1] -> 'Nov–Jan'."""
    if len(numbers) >= 10:
        return "all year"
    flown = set(numbers)
    # Start each run at a counted month whose previous month is not counted (wrapping December to January).
    starts = [m for m in range(1, 13) if m in flown and (m - 2) % 12 + 1 not in flown]
    runs = []
    for start in starts:
        end, length = start, 1
        while end % 12 + 1 in flown and length < 12:
            end, length = end % 12 + 1, length + 1
        runs.append(MONTH_NAMES[start - 1] if start == end else f"{MONTH_NAMES[start - 1]}–{MONTH_NAMES[end - 1]}")
    return ", ".join(runs)


def _plain(text: str | None) -> str:
    folded = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return " ".join("".join(ch if ch.isalnum() else " " for ch in folded).split())


def place_name(airport: Mapping[str, Any]) -> str:
    """What a destination reads as: its town when the airport is named after it ("Palma de Mallorca", "Gran
    Canaria"), else the airport's own name ("César Manrique-Lanzarote", not its municipality San Bartolomé)."""
    town = (airport.get("municipality") or "").strip()
    if town.lower().endswith(" island"):
        town = town[: -len(" island")]
    name = (airport.get("name") or airport["iata"]).replace(" International Airport", "").replace(" Airport", "")
    return town if town and _plain(town) in _plain(name) else name


def _optional(connection: Any, sql: str, params: tuple = ()) -> list[dict] | None:
    from .commute import _optional as optional
    return optional(connection, sql, params)


def network(connection: Any) -> dict | None:
    """The routes the call serves: {source, releaseId, period, airports {iata: row}, routes {foreign: [route]}}, or
    None before migration 146 or any load. CAA only with CLOSE_KNIT_FLIGHTS_CAA; Eurostat otherwise."""
    active = {row["source"]: row["source_release_id"] for row in _optional(connection, ACTIVE_SQL) or []}
    source = "caa" if feature_flags.flights_caa() and "caa" in active else "eurostat" if "eurostat" in active else None
    if source is None:
        return None
    key = (source, active[source])
    with _LOCK:
        if key in _CACHE:
            return _CACHE[key]
    airports = {row["iata"].strip(): dict(row, iata=row["iata"].strip()) for row in _optional(connection, AIRPORTS_SQL) or []}
    routes: dict[str, list[dict]] = {}
    period = None
    for row in _optional(connection, ROUTES_SQL, (active[source],)) or []:
        uk, foreign = row["uk_iata"].strip(), row["foreign_iata"].strip()
        if uk not in airports or foreign not in airports:
            continue
        period = period or {"start": f"{row['period_start']:%Y-%m}", "end": f"{row['period_end']:%Y-%m}"}
        origin, there = airports[uk], airports[foreign]
        flown = months(row["months_flown"])
        charter = row.get("pax_charter_12m")
        routes.setdefault(foreign, []).append({
            "iata": uk, "name": origin["name"], "latitude": origin["latitude"], "longitude": origin["longitude"],
            "months": flown, "monthsLabel": months_label(flown), "seasonal": bool(row["seasonal"]),
            "maybeEnded": bool(row["maybe_ended"]),
            "mostlyCharter": charter is not None and row["pax_12m"] > 0 and charter > row["pax_12m"] / 2,
            "flightMinutes": round(block_minutes(haversine_km(origin["latitude"], origin["longitude"],
                                                              there["latitude"], there["longitude"]))),
        })
    for items in routes.values():
        items.sort(key=lambda item: item["iata"])
    value = {"source": source, "releaseId": active[source], "period": period, "airports": airports, "routes": routes}
    with _LOCK:
        _CACHE[key] = value
    return value


def _about(data: Mapping[str, Any]) -> dict:
    """What every flights answer says about its routes."""
    if data is None:
        return {"routeSource": None, "period": None, "attribution": [], "caveats": ["No flight routes are loaded."]}
    caveats = [f"From passenger counts {data['period']['start']} to {data['period']['end']}, not a timetable."
               if data["period"] else "No routes in the loaded release."]
    if data["source"] == "eurostat":
        caveats.append("Routes to EU/EEA airports only (Eurostat), until UK CAA route data can be published.")
    caveats.append(f"Flight time estimated from distance; {AIRPORT_MINUTES // 60} h at the airport.")
    return {"routeSource": data["source"], "period": data["period"],
            "attribution": [ATTRIBUTION[data["source"]], AIRPORTS_ATTRIBUTION], "caveats": caveats}


def destination_entry(data: Mapping[str, Any], iata: str) -> dict:
    airport = data["airports"][iata]
    return {"iata": iata, "name": place_name(airport), "airportName": airport["name"],
            "country": airport.get("country_name") or airport["iso_country"],
            "latitude": airport["latitude"], "longitude": airport["longitude"],
            "ukAirports": len(data["routes"].get(iata, []))}


def search(connection: Any, query: str, limit: int = SEARCH_LIMIT) -> dict:
    """Destinations with a direct route from England matching a town, airport name or IATA code, best first:
    the code, then a town or name that starts with the words, then one that contains them; more English
    airports first within each."""
    data = network(connection)
    needle = _plain(query)
    results = []
    if data and len(needle) >= 2:
        for iata in data["routes"]:
            airport = data["airports"][iata]
            town, name = _plain(airport.get("municipality")), _plain(airport["name"])
            if needle == iata.lower():
                rank = 0
            elif town.startswith(needle) or name.startswith(needle):
                rank = 1
            elif f" {needle}" in f" {town}" or f" {needle}" in f" {name}" or f" {needle}" in f" {_plain(airport.get('country_name'))}":
                rank = 2
            else:
                continue
            results.append((rank, -len(data["routes"][iata]), iata))
    results.sort()
    return {"results": [destination_entry(data, iata) for _, _, iata in results[:limit]], **_about(data)}


def destination(connection: Any, iata: str) -> dict | None:
    """One destination and every English airport with a direct route there (months, flags, flight minutes)."""
    data = network(connection)
    if data is None or iata not in data["routes"]:
        return None
    return {**destination_entry(data, iata), "airports": data["routes"][iata], **_about(data)}


def origin_airports(connection: Any, iata: str) -> list[dict]:
    data = network(connection)
    return list(data["routes"].get(iata, [])) if data else []


def airport_place(place: Mapping[str, Any], airport: Mapping[str, Any]) -> dict:
    """An airport as a pinned point (the internal `_airport` mark: snapped within AIRPORT_SNAP_KM, no last leg)."""
    return {**place, "target": {"kind": "point", "latitude": airport["latitude"], "longitude": airport["longitude"],
                                "_airport": True}}


def place_rows(connection: Any, release_id: str, place: Mapping[str, Any], scope: Any = None) -> list[dict]:
    """`place:<id>` rows for a flight place: per area, the quickest English airport with the route (its code in
    detail.airport). No route loaded to the destination: no rows (no evidence, never a guess)."""
    from . import personal_places

    best: dict[str, dict] = {}
    for airport in origin_airports(connection, place["target"]["destination"]):
        for row in personal_places.place_rows(connection, release_id, [airport_place(place, airport)], scope):
            current = best.get(row["geography_id"])
            if current is None or row["raw_value"] < current["raw_value"]:
                best[row["geography_id"]] = {**row, "detail": {"airport": airport["iata"]}}
    return list(best.values())


def area_entry(connection: Any, network_row: Mapping[str, Any], area_id: str, place: Mapping[str, Any],
               release_id: str | None = None) -> dict:
    """For one area's Getting around: the quickest airport in the place's own mode (as My match scores it), every
    airport with the route and its ground minutes, and the door-to-destination line."""
    from . import commute

    dest = place["target"]["destination"]
    data = network(connection)
    airports = origin_airports(connection, dest)
    about = _about(data)
    there = destination_entry(data, dest) if data and dest in data["airports"] else {"iata": dest, "name": dest}
    if not airports:
        return {"placeId": place["id"], "label": place["label"], "hub": None, "routes": [], "paths": {},
                "modes": {}, "reason": "no-direct-route", "flight": {"destination": there, "airports": [], **about}}
    entries = commute.area_commute(connection, network_row, area_id, [airport_place(place, a) for a in airports],
                                   release_id)
    mode = place["mode"]
    options = []
    for airport, entry in zip(airports, entries):
        minutes = (entry.get("modes") or {}).get(mode, {}).get("minutes")
        options.append({**airport, "minutes": minutes, "estimate": bool(entry.get("estimate"))})
    reachable = [(o, e) for o, e in zip(options, entries) if o["minutes"] is not None]
    best, entry = min(reachable, key=lambda pair: pair[0]["minutes"]) if reachable else (None, entries[0])
    flight = {"destination": there, "airport": best["iata"] if best else None, "bufferMinutes": AIRPORT_MINUTES,
              "doorMinutes": door_minutes(best["minutes"], best["flightMinutes"]) if best else None,
              "airports": sorted(options, key=lambda o: (o["minutes"] is None, o["minutes"] or 0, o["iata"])), **about}
    if best and best["seasonal"]:
        # The nearest flies only some months: the nearest that flies all year, when one is in reach.
        year_round = [o for o in options if o["minutes"] is not None and not o["seasonal"]]
        if year_round:
            flight["allYear"] = min(year_round, key=lambda o: o["minutes"])["iata"]
    out = {**entry, "placeId": place["id"], "label": place["label"], "flight": flight}
    if best is None and "reason" not in out:
        out["reason"] = "over-cap"
    return out
