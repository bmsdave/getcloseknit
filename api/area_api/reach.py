"""The reach map's LSOA-to-LSOA transit minutes (docs/reach-map.md), one contract for the site and the MCP tools.

reach_matrix holds, per routing release, mode and departure band, one row per destination LSOA with one byte per origin
(deploy/tools/etl_reach.py): 0-120 whole minutes, 255 over the cap or no trip found. Every number is minutes from an
LSOA to the pin. R5 runs offline only: nothing here routes. The site asks for an LSOA's row and the pin stays in the
browser; the tools snap a pinned place to its LSOA and read the same row (place_via). Behind CLOSE_KNIT_REACH_MAP
(and CLOSE_KNIT_REACH_WEAK_BANDS for the bands that under-report): off, no SQL runs and answers are those of before.
CLOSE_KNIT_REACH_ALL_TRANSPORT swaps the TfL-only `transit` matrix for `transit-all` once it is loaded, and
CLOSE_KNIT_REACH_STREET_MODES opens `walk`, `cycle` and `car`, which have one row set under the band `any`.
CLOSE_KNIT_REACH_ENGLAND adds the England matrix (reach_sparse, migration 163) for LSOAs outside London: a pin is
read from London's dense rows when its LSOA is in London's order, else from England's sparse rows, where only the
origins within the cap are listed and `computed` says which origins were routed at all (docs/reach-map.md section 12).
Band lists and the order are cached per routing release, so a load needs the api and mcp services restarted.
"""
from __future__ import annotations

import base64
import datetime
import hashlib
import math
import re
import struct
from typing import Any, Literal, Mapping

from . import feature_flags, personal_places

ReachBand = Literal["weekday-am", "weekday-day", "weekday-pm", "late-evening", "saturday"]
DEFAULT_BAND = "weekday-am"
# deploy/routing/r5/commute_r5.py's window for each band; `weakReason` is why the band stops short of the others.
REACH_BANDS = (
    {"id": "weekday-am", "label": "Weekday morning", "departure": "Tuesday 08:00-09:00", "verifyTime": "0830",
     "confidence": "normal", "weakReason": None},
    {"id": "weekday-day", "label": "Weekday midday", "departure": "Tuesday 12:00-13:00", "verifyTime": "1230",
     "confidence": "normal", "weakReason": None},
    {"id": "weekday-pm", "label": "Weekday evening peak", "departure": "Tuesday 17:30-18:30", "verifyTime": "1800",
     "confidence": "normal", "weakReason": None},
    {"id": "late-evening", "label": "Late evening", "departure": "Tuesday 23:00-24:00", "verifyTime": "2330",
     "confidence": "low",
     "weakReason": "the Overground and Elizabeth line stop at 23:30 here, and later trips are missing",
     "weakReasonAll": "trips that run after midnight are missing"},
    {"id": "saturday", "label": "Saturday", "departure": "Saturday 11:00-12:00", "verifyTime": "1130",
     "confidence": "low", "weakReason": "the Overground and Elizabeth line are missing on Saturdays"},
)
BANDS = {band["id"]: band for band in REACH_BANDS}
TFL_ONLY, TRANSIT_ALL = "transit", "transit-all"  # the two transit matrices a release can hold
STREET_BAND = "any"  # walking, cycling and driving do not vary by band
LONDON, ENGLAND = "london", "england"  # London's dense reach_matrix, England's sparse reach_sparse
REACH_MODES = ({"id": "transit", "label": "Public transport"}, {"id": "walk", "label": "Walk"},
               {"id": "cycle", "label": "Cycle"}, {"id": "car", "label": "Drive"})
MODE_IDS = tuple(mode["id"] for mode in REACH_MODES)
STREET_MODES = MODE_IDS[1:]
REACH_UNREACHABLE = 255
REACH_CAP_MINUTES = 120  # commute.MATRIX_CAP_MINUTES
# p10-p90 is the spread across departures in the hour, not the model's error: TfL fell inside [p10 - 10, p90 + 10]
# on 32 of 37 pairs, inside [p10, p90] on 14 (the pilot, docs/reach-map.md).
REACH_RANGE_MARGIN = 10
FAR_PIN_KM = 1.0
# Exact pins (CLOSE_KNIT_REACH_EXACT_PINS): the minutes to a point blend its 4 nearest area centres, weighted 1/km².
# Measured against TfL Journey Planner point answers, weekday morning, all-transport matrix (docs/reach-map.md 12):
# 200 station pins MAE 4.1 -> 4.0 min, 8.9% -> 8.3%; 40 place pins 4.7 -> 4.4 min, 9.3% -> 8.7%.
EXACT_PIN_NEIGHBOURS = 4
EXACT_PIN_POWER = 2
EXACT_PIN_FLOOR_KM = 0.05
EXACT_PIN_MIN_SHARE = 0.5
EXACT_PIN_WALK_METRES_PER_MINUTE = 80  # commute.WALK_METRES_PER_MINUTE, at personal_places.DETOUR
# The fastest a trip can cover the straight line to the pin, metres a minute, by way: a blend never reads faster.
EXACT_PIN_FLOOR_METRES_PER_MINUTE = {"walk": 100, "cycle": 500, "car": 1900, "transit": 3300}
# Street ways take each neighbour's pace (its minutes over the origin's line to it) times the origin's line to the pin,
# from neighbours at least this far from the origin, and no walk cap: a line cap cuts river detours and the origin's own
# centre among the neighbours drags the mean down (docs/reach-map.md 15.4 has the measurements).
EXACT_PIN_PACE_MIN_KM = 0.5
EXACT_PIN_PACE_MODES = ("walk", "cycle", "car")
ATTRIBUTION = "Powered by TfL Open Data"
ATTRIBUTION_ALL = ("Powered by TfL Open Data · National Rail timetables · Bus Open Data Service, Open Government "
                   "Licence")
LSOA_ID = re.compile(r"^uk:lsoa:E\d{8}$")

CAVEAT_MODEL = ("Minutes run between neighbourhood centres on TfL timetables. National Rail is not modelled, so south "
                "London can read slower. The Overground and Elizabeth line are a frequency approximation.")
CAVEAT_MODEL_ALL = ("Minutes run between neighbourhood centres on published timetables for trains, the Tube, buses, "
                    "trams, coaches and boats. Delays and engineering work on the day are not in them.")
CAVEAT_STREET = {"walk": "Minutes are a street route between neighbourhood centres at 4.8 km/h.",
                 "cycle": "Minutes are a street route between neighbourhood centres at observed London cycling speed.",
                 "car": "Minutes are a street route between neighbourhood centres at morning-peak speeds. Parking, the "
                        "congestion charge and ULEZ are not part of the time."}
# England's street minutes use London's calibration, and a car tile routes only inside its box plus 60 km.
CAVEAT_STREET_ENGLAND = {
    "walk": CAVEAT_STREET["walk"],
    "cycle": "Minutes are a street route between neighbourhood centres at London's observed cycling speed, used "
             "outside London too.",
    "car": "Minutes are a street route between neighbourhood centres at morning-peak speeds. Parking is not part of "
           "the time. Drives that leave about 150 km around the start are missing, so a long drive may read as out of "
           "reach."}
# England from TTM 2023 (deploy/routing/ttm_reach.py, docs/reach-map.md section 14): the tile `ttm2023` marks it. Its
# departure windows replace the band's hour, its p25-p75 sits in the p10-p90 bytes, and its walk is TTM's.
TTM_TILE = "ttm2023"
TTM_DEPARTURE = {"weekday-am": "Weekday 07:00-10:00", "late-evening": "Weekday 21:00-24:00"}
ATTRIBUTION_TTM = ("Travel times: TTM 2023, Urban Big Data Centre, University of Glasgow (Verduzco Torres and "
                   "McArthur), Open Government Licence")
CAVEAT_MODEL_TTM = ("Minutes come from TTM 2023 (University of Glasgow): published timetables of 2023 between 2011 "
                    "neighbourhood centres, departures 07:00-10:00 or 21:00-24:00, the range the middle half of those "
                    "departures. Against Google Maps on 22 routes outside London it was 9 minutes off on average.")
CAVEAT_WALK_TTM = ("Walking minutes come from TTM 2023 (University of Glasgow): a street route between neighbourhood "
                   "centres at 4.8 km/h.")
CAVEAT_EXACT_PIN = ("Minutes to the pin blend the 4 neighbourhood centres nearest it, weighted by distance: walking, "
                    "cycling and driving at each one's pace over the line from the area's centre to the pin, public "
                    "transport capped by a walk from that centre.")
CAVEAT_WITHHELD = "time_band is not available yet: minutes are for weekday 08:00-09:00."
CAVEAT_NOT_LOADED = "The time band is not loaded: minutes are for weekday 08:00-09:00."

BANDS_SQL = """-- reach:bands
SELECT DISTINCT mode, band, matrix_version FROM reach_matrix WHERE network_release_id = %s"""

ORDER_SQL = """-- reach:order
SELECT destination_geography_id FROM reach_matrix WHERE network_release_id = %s AND mode = %s AND band = %s
ORDER BY destination_geography_id COLLATE "C\""""

ROW_SQL = """-- reach:row
SELECT matrix_version, p10, p50, p90 FROM reach_matrix
WHERE network_release_id = %s AND mode = %s AND band = %s AND destination_geography_id = %s"""

ENGLAND_BANDS_SQL = """-- reach:england-bands
SELECT mode, band, matrix_version, computed, tiles FROM reach_sparse_band
WHERE network_release_id = %s AND coverage = 'england'"""

ENGLAND_ORDER_SQL = """-- reach:england-order
SELECT order_hash, ids FROM reach_order WHERE network_release_id = %s AND coverage = 'england'"""

ENGLAND_ROW_SQL = """-- reach:england-row
SELECT b.matrix_version, s.origins, s.p10, s.p50, s.p90 FROM reach_sparse s
JOIN reach_sparse_band b USING (network_release_id, coverage, mode, band)
WHERE s.network_release_id = %s AND s.coverage = 'england' AND s.mode = %s AND s.band = %s
  AND s.destination_geography_id = %s"""


def _weak_reason(band: str | None, matrix: str = TFL_ONLY) -> str | None:
    """Why this band under-reports on this matrix, None when it does not."""
    if band not in BANDS:
        return None
    return BANDS[band].get("weakReasonAll") if matrix == TRANSIT_ALL else BANDS[band]["weakReason"]


def caveat_weak(band: str, matrix: str = TFL_ONLY) -> str:
    return f"This time band under-reports: {_weak_reason(band, matrix)}. An area with no trip here may still have one."


def caveat_far_pin(km: float) -> str:
    return f"The pin is {km} km from its area's centre, so minutes may differ more than the range."


def is_weak(band: str | None, matrix: str = TFL_ONLY) -> bool:
    return _weak_reason(band, matrix) is not None


def _allowed(band: str, matrix: str = TFL_ONLY) -> bool:
    return feature_flags.reach_map() and (feature_flags.reach_weak_bands() or not is_weak(band, matrix))


def band_day(day: datetime.date, band: str) -> datetime.date:
    """The day a band's TfL check asks about: `day` (live_tfl.journey_date), or the Saturday after it."""
    return day + datetime.timedelta(days=(5 - day.weekday()) % 7) if band == "saturday" else day


def reach_range(p10: int, p90: int) -> list[int]:
    """[quick, slow] whole minutes of a cell: the hour's spread plus the model's margin; a 255 p90 reads as the cap."""
    high = REACH_CAP_MINUTES if p90 == REACH_UNREACHABLE else min(REACH_CAP_MINUTES, p90 + REACH_RANGE_MARGIN)
    return [max(0, p10 - REACH_RANGE_MARGIN), high]


def spread(p10: int, p90: int) -> list[int | None]:
    return [p10, None if p90 == REACH_UNREACHABLE else p90]


def fact_basis(band: str, exact: bool = False, source: str | None = None) -> str:
    """What a matrix minute is, in the words of get_commute's per-mode fact; `exact`: blended to the pin itself;
    `source` TTM_TILE: England's minutes from TTM 2023."""
    between = "from area centres to the pin" if exact else "between area centres"
    if band == STREET_BAND:
        return f"Street route {between}" + (" (TTM 2023)" if source == TTM_TILE else "")
    if source == TTM_TILE:
        return (f"{BANDS[band]['label']} departures {TTM_DEPARTURE.get(band, '')[8:]} {between} (TTM 2023; median, "
                f"range the middle half of departures plus {REACH_RANGE_MARGIN} minutes each side)")
    return (f"{BANDS[band]['label']} departures {between} (median; range is the hour's spread plus "
            f"{REACH_RANGE_MARGIN} minutes each side)")


def loaded_matrices(connection: Any, network: Mapping[str, Any] | None) -> dict[str, dict[str, str]]:
    """{mode: {band: matrix_version}} loaded for the network: empty without one, without rows or without the table.
    Only a found list is cached, so a table that appears is seen at once."""
    from . import commute

    if network is None:
        return {}
    key = (network["id"], "reach-bands")
    if key in commute._CACHE:
        return commute._CACHE[key]
    rows = commute._optional(connection, BANDS_SQL, (network["id"],)) or []
    if not rows:
        return {}

    def grouped() -> dict[str, dict[str, str]]:
        out: dict[str, dict[str, str]] = {}
        for row in rows:
            out.setdefault(row["mode"], {})[row["band"]] = row["matrix_version"]
        return out
    return commute._cached(key, grouped)


def _england_bands(connection: Any, network: Mapping[str, Any] | None) -> dict[str, dict[str, dict]]:
    """{mode: {band: {version, computed}}} of the England matrix: empty with its flag off (no SQL), without a network,
    rows or the table. Only a found list is cached."""
    from . import commute

    if network is None or not feature_flags.reach_england():
        return {}
    key = (network["id"], "reach-bands-england")
    if key in commute._CACHE:
        return commute._CACHE[key]
    rows = commute._optional(connection, ENGLAND_BANDS_SQL, (network["id"],)) or []
    if not rows:
        return {}

    def grouped() -> dict[str, dict[str, dict]]:
        out: dict[str, dict[str, dict]] = {}
        for row in rows:
            out.setdefault(row["mode"], {})[row["band"]] = {"version": row["matrix_version"],
                                                            "computed": bytes(row["computed"]),
                                                            "tiles": list(row.get("tiles") or [])}
        return out
    return commute._cached(key, grouped)


def england_from_ttm(connection: Any, network: Mapping[str, Any] | None, matrix: str = TRANSIT_ALL) -> bool:
    """Whether England's `matrix` (transit by default) is TTM 2023's (one tile, `ttm2023`) rather than our own tiles:
    each matrix is judged alone, since our street modes sit beside TTM's transit (section 15.1)."""
    bands = _england_bands(connection, network).get(matrix, {})
    return bool(bands) and all(entry.get("tiles") == [TTM_TILE] for entry in bands.values())


def england_matrices(connection: Any, network: Mapping[str, Any] | None) -> dict[str, dict[str, str]]:
    """{mode: {band: matrix_version}} of the England matrix, as loaded_matrices for London's."""
    return {mode: {band: entry["version"] for band, entry in bands.items()}
            for mode, bands in _england_bands(connection, network).items()}


def one_map_matrices(connection: Any, network: Mapping[str, Any] | None) -> dict[str, dict[str, str]]:
    """England's {mode: {band: version}} with London's joined in (section 15, one map): a London destination's row
    takes London's own minutes for London origins, so a band or mode London holds is ready before England has it.
    London's served transit matrix stands for England's all-transport one; a version present in both reads "eng+lon"."""
    england = england_matrices(connection, network)
    london = loaded_matrices(connection, network)
    served = transit_matrix(london)
    out = {mode: dict(bands) for mode, bands in england.items()}
    for mode, bands in london.items():
        if mode in (TFL_ONLY, TRANSIT_ALL) and mode != served:
            continue
        joined = out.setdefault(TRANSIT_ALL if mode == served else mode, {})
        for band, version in bands.items():
            joined[band] = f"{joined[band]}+{version}" if band in joined else version
    return out


def _london_positions(connection: Any, network: Mapping[str, Any]) -> list[tuple[int, int]]:
    """(London index, England index) of every London LSOA England's order holds."""
    from . import commute

    def positions() -> list[tuple[int, int]]:
        london = _order(connection, network, loaded_matrices(connection, network))
        england = _order(connection, network, {}, ENGLAND)
        return [(at, england["index"][area]) for at, area in enumerate(london["ids"]) if area in england["index"]]
    return commute._cached((network["id"], "reach-london-in-england"), positions)


def _one_map_row(connection: Any, network: Mapping[str, Any], mode: str, band: str, lsoa_id: str,
                 london_ok: bool, england_ok: bool) -> dict | None:
    """A destination's row in England's order: England's minutes, then London's own for London origins when London's
    matrix holds the destination. None when neither has it."""
    london = loaded_matrices(connection, network)
    london_matrix = mode if mode in STREET_MODES else transit_matrix(london)
    england_matrix = mode if mode in STREET_MODES else TRANSIT_ALL
    found = _row(connection, network, england_matrix, band, lsoa_id, ENGLAND) if england_ok else None
    inner = None
    if london_ok and lsoa_id in _order(connection, network, london)["index"]:
        inner = _row(connection, network, london_matrix, band, lsoa_id)
    if inner is None:
        return found
    length = len(_order(connection, network, {}, ENGLAND)["ids"])
    cells = {key: bytearray(found[key]) if found else bytearray([REACH_UNREACHABLE]) * length
             for key in ("p10", "p50", "p90")}
    computed = bytearray(found["computed"]) if found and found.get("computed") is not None else bytearray((length + 7) // 8)
    for at, index in _london_positions(connection, network):
        for key in cells:
            cells[key][index] = inner[key][at]
        computed[index >> 3] |= 0x80 >> (index & 7)
    version = "+".join(entry["matrix_version"] for entry in (found, inner) if entry)
    return {"matrix_version": version, "computed": bytes(computed), **{key: bytes(value) for key, value in cells.items()}}


def _computed(bits: bytes | None, index: int) -> bool:
    """Whether origin `index` was routed: a bit per origin, most significant first; London's (None) has them all."""
    return bits is None or bool(bits[index >> 3] & (0x80 >> (index & 7)))


def transit_matrix(loaded: Mapping[str, Any]) -> str:
    """The transit matrix to serve: all transport with its flag on and the matrix loaded, else TfL's alone."""
    return TRANSIT_ALL if feature_flags.reach_all_transport() and TRANSIT_ALL in loaded else TFL_ONLY


def covers_rail(via: Mapping[str, Any] | None) -> bool:
    """Whether a route carries National Rail itself, so no rail estimate or caveat belongs beside it."""
    return via is not None and via.get("matrix") == TRANSIT_ALL


def _indexed(ids: list[str]) -> dict:
    return {"ids": ids, "index": {area: index for index, area in enumerate(ids)},
            "hash": hashlib.sha256("\n".join(ids).encode()).hexdigest()[:12]}


def _order(connection: Any, network: Mapping[str, Any], loaded: Mapping[str, Mapping[str, str]],
           coverage: str = LONDON) -> dict:
    """The published LSOA order, shared by every mode and band of a release and coverage: {ids, index, hash}.
    London's is reach_matrix's destinations; England's is reach_order's ids (every England LSOA)."""
    from . import commute

    if coverage == ENGLAND:
        def england() -> dict:
            rows = list(connection.execute(ENGLAND_ORDER_SQL, (network["id"],)))
            return _indexed(list(rows[0]["ids"]) if rows else [])
        return commute._cached((network["id"], "reach-order-england"), england)

    def load() -> dict:
        mode, bands = next(iter(sorted(loaded.items())))
        band = next(iter(sorted(bands)))
        ids = [row["destination_geography_id"] for row in connection.execute(ORDER_SQL, (network["id"], mode, band))]
        return _indexed(ids)
    return commute._cached((network["id"], "reach-order"), load)


def _dense(found: Mapping[str, Any], length: int) -> dict:
    """An England row as London's: a byte per origin in the order, 255 where it is not listed. A street mode stores
    p50 alone, so p10 and p90 repeat it."""
    origins = bytes(found["origins"])
    listed = struct.unpack(f"<{len(origins) // 2}H", origins)
    out = {}
    for key in ("p10", "p50", "p90"):
        values = bytes(found[key] if found[key] is not None else found["p50"])
        cells = bytearray([REACH_UNREACHABLE]) * length
        for origin, value in zip(listed, values):
            cells[origin] = value
        out[key] = bytes(cells)
    return out


def _row(connection: Any, network: Mapping[str, Any], matrix: str, band: str, lsoa_id: str,
         coverage: str = LONDON) -> dict | None:
    """One destination's {matrix_version, p10, p50, p90}, dense in the coverage's order; England's also carries
    `computed` (its band's routed origins). None when the destination has no row."""
    if coverage != ENGLAND:
        rows = list(connection.execute(ROW_SQL, (network["id"], matrix, band, lsoa_id)))
        return dict(rows[0]) if rows else None
    entry = _england_bands(connection, network).get(matrix, {}).get(band)
    rows = list(connection.execute(ENGLAND_ROW_SQL, (network["id"], matrix, band, lsoa_id))) if entry else []
    if not rows:
        return None
    order = _order(connection, network, {}, ENGLAND)
    return {"matrix_version": rows[0]["matrix_version"], "computed": entry["computed"],
            **_dense(rows[0], len(order["ids"]))}


def _cells(order: Mapping[str, Any], found: Mapping[str, Any], cells: list | None = None) -> dict:
    """{origin: (p10, p50, p90)} of a row (or of `cells` blended from rows), 255 kept; an origin England has not
    routed is left out, so the caller falls back to today's estimate for it."""
    computed = found.get("computed")
    values = cells if cells is not None else zip(found["p10"], found["p50"], found["p90"])
    return {area: cell for index, (area, cell) in enumerate(zip(order["ids"], values)) if _computed(computed, index)}


def pin_weights(points: list[Any], latitude: float, longitude: float, k: int = EXACT_PIN_NEIGHBOURS) -> list[tuple[int, float]]:
    """The k area points nearest an exact pin, by index in the order, with weights 1/km² (floored at 50 m) that sum
    to 1, nearest first. `points` is [lon, lat] per area, None where an area has none. web/src/lib/reach.ts does
    the same sums."""
    near = sorted((personal_places.haversine_km(latitude, longitude, point[1], point[0]), index)
                  for index, point in enumerate(points) if point is not None)[:k]
    raw = [(index, 1 / max(km, EXACT_PIN_FLOOR_KM) ** EXACT_PIN_POWER) for km, index in near]
    total = sum(weight for _, weight in raw)
    return [(index, weight / total) for index, weight in raw]


def walk_minutes(at: list[float], point: list[float]) -> float:
    """A street walk between two [lon, lat] points: the line at personal_places.DETOUR, 80 m a minute."""
    km = personal_places.haversine_km(at[1], at[0], point[1], point[0])
    return km * 1000 * personal_places.DETOUR / EXACT_PIN_WALK_METRES_PER_MINUTE


def _whole(value: float) -> int:
    """Half up, as JavaScript's Math.round, so the map and the tools round alike."""
    return math.floor(value + 0.5)


def blend_cells(rows: list[Mapping[str, Any]], weights: list[float], walks: list[float | None] | None = None,
                mode: str = "transit", hops: list[list[float | None]] | None = None) -> list[tuple[int, int, int]]:
    """An exact pin's (p10, p50, p90) per origin from its neighbours' rows (pin_weights). A neighbour counts where its
    p50 has a trip; under half the weight with one, the cell is 255. p90 is 255 when a counted neighbour's is.
    `walks` is the line walk (walk_minutes) from each origin's point to the pin; `hops[n]` the same from each origin's
    point to neighbour n's. Street ways (EXACT_PIN_PACE_MODES) scale each counted neighbour at least
    EXACT_PIN_PACE_MIN_KM from the origin by walk / hop, so a river or the origin's own centre among the neighbours
    keeps its pace; with none that far the mean stands. Transit's walk caps every value within the cap: next door,
    walking wins. The line at the way's top speed (EXACT_PIN_FLOOR_METRES_PER_MINUTE) is a floor for all; a floor past
    the cap is 255."""
    top = EXACT_PIN_FLOOR_METRES_PER_MINUTE["transit" if mode == "transit-all" else mode]
    street = mode in EXACT_PIN_PACE_MODES
    near = EXACT_PIN_PACE_MIN_KM * 1000 * personal_places.DETOUR / EXACT_PIN_WALK_METRES_PER_MINUTE  # as a walk
    out = []
    for origin in range(len(rows[0]["p50"]) if rows else 0):
        cells = [(row["p10"][origin], row["p50"][origin], row["p90"][origin]) for row in rows]
        walk = walks[origin] if walks else None
        counted = [(weight, cell, hops[at][origin] if hops else None)
                   for at, (weight, cell) in enumerate(zip(weights, cells)) if cell[1] != REACH_UNREACHABLE]
        share = sum(weight for weight, _, _ in counted)
        paced = [(weight, cell, walk / hop) for weight, cell, hop in counted
                 if street and walk is not None and hop is not None and hop >= near]
        if share < EXACT_PIN_MIN_SHARE:
            value = (REACH_UNREACHABLE,) * 3
        else:
            used = paced or [(weight, cell, 1.0) for weight, cell, _ in counted]
            total = sum(weight for weight, _, _ in used)

            def mean(at: int) -> int:
                return _whole(sum(weight * cell[at] * scale for weight, cell, scale in used) / total)
            slow = REACH_UNREACHABLE if any(cell[2] == REACH_UNREACHABLE for _, cell, _ in counted) else mean(2)
            value = (mean(0), mean(1), slow)
        if walk is not None:
            cap = _whole(walk)
            floor = _whole(walk * EXACT_PIN_WALK_METRES_PER_MINUTE / (personal_places.DETOUR * top))
            if cap <= REACH_CAP_MINUTES and not street:
                value = tuple(min(part, cap) for part in value)
            value = tuple(REACH_UNREACHABLE if part == REACH_UNREACHABLE or max(part, floor) > REACH_CAP_MINUTES
                          else max(part, floor) for part in value)
        out.append(value)
    return out


def _exact_cells(connection: Any, network: Mapping[str, Any], matrix: str, band: str, order: Mapping[str, Any],
                 target: Mapping[str, Any], coverage: str = LONDON) -> tuple[dict, list[dict]] | None:
    """{origin: (p10, p50, p90)} to the exact point, and the neighbours blended; None when a row is missing."""
    by_id = {row["geography_id"]: row for row in personal_places.area_points(connection, _active_release_id(connection))}
    # The points meta publishes, at four decimals, so the browser's sums give the same minutes.
    points = [[round(by_id[area]["lon"], 4), round(by_id[area]["lat"], 4)] if area in by_id else None
              for area in order["ids"]]
    weights = pin_weights(points, target["latitude"], target["longitude"])
    rows = [_row(connection, network, matrix, band, order["ids"][index], coverage) for index, _ in weights]
    if not weights or any(row is None for row in rows):
        return None
    at = [target["longitude"], target["latitude"]]
    walks = [None if point is None else walk_minutes(at, point) for point in points]
    hops = [[None if point is None else walk_minutes(points[index], point) for point in points]
            for index, _ in weights] if matrix in EXACT_PIN_PACE_MODES else None
    cells = blend_cells(rows, [weight for _, weight in weights], walks, matrix, hops)
    return _cells(order, rows[0], cells), [{"id": order["ids"][index], "weight": round(weight, 4)}
                                            for index, weight in weights]


def _band_entry(band: Mapping[str, Any], versions: Mapping[str, str], matrix: str) -> dict:
    if not _allowed(band["id"], matrix):
        status = "withheld"
    else:
        status = "ready" if band["id"] in versions else "not-loaded"
    weak = is_weak(band["id"], matrix)
    return {"id": band["id"], "label": band["label"], "departure": band["departure"],
            "confidence": "low" if weak else "normal", "status": status,
            "version": versions[band["id"]] if status == "ready" else None,
            "caveat": caveat_weak(band["id"], matrix) if weak else None}


def _mode_entry(mode: Mapping[str, Any], loaded: Mapping[str, Mapping[str, str]], matrix: str,
                coverage: str = LONDON) -> dict:
    if mode["id"] == "transit":
        status, version = ("ready" if loaded.get(matrix) else "not-loaded"), None
    elif not feature_flags.reach_street_modes():
        status, version = "withheld", None
    else:
        version = loaded.get(mode["id"], {}).get(STREET_BAND)
        status = "ready" if version else "not-loaded"
    caveat = None if mode["id"] == "transit" else (CAVEAT_STREET_ENGLAND if coverage == ENGLAND
                                                   else CAVEAT_STREET)[mode["id"]]
    return {"id": mode["id"], "label": mode["label"], "status": status, "version": version, "caveat": caveat}


def _meta_shape(coverage: str = LONDON) -> dict:
    return {"schemaVersion": "reach-meta.v1", "available": False, "reason": "withheld", "withheld": ["reachMap"],
            "coverage": coverage, "networkReleaseId": None, "orderHash": None, "order": None, "points": None, "nationalRailOnly": None,
            "transitSource": None, "modes": None, "unreachable": REACH_UNREACHABLE, "capMinutes": REACH_CAP_MINUTES,
            "rangeMarginMinutes": REACH_RANGE_MARGIN, "defaultBand": None, "bands": None, "attribution": None,
            "caveats": None, "pinBlend": None}


def pin_blend() -> dict | None:
    """The exact-pin rule the browser applies to a tap (pin_weights, blend_cells), or None with its flag off."""
    if not feature_flags.reach_exact_pins():
        return None
    return {"neighbours": EXACT_PIN_NEIGHBOURS, "power": EXACT_PIN_POWER, "floorKm": EXACT_PIN_FLOOR_KM,
            "minShare": EXACT_PIN_MIN_SHARE, "walkMetresPerMinute": EXACT_PIN_WALK_METRES_PER_MINUTE,
            "detour": personal_places.DETOUR, "floorMetresPerMinute": dict(EXACT_PIN_FLOOR_METRES_PER_MINUTE),
            "paceMinKm": EXACT_PIN_PACE_MIN_KM, "paceModes": list(EXACT_PIN_PACE_MODES)}


def meta_withheld(coverage: str = LONDON) -> dict:
    """The flag off: every key kept, no database read. England's meta with CLOSE_KNIT_REACH_ENGLAND off names it."""
    if coverage == ENGLAND and feature_flags.reach_map():
        return {**_meta_shape(ENGLAND), "withheld": ["reachEngland"]}
    return _meta_shape(coverage)


def meta(connection: Any, release_id: str, coverage: str = LONDON) -> dict:
    """The order and the bands (reach-meta.v1), fetched once when reach opens. `coverage` england: the England
    matrix's order (every England LSOA) and bands, behind CLOSE_KNIT_REACH_ENGLAND."""
    from . import commute

    if coverage == ENGLAND and not feature_flags.reach_england():
        return meta_withheld(ENGLAND)
    network = commute.active_network(connection)
    loaded = one_map_matrices(connection, network) if coverage == ENGLAND else loaded_matrices(connection, network)
    matrix = TRANSIT_ALL if coverage == ENGLAND else transit_matrix(loaded)
    all_transport = matrix == TRANSIT_ALL
    versions = loaded.get(matrix, {})
    bands = [_band_entry(band, versions, matrix) for band in REACH_BANDS]
    ready = any(band["status"] == "ready" for band in bands)
    body = {**_meta_shape(coverage), "available": ready,
            "reason": None if ready else "withheld" if versions else "not-loaded",
            "withheld": feature_flags.withheld(("reachWeakBands", "reachAllTransport", "reachStreetModes",
                                                "reachExactPins")),
            "pinBlend": pin_blend(),
            "networkReleaseId": network["id"] if network else None, "defaultBand": DEFAULT_BAND, "bands": bands,
            "transitSource": "all" if all_transport else "tfl",
            "modes": [_mode_entry(mode, loaded, matrix, coverage) for mode in REACH_MODES],
            "attribution": ATTRIBUTION_ALL if all_transport else ATTRIBUTION,
            "caveats": [CAVEAT_MODEL_ALL if all_transport else CAVEAT_MODEL]}
    if coverage == ENGLAND and england_from_ttm(connection, network):
        for entry in body["bands"]:
            entry["departure"] = TTM_DEPARTURE.get(entry["id"], entry["departure"])
        for entry in body["modes"]:
            ttm_walk = entry["id"] == "walk" and england_from_ttm(connection, network, "walk")
            entry["caveat"] = CAVEAT_WALK_TTM if ttm_walk else entry["caveat"]
        body.update(attribution=ATTRIBUTION_TTM, caveats=[CAVEAT_MODEL_TTM])
    if not versions:
        return body
    order = _order(connection, network, loaded, coverage)
    points = {row["geography_id"]: [round(row["lon"], 4), round(row["lat"], 4)]
              for row in personal_places.area_points(connection, release_id)}
    rail = () if all_transport else commute.national_rail_only(connection, network_id=network["id"])
    return {**body, "orderHash": order["hash"], "order": order["ids"],
            "points": [points.get(area) for area in order["ids"]],
            "nationalRailOnly": [order["index"][area] for area in rail if area in order["index"]]}


def _row_shape(lsoa_id: str, band: str, reason: str | None, withheld: list[str], mode: str = "transit",
               coverage: str = LONDON) -> dict:
    return {"schemaVersion": "reach-row.v1", "available": False, "reason": reason, "withheld": withheld,
            "lsoaId": lsoa_id, "mode": mode, "band": band, "coverage": coverage, "matrixVersion": None,
            "orderHash": None, "encoding": None, "length": None, "p10": None, "p50": None, "p90": None,
            "computed": None}


def row_withheld(lsoa_id: str, band: str, mode: str = "transit", coverage: str = LONDON) -> dict | None:
    """A row its flag closes: every key kept, no database read. A weak band is judged again once the matrix is known,
    because it depends on which one is served. None: go on."""
    if not feature_flags.reach_map():
        return _row_shape(lsoa_id, band, "withheld", ["reachMap"], mode, coverage)
    if coverage == ENGLAND and not feature_flags.reach_england():
        return _row_shape(lsoa_id, STREET_BAND if mode in STREET_MODES else band, "withheld", ["reachEngland"], mode,
                          ENGLAND)
    if mode in STREET_MODES:
        closed = not feature_flags.reach_street_modes()
        return _row_shape(lsoa_id, STREET_BAND, "withheld", ["reachStreetModes"], mode) if closed else None
    if feature_flags.reach_all_transport() or _allowed(band):
        return None
    return _row_shape(lsoa_id, band, "withheld", ["reachWeakBands"], mode)


def row(connection: Any, lsoa_id: str, band: str, mode: str = "transit", coverage: str = LONDON) -> dict | None:
    """One destination's row (reach-row.v1); None for a valid id the loaded band has no row for (outside London's
    order, or with `coverage` england outside the tiles routed). England's row is dense in England's order, as
    London's, and `computed` says which origins were routed (base64, a bit per origin, most significant first)."""
    from . import commute

    network = commute.active_network(connection)
    loaded = england_matrices(connection, network) if coverage == ENGLAND else loaded_matrices(connection, network)
    matrix = mode if mode in STREET_MODES else TRANSIT_ALL if coverage == ENGLAND else transit_matrix(loaded)
    band = STREET_BAND if mode in STREET_MODES else band
    if mode not in STREET_MODES and not _allowed(band, matrix):
        return _row_shape(lsoa_id, band, "withheld", ["reachWeakBands"], mode, coverage)
    if coverage == ENGLAND:
        london = loaded_matrices(connection, network)
        london_ok = band in london.get(mode if mode in STREET_MODES else transit_matrix(london), {})
        england_ok = band in loaded.get(matrix, {})
        if not (london_ok or england_ok) or lsoa_id not in _order(connection, network, loaded, ENGLAND)["index"]:
            return _row_shape(lsoa_id, band, "not-loaded", [], mode, coverage) if not (london_ok or england_ok) else None
        found = _one_map_row(connection, network, mode, band, lsoa_id, london_ok, england_ok)
        if found is None:
            return _row_shape(lsoa_id, band, "not-loaded", [], mode, coverage) if not england_ok else None
    else:
        if band not in loaded.get(matrix, {}):
            return _row_shape(lsoa_id, band, "not-loaded", [], mode, coverage)
        found = _row(connection, network, matrix, band, lsoa_id, coverage)
        if found is None:
            return None
    computed = found.get("computed")
    return {**_row_shape(lsoa_id, band, None, [], mode, coverage), "available": True,
            "matrixVersion": found["matrix_version"],
            "orderHash": _order(connection, network, loaded, coverage)["hash"], "encoding": "base64-u8",
            "length": len(found["p50"]),
            **{key: base64.b64encode(bytes(found[key])).decode("ascii") for key in ("p10", "p50", "p90")},
            "computed": base64.b64encode(computed).decode("ascii") if computed is not None else None}


def _pin_area(connection: Any, target: Mapping[str, Any]) -> str | None:
    """The LSOA a pinned point lies in, whatever the request's scope: the order says whether reach holds it."""
    from .evidence import AREA_AT_SQL

    rows = list(connection.execute(AREA_AT_SQL.replace("{scope}", ""), (target["longitude"], target["latitude"])))
    return rows[0]["id"] if rows else None


def _active_release_id(connection: Any) -> str | None:
    from .evidence import ACTIVE_RELEASE_SQL

    rows = list(connection.execute(ACTIVE_RELEASE_SQL))
    return rows[0]["release_id"] if rows else None


def _band_of(place: Mapping[str, Any], versions: Mapping[str, str], matrix: str) -> str | None:
    """The band a place's minutes come from: the one asked for when it is allowed and loaded, else the morning's;
    None when the morning is not loaded either."""
    asked = place.get("timeBand")
    if asked and _allowed(asked, matrix) and asked in versions:
        return asked
    return DEFAULT_BAND if DEFAULT_BAND in versions else None


def _matrix_band(place: Mapping[str, Any], loaded: Mapping[str, Mapping[str, str]], street: bool,
                 ) -> tuple[str, str | None]:
    """The matrix and band a place reads from these loaded matrices; band None when none fits."""
    matrix = place["mode"] if street else transit_matrix(loaded)
    versions = loaded.get(matrix, {})
    band = (STREET_BAND if STREET_BAND in versions else None) if street else _band_of(place, versions, matrix)
    return matrix, band


def place_via(connection: Any, network: Mapping[str, Any] | None, place: Mapping[str, Any]) -> dict | None:
    """A pinned place's route through the matrix (the table in docs/reach-map.md section 6), or None for today's
    answer. `cells` holds {origin: (p10, p50, p90)}, 255 kept. No walk is added: a pin sits about as often nearer its
    stop than the area's point as further from it. A pin outside London's order reads England's matrix with
    CLOSE_KNIT_REACH_ENGLAND (`coverage: england`); an origin England has not routed is not in `cells`."""
    from . import commute

    target = place["target"]
    mode = place.get("mode")
    street = mode in STREET_MODES and feature_flags.reach_street_modes()
    if not feature_flags.reach_map() or target["kind"] != "point" or (mode != "transit" and not street) \
            or target.get("_airport") or place.get("_anyOf"):
        return None
    loaded = loaded_matrices(connection, network)
    matrix, band = _matrix_band(place, loaded, street)
    coverage, pin = None, None
    if band is not None:
        # The hub path is the calibrated one in the morning and for the streets, but it has no National Rail.
        if (street or (band == DEFAULT_BAND and matrix != TRANSIT_ALL)) and commute.nearest_hub(
                commute.hubs(connection, network["id"]), target["latitude"], target["longitude"],
                commute.place_snap_km(target)):
            return None
        order = _order(connection, network, loaded)
        pin = _pin_area(connection, target)
        coverage = LONDON if pin in order["index"] else None
    if coverage is None:
        england = england_matrices(connection, network)  # {} with the flag off: London's answer as before
        matrix, band = _matrix_band(place, england, street)
        if band is None:
            return None
        order = _order(connection, network, england, ENGLAND)
        pin = pin or _pin_area(connection, target)
        if pin not in order["index"]:
            return None
        coverage = ENGLAND
    found = _row(connection, network, matrix, band, pin, coverage)
    point = personal_places.area_point(connection, _active_release_id(connection), pin)
    if found is None or point is None:
        return None
    km = personal_places.haversine_km(target["latitude"], target["longitude"], point["lat"], point["lon"])
    exact = _exact_cells(connection, network, matrix, band, order, target, coverage) \
        if feature_flags.reach_exact_pins() else None
    cells = exact[0] if exact else _cells(order, found)
    return {"kind": "area-matrix", "id": pin, "mode": mode, "matrix": matrix, "band": band,
            "weak": is_weak(band, matrix), "latitude": point["lat"], "longitude": point["lon"], "km": round(km, 2),
            "lastLegMinutes": 0, "matrixVersion": found["matrix_version"], "cells": cells,
            **({"exact": True, "blend": exact[1]} if exact else {}),
            **({"coverage": ENGLAND} if coverage == ENGLAND else {}),
            **({"source": TTM_TILE} if coverage == ENGLAND and england_from_ttm(connection, network, matrix) else {})}


def minutes(via: Mapping[str, Any]) -> dict[str, int | None]:
    """{origin: p50} as place_rows reads a hub's minutes. A normal band's 255 is None, out of reach; a weak band's
    leaves the key out, so the row is the lower bound: "no trip found" never rules an area out."""
    out: dict[str, int | None] = {}
    for origin, (_, p50, _) in via["cells"].items():
        if p50 != REACH_UNREACHABLE:
            out[origin] = p50
        elif not via["weak"]:
            out[origin] = None
    return out


def caveats(connection: Any, network: Mapping[str, Any] | None, places: list[Mapping[str, Any]],
            area_id: str | None = None) -> list[str]:
    """What an answer must say for these places: how the matrix works when it was used (from `area_id` in get_commute),
    and what became of a time band asked for. No SQL with the flag off."""
    out: list[str] = []
    for place in places:
        asked = place.get("timeBand")
        if not feature_flags.reach_map():
            out += [CAVEAT_WITHHELD] if asked else []
            continue
        via = place_via(connection, network, place)
        used = via is not None and (area_id is None or area_id in via["cells"])
        if used:
            street = CAVEAT_STREET_ENGLAND if via.get("coverage") == ENGLAND else CAVEAT_STREET
            if via.get("source") == TTM_TILE:
                out.append(CAVEAT_WALK_TTM if via["mode"] == "walk" else CAVEAT_MODEL_TTM)
            else:
                out.append(street[via["mode"]] if via["mode"] in STREET_MODES
                           else CAVEAT_MODEL_ALL if covers_rail(via) else CAVEAT_MODEL)
            out += [caveat_weak(via["band"], via["matrix"])] if via["weak"] else []
            out += [CAVEAT_EXACT_PIN] if via.get("exact") else []
            out += [caveat_far_pin(via["km"])] if via["km"] > FAR_PIN_KM else []
        if asked and not _allowed(asked):
            out.append(CAVEAT_WITHHELD)
        elif asked and asked != DEFAULT_BAND and place["target"]["kind"] == "point" \
                and place.get("mode") == "transit" and not (used and via["band"] == asked):
            out.append(CAVEAT_NOT_LOADED)
    return list(dict.fromkeys(out))


def may_matter(places: list[Mapping[str, Any]]) -> bool:
    """Whether caveats() can say anything: a band was asked for, or the flag is on and a place is pinned by transit."""
    modes = ("transit", *STREET_MODES) if feature_flags.reach_street_modes() else ("transit",)
    return any(place.get("timeBand") or (feature_flags.reach_map() and place["target"]["kind"] == "point"
                                         and place.get("mode") in modes) for place in places)


# ---- Several pins (docs/reach-map.md section 12): the map and find_areas judge them by the same three rules. ----
FAIREST_MARGIN_MINUTES = 10  # the fairest view keeps areas whose longest trip is this close to the best one


def combine_pins(minutes: list[list[int | None]], limits: list[int]) -> list[dict]:
    """Per area, from each pin's minutes (by area; 255 or None is no trip) and its own limit: meetsAll (every pin
    within its limit), longest (the slowest trip, None when a pin has none) and longestPin, and binding: the pin with
    the fewest minutes to spare, a pin with no trip first, the earlier pin on a tie. web/src/lib/reach.ts agrees."""
    out = []
    for cells in zip(*minutes):
        trips = [None if cell is None or cell == REACH_UNREACHABLE else cell for cell in cells]
        spare = [None if trip is None else limit - trip for trip, limit in zip(trips, limits)]
        binding = min(range(len(trips)), key=lambda pin: (spare[pin] is not None, spare[pin] or 0, pin))
        missing = [pin for pin, trip in enumerate(trips) if trip is None]
        longest_pin = missing[0] if missing else max(range(len(trips)), key=lambda pin: (trips[pin], -pin))
        out.append({"meetsAll": not missing and all(value >= 0 for value in spare),
                    "longest": None if missing else trips[longest_pin], "longestPin": longest_pin,
                    "binding": binding, "spare": spare[binding],
                    "total": None if missing else sum(trips)})
    return out


def fairest(combined: list[dict], margin: int = FAIREST_MARGIN_MINUTES) -> list[int]:
    """Indexes of the areas that meet every limit with the longest trip within `margin` of the best one, best first
    (longest, then the sum of the trips, then the index)."""
    meeting = sorted((entry["longest"], entry["total"], index) for index, entry in enumerate(combined)
                     if entry["meetsAll"])
    if not meeting:
        return []
    return [index for longest, _, index in meeting if longest <= meeting[0][0] + margin]
