"""get_places (docs/architecture/mcp-data-api.md §8): the places themselves, near a point or inside an area.

Rows come from the unified `place` table (migration 034: OpenStreetMap merged with Overture, Foursquare and the FSA
register), only at confidence 0.6 or more, as on the map tiles. Places of worship and religion are never listed:
they describe who lives somewhere (downloads.PLACES_COPY_SQL leaves them out the same way), and neither is a place
closed by its OSM tags (personal_places.closed_sql) or a surgery the NHS closed (place_closed, migration 147).

No bare distance reads as a walk (round 5, tech-dev: "PureGym 540 m" was 14 minutes on foot). `line_m` is the
straight line; `walk` says how `walk_min` was made: "streets" (street_walk: OS Open Roads in London, `walk_m` along
them) or "straight-line" (outside the road graph: the line × 1.3 at 80 m a minute, with `walk_range` for streets
that stretch it 1.1-1.6 times, commute.STREET_DETOUR_RANGE).
"""
from __future__ import annotations

import difflib
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from pydantic import Field

from . import custom_criteria, data_catalogue, data_ids, evidence, personal_places, scope, share_links, street_walk
from .commute import STREET_DETOUR_RANGE
from .data_envelope import DataError, size, wrap
from .data_ids import Named
from .data_query_sql import begin_read_only, run
from .toolspec import InvalidToolArguments, StrictInput, ToolContext

SCHEMA_VERSION = "tool-get-places.v1"
BUDGET = 6_000
MAX_PAGE_SIZE = 50
MIN_CONFIDENCE = custom_criteria.MIN_CONFIDENCE
WALK_FACTOR, WALK_METRES_PER_MINUTE = 1.3, 80
PEOPLE_CATEGORIES = frozenset({"place_of_worship", "monastery", "religion"})
# Everyday words for a category whose key in the place table differs (OSM's keys): get_places(category: "gym")
# reads fitness_centre. Used only when the word itself is not a category in the served scope.
CATEGORY_ALIASES = {"gym": "fitness_centre", "pool": "swimming_pool", "coffee": "cafe", "doctor": "doctors",
                    "gp": "doctors", "nursery": "kindergarten"}
SOURCE_LABELS = {"osm": "OSM", "overture": "Overture", "fsq": "Foursquare", "fhrs": "FSA"}
ODBL = "ODbL 1.0 · © OpenStreetMap contributors"
NOT_FOUND_HINT = "search_places(q) finds a place, school or area by name"
AREAS = (*data_ids.AREA_KINDS, "rgn")  # the ids a place list can be inside or near as an area
_RELIGION = ("p.category NOT IN ('place_of_worship', 'monastery', 'religion') AND NOT (p.tags ? 'religion') "
             "AND coalesce(p.tags->>'amenity', '') NOT IN ('place_of_worship', 'monastery') "
             "AND coalesce(p.tags->>'shop', '') <> 'religion' AND coalesce(p.tags->>'office', '') <> 'religion'")

# An area's point is find_areas' (personal_places.AREA_POINT_SQL: its homes' point where it has one).
_ORIGIN = {
    "area": f"SELECT ST_X(c) AS lon, ST_Y(c) AS lat FROM (SELECT {personal_places.AREA_POINT_SQL} AS c "
            "FROM area_geography g WHERE g.id = %(key)s) a",
    # A postcode has no point of its own here: its LSOA's (POSTCODE_AREA_SQL reads the same row).
    "pc": f"SELECT ST_X(c) AS lon, ST_Y(c) AS lat FROM (SELECT {personal_places.AREA_POINT_SQL} AS c "
          "FROM postcode_civic p JOIN area_geography g ON g.id = 'uk:lsoa:' || p.lsoa_code WHERE p.postcode = %(key)s "
          "AND p.terminated IS NULL) a",
    "uprn": "SELECT ST_X(p.location) AS lon, ST_Y(p.location) AS lat FROM property p WHERE p.uprn = %(key)s "
            "AND NOT EXISTS (SELECT 1 FROM suppressed_dwelling d WHERE d.uprn = p.uprn)",
    "school": "SELECT ST_X(location) AS lon, ST_Y(location) AS lat FROM school WHERE urn = %(key)s",
    "place": "SELECT ST_X(location) AS lon, ST_Y(location) AS lat FROM place WHERE id = %(key)s",
}
_COLUMNS = ("p.id, p.name, p.category, p.tags->>'brand' AS brand, p.sources, p.hygiene_rating, p.lsoa_id")
_INSIDE = ("p.lsoa_id IN (SELECT g.id FROM area_geography g LEFT JOIN area_geography m ON m.id = g.parent_id "
           "WHERE g.kind = 'lsoa' AND (g.id = %(area)s OR g.parent_id = %(area)s OR m.parent_id = %(area)s "
           "OR g.region_id = %(area)s))")
# Closed: by the OSM place's own tags (place_poi holds them; the unified table keeps a few) or by the NHS.
_OPEN = (f"NOT EXISTS (SELECT 1 FROM place_poi t WHERE left(p.id, 4) = 'osm:' AND t.id = substr(p.id, 5) "
         f"AND {personal_places.closed_sql('t')}) AND NOT {personal_places.nhs_closed_sql('p.id')}")
ONE_SQL = f"""-- data-places:one
SELECT {_COLUMNS}, ST_Y(p.location) AS lat, ST_X(p.location) AS lon FROM place p WHERE p.id = %(id)s AND p.confidence >= {MIN_CONFIDENCE} AND {_RELIGION} AND {_OPEN}"""

WALK_DEFS = {
    "line_m": {"what": "straight-line metres from the point, not a walk", "unit": "m"},
    "walk_m": {"what": "metres walked along roads (OS Open Roads; footpaths not in it)", "unit": "m",
               "quality": "modelled"},
    "walk_min": {"what": "walking minutes at 80 m a minute: along roads when walk is streets, else the straight "
                         "line × 1.3", "unit": "min"},
    "walk_range": {"what": "straight-line walk's minutes if the streets stretch it 1.1-1.6 times", "unit": "min",
                   "quality": "estimate"},
    "walk": {"what": "how walk_min was made: streets (modelled) or straight-line (estimate)"},
}
STRAIGHT_LINE_CAVEAT = ("Places marked walk: straight-line have no street route here (outside London's road graph, or "
                        "over 2 km away): their walk_min is an estimate, say the range and check the route on a map.")
OS_OPEN_ROADS = "Contains OS data © Crown copyright and database right 2026 (OS Open Roads)"


class GetPlacesInput(StrictInput):
    near: str | dict | None = Field(default=None, description=(
        "[scope] Distance from this: a typed id (uk:lsoa:…, uk:msoa:…, uk:lad:…, pc:…, uprn:…, school:…, place:…) or "
        "{lat, lon} from search_places. One of near or area."))
    area: str | None = Field(default=None, description="[scope] Places inside this area's shape: a typed area id.")
    category: str | None = Field(default=None, max_length=60, description=(
        "[filter: exact] A place category key from describe_data(kind: 'place'), exact case, e.g. fitness_centre (or gym), cafe, pub."))
    brand: str | None = Field(default=None, max_length=60, description="[filter: exact] A brand, any case, e.g. PureGym, Waitrose.")
    radius_m: int = Field(default=1000, ge=100, le=3000, description="[scope] With near: metres, 100-3000.")
    page: int = Field(default=1, ge=1, le=1000, description="[paging] Page; next gives the following one.")
    page_size: int = Field(default=10, ge=1, description="[paging] Places per page, at most 50.")


def check_category(context: ToolContext, category: str | None, release: str) -> str | None:
    """The category key to read: the key itself, or its CATEGORY_ALIASES key when the word is not a category in the
    served scope (describe_data's list, read once per release and scope). `people` for religion, `unknown-field` with
    didYouMean for anything else."""
    if category is None:
        return None
    if category in PEOPLE_CATEGORIES:
        raise DataError("people", metric=category, hint="places of worship and religion are never listed or counted")
    known = sorted(row[0] for row in data_catalogue.place_categories(context, release))
    if category not in known and CATEGORY_ALIASES.get(category) in known:
        return CATEGORY_ALIASES[category]
    if category not in known:
        raise DataError("unknown-field", field=category, didYouMean=difflib.get_close_matches(category, known, n=3),
                        valid="describe_data(kind: 'place') lists every category")
    return category


def brand_categories(context: ToolContext, brand: str, release: str) -> tuple[str, ...]:
    """The categories a brand's places are in, any case (describe_data's brand list, read once per release and
    scope), so a brand filter reads the category index, not the tags of 2.58 m places (EXPLAIN: a sequential scan,
    1.7 s, before); `unknown-field` with didYouMean when no place in the served scope has the brand."""
    rows = data_catalogue.place_brands(context, release)
    wanted = brand.strip().lower()
    found = tuple(sorted({category for name, category, _ in rows if name.lower() == wanted}))
    if not found:
        known = sorted({name for name, _, _ in rows})
        raise DataError("unknown-field", field=brand, didYouMean=difflib.get_close_matches(brand, known, n=3),
                        valid="describe_data(kind: 'place', query: <brand>) lists brands")
    return found


def area_names(reader: Any, stored_ids: Iterable[str | None], cancel: Callable[[], bool] | None = None
               ) -> dict[str, Named]:
    """Stored area ids (uk:lsoa:…, uk:region:…) by id with their names, as data_ids.names gives them (the site's
    names), at most evidence.MAX_NAME_IDS a call. Ids that parse as no area are left out."""
    refs: dict[str, data_ids.Ref] = {}
    for stored in stored_ids:
        if stored and stored not in refs:
            try:
                refs[stored] = data_ids.parse(stored)
            except DataError:
                continue
    pairs, found = list(refs.items()), {}
    for start in range(0, len(pairs), evidence.MAX_NAME_IDS):
        chunk = pairs[start:start + evidence.MAX_NAME_IDS]
        named = data_ids.names([ref for _, ref in chunk], reader, cancel)
        found.update({stored: named[ref.public_id] for stored, ref in chunk if ref.public_id in named})
    return found


def walk_minutes(metres: float) -> int:
    """A straight line's walking minutes: × WALK_FACTOR at WALK_METRES_PER_MINUTE."""
    return round(metres * WALK_FACTOR / WALK_METRES_PER_MINUTE)


def walk_fields(line_m: float, street_m: float | None) -> dict:
    """A place's distance keys: the straight line, and the walk along streets when the road graph has one, else the
    straight line's estimate with the range streets give it. Never a bare distance."""
    fields: dict[str, Any] = {"line_m": int(round(line_m, -1))}
    if street_m is not None:
        return {**fields, "walk_m": int(round(street_m, -1)),
                "walk_min": max(1, round(street_m / WALK_METRES_PER_MINUTE)), "walk": "streets"}
    low, high = (max(1, round(line_m * detour / WALK_METRES_PER_MINUTE)) for detour in STREET_DETOUR_RANGE)
    return {**fields, "walk_min": max(1, walk_minutes(line_m)), "walk_range": [low, high], "walk": "straight-line"}


def _item(row: Mapping[str, Any], names: Mapping[str, Named], street_m: Mapping[str, float] | None = None) -> dict:
    lsoa = row.get("lsoa_id")
    item = {"id": f"place:{row['id']}", "name": row.get("name") or row["category"].replace("_", " ").capitalize(),
            "category": row["category"], "brand": row.get("brand")}
    if row.get("m") is not None:
        item.update(walk_fields(float(row["m"]), (street_m or {}).get(row["id"])))
    item["lsoa"] = {"id": lsoa, "name": names[lsoa].name if lsoa in names else None} if lsoa else None
    item["source"] = [SOURCE_LABELS[source] for source in row.get("sources") or () if source in SOURCE_LABELS]
    item["hygiene"] = row.get("hygiene_rating")
    return {key: value for key, value in item.items() if value is not None}


def get_place(reader: Any, public_id: str, cancel: Callable[[], bool] | None = None) -> dict:
    """One place for get(["place:…"]): the item without a distance; `not-found` when it is not listed."""
    ref = data_ids.parse(public_id)
    with reader._connect() as connection:
        rows = list(connection.execute(ONE_SQL, {"id": ref.key})) if ref.kind == "place" else []
    if not rows or not scope.current().contains(rows[0]["lat"], rows[0]["lon"]):
        raise data_ids.not_found(ref)
    row = dict(rows[0])
    return _item(row, area_names(reader, [row.get("lsoa_id")], cancel))


def _origin(connection: Any, near: str | dict, served: scope.Scope) -> tuple[float, float]:
    if isinstance(near, dict):
        try:
            lat, lon = float(near["lat"]), float(near["lon"])
        except (KeyError, TypeError, ValueError) as error:
            raise InvalidToolArguments("near as a point is {lat, lon}") from error
        if not served.contains(lat, lon):
            raise DataError("not-found", id=f"{lat},{lon}", hint=f"this service covers {served.covers}")
        return lat, lon
    ref = data_ids.parse(near)
    kind = "area" if ref.kind in AREAS else ref.kind
    if kind not in _ORIGIN:
        raise DataError("unsupported", id=near, section="near", kinds=["area", "pc", "uprn", "school", "place"])
    rows = list(connection.execute(f"-- data-places:origin\n{_ORIGIN[kind]}", {"key": ref.key}))
    if not rows or rows[0]["lat"] is None or not served.contains(rows[0]["lat"], rows[0]["lon"]):
        raise DataError("not-found", id=near, hint=NOT_FOUND_HINT)
    return rows[0]["lat"], rows[0]["lon"]


def _licence(rows: list[Mapping[str, Any]]) -> str:
    used = {source for row in rows for source in row.get("sources") or ()}
    extra = [custom_criteria.PLACE_SOURCES[source]["attribution"] for source in ("overture", "fsq", "fhrs")
             if source in used]
    return " · ".join([ODBL, *extra])


def get_places(context: ToolContext, args: GetPlacesInput) -> dict:
    if (args.near is None) == (args.area is None):
        raise InvalidToolArguments("give one of near (a point or id) or area (an area id)")
    page_size, caveats = min(args.page_size, MAX_PAGE_SIZE), []
    if args.page_size > MAX_PAGE_SIZE:
        caveats.append(f"page_size is at most {MAX_PAGE_SIZE}: pages of {MAX_PAGE_SIZE}")
    served = scope.current()
    params: dict[str, Any] = {"limit": page_size, "offset": (args.page - 1) * page_size}
    where = [f"p.confidence >= {MIN_CONFIDENCE}", _RELIGION, _OPEN]
    reader, cancel = context.reader, context.cancel
    release = reader.list_metrics(cancel=cancel)["productReleaseId"]
    category = check_category(context, args.category, release)
    if category is not None:
        where.append("p.category = %(category)s")
        params["category"] = category
    if args.brand is not None:
        if args.category is None:  # the brand's categories: the category index, not every place's tags
            where.append("p.category = ANY(%(brand_categories)s::text[])")
            params["brand_categories"] = list(brand_categories(context, args.brand, release))
        where.append("lower(p.tags->>'brand') = lower(%(brand)s)")
        params["brand"] = args.brand
    if args.area is not None:
        ref = data_ids.parse(args.area)
        if ref.kind not in AREAS:
            raise DataError("unsupported", id=args.area, section="area", kinds=list(AREAS))
        if ref.kind == "rgn" and args.category is None and args.brand is None:
            # A region holds ~350,000 places: every one read and sorted for one page (EXPLAIN: 1 s).
            raise DataError("too-broad", id=args.area, hint="name a category or a brand, or a smaller area")
        params["area"] = data_ids.resolve([ref], reader, cancel)[0].ref.key
        where.append(_INSIDE)
    with reader._connect() as connection:
        begin_read_only(connection)
        params["lat"], params["lon"] = _origin(connection, args.near if args.near is not None else args.area, served)
        if args.near is not None:
            params["radius"] = args.radius_m
            where.append("ST_DWithin(p.location::geography, o.pt, %(radius)s)")
        rows = run(connection, (
            f"-- data-places:list\nWITH o AS (SELECT ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326)::geography AS pt)\n"
            f"SELECT {_COLUMNS}, ST_Y(p.location) AS lat, ST_X(p.location) AS lon, "
            f"ST_Distance(p.location::geography, o.pt) AS m, count(*) OVER () AS total\n"
            f"FROM place p, o WHERE {' AND '.join(where)}\nORDER BY m, p.id LIMIT %(limit)s OFFSET %(offset)s"),
            params)
        street_m = street_walk.walk_metres(connection, (params["lat"], params["lon"]), {
            row["id"]: (row["lat"], row["lon"], float(row["m"])) for row in rows
            if row.get("m") is not None and row.get("lat") is not None}) if args.near is not None else {}
    names = area_names(reader, [row.get("lsoa_id") for row in rows], cancel)
    items = [_item(row, names, street_m) for row in rows]
    total = rows[0]["total"] if rows else None
    more = total is not None and params["offset"] + len(rows) < total
    if any(item.get("walk") == "straight-line" for item in items):
        caveats.append(STRAIGHT_LINE_CAVEAT)
    if args.near is not None and isinstance(args.near, str) and args.near.lower().startswith("pc:"):
        caveats.append("Distances run from the postcode's area (its LSOA), not from the postcode itself.")
    answer = wrap(
        {"items": items}, schema_version=SCHEMA_VERSION,
        defs=WALK_DEFS if args.near is not None else {},
        page=[args.page, page_size], total=total, next_={"page": args.page + 1} if more else None,
        sources_=[{"name": custom_criteria.PLACE_SOURCES[source]["name"],
                   "url": custom_criteria.PLACE_SOURCES[source]["url"]}
                  for source in ("osm", "overture", "fsq", "fhrs")
                  if any(source in (row.get("sources") or ()) for row in rows)],
        caveats=caveats)
    answer["licence"] = _licence(rows) + (f" · {OS_OPEN_ROADS}" if street_m else "")
    answer["download"] = f"{share_links.site_url()}/api/v2/downloads/places.csv"
    if size(answer) > BUDGET:  # §10: source and hygiene go first
        for item in answer["value"]["items"]:
            item.pop("source", None)
            item.pop("hygiene", None)
        answer["truncated"] = True
        answer["caveats"].append("Each place's sources and hygiene rating were left out to keep the page small; "
                                 "a smaller page_size keeps them.")
    return answer
