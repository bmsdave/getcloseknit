"""find_areas answers big to small (docs/architecture/find-areas-levels.md): up to 3 lists for the user's scope
(London: boroughs, neighbourhoods, then value.areas; England: regions, local authorities, then areas), standouts
(great areas inside groups that rank low), one nearby group just outside the scope, and facts on every item.

The scoring is not changed: it groups what find_areas already computed for every area in scope.
- A group's score is the mean standing of its best tenth of areas, k = max(2, ceil(total / 10)) slots, filled by its
  fits (every must met, within budget); an empty slot counts 0. A group with no fit is scored on its near-fits
  (unverified or a stretch) and marked tier unverified.
- Facts are {key: [value, rating]} ([value] without a better end; a third element "md", "e" or "m" for modelled,
  estimate or measured minutes). The rating is a decile 1-10 within factScope toward defs[key].better. A group's
  value is the median over its fits. defs says once what each key counts.
- Names in words: a region or local authority by name, a neighbourhood (MSOA) by its HoC Library name with its
  nearest stations (near) and postcode district, an area as "<neighbourhood> · <outcode>".

The LSOA -> (MSOA, LAD, region) map with names is read once and kept HIERARCHY_TTL_SECONDS, as regions.py does.
"""
from __future__ import annotations

import bisect
import json
import logging
import math
import statistics
import sys
import threading
import time
from collections import Counter
from typing import Any, Callable, Mapping, NamedTuple

from . import answer_cache, coverage, decision, feature_flags, kinds

LOGGER = logging.getLogger(__name__)

class Place(NamedTuple):
    msoa: str
    msoa_name: str
    msoa_outcode: str | None
    lad: str
    lad_name: str
    region: str | None
    outcode: str | None


# kind as the enum, not ::text: the planner has no statistics for the cast and took ~2 s where this takes ~0.7 s.
HIERARCHY_SQL = """-- area-levels:hierarchy
SELECT l.id AS lsoa, m.id AS msoa, coalesce(ml.friendly_name, m.name) AS msoa_name,
  ml.postcode_district AS msoa_outcode, d.id AS lad, d.name AS lad_name, r.region_code,
  ll.postcode_district AS outcode
FROM area_geography l
JOIN area_geography m ON m.id = l.parent_id AND m.kind = 'msoa'
JOIN area_geography d ON d.id = m.parent_id
LEFT JOIN area_label ml ON ml.geography_id = m.id
LEFT JOIN area_label ll ON ll.geography_id = l.id
LEFT JOIN area_region r ON r.area_id = l.id
WHERE l.kind = 'lsoa'"""
# The nearest station of each listed area (lsoa_station_walk), for a neighbourhood's `near`.
STATIONS_SQL = """-- area-levels:stations
SELECT DISTINCT ON (w.geography_id) w.geography_id, s.name, w.median_minutes
FROM lsoa_station_walk w
JOIN station s ON s.id = w.station_id
JOIN product_release_member member ON member.source_release_id = w.source_release_id
WHERE member.release_id = (SELECT release_id FROM active_product_release) AND w.geography_id = ANY(%s)
ORDER BY w.geography_id, w.median_minutes"""
HIERARCHY_TTL_SECONDS = 600.0
FAILED_TTL_SECONDS = 30.0
NEAR_WALK_MINUTES = 12

MAX_ITEMS = 5
STANDOUTS = {"compact": 3, "full": 5}
COMPACT_FACTS = 16
# Bytes the levels may add to an answer (compact JSON); over it, CUT_ORDER applies (section 6).
LIMITS = {"compact": 12_000, "full": 18_000}
# A cold fact layer can cost a database read: past this many seconds the rest are warmed in the background.
FACT_LOAD_BUDGET_SECONDS = 1.0
ADDED_KEYS = ("segment", "detail", "factScope", "factOrder", "defs", "levels", "standouts", "nearby", "levelsBasis")
LEVEL_LABELS = {"region": "Regions", "lad": "Local authorities", "msoa": "Neighbourhoods", "lsoa": "Areas"}
LEVELS_BASIS = ("Groups rank by the mean standing of their best tenth of areas (at least 2) that meet every must within "
                "budget; fits/total count such areas, share is fits/total in %. f[key] = [value, decile 1-10 within "
                "factScope toward defs[key].better]; one number = no better end; md/e/m = modelled, estimate, measured. "
                "A group's value is the median of its fits. Group counts use the modelled minutes; live TfL checks only "
                "the listed areas.")
QUALITY_CODES = {"modelled": "md", "estimate": "e", "measured": "m"}
SEGMENTS = ("family", "first-time-buyer", "renter", "relocator", "landlord", "downsizer", "explorer")


class Fact(NamedTuple):
    layer: str | None  # the map layer read (load_fact_values); None: derived
    what: str
    unit: str
    better: str | None  # "low", "high" or None (no better end)
    src: str


# Extras in the area card's section order: Price, Getting around, Safety, Schools, Local places, Environment, Homes,
# Living costs. Census layers and religion never appear; income and social housing only when asked for.
FACTS = {
    "pt": Fact("hpi-change-5y", "Change in the house price index over 5 years", "%", None, "HM Land Registry UK HPI"),
    "stw": Fact("station-access", "Walk to the nearest station", "min", "low", "OpenStreetMap stations, walk model"),
    "cr": Fact("crime", "Street crimes per 1,000 residents a year (not split by time of day)", "/1k", "low",
               "police.uk"),
    "dis": Fact("disorder", "Anti-social behaviour, criminal damage and public order per 1,000 residents", "/1k",
                "low", "police.uk"),
    "rc": Fact("road-collisions", "Road collisions per 1,000 residents a year", "/1k", "low", "DfT STATS19"),
    "sch": Fact("good-schools-nearby", "State primaries within 1.5 km in England's top 25% for KS2 results", "n", "high",
                "DfE"),
    "gp": Fact("gp-walk", "Walk to the nearest GP surgery", "min", "low", "NHS ODS, walk model"),
    "shop": Fact("supermarket-walk", "Walk to the nearest supermarket", "min", "low", "OpenStreetMap, walk model"),
    "nz": Fact("noise", "Homes at 55 dB Lden or more from road, rail or aircraft (modelled)", "%", "low",
               "Defra strategic noise maps 2022"),
    "fl": Fact("flood-risk", "Homes at surface-water or river flood risk", "%", "low", "Environment Agency"),
    "no2": Fact("air-no2", "Yearly mean NO2 at homes (modelled)", "µg/m³", "low", "LAEI 2022 (GLA, TfL)"),
    "gc": Fact("nature-score", "Green space, trees and wildlife (percentile)", "pctl", "high", "Close Knit nature score"),
    "hs": Fact(None, "Houses among sales", "%", "high", "HM Land Registry Price Paid, 36 months"),
    "lh": Fact("leasehold-share", "Leasehold share of last year's sales", "%", None, "HM Land Registry Price Paid"),
    "epc": Fact("epc-share", "Homes with an EPC rated A-C (certificates up to 10 years old)", "%", "high",
                "EPC register"),
    "bb": Fact("broadband-gigabit", "Homes that can get gigabit broadband", "%", "high", "Ofcom Connected Nations"),
    "pop": Fact("planning-refusal-rate", "Planning applications refused", "%", None, "local planning authorities"),
    "ct": Fact("council-tax-band-mean", "Mean council tax band (A = 1 … H = 8)", "band", "low", "VOA"),
    "rent": Fact("typical-rent", "Typical private rent a month (local authority)", "£/mo", None, "ONS PIPR"),
    "yld": Fact(None, "Gross yield: local authority rent × 12 / typical price", "%", "high", "ONS PIPR, HM Land Registry"),
    "dep": Fact("deprivation", "Index of Multiple Deprivation decile (10 = least deprived)", "decile", "high",
                "MHCLG IoD 2025"),
}
LAYER_KEYS = {fact.layer: key for key, fact in FACTS.items() if fact.layer}
# Each segment's facts it did not ask for (at most 2): showing a criterion at search time changes what people choose.
SEGMENT_DEFAULTS = {"family": ("hs", "sch"), "first-time-buyer": ("lh", "pt"), "renter": ("cr", "ct"),
                    "relocator": ("cr", "ct"), "landlord": ("yld", "epc"), "downsizer": ("gp", "fl"), "explorer": ()}

_lock = threading.Lock()
_cache: tuple[float, dict[str, Place]] | None = None


def clear_cache() -> None:
    global _cache
    with _lock:
        _cache = None


def set_hierarchy_for_tests(places: Mapping[str, Place]) -> None:
    global _cache
    with _lock:
        _cache = (time.monotonic(), dict(places))


def _lad_id(area_id: str) -> str:
    return kinds.ID_PREFIX + area_id[len(kinds.OLD_ID_PREFIX):] if area_id.startswith(kinds.OLD_ID_PREFIX) else area_id


def _intern(value: str | None) -> str | None:
    return sys.intern(value) if value else value  # an MSOA's or LAD's names repeat on each of its LSOAs


def hierarchy(connect: Callable[[], Any] | None) -> dict[str, Place]:
    """lsoa -> Place, cached HIERARCHY_TTL_SECONDS; empty without a database."""
    global _cache
    now = time.monotonic()
    with _lock:
        if _cache is not None and now - _cache[0] < HIERARCHY_TTL_SECONDS:
            return _cache[1]
    places = None
    if connect is not None:
        try:
            with connect() as connection:
                places = {row["lsoa"]: Place(*(_intern(value) for value in (
                    row["msoa"], row["msoa_name"], row["msoa_outcode"], _lad_id(row["lad"]), row["lad_name"],
                    row["region_code"], row["outcode"]))) for row in connection.execute(HIERARCHY_SQL)}
        except Exception:  # noqa: BLE001 - no tables: no levels, the answer stands
            places = None
    with _lock:
        _cache = (now, places) if places else (now - HIERARCHY_TTL_SECONDS + FAILED_TTL_SECONDS, {})
    return places or {}


def _stations(connect: Callable[[], Any] | None, area_ids: list[str]) -> dict[str, str]:
    """area -> its nearest station's name within NEAR_WALK_MINUTES, for the listed areas only."""
    if connect is None or not area_ids:
        return {}
    try:
        with connect() as connection:
            return {row["geography_id"]: row["name"] for row in connection.execute(STATIONS_SQL, (area_ids,))
                    if row["median_minutes"] is not None and row["median_minutes"] <= NEAR_WALK_MINUTES}
    except Exception:  # noqa: BLE001 - no stations table: the item keeps its name
        answer_cache.spoil()
        return {}


def decile(value: float, pool: list[float], better: str | None) -> int | None:
    """1-10: the share of the (sorted) pool this value beats toward `better`, ties counting half."""
    if better not in ("low", "high") or not pool:
        return None
    below = bisect.bisect_left(pool, value)
    above = len(pool) - bisect.bisect_right(pool, value)
    beaten = (above if better == "low" else below) + (len(pool) - below - above) / 2
    return max(1, min(10, math.ceil(10 * beaten / len(pool))))


def _num(value: float) -> float | int:
    return int(round(value)) if abs(value) >= 10 else round(value, 1)


def segment_of(segment: str | None, profile: Mapping[str, Any]) -> str | None:
    """The segment asked for; else a rent search is a renter, a school place a family; else none."""
    if segment:
        return segment
    if profile.get("market") == "rent":
        return "renter"
    if any((item.get("kind") == "place" and (item.get("target") or {}).get("kind") in ("school", "school-filter"))
           or (item.get("kind") == "range" and item.get("layer") == "good-schools-nearby")
           for item in profile.get("criteria", [])):
        return "family"
    return None


def scope_lists(served: Any, zones: list[Mapping[str, Any]]) -> list[str]:
    """The lists for the request's scope, big to small, before the areas (section 2)."""
    if any(zone.get("kind") == "station" for zone in zones):
        return ["msoa"]
    boroughs = [zone for zone in zones if zone.get("kind") == "borough"]
    if boroughs:
        return (["lad"] if len(boroughs) > 1 else []) + ["msoa"]
    regions = getattr(served, "regions", None)
    return ["lad", "msoa"] if regions is not None and len(regions) == 1 else ["region", "lad"]


class _Criteria:
    """The user's criteria as facts: key, spec and each area's value (with its quality code) from the pack."""

    def __init__(self, pack: Mapping[str, Any], profile: Mapping[str, Any]):
        items = {f"place:{item['id']}": item for item in profile.get("criteria", []) if item.get("kind") == "place"}
        self.keys: list[tuple[str, dict]] = []
        by_factor: dict[str, str] = {}
        taken: set[str] = set()
        specs = sorted((spec for spec in pack["criteria"] if spec["kind"] in ("range", "place", "custom")),
                       key=lambda spec: (not spec["must"], spec["priority"]))
        for spec in specs:
            if spec["kind"] == "range":
                key = LAYER_KEYS.get(spec.get("layer"), spec.get("layer") or spec["id"])
            else:
                key = spec["id"].split(":", 1)[-1]
                if key in FACTS:
                    key = f"{spec['kind'][0]}-{key}"
            while key in taken:
                key += "_"
            taken.add(key)
            by_factor[spec["id"]] = key
            self.keys.append((key, {**spec, "item": items.get(spec["id"])}))
        self.values: dict[str, dict[str, float]] = {key: {} for key, _ in self.keys}
        self.quality: dict[str, dict[str, str]] = {key: {} for key, _ in self.keys}
        for result in pack["values"]:
            for component in result["components"]:
                key = by_factor.get(component["factorId"])
                if key is None or component.get("rawValue") is None:
                    continue
                quality = None
                if decision.is_place(component):
                    quality = decision.fact_quality(component)
                    if quality == "unknown":
                        continue
                self.values[key][result["geographyId"]] = component["rawValue"]
                if quality in QUALITY_CODES:
                    self.quality[key][result["geographyId"]] = QUALITY_CODES[quality]

    def defs(self, metrics: Mapping[str, Mapping[str, Any]]) -> dict[str, dict]:
        out = {}
        for key, spec in self.keys:
            better = {"lower": "low", "higher": "high"}.get(spec.get("better"))
            item = spec.get("item")
            if spec["kind"] == "place":
                better = "low"
                mode = (item or {}).get("mode", "transit")
                entry = {"what": f"{'Door-to-door' if mode == 'transit' else mode.capitalize()} minutes to "
                                 f"{(item or {}).get('label') or key}" + (", weekday 08:30" if mode == "transit" else ""),
                         "unit": "min", "level": "lsoa point",
                         "src": "route model on TfL timetables" if mode == "transit" else "walk model on OpenStreetMap"}
                if spec["must"] and (item or {}).get("targetMinutes"):
                    entry["must"] = f"max {item['targetMinutes']}"
            elif spec["kind"] == "custom":
                entry = {"what": f"Own criterion {key}: places counted on OpenStreetMap (percentile in the region)",
                         "unit": "pctl", "level": "lsoa", "src": "OpenStreetMap"}
            else:
                fact = FACTS.get(key)
                metric = metrics.get(spec.get("layer") or "", {})
                entry = {"what": fact.what if fact else f"{spec.get('layer') or spec['id']} (map layer)",
                         "unit": fact.unit if fact else metric.get("unit") or "",
                         "period": max(metric.get("periods") or [""]), "level": "lsoa",
                         "src": (metric.get("provenance") or {}).get("sourceName") or (fact.src if fact else "Close Knit")}
                entry = {name: value for name, value in entry.items() if value}
                if spec["must"]:
                    entry["must"] = "inside the band"
            if better:
                entry["better"] = better
            out[key] = {**entry, "from": "user"}
        return out


class _Extras:
    """Facts the user did not ask for: map layers read for every area in scope (load_fact_values) and two derived
    ones (houses among sales, gross yield)."""

    def __init__(self, context: Any, served: Any, wanted: list[str], house_share: Mapping[str, float]):
        hidden = feature_flags.hidden_metrics()  # a withheld layer (air-no2 with its flag off) is never a fact
        wanted = [key for key in wanted if FACTS[key].layer not in hidden]
        layers = [FACTS[key].layer for key in wanted if FACTS[key].layer]
        if "yld" in wanted:
            layers += ["typical-rent", "typical-price"]
        loaded = _load_layers(context, list(dict.fromkeys(layers)), served)
        self.values: dict[str, Mapping[str, float]] = {}
        self.meta: dict[str, dict] = {}
        for key in wanted:
            fact = FACTS[key]
            if fact.layer and fact.layer in loaded:
                self.values[key] = loaded[fact.layer]["values"]
                self.meta[key] = loaded[fact.layer]
        if "hs" in wanted and house_share:
            self.values["hs"] = {area: 100 * share for area, share in house_share.items()}
            self.meta["hs"] = {"level": "msoa"}
        if "yld" in wanted and "typical-rent" in loaded and "typical-price" in loaded:
            rents, prices = loaded["typical-rent"]["values"], loaded["typical-price"]["values"]
            self.values["yld"] = {area: 100 * 12 * rents[area] / price for area, price in prices.items()
                                  if price and rents.get(area)}

    def defs(self, catalogue: Mapping[str, Mapping[str, Any]], keys: list[str], segment_keys: set[str]) -> dict:
        out = {}
        for key in keys:
            fact = FACTS[key]
            meta = self.meta.get(key, {})
            metric = catalogue.get(fact.layer or "", {})
            entry = {"what": fact.what, "unit": fact.unit, "period": max(metric.get("periods") or [""]),
                     "level": meta.get("level") or "lsoa",
                     "src": (metric.get("provenance") or {}).get("sourceName") or fact.src}
            if not entry["period"] and meta.get("release"):
                entry["release"] = meta["release"]  # a My match factor's rows: the release names the period
            if fact.better:
                entry["better"] = fact.better
            out[key] = {key2: value for key2, value in entry.items() if value} | {
                "from": "segment" if key in segment_keys else "extra"}
        return out


def _load_layers(context: Any, layers: list[str], served: Any) -> dict[str, dict]:
    """Each layer's values in turn; once FACT_LOAD_BUDGET_SECONDS is spent the rest are warmed in the background (the
    next answer has them). A failed read leaves the layer out."""
    load = getattr(context, "load_fact_values", None)
    if load is None or not layers:
        return {}
    started, out = time.monotonic(), {}
    for index, layer in enumerate(layers):
        if time.monotonic() - started > FACT_LOAD_BUDGET_SECONDS:
            answer_cache.spoil()
            rest = layers[index:]
            threading.Thread(target=lambda: _quiet(load, rest, served), daemon=True).start()
            break
        out.update(_quiet(load, [layer], served))
    return out


def _quiet(load: Callable[..., dict], layers: list[str], served: Any) -> dict:
    try:
        return load(layers, served) or {}
    except Exception:  # noqa: BLE001 - an optional fact never breaks the answer
        answer_cache.spoil()
        return {}


class _Facts:
    """Every key's values, the sorted rating pool, refs and the item builders. pool_ids None: every area rates."""

    def __init__(self, sources: dict[str, Mapping[str, float]], quality: Mapping[str, Mapping[str, str]],
                 better: Mapping[str, str | None], pool_ids: set[str] | None, pool_key: tuple, held: set[str]):
        self.sources = sources
        self.quality = quality
        self.better = better
        self.pool = {key: _pool(values, pool_ids, pool_key if key in held else None)
                     for key, values in sources.items()}

    def ref(self, key: str) -> float | None:
        pool = self.pool.get(key)
        return _num(statistics.median(pool)) if pool else None

    def _fact(self, key: str, value: float, quality: str | None) -> list:
        fact = [_num(value)]
        rating = decile(value, self.pool.get(key, []), self.better.get(key))
        if rating is not None:
            fact.append(rating)
            if quality:
                fact.append(quality)
        return fact

    def area(self, area_id: str, keys: list[str]) -> dict:
        return {key: self._fact(key, self.sources[key][area_id], self.quality.get(key, {}).get(area_id))
                for key in keys if area_id in self.sources.get(key, {})}

    def group(self, area_ids: list[str], keys: list[str], musts: set[str]) -> tuple[dict, dict]:
        f, fr = {}, {}
        for key in keys:
            values = self.sources.get(key, {})
            numbers = [values[area] for area in area_ids if area in values]
            if not numbers:
                continue
            marked = self.quality.get(key)
            qualities = {marked[area] for area in area_ids if area in marked} if marked else set()
            f[key] = self._fact(key, statistics.median(numbers),
                                ("md" if "md" in qualities else sorted(qualities)[0]) if qualities else None)
            if key in musts and len(numbers) > 1:
                fr[key] = [_num(min(numbers)), _num(max(numbers))]
        return f, fr


# Sorted rating pools of held fact layers (their maps live on in repository's cache), by (map, the pool's regions):
# the same for every request of a release and scope. A request's own criteria are sorted afresh.
POOLS_HELD = 40
_pools: dict[tuple, tuple[Mapping, list]] = {}


def _pool(values: Mapping[str, float], pool_ids: set[str] | None, cache_key: tuple | None) -> list[float]:
    key = (id(values), cache_key)
    held = _pools.get(key) if cache_key is not None else None
    if held is not None and held[0] is values:
        return held[1]
    pool = sorted(values.values() if pool_ids is None else
                  (value for area, value in values.items() if area in pool_ids))
    if cache_key is not None:
        if len(_pools) >= POOLS_HELD:
            _pools.clear()
        _pools[key] = (values, pool)
    return pool


def _groups(level: str, ids: list[str], hierarchy_map: Mapping[str, Place], classes: Mapping[str, tuple],
            standing: Mapping[str, float]) -> tuple[list[dict], int]:
    """Every group of the level over these areas, ordered (section 3): with fits by score, fits, id; then near-fit
    only groups, marked unverified. Groups with neither are left out, but counted (the int)."""
    members: dict[str, list[str]] = {}
    for area in ids:
        place = hierarchy_map.get(area)
        if place is None:
            continue
        group = {"region": place.region, "lad": place.lad, "msoa": place.msoa}[level]
        if group:
            members.setdefault(group, []).append(area)
    out = []
    for group, areas in members.items():
        fits = [area for area in areas if classes.get(area, (None,))[0] == "fit"]
        near = [area for area in areas if classes.get(area, (None,))[0] == "near"]
        counted = fits or near
        slots = max(2, math.ceil(len(areas) / 10))
        best = sorted(counted, key=lambda area: (-standing.get(area, 0), area))
        score = sum(standing.get(area, 0) for area in best[:slots]) / slots
        out.append({"id": group, "areas": areas, "fits": fits, "near": near, "best": best, "score": score,
                    "total": len(areas)})
    ranked = [group for group in out if group["fits"] or group["near"]]
    # The exact score: on the rounded one a bigger group won every near tie on its count of fits.
    ranked.sort(key=lambda group: (not group["fits"], -group["score"], -len(group["fits"] or group["near"]),
                                   group["id"]))
    return ranked, len(out)


def _area_name(area_id: str, hierarchy_map: Mapping[str, Place]) -> str:
    place = hierarchy_map.get(area_id)
    if place is None:
        return area_id
    return f"{place.msoa_name} · {place.outcode}" if place.outcode else place.msoa_name


def _near(area_ids: list[str], stations: Mapping[str, str]) -> str | None:
    counted = Counter(stations[area] for area in area_ids if area in stations)
    return " / ".join(name for name, _ in counted.most_common(2)) or None


def _item(level: str, group: dict, hierarchy_map: Mapping[str, Place], classes: Mapping[str, tuple],
          stations: Mapping[str, str]) -> dict:
    sample = hierarchy_map[group["areas"][0]]
    counted = group["fits"] or group["near"]
    item: dict[str, Any] = {"id": group["id"]}
    if level == "region":
        item["name"] = coverage.region_name(group["id"]) or group["id"]
    elif level == "lad":
        item["name"] = sample.lad_name
    else:
        item["name"] = sample.msoa_name
        near = _near(counted, stations)
        if near:
            item["near"] = near
        if sample.msoa_outcode:
            item["outcode"] = sample.msoa_outcode
        item["lad"] = sample.lad_name
    prices = [classes[area][1].get("estimatedPrice") for area in counted
              if classes[area][1].get("estimatedPrice") is not None]
    bands = Counter(classes[area][1].get("budgetBand") for area in group["areas"] if classes.get(area, (None,))[0])
    item.update({"fits": len(group["fits"]), "total": group["total"],
                 "share": round(100 * len(group["fits"]) / group["total"]), "score": round(group["score"])})
    if not group["fits"]:
        item["tier"] = "unverified"
    if prices:
        item["price"] = [int(min(prices)), int(max(prices))]
    item["band"] = [bands.get("within", 0), bands.get("stretch", 0)]
    item["best"] = {"id": group["best"][0], "name": _area_name(group["best"][0], hierarchy_map)}
    return item


def answer(context: Any, *, pack: Mapping[str, Any], standing: Mapping[int, float],
           fit_class: Callable[[Mapping[str, Any]], tuple[str | None, dict]], in_scope: Callable[[Mapping], bool],
           served: Any, nearby_standing: Mapping[int, float] | None, zones: list[Mapping[str, Any]], profile: Mapping[str, Any], candidates: list, areas: list[dict],
           top_n: int, detail: str, segment: str | None, house_share: Mapping[str, float],
           live_failed: set[str], catalogue: Mapping[str, Any], places_of: Callable[[list[str]], dict],
           verify_urls: Callable[[Mapping[str, Any]], dict]) -> dict:
    """The keys find_areas adds (ADDED_KEYS) and each area's f; {} without the hierarchy map. The levels are an
    addition: if building them fails, the shortlist stands without them (and without f), and the error is logged."""
    try:
        return _answer(context, pack=pack, standing=standing, fit_class=fit_class, in_scope=in_scope, served=served,
                       nearby_standing=nearby_standing, zones=zones, profile=profile, candidates=candidates,
                       areas=areas, top_n=top_n, detail=detail, segment=segment, house_share=house_share,
                       live_failed=live_failed, catalogue=catalogue, places_of=places_of, verify_urls=verify_urls)
    except Exception:  # noqa: BLE001 - find_areas is the main tool: its levels never break it
        LOGGER.exception("find_areas levels failed; the answer goes without them")
        answer_cache.spoil()
        for area in areas:
            area.pop("f", None)
        return {}


def _answer(context: Any, *, pack: Mapping[str, Any], standing: Mapping[int, float],
            fit_class: Callable[[Mapping[str, Any]], tuple[str | None, dict]], in_scope: Callable[[Mapping], bool],
            served: Any, nearby_standing: Mapping[int, float] | None, zones: list[Mapping[str, Any]],
            profile: Mapping[str, Any], candidates: list, areas: list[dict], top_n: int, detail: str,
            segment: str | None, house_share: Mapping[str, float], live_failed: set[str],
            catalogue: Mapping[str, Any], places_of: Callable[[list[str]], dict],
            verify_urls: Callable[[Mapping[str, Any]], dict]) -> dict:
    connect = getattr(context.reader, "_connect", None)
    hierarchy_map = hierarchy(connect)
    if not hierarchy_map:
        answer_cache.spoil()
        return {}
    by_area = {result["geographyId"]: result for result in pack["values"]}
    standing_of = {result["geographyId"]: standing.get(id(result), 0.0) for result in pack["values"]}
    classes: dict[str, tuple] = {}
    scope_ids, outside_ids = [], []
    for result in pack["values"]:
        area_id = result["geographyId"]
        cls, estimate = fit_class(result)
        if area_id in live_failed:
            cls = None
        classes[area_id] = (cls, estimate)
        (scope_ids if in_scope(result) else outside_ids).append(area_id)
    regions = {hierarchy_map[area].region for area in scope_ids if area in hierarchy_map}
    regions.discard(None)
    # The rating pool: the scope's regions (London for a London search, a borough's region), else every area.
    pool_ids = {area for area in by_area if (place := hierarchy_map.get(area)) is not None and place.region in regions}
    if not regions or len(pool_ids) == len(by_area):
        pool_ids = None
    fact_scope = (coverage.region_name(next(iter(regions))) or "England") if len(regions) == 1 else "England"
    segment = segment_of(segment, profile)

    # Facts: the user's criteria, then the segment's defaults, then extras in section order.
    criteria = _Criteria(pack, profile)
    criteria_keys = [key for key, _ in criteria.keys if criteria.values[key]]
    defaults = [key for key in SEGMENT_DEFAULTS.get(segment or "", ()) if key not in criteria_keys][:2]
    room = len(FACTS) if detail == "full" else max(0, COMPACT_FACTS - len(criteria_keys) - len(defaults))
    extra_wanted = [key for key in FACTS if key not in criteria_keys and key not in defaults
                    and (key != "yld" or detail == "full")][:room + 3]
    extras = _Extras(context, served, defaults + extra_wanted, house_share)
    present_defaults = [key for key in defaults if extras.values.get(key)]
    present_extras = [key for key in extra_wanted if extras.values.get(key)][:room]
    order = criteria_keys + present_defaults + present_extras
    metrics = {metric["id"]: metric for metric in catalogue.get("metrics", [])
               if isinstance(metric, Mapping) and "id" in metric}
    criteria_defs = criteria.defs(metrics)
    better = {**{key: criteria_defs[key].get("better") for key in criteria_keys},
              **{key: FACTS[key].better for key in present_defaults + present_extras}}
    facts = _Facts({**{key: criteria.values[key] for key in criteria_keys},
                    **{key: extras.values[key] for key in present_defaults + present_extras}},
                   criteria.quality, better, pool_ids, ("pool", tuple(sorted(regions)) if pool_ids else None),
                   held={key for key in present_defaults + present_extras if key in extras.meta and key != "hs"})
    defs = {**criteria_defs, **extras.defs(metrics, present_defaults + present_extras, set(present_defaults))}
    defs = {key: defs[key] for key in order}
    for key in order:
        ref = facts.ref(key)
        if ref is not None:
            defs[key]["ref"] = ref
    musts = {key for key, spec in criteria.keys if spec["must"]}

    # Lists, big to small.
    lists = scope_lists(served, zones)
    london = fact_scope == "London"
    ranked_by_level = {level: _groups(level, scope_ids, hierarchy_map, classes, standing_of) for level in lists}
    listed_items = {}
    for level in lists:
        groups, _ = ranked_by_level[level]
        listed_items[level] = groups[:MAX_ITEMS]
    station_ids = [area for level in lists if level == "msoa" for group in listed_items[level]
                   for area in (group["fits"] or group["near"])][:200]

    # Standouts: fits within the first 2 × top_n of the one order, outside the top list's listed groups and the areas.
    top_level = lists[0]
    top_rank = {group["id"]: index + 1 for index, group in enumerate(ranked_by_level[top_level][0])}
    listed_top = {group["id"] for group in listed_items[top_level]}
    shown = {area["geographyId"] for area in areas}
    picks = []
    for rank, (result, _) in enumerate(candidates[:2 * top_n], start=1):
        area_id = result["geographyId"]
        place = hierarchy_map.get(area_id)
        if place is None or classes.get(area_id, (None,))[0] != "fit" or area_id in shown:
            continue
        group = {"region": place.region, "lad": place.lad, "msoa": place.msoa}[top_level]
        if group in listed_top or group not in top_rank:
            continue
        picks.append((area_id, group, rank))
        if len(picks) >= STANDOUTS["full" if detail == "full" else "compact"]:
            break
    stations = _stations(connect, list(dict.fromkeys(station_ids + [area for area, _, _ in picks])))
    found = places_of([area for area, _, _ in picks]) if picks else {}

    levels = []
    for level in lists:
        groups, count = ranked_by_level[level]
        items = []
        for group in listed_items[level]:
            item = _item(level, group, hierarchy_map, classes, stations)
            item["f"], fr = facts.group(group["fits"] or group["near"], order, musts)
            if fr:
                item["fr"] = fr
            items.append(item)
        label = "Boroughs" if level == "lad" and london else LEVEL_LABELS[level]
        levels.append({"level": level, "label": label, "groups": count,
                       "withFits": sum(1 for group in groups if group["fits"]), "items": items})
    levels.append({"level": "lsoa", "label": LEVEL_LABELS["lsoa"], "in": "areas"})

    standouts = []
    for area_id, group, rank in picks:
        place = hierarchy_map[area_id]
        estimate = classes[area_id][1]
        entry = {"id": area_id, "name": _area_name(area_id, hierarchy_map)}
        if stations.get(area_id):
            entry["near"] = stations[area_id]
        entry.update({"lad": place.lad_name, "groupRank": [top_rank[group], len(top_rank)], "areaRank": rank})
        if estimate.get("estimatedPrice") is not None:
            entry["price"] = int(estimate["estimatedPrice"])
        entry["band"] = estimate.get("budgetBand")
        entry["f"] = facts.area(area_id, order)
        place_keys = {spec["id"].split(":", 1)[-1]: key for key, spec in criteria.keys if spec["kind"] == "place"}
        urls = {place_keys.get(name, name): url for name, url in verify_urls(found.get(area_id, {})).items()
                if url and place_keys.get(name, name) in entry["f"]}
        if urls:
            entry["urls"] = urls
        standouts.append(entry)

    for area in areas:
        area["f"] = facts.area(area["geographyId"], order)

    nearby = _nearby(zones, outside_ids, scope_ids, hierarchy_map, classes,
                     {result["geographyId"]: nearby_standing.get(id(result), 0.0) for result in pack["values"]}
                     if nearby_standing is not None else None)
    added = {"segment": segment, "detail": detail, "factScope": fact_scope, "factOrder": order, "defs": defs,
             "levels": levels, "standouts": standouts, "nearby": nearby, "levelsBasis": LEVELS_BASIS}
    _fit_budget(added, areas, criteria_keys + present_defaults, LIMITS["full" if detail == "full" else "compact"])
    return added


def _nearby(zones: list[Mapping[str, Any]], outside_ids: list[str], scope_ids: list[str],
            hierarchy_map: Mapping[str, Place], classes: Mapping[str, tuple],
            standing: Mapping[str, float] | None) -> dict | None:
    """v1: the best local authority outside the borough zones (only_in_zones false: the pack scored it) whose score,
    on the standing without the Where criterion, beats the zones' best one. A region scope's nearby needs a second
    pack (phase B): skipped."""
    if standing is None or not outside_ids or not any(zone.get("kind") == "borough" for zone in zones):
        return None
    inside, _ = _groups("lad", scope_ids, hierarchy_map, classes, standing)
    zone_lads = {zone["id"] for zone in zones if zone.get("kind") == "borough"}
    outside, _ = _groups("lad", outside_ids, hierarchy_map, classes, standing)
    outside = [group for group in outside if group["fits"] and group["id"] not in zone_lads]
    best_inside = inside[0]["score"] if inside else 0
    if not outside or outside[0]["score"] <= best_inside:
        return None
    group = outside[0]
    return {"id": group["id"], "name": hierarchy_map[group["areas"][0]].lad_name, "level": "lad",
            "fits": len(group["fits"]), "total": group["total"],
            "share": round(100 * len(group["fits"]) / group["total"]), "score": round(group["score"])}


def _size(added: Mapping[str, Any], areas: list[dict]) -> int:
    return len(json.dumps([added, [area.get("f") for area in areas]], separators=(",", ":"), ensure_ascii=False))


def _fit_budget(added: dict, areas: list[dict], kept: list[str], limit: int) -> None:
    """Section 6's cut order when the added bytes are over the limit; the user's criteria and the segment
    defaults are never cut."""
    if _size(added, areas) <= limit:
        return
    criteria = [key for key in kept if added["defs"].get(key, {}).get("from") == "user"]
    for area in areas:  # 1. areas' f keys that repeat factors (the criteria)
        for key in criteria:
            area.get("f", {}).pop(key, None)
    extras = [key for key in reversed(added["factOrder"]) if key not in kept]
    groups = [item for level in added["levels"] for item in level.get("items", [])]
    for subset in ([item for level in added["levels"] for item in level.get("items", [])[3:]], groups):
        for key in extras:  # 2. extras on groups ranked 4-5, then 3. on every group, from the end
            if _size(added, areas) <= limit:
                break
            for item in subset:
                item["f"].pop(key, None)
    if _size(added, areas) > limit:
        added["nearby"] = None  # 4.
    while len(added["standouts"]) > 1 and _size(added, areas) > limit:
        added["standouts"].pop()  # 5.
    used = {key for item in groups + added["standouts"] + areas for key in item.get("f", {})}
    added["factOrder"] = [key for key in added["factOrder"] if key in used or key in kept]
    added["defs"] = {key: added["defs"][key] for key in added["factOrder"]}
