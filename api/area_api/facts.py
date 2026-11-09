"""The typed fact (docs/architecture/mcp-decision-layer.md §4): one value with its quality, level, source, date,
basis and a link to check it. MCP answers attach it beside the keys they already had; nothing reads it back."""
from __future__ import annotations

import datetime
from typing import Any, Mapping
from urllib.parse import quote, urlencode

from . import live_tfl

QUALITIES = ("measured", "modelled", "estimate", "unknown")
TFL_CHECK_WEEKDAYS = (1, 2, 3)  # Tuesday to Thursday: a usual weekday morning
TFL_CHECK_DAYS_AHEAD = 2
ROUTE_MODEL_SOURCE = "Close Knit route model on TfL timetables (Powered by TfL Open Data)"
ESTIMATE_SOURCE = "Close Knit straight-line estimate"
PLACES_SOURCE = "OpenStreetMap places, nearest found"
# Round 4 3b/3c: verify links an assistant's fetch tool reads as JSON, each with a note on how it differs from our figure.
PPD_RECORDS_URL = "https://landregistry.data.gov.uk/data/ppi/transaction-record.json"
POLICE_CRIMES_URL = "https://data.police.uk/api/crimes-street/all-crime"
CRIME_VERIFY_NOTE = "1-mile radius, one month; our figure is 12 months per 1,000 residents in the LSOA"
PRICE_WINDOW_MONTHS = 12
ALL_TYPES = ("D", "S", "T", "F", "O")
# The full postcode with the most standard sales of the type in the last 12 months, per area (an LSOA or the MSOA its
# figure stepped up to), from the recent-sales list (migration 016) with privacy objections applied.
PRICE_POSTCODE_SQL = """-- facts:price-postcode
WITH hit AS (
  SELECT lsoa_id AS geography_id, postcode, completion_date, property_type, address_id, uprn
  FROM area_recent_sale WHERE lsoa_id = ANY(%(ids)s)
  UNION ALL
  SELECT msoa_id, postcode, completion_date, property_type, address_id, uprn
  FROM area_recent_sale WHERE msoa_id = ANY(%(ids)s)
)
SELECT DISTINCT ON (h.geography_id) h.geography_id, h.postcode, count(*) AS sales
FROM hit h
WHERE h.property_type = ANY(%(codes)s)
  AND h.completion_date > (SELECT max(completion_date) FROM area_recent_sale) - make_interval(months => %(months)s)
  AND NOT EXISTS (SELECT 1 FROM suppressed_dwelling d
                  WHERE d.address_id = h.address_id OR (h.uprn IS NOT NULL AND d.uprn = h.uprn))
GROUP BY h.geography_id, h.postcode
ORDER BY h.geography_id, count(*) DESC, h.postcode"""


def fact(value: Any, unit: str, quality: str, *, level: str, source: str, as_of: str | None = None,
         basis: str | None = None, verify_url: str | None = None, value_range: list | None = None,
         sample: Mapping[str, Any] | None = None) -> dict:
    """{value, unit, quality, level, source, asOf, basis, verifyUrl, range?, sample?}."""
    if quality not in QUALITIES:
        raise ValueError(f"fact quality is one of {QUALITIES}, not {quality!r}")
    out = {"value": value, "unit": unit, "quality": quality, "level": level, "source": source, "asOf": as_of,
           "basis": basis, "verifyUrl": verify_url}
    if value_range is not None:
        out["range"] = list(value_range)
    if sample is not None:
        out["sample"] = dict(sample)
    return out


def check_day(today: datetime.date | None = None) -> datetime.date:
    """The next Tuesday to Thursday at least two days ahead: the day a journey check plans for."""
    day = (today or datetime.date.today()) + datetime.timedelta(days=TFL_CHECK_DAYS_AHEAD)
    while day.weekday() not in TFL_CHECK_WEEKDAYS:
        day += datetime.timedelta(days=1)
    return day


def tfl_verify_url(origin: tuple[float, float] | None, destination: tuple[float, float] | None,
                   today: datetime.date | None = None) -> str | None:
    """TfL's keyless JourneyResults JSON (live_tfl.verify_url) for (latitude, longitude) to (latitude, longitude),
    departing 08:30 on check_day: a link an assistant's fetch tool opens (round 4 3a: the planner page needs
    JavaScript), never fetched here."""
    if not origin or not destination:
        return None
    return live_tfl.verify_url(origin, destination, check_day(today))


def minutes_fact(minutes: float | None, quality: str, *, basis: str | None, verify_url: str | None,
                 value_range: list | None = None, as_of: str | None = None) -> dict:
    """A journey's minutes from an area (its centre, level lsoa) to a place."""
    source = {"measured": live_tfl.SOURCE, "modelled": ROUTE_MODEL_SOURCE, "estimate": ESTIMATE_SOURCE,
              "unknown": PLACES_SOURCE}[quality]
    return fact(minutes, "minutes", quality, level="lsoa", source=source, as_of=as_of, basis=basis,
                verify_url=verify_url, value_range=value_range)


def crime_verify_url(latitude: float | None, longitude: float | None, month: str | None = None) -> str | None:
    """police.uk's street-level crimes within a mile of an area's public point (its LSOA's point on surface) in one
    month ("2026-08"; none: police.uk's latest), as JSON. Read it with CRIME_VERIFY_NOTE: our figure is not that."""
    if latitude is None or longitude is None:
        return None
    url = f"{POLICE_CRIMES_URL}?lat={latitude:.5f}&lng={longitude:.5f}"
    return f"{url}&date={month[:7]}" if month else url


def price_postcodes(connection: Any, geography_ids: list[str], property_type: str | None = None) -> dict[str, dict]:
    """{geography id: {postcode, sales}}: the full postcode with the most sales of the type (repository.TYPE_CODES,
    every type without one) in the last PRICE_WINDOW_MONTHS, for price_fact's verify link."""
    if not geography_ids:
        return {}
    from .repository import TYPE_CODES

    codes = list(TYPE_CODES.get(property_type or "", ALL_TYPES))
    rows = connection.execute(PRICE_POSTCODE_SQL, {"ids": list(geography_ids), "codes": codes,
                                                   "months": PRICE_WINDOW_MONTHS})
    return {row["geography_id"]: {"postcode": row["postcode"], "sales": int(row["sales"])} for row in rows}


def ppd_verify_url(postcode: str) -> str:
    """HM Land Registry's price paid records on one postcode, newest first, as JSON."""
    return f"{PPD_RECORDS_URL}?" + urlencode({"propertyAddress.postcode": postcode, "_pageSize": 50,
                                              "_sort": "-transactionDate"}, quote_via=quote)


def price_fact(estimate: Mapping[str, Any], market: str, typical: Mapping[str, Any] | None = None,
               postcode: Mapping[str, Any] | None = None) -> dict | None:
    """estimatedPrice as a fact: a same-type median of recorded sales (measured, with its sample), the borough's
    average rent (measured, level lad), or the £/m² × floor area ballpark (estimate). With `postcode` (price_postcodes
    for the figure's area), a sale price links HM Land Registry's records on that postcode, with a verifyNote."""
    value = estimate.get("estimatedPrice")
    if value is None:
        return None
    if market == "rent":
        rent = estimate.get("estimatedRent") or {}
        return fact(value, "GBP/month", "measured", level="lad", source="ONS Price Index of Private Rents",
                    as_of=rent.get("period"), basis="borough average private rent, new and existing tenancies")
    basis = estimate.get("priceBasis")
    if basis in (None, "ballpark-ppm"):
        return link_price(fact(value, "GBP", "estimate", level="lsoa", source="HM Land Registry Price Paid",
                               basis=f"median £/m² × an assumed {estimate.get('assumedFloorArea') or 'typical'} m²"),
                          postcode)
    sample = {key: typical[key] for key in ("n", "windowMonths") if (typical or {}).get(key) is not None}
    # typical-12m steps up to the MSOA on too few sales: the figure's own geography says which.
    msoa = basis.startswith("msoa") or ":msoa:" in str((typical or {}).get("geographyId") or "")
    return link_price(fact(value, "GBP", "measured", level="msoa" if msoa else "lsoa",
                           source="HM Land Registry Price Paid", basis=f"median sale price of a "
                           f"{estimate.get('homeType')} ({basis})", sample=sample or None), postcode)


def link_price(out: dict | None, postcode: Mapping[str, Any] | None) -> dict | None:
    """A sale-price fact (price_fact) with HM Land Registry's records on `postcode` (price_postcodes) as its
    verifyUrl and a verifyNote on how they differ from the figure; a rent or no postcode stays as it is."""
    if not out or out.get("unit") != "GBP" or not (postcode or {}).get("postcode"):
        return out
    out["verifyUrl"] = ppd_verify_url(postcode["postcode"])
    out["verifyNote"] = ("sales on this postcode; our figure is a £/m² estimate, not a median of sales"
                         if out["quality"] == "estimate" else
                         f"sales on this postcode; the median covers {(out.get('sample') or {}).get('n', 'its')} sales")
    return out
