"""How a caller learns a tool: the usage label every field's description starts with, where a field's values come
from, and one valid call per tool. tool_errors.py shows them on a wrong call; tests/test_tool_errors.py holds every
field and tool to them.

The label sits in the description because client tools often drop non-standard schema keys. Each label says what the
code does with the field, read from its handler and SQL, not what its name suggests:

search: contains      text found anywhere in a name, any case (SQL ILIKE '%text%', or each word of it)
search: prefix        text at the start of a name, any case
search: whole phrase  the whole text as one phrase; no field works this way today
search: fuzzy         a close spelling also matches; no field works this way today
filter: exact         keeps only rows equal to the value(s)
filter: range         keeps only rows inside a minimum or maximum
sort                  orders the rows; keeps them all
rank weight           moves areas up or down the ranking; keeps them all unless a must says otherwise
scope                 which areas or schools are read at all
paging                how many rows, which page
select fields         which facts the answer carries
id                    names one known thing
option                a switch between ways of answering
input value           a value the tool computes with or hands back
"""
from __future__ import annotations

import re

from . import feature_flags

USAGE_LABELS = ("search: contains", "search: prefix", "search: whole phrase", "search: fuzzy", "filter: exact",
                "filter: range", "sort", "rank weight", "scope", "paging", "select fields", "id", "option",
                "input value")
_LABEL = re.compile(r"^\[([^\]]+)\]")

_AREA_IDS = "search_places(q) or find_areas"
_METRICS = "describe_data(query)"
_ADDRESS = "search_places(q): addresses[].addressId"
_PLACE_KINDS = "describe_data(kind: 'place')"
_PRESETS = "describe_data(kind: 'custom')"
_SCHOOL_MEASURES = "describe_data(kind: 'school')"
_PATHS = "describe_data(kind: <the id's kind>)"
# Where a top-level field's values come from: by field name, or `tool.field` where one tool differs.
FIND_WITH = {
    "ids": "search_places(q) for ids from names; describe_data() for the kinds",
    "area_id": _AREA_IDS,
    "area_ids": _AREA_IDS,
    "exclude_area_ids": _AREA_IDS,
    "liked_area_ids": _AREA_IDS,
    "get_places.area": _AREA_IDS,
    "near": "search_places(q)",
    "scope": "search_places(q) for area ids",
    "address_id": _ADDRESS,
    "property_ref": _ADDRESS,
    "uprn": "search_places(q): addresses[].uprn",
    "get_flood_risk.postcode": "search_places(q): addresses[].postcode",
    "metric_id": _METRICS,
    "fields": _METRICS,
    "filters": _METRICS,
    "group_filters": _METRICS,
    "sort": _METRICS,
    "ranges": _METRICS,
    "period": f"{_METRICS}: each metric's period",
    "theme": "describe_data()",
    "list_metrics.detail": "describe_data()",
    "select": _PATHS,
    "sections": _PATHS,
    "saved": "describe_data(kind: 'ranking')",
    "category": _PLACE_KINDS,
    "brand": f"{_PLACE_KINDS[:-1]}, query: <brand>)",
    "custom": _PRESETS,
    "preset_id": _PRESETS,
    "criteria": _SCHOOL_MEASURES,
    "boroughs": "search_places(q)",
    "exclude_boroughs": "search_places(q)",
    "near_stations": "search_places(q): stations[].stationId",
    "places": "search_places(q) for pins",
    "call_id": "the callId on the answer you are rating",
}

_AREA = "uk:lsoa:E01000951"
_ADDRESS_ID = "uk:addr:1b273e3a8181"
_LATEST = "2026-08"
# One valid call per tool: a caller's fastest way to a working shape. Ids are real, and public places, not homes.
EXAMPLES = {
    "describe_data": {"query": "crime"},
    "get": {"ids": [_AREA], "select": ["safety.rate"]},
    "query": {"level": "lad", "scope": "london", "sort": {"metric": "crime", "dir": "asc"}},
    "get_places": {"near": _AREA, "category": "cafe", "radius_m": 500},
    "list_metrics": {"compact": True},
    "search_areas": {"q": "Hackney"},
    "get_area_metric": {"area_id": _AREA, "metric_id": "crime", "period": _LATEST},
    "rank_areas_by_metric": {"metric_id": "crime", "period": _LATEST, "region": "London", "order": "asc", "top_n": 5},
    "get_address_history": {"address_id": _ADDRESS_ID},
    "get_home_prices": {"property_ref": _ADDRESS_ID},
    "match_areas": {"profile": {"schemaVersion": "preference-profile.v2", "market": "buy", "targetBudget": 450000,
                                "maximumBudget": 500000, "bedrooms": 2, "criteria": [
                                    {"kind": "budget", "must": False},
                                    {"kind": "range", "layer": "crime", "scale": "percentile", "max": 40}]}},
    "get_market_depth": {"area_id": _AREA},
    "get_nearby_sales_summary": {"address_id": _ADDRESS_ID},
    "get_area_evidence_pack": {"area_id": _AREA},
    "search_places": {"q": "Liverpool Street"},
    "find_areas": {"market": "buy", "max_budget": 600000, "bedrooms": 2, "regions": ["london"],
                   "priorities": [{"factor": "crime", "importance": 4}]},
    "open_shared_search": {"link": "https://getcloseknit.com/#profile=v3.eyJtIjowLCJ0Ijo0NTAwMDAsIngiOjUwMDAwMCwiYiI6"
                                   "MiwiYyI6W1siYiIsMF0sWyJyIiwiY3JpbWUiLDEsbnVsbCw0MCxudWxsLG51bGwsMF1dfQ"},
    "get_commute": {"area_id": _AREA, "places": [{"label": "Office", "latitude": 51.5176, "longitude": -0.0864}]},
    "find_similar_areas": {"area_id": _AREA, "cheaper": True},
    "get_area_overview": {"area_id": _AREA, "market": "rent", "bedrooms": 2},
    "get_flood_risk": {"area_id": _AREA},
    "get_rent_levels": {"area_ids": [_AREA], "bedrooms": 2},
    "get_listing_search_links": {"area_ids": [_AREA], "market": "rent", "max_price": 2500, "min_bedrooms": 2},
    "assess_listing": {"postcode": "EC2M 7PY", "asking_price": 650000, "bedrooms": 2},
    "list_custom_presets": {},
    "evaluate_custom_criterion": {"preset_id": "kebab-cafe"},
    "build_watch_spec": {"name": "Euston 2-bed", "area_ids": [_AREA], "market": "rent", "max_price": 2500},
    "send_feedback": {"kind": "idea", "message": "Bus journey times in find_areas would help.",
                      "tools": ["find_areas"]},
    "rank_schools": {"criteria": [{"measure": "ks4-attainment8", "weight": 5}], "region": "E12000007",
                     "phase": "secondary", "limit": 5},
    "list_school_measures": {},
    "rate_answer": {"rating": 4, "good": "Clear sources."},
}


def usage_of(description: str | None) -> str | None:
    """The label a field's description starts with, without its brackets."""
    found = _LABEL.match(description or "")
    return found[1] if found else None


def find_with(tool: str, field: str) -> str | None:
    if field == "places" and tool in ("find_areas", "get_commute") and feature_flags.reach_map():
        return "search_places(q) for the pin; each place takes time_band for trips outside the weekday morning"
    return FIND_WITH.get(f"{tool}.{field}") or FIND_WITH.get(field)
