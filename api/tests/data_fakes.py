"""Fakes for the data tool tests (test_data_query*.py, test_data_places.py, test_data_saved.py).

FakeConnection answers by the statement's marker comment (`-- data-query:rows`, `-- data-places:list`, ...) and records
every statement with its parameters, so a test can say what ran and that no request text reached the SQL string.
"""
from __future__ import annotations

from area_api import evidence, regions
from area_api.toolspec import ToolContext

PERIODS = [f"{year}-06" for year in range(2021, 2027)]
ENGLAND_COVERAGE = [{"scopeId": "uk:nation:E92000001", "share": 0.99}, {"scopeId": "uk:region:E12000007", "share": 1.0},
                    {"scopeId": "uk:region:E12000006", "share": 0.98}]
LONDON_ONLY = [{"scopeId": "uk:region:E12000007", "share": 1.0}]


def metric(metric_id, carrier="lsoa", direction="higher-is-more", coverage=ENGLAND_COVERAGE, label=None, **extra):
    return {"id": metric_id, "label": label or metric_id.replace("-", " ").capitalize(), "carrier": carrier,
            "unit": "per 1,000", "direction": direction, "periods": PERIODS, "defaultPeriod": PERIODS[-1],
            "provenance": {"sourceName": f"{metric_id} source", "sourceUrl": f"https://example.org/{metric_id}",
                           "release": f"src-{metric_id}-2026-06", "licence": "OGL-3.0"},
            "coverage": coverage, **extra}


CATALOGUE = {
    "productReleaseId": "rel-2026-10",
    "metrics": [
        metric("crime", label="Crime"),
        metric("air-no2", coverage=LONDON_ONLY, label="Air NO2"),
        metric("price-per-square-metre", label="Price per m²"),
        metric("broadband-gigabit", direction="higher-is-better", label="Gigabit broadband"),
        metric("stock-value", carrier="lad", label="Stock value"),
        metric("hpi-change-5y", direction="neutral", label="Price change over 5 years"),
        metric("census-ethnicity-white", descriptiveOnly=True, label="White (Census)"),
    ],
}

NAMES = {
    "uk:lsoa:E01000001": {"id": "uk:lsoa:E01000001", "kind": "lsoa", "name": "Camden 001A", "region_id": "uk:region:E12000007",
                          "friendly_name": "Somers Town", "postcode_district": "NW1", "parent_name": "Somers Town"},
    "uk:lsoa:E01000002": {"id": "uk:lsoa:E01000002", "kind": "lsoa", "name": "Camden 001B", "region_id": "uk:region:E12000007",
                          "friendly_name": "Somers Town", "postcode_district": "NW1", "parent_name": "Somers Town"},
    "uk:lsoa:E01000003": {"id": "uk:lsoa:E01000003", "kind": "lsoa", "name": "Camden 002A", "region_id": "uk:region:E12000007",
                          "friendly_name": "Kentish Town", "postcode_district": "NW5", "parent_name": "Kentish Town"},
    "uk:lad:E09000007": {"id": "uk:lad:E09000007", "kind": "lad", "name": "Camden", "region_id": "uk:region:E12000007",
                         "friendly_name": "Camden", "postcode_district": None, "parent_name": None},
    "uk:lad:E09000019": {"id": "uk:lad:E09000019", "kind": "lad", "name": "Islington", "region_id": "uk:region:E12000007",
                         "friendly_name": "Islington", "postcode_district": None, "parent_name": None},
    "uk:lad:E07000072": {"id": "uk:lad:E07000072", "kind": "lad", "name": "Epping Forest",
                         "region_id": "uk:region:E12000006", "friendly_name": None, "postcode_district": None,
                         "parent_name": None},
    "uk:region:E12000007": {"id": "uk:region:E12000007", "kind": "region", "name": "London", "region_id": None,
                            "friendly_name": None, "postcode_district": None, "parent_name": None},
}


# The area -> region map (area_region) of the areas above, as evidence.in_scope and regions.region_of read it.
REGION_MAP = {area_id: row["region_id"].rsplit(":", 1)[1] for area_id, row in NAMES.items() if row["kind"] != "region"}


class QueryCanceled(Exception):
    sqlstate = "57014"


class FakeConnection:
    def __init__(self, routes=None, fail=None):
        self.routes = dict(routes or {})
        self.fail = fail  # a marker whose statement raises QueryCanceled
        self.statements: list[tuple[str, dict | None]] = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, statement, params=None):
        text = statement.as_string(None) if hasattr(statement, "as_string") else str(statement)
        self.statements.append((text, params))
        marker = text.split("\n", 1)[0].removeprefix("-- ").strip()
        if self.fail and marker == self.fail:
            raise QueryCanceled("canceling statement due to statement timeout")
        route = self.routes.get(marker, [])
        return route(params) if callable(route) else list(route)

    def ran(self, marker):
        return [(text, params) for text, params in self.statements if text.startswith(f"-- {marker}")]


class FakeReader:
    def __init__(self, connection, catalogue=CATALOGUE):
        self.connection = connection
        self.catalogue = catalogue
        self.rank_requests: list[dict] = []
        self.rank_answer = {"schools": [], "rankedCount": 0, "sources": [], "caveats": [], "warnings": [],
                            "productReleaseId": "rel-2026-10", "withheld": []}

    def _connect(self):
        return self.connection

    def list_metrics(self, cancel=None):
        return self.catalogue

    def _cached(self, release_id, key, read):
        return read()

    def area_names(self, area_ids, cancel=None):
        """As the repository's: the site's display name of each known area id."""
        return {"names": {i: evidence.display_name(NAMES[i]) for i in area_ids if i in NAMES}}

    def area_lookup(self, area_ids, cancel=None):
        return {"places": {i: {"geographyId": i, "name": NAMES[i]["name"]} for i in area_ids if i in NAMES}}

    def rank_schools(self, request, cancel=None):
        self.rank_requests.append(dict(request))
        return self.rank_answer

    def preset_pack(self, criterion_id, titles, cancel=None, level=None):
        return {"values": [{"geographyId": "uk:lsoa:E01000001", "value": 4.0},
                           {"geographyId": "uk:lsoa:E01000002", "value": None}]}


def context(connection, **reader_args) -> ToolContext:
    """A tool context over the fake reader; the area -> region map is the fakes' (regions.clear_cache drops it)."""
    regions.set_for_tests(REGION_MAP)
    return ToolContext(reader=FakeReader(connection, **reader_args))
