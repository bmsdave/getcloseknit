"""Flood risk for an area and one home (Environment Agency NaFRA2, migration 018).

Two separate sources, never merged into one score: rivers and sea, and
surface water. Each uses the EA's four bands, the chance of flooding in any
one year. Area figures are shares of the area's land, not of its buildings.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from . import civic, evidence, schools

SCHEMA_VERSION = "area-flood.v1"
SOURCE_ID = "ea-nafra2"
SOURCE_NAME = "Environment Agency National Flood Risk Assessment (NaFRA2)"
BANDS = ("very-low", "low", "medium", "high")
SOURCES = {"rivers-sea": "riversSea", "surface-water": "surfaceWater"}
# The highest band must cover at least this share of the land, so a sliver at
# the area's edge does not label the whole area.
HIGHEST_BAND_MIN_SHARE = 0.01
HIGHEST_BAND_RULE = "covers ≥1% of land"

AREA_FLOOD_SQL = """-- evidence:area-flood
SELECT f.source, f.area_m2, f.low_m2, f.medium_m2, f.high_m2, f.source_release_id,
  s.caveats, s.attribution
FROM area_flood f JOIN source_release s ON s.id = f.source_release_id
WHERE f.geography_id = %s ORDER BY f.source"""

DWELLING_FLOOD_SQL = """-- evidence:dwelling-flood
SELECT f.rivers_sea_band, f.surface_water_band FROM dwelling_flood f
WHERE f.uprn = %s AND NOT EXISTS (SELECT 1 FROM suppressed_dwelling d WHERE d.uprn = f.uprn)"""

# The recorded homes at a postcode (address -> property, the active release) and each one's bands at its OS Open
# UPRN point; a hidden home (suppressed_dwelling) is never counted.
POSTCODE_FLOOD_SQL = """-- evidence:postcode-flood
SELECT DISTINCT p.uprn, f.rivers_sea_band, f.surface_water_band, f.source_release_id
FROM active_product_release active
JOIN product_release_member member ON member.release_id = active.release_id
JOIN address a ON a.source_release_id = member.source_release_id
JOIN property p ON p.address_id = a.id
  AND p.source_release_id IN (SELECT m.source_release_id FROM product_release_member m
                              WHERE m.release_id = active.release_id)
JOIN dwelling_flood f ON f.uprn = p.uprn
WHERE a.postcode = %s
  AND NOT EXISTS (SELECT 1 FROM suppressed_dwelling d WHERE d.uprn = p.uprn OR d.address_id = a.id)
ORDER BY p.uprn"""


def band_name(code: int | None) -> str | None:
    return BANDS[code - 1] if code in (1, 2, 3, 4) else None


def area_bands(row: Mapping[str, Any]) -> dict | None:
    """Share of the land in each band and the highest band covering at least
    1% of it. Very low is the land not mapped in a higher band."""
    total = float(row["area_m2"] or 0)
    if total <= 0:
        return None
    mapped = {band: min(1.0, max(0.0, float(row[f"{band}_m2"] or 0) / total))
              for band in ("low", "medium", "high")}
    shares = {"very-low": max(0.0, 1.0 - sum(mapped.values())), **mapped}
    highest = next((band for band in ("high", "medium", "low")
                    if shares[band] >= HIGHEST_BAND_MIN_SHARE), "very-low")
    # Beside the 1% rule: the highest band mapped on any of the land, and the land in low, medium or high.
    mapped_highest = next((band for band in ("high", "medium", "low") if shares[band] > 0), "very-low")
    return {"shares": {band: round(shares[band], 4) for band in BANDS}, "highestBand": highest,
            "highestMappedBand": mapped_highest, "atRiskShare": round(sum(mapped.values()), 4),
            "highestBandRule": HIGHEST_BAND_RULE, "shareOf": "land"}


def flood_payload(area_id: str, release_id: str, rows: list[Mapping[str, Any]],
                  dwelling: Mapping[str, Any] | None, uprn: str | None) -> dict:
    by_source = {row["source"]: row for row in rows}
    first = rows[0] if rows else None
    return {
        "schemaVersion": SCHEMA_VERSION,
        "productReleaseId": release_id,
        "geographyId": area_id,
        "available": bool(rows),
        **{key: (area_bands(by_source[source]) if source in by_source else None)
           for source, key in SOURCES.items()},
        "dwelling": ({"uprn": uprn,
                      "riversSea": band_name(dwelling["rivers_sea_band"]),
                      "surfaceWater": band_name(dwelling["surface_water_band"])}
                     if dwelling else None),
        "sourceVersion": first["source_release_id"] if first else None,
        "attribution": first["attribution"] if first else None,
        "caveats": list(first["caveats"]) if first else [],
    }


def area_flood(reader: evidence.EvidenceReader, area_id: str, uprn: str | None = None,
               cancel: Callable[[], bool] | None = None) -> dict:
    """Flood bands for the area's land and, with a UPRN, that home's bands."""
    evidence._check_cancelled(cancel)
    if not schools.AREA_PATTERN.match(area_id or ""):
        raise evidence.MalformedQuery(f"invalid area id: {area_id}")
    if uprn is not None and not schools.UPRN_PATTERN.match(uprn):
        raise evidence.MalformedQuery(f"invalid UPRN: {uprn}")
    with reader._connect() as connection:
        release_id = evidence._active_release(connection, cancel)
        if not list(connection.execute(schools.AREA_EXISTS_SQL, (area_id,))):
            raise evidence.AreaNotFound(f"unknown area: {area_id}")
        rows = list(connection.execute(AREA_FLOOD_SQL, (area_id,)))
        dwelling = list(connection.execute(DWELLING_FLOOD_SQL, (uprn,))) if uprn else []
        return flood_payload(area_id, release_id, rows, dwelling[0] if dwelling else None, uprn)


def postcode_bands(reader: evidence.EvidenceReader, postcode: str,
                   cancel: Callable[[], bool] | None = None) -> dict | None:
    """How many of a postcode's recorded homes are in each band, per source (round 3 M10: SE15 4QY's surface
    water is high for 11 of 14 homes, which its area's land shares hide); None when no home there has a band."""
    evidence._check_cancelled(cancel)
    normalised = civic.normalise_postcode(postcode)
    if normalised is None:
        raise evidence.MalformedQuery(f"invalid postcode: {postcode}")
    with reader._connect() as connection:
        homes = list(connection.execute(POSTCODE_FLOOD_SQL, (normalised,)))
    if not homes:
        return None

    def counted(column: str) -> dict:
        counts = {band: sum(1 for home in homes if band_name(home[column]) == band) for band in BANDS}
        return {"counts": counts, "highestBand": next(band for band in reversed(BANDS) if counts[band])}

    return {"level": "postcode", "postcode": normalised, "homes": len(homes), "shareOf": "homes",
            "riversSea": counted("rivers_sea_band"), "surfaceWater": counted("surface_water_band"),
            "sourceVersion": homes[0]["source_release_id"]}
