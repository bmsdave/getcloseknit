"""The publisher's own page for each thing `get` answers about, so every figure can be checked where it comes from.

`get` puts one `verifyUrls` map on each item: {area: the ONS area page, crime: police.uk's street crimes around the
area's point (JSON), flood: the Environment Agency's long-term flood risk map at that point, prices: HM Land
Registry's price paid records on the postcode (JSON), ofsted / results: a school's Ofsted page and its DfE
performance tables}. A key is left out where the publisher has no page for that kind of place (no crime link for a
borough: police.uk counts within a mile). The point is the area's point on surface, a postcode's mean address point,
or the home's own; a missing point (or table) only drops the links that need it.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from . import facts, school_links

if TYPE_CHECKING:
    from .data_ids import Named

ONS_AREA_URL = "https://www.ons.gov.uk/explore-local-statistics/areas/"
EA_FLOOD_MAP_URL = "https://check-long-term-flood-risk.service.gov.uk/map"
PLANNING_ENTITY_URL = "https://www.planning.data.gov.uk/entity/"
# police.uk's page is not our crime figure: say so once per answer, as find_areas' verifyNote does.
CRIME_CAVEAT = f"verifyUrls.crime: {facts.CRIME_VERIFY_NOTE.replace('in the LSOA', 'in the area')}"
ONS_CODES = ("E01", "E02", "E06", "E07", "E08", "E09", "E12")

_POINT = ("ST_Y({p}) AS lat, ST_X({p}) AS lng, round(ST_X(ST_Transform({p}, 27700)))::integer AS easting, "
          "round(ST_Y(ST_Transform({p}, 27700)))::integer AS northing")
AREA_POINT_SQL = f"""-- verify-links:area-point
SELECT {_POINT.format(p="p.point")}
FROM (SELECT ST_PointOnSurface(geometry) AS point FROM area_geography WHERE id = %s) p"""
_FROM_GRID = "ST_Transform(ST_SetSRID(ST_MakePoint(easting, northing), 27700), 4326)"
POSTCODE_POINT_SQL = f"""-- verify-links:postcode-point
SELECT ST_Y({_FROM_GRID}) AS lat, ST_X({_FROM_GRID}) AS lng, easting, northing
FROM (SELECT round(avg(easting))::integer AS easting, round(avg(northing))::integer AS northing
      FROM address WHERE postcode = %s AND easting IS NOT NULL AND northing IS NOT NULL) a
WHERE easting IS NOT NULL"""
ADDRESS_POINT_SQL = f"""-- verify-links:address-point
SELECT ST_Y({_FROM_GRID}) AS lat, ST_X({_FROM_GRID}) AS lng, easting, northing, postcode
FROM address WHERE id = %s AND easting IS NOT NULL AND northing IS NOT NULL"""


def ons_area_url(code: str | None) -> str | None:
    """ONS Explore local statistics for an LSOA, MSOA, LAD or region code (E01…, E02…, E06-E09…, E12…)."""
    code = (code or "").rsplit(":", 1)[-1]
    return f"{ONS_AREA_URL}{code}" if code[:3] in ONS_CODES else None


def flood_map_url(easting: Any, northing: Any) -> str | None:
    """The Environment Agency's long-term flood risk map centred on a British National Grid point."""
    if not isinstance(easting, (int, float)) or not isinstance(northing, (int, float)):
        return None
    return f"{EA_FLOOD_MAP_URL}?easting={round(easting)}&northing={round(northing)}"


def planning_entity_url(entity_id: str | None) -> str | None:
    """planning.data.gov.uk's page for one entity ("pd:7010006756" as article4_area stores it)."""
    entity = str(entity_id or "").removeprefix("pd:")
    return f"{PLANNING_ENTITY_URL}{entity}" if entity.isdigit() else None


def school_urls(urn: str | None) -> dict:
    """{verifyUrl: the school's Ofsted page, resultsUrl: its DfE performance tables}; empty for a bad URN."""
    row = {"urn": urn or ""}
    return {key: url for key, url in (("verifyUrl", school_links.destination("ofsted", row)),
                                      ("resultsUrl", school_links.destination("dfe-performance", row))) if url}


def _point(reader: Any, named: "Named") -> Mapping[str, Any] | None:
    kind, key = named.ref.kind, named.ref.key
    if kind in ("lsoa", "msoa"):
        sql, param = AREA_POINT_SQL, key
    elif kind == "pc":
        sql, param = POSTCODE_POINT_SQL, key
    elif kind == "uprn" and (named.extra or {}).get("addressId"):
        sql, param = ADDRESS_POINT_SQL, named.extra["addressId"]
    else:
        return None
    try:
        with reader._connect() as connection:
            rows = list(connection.execute(sql, (param,)))
    except Exception:  # noqa: BLE001 - a link is a convenience: no point drops the links that need one
        return None
    return rows[0] if rows else None


def links(reader: Any, named: "Named", cancel: Callable[[], bool] | None = None) -> dict:
    """The item's verifyUrls (see the module docstring); {} for a kind with no publisher page (sector, place)."""
    kind = named.ref.kind
    if kind == "school":
        urls = school_urls(named.ref.key)
        return {key: url for key, url in (("ofsted", urls.get("verifyUrl")), ("results", urls.get("resultsUrl")))
                if url}
    out: dict[str, str | None] = {}
    if kind in ("lsoa", "msoa", "lad", "rgn"):
        out["area"] = ons_area_url(named.ref.key)
    elif kind in ("pc", "uprn"):
        out["area"] = ons_area_url(named.area_id)
    if not (cancel is not None and cancel()):
        point = _point(reader, named) or {}
        if point.get("lat") is not None and point.get("lng") is not None:
            out["crime"] = facts.crime_verify_url(float(point["lat"]), float(point["lng"]))
        out["flood"] = flood_map_url(point.get("easting"), point.get("northing"))
        postcode = named.ref.key if kind == "pc" else point.get("postcode")
        if postcode:
            out["prices"] = facts.ppd_verify_url(postcode)
    return {key: url for key, url in out.items() if url}
