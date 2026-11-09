"""Typed ids of the MCP data API (docs/architecture/mcp-data-api.md §3): the one parser, and names for a batch.

A public id picks the entity: uk:rgn:, uk:lad:, uk:msoa:, uk:lsoa:, sector:, pc:, uprn:, school:, place:. The stored
forms (uk:region:, uk:borough:, uk:school:) and the bare codes agents paste (E01..., a postcode, a URN) are read too;
a bare code says in `read_as` what it was read as. Answers always write the public form, with a name in words.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from . import civic, coverage, kinds, schools, scope, zones_sector
from .data_envelope import DataError

KINDS = ("rgn", "lad", "msoa", "lsoa", "sector", "pc", "uprn", "school", "place")
AREA_KINDS = ("lad", "msoa", "lsoa")
GRAMMAR = ("uk:rgn:E12…, uk:lad:E06…-E09…, uk:msoa:E02…, uk:lsoa:E01…, sector:e17-4, pc:E17 4PP, uprn:<digits>, "
           "school:<6-digit URN>, place:<source>:<id> (e.g. place:osm:n123), guide:<slug> (get only)")
FIND_HINT = {
    "school": "search_places(q) finds a school by name",
    "place": "get_places(near, category) lists places with their ids",
    "uprn": "search_places(q) finds a home by its address",
}
DEFAULT_HINT = "search_places(q) finds an area, postcode or home by name"

_CODE = {"lsoa": r"E01\d{6}", "msoa": r"E02\d{6}", "lad": r"E0[6-9]\d{6}", "rgn": r"E12\d{6}"}
_TYPED = re.compile(r"^uk:(rgn|region|lad|borough|msoa|lsoa):([A-Z]\d{8})$", re.IGNORECASE)
_BARE = re.compile(r"^(E0[1-9]|E12)\d{6}$", re.IGNORECASE)
_URN = re.compile(r"^\d{6}$")
_UPRN = re.compile(r"^\d{1,12}$")
_PLACE = re.compile(r"^([a-z]+)[:-]([A-Za-z0-9_.:-]+)$")


@dataclass(frozen=True)
class Ref:
    kind: str  # one of KINDS
    key: str  # what the stored data is keyed by: uk:region:E12000007, a sector slug, "E17 4PP", a URN, osm:n123
    public_id: str  # the id answers write: uk:rgn:E12000007, sector:e17-4, pc:E17 4PP, school:102345
    read_as: str | None = None  # set when the input was a bare code: "E01004394 read as uk:lsoa:E01004394"


def _bad(text: str) -> DataError:
    return DataError("bad-id", id=text, hint=GRAMMAR)


def _area(kind: str, code: str, text: str, bare: bool) -> Ref:
    code = code.upper()
    if not re.fullmatch(_CODE[kind], code):
        raise _bad(text)
    key = f"uk:region:{code}" if kind == "rgn" else f"uk:{kind}:{code}"
    public = f"uk:{kind}:{code}"
    return Ref(kind, key, public, f"{text} read as {public}" if bare else None)


def _postcode(value: str, text: str, bare: bool) -> Ref | None:
    normal = civic.normalise_postcode(value)
    if not normal:
        return None
    public = f"pc:{normal}"
    return Ref("pc", normal, public, f"{text} read as {public}" if bare else None)


def parse(text: Any) -> Ref:
    """One typed id (or a bare code) as a Ref; DataError bad-id for anything that parses as no kind."""
    if not isinstance(text, str) or not text.strip() or len(text) > 80:
        raise _bad(str(text))
    value = text.strip()
    lower = value.lower()
    if typed := _TYPED.match(value):
        kind = {"region": "rgn", "borough": kinds.LAD}.get(typed.group(1).lower(), typed.group(1).lower())
        return _area(kind, typed.group(2), value, False)
    if lower.startswith("sector:"):
        slug = value[7:].strip().lower().replace(" ", "-")
        if zones_sector.code_for_slug(slug) is None:
            raise _bad(value)
        return Ref("sector", slug, f"sector:{slug}")
    if lower.startswith("pc:"):
        return _postcode(value[3:], value, False) or _raise(_bad(value))
    if lower.startswith("uprn:"):
        digits = value[5:].strip()
        if not _UPRN.match(digits):
            raise _bad(value)
        return Ref("uprn", digits, f"uprn:{digits}")
    if lower.startswith(("school:", "uk:school:")):
        urn = value.rsplit(":", 1)[1].strip()
        if not _URN.match(urn):
            raise _bad(value)
        return Ref("school", urn, f"school:{urn}")
    if lower.startswith("place:"):
        match = _PLACE.match(value[6:].strip())
        if not match:
            raise _bad(value)
        key = f"{match.group(1).lower()}:{match.group(2)}"
        return Ref("place", key, f"place:{key}")
    if _BARE.match(value):
        prefix = value[:3].upper()
        kind = "rgn" if prefix == "E12" else {"E01": "lsoa", "E02": "msoa"}.get(prefix, kinds.LAD)
        return _area(kind, value, value, True)
    if _URN.match(value):
        return Ref("school", value, f"school:{value}", f"{value} read as school:{value}")
    if (ref := _postcode(value, value, True)) is not None:
        return ref
    raise _bad(value)


def _raise(error: Exception) -> Any:
    raise error


def not_found(ref: Ref) -> DataError:
    return DataError("not-found", id=ref.public_id, hint=FIND_HINT.get(ref.kind, DEFAULT_HINT))


# Names in one query per kind. A row missing from an answer is an id the database does not hold, or one outside the
# served scope (London's schools and sectors alone with CLOSE_KNIT_ENGLAND off, as /schools/{urn} and /sectors/{slug}).
SCHOOL_NAMES_SQL = f"""-- data-ids:school-names
SELECT s.urn, s.name FROM school s WHERE s.urn = ANY(%s) AND {schools.scope()}"""

SECTOR_NAMES_SQL = """-- data-ids:sector-names
SELECT s.code, s.name FROM postcode_sector s WHERE s.code = ANY(%s)/*scope:s.borough_id*/"""

# Places of worship are never served (as the places download leaves them out): they describe people.
PLACE_NAMES_SQL = """-- data-ids:place-names
SELECT p.id, p.name, p.category, p.tags->>'brand' AS brand, p.lsoa_id FROM place p
WHERE p.id = ANY(%s) AND p.category NOT IN ('place_of_worship', 'monastery', 'religion') AND NOT (p.tags ? 'religion')"""

POSTCODE_SQL = """-- data-ids:postcode
SELECT postcode, lsoa_code FROM postcode_civic WHERE postcode = ANY(%s)"""


@dataclass(frozen=True)
class Named:
    """A resolved ref: its name in words and, for pc and place, the LSOA its area facts come from."""
    ref: Ref
    name: str
    area_id: str | None = None  # the area kinds' own id; a postcode's or a place's LSOA
    extra: dict | None = None  # what the lookup read on the way (a place's category and brand)


def names(refs: Iterable[Ref], reader: Any, cancel: Callable[[], bool] | None = None) -> dict[str, Named]:
    """Each known ref by public id with its name; unknown refs are left out. One query per kind."""
    by_kind: dict[str, list[Ref]] = {}
    for ref in refs:
        by_kind.setdefault(ref.kind, []).append(ref)
    found: dict[str, Named] = {}
    areas = by_kind.get("lsoa", []) + by_kind.get("msoa", []) + by_kind.get("lad", [])
    if areas:
        shown = reader.area_names([ref.key for ref in areas], cancel=cancel)["names"]
        found.update({ref.public_id: Named(ref, shown[ref.key], ref.key) for ref in areas if ref.key in shown})
    for ref in by_kind.get("rgn", []):
        if name := coverage.region_name(ref.key.rsplit(":", 1)[1]):
            found[ref.public_id] = Named(ref, name, ref.key)
    for ref in by_kind.get("uprn", []):
        if (home := _home(reader, ref, cancel)) is not None:
            found[ref.public_id] = home
    lookups = [(kind, sql) for kind, sql in (("school", schools.scoped(SCHOOL_NAMES_SQL)),
                                             ("sector", zones_sector.scoped(SECTOR_NAMES_SQL)),
                                             ("place", PLACE_NAMES_SQL), ("pc", POSTCODE_SQL)) if by_kind.get(kind)]
    if lookups:
        with reader._connect() as connection:
            for kind, sql in lookups:
                # A sector is keyed by its slug and stored by its code: sector:e17-4 is the row "E17 4".
                wanted = {zones_sector.code_for_slug(ref.key) if kind == "sector" else ref.key: ref
                          for ref in by_kind[kind]}
                for row in connection.execute(sql, (list(wanted),)):
                    found.update(_named(kind, wanted, row))
        pc_areas = [named.area_id for named in found.values() if named.ref.kind == "pc" and named.area_id]
        if pc_areas:
            shown = reader.area_names(pc_areas, cancel=cancel)["names"]
            for public_id, named in list(found.items()):
                if named.ref.kind == "pc" and named.area_id in shown:
                    found[public_id] = Named(named.ref, f"{named.name} · {shown[named.area_id]}", named.area_id)
    return found


def resolve(refs: Iterable[Ref], reader: Any, cancel: Callable[[], bool] | None = None) -> list[Named]:
    """Each ref with its name, in order; the first unknown or out-of-coverage id is not-found (as the site's
    _scoped: an area outside the served scope does not exist)."""
    refs = list(refs)
    found = names(refs, reader, cancel)
    out = []
    for ref in refs:
        item = found.get(ref.public_id)
        if item is None or not in_scope(reader, item):
            raise not_found(ref)
        out.append(item)
    return out


def resolve_each(refs: Iterable[Ref], reader: Any,
                 cancel: Callable[[], bool] | None = None) -> tuple[list[Named], list[DataError]]:
    """As `resolve`, but an unknown or out-of-coverage id is its own not-found beside the found ones."""
    refs = list(refs)
    found = names(refs, reader, cancel)
    named, errors = [], []
    for ref in refs:
        item = found.get(ref.public_id)
        if item is None or not in_scope(reader, item):
            errors.append(not_found(ref))
        else:
            named.append(item)
    return named, errors


def in_scope(reader: Any, item: Named) -> bool:
    """A named ref inside the served scope: a region by its code, an area (or a postcode's, a place's LSOA) by the
    area -> region map, as the site's routes check it."""
    from . import evidence

    if item.ref.kind == "rgn":
        served = scope.current().regions
        return served is None or item.ref.key.rsplit(":", 1)[1] in served
    if item.area_id and item.area_id.startswith(("uk:lsoa:", "uk:msoa:", "uk:lad:")):
        return evidence.in_scope(reader._connect, item.area_id)
    return True


def _home(reader: Any, ref: Ref, cancel: Callable[[], bool] | None) -> Named | None:
    """A home by its property page (/properties/{uprn}, flags as on the site): its address, LSOA and address id."""
    from . import evidence

    try:
        home = reader.get_property(ref.key, cancel=cancel).get("property") or {}
    except (evidence.PropertyNotFound, evidence.AddressNotFound):
        return None
    return Named(ref, home.get("displayAddress") or f"Home {ref.key}", home.get("geographyId"),
                 {"addressId": home.get("addressId")})


def _named(kind: str, wanted: dict[str, Ref], row: Any) -> dict[str, Named]:
    if kind == "school":
        ref = wanted[row["urn"]]
        return {ref.public_id: Named(ref, row["name"])}
    if kind == "sector":  # the sector page's label: its code, then its informal name
        ref = wanted[row["code"]]
        return {ref.public_id: Named(ref, f"{row['code']} · {row['name']}" if row["name"] else row["code"])}
    if kind == "place":
        ref = wanted[row["id"]]
        label = row["name"] or (row["category"] or "place").replace("_", " ")
        return {ref.public_id: Named(ref, label, row.get("lsoa_id"),  # place.lsoa_id holds the full uk:lsoa: id
                                     {"category": row["category"], "brand": row.get("brand")})}
    ref = wanted[row["postcode"]]
    return {ref.public_id: Named(ref, row["postcode"], f"uk:lsoa:{row['lsoa_code']}" if row["lsoa_code"] else None)}
