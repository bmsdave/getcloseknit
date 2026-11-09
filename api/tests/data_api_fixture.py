"""Shared fakes of the MCP data API tests (test_data_*): a reader over the recorded web payloads.

The recorded bodies (fixtures/recorded*, captured from the API on the fixture release) are what the section calls
answer, so a `get` test reads the same payloads the site's routes serve.
"""
import contextlib
import json
from pathlib import Path
from unittest import mock

from area_api.toolspec import ToolContext

FIXTURES = Path(__file__).resolve().parent / "fixtures"
LSOA, LSOA_B, MSOA, LAD = "uk:lsoa:E01000900", "uk:lsoa:E01000901", "uk:msoa:E02000166", "uk:lad:E09000007"
LONDON = {"code": "E12000007", "name": "London"}


def recorded(name: str) -> dict:
    """A recorded route body: recorded/<name>.json, else recorded-derived/<name>.json."""
    for folder in ("recorded", "recorded-derived"):
        path = FIXTURES / folder / f"{name}.json"
        if path.exists():
            body = json.loads(path.read_text(encoding="utf-8"))["body"]
            return json.loads(body) if isinstance(body, str) else body
    raise FileNotFoundError(name)


def census_metric(metric_id: str, table: str) -> dict:
    return {"id": metric_id, "label": metric_id, "shortLabel": table, "description": f"{table} share",
            "carrier": "lsoa", "unit": "%", "direction": "higher-is-more", "periods": ["2021-03"],
            "defaultPeriod": "2021-03", "legend": [],
            "provenance": {"sourceId": "ons-census", "sourceName": "ONS Census 2021", "sourceUrl": "https://ons.gov.uk",
                           "release": "census-2021", "checksum": "", "licence": "OGL-3.0", "attribution": "ONS",
                           "transformationVersion": "c1"},
            "freshness": "census-2021", "methodologyPath": "/guide/census", "caveats": [], "descriptiveOnly": True,
            "coverage": [{"scopeId": "uk:nation:E92000001", "share": 1.0}]}


def metrics() -> dict:
    payload = recorded("metrics")
    payload["metrics"] += [census_metric("census-tenure-owned", "Tenure"),
                           census_metric("census-tenure-social", "Tenure"),
                           census_metric("census-religion-christian", "Religion")]
    return payload


class Connection:
    """Answers each statement by its marker line (the `-- name` first line), like the other API test fakes."""

    def __init__(self, answers: dict | None = None):
        self.answers = answers or {}
        self.seen: list[str] = []

    def execute(self, sql, params=()):
        marker = sql.split("\n", 1)[0].removeprefix("-- ")
        self.seen.append(marker)
        answer = self.answers.get(marker, [])
        return answer(params) if callable(answer) else list(answer)


class Reader:
    """A reader whose methods answer the recorded payloads; `names` are the areas it knows."""

    def __init__(self, names: dict | None = None, answers: dict | None = None):
        self.names = names if names is not None else {LSOA: "Camden 001A", LSOA_B: "Camden 001B",
                                                      MSOA: "Camden 001", LAD: "Camden"}
        self.connection = Connection(answers)
        self.calls: list[str] = []

    @contextlib.contextmanager
    def _connect(self):
        yield self.connection

    def _cached(self, release_id, key, load):
        return load()

    def list_metrics(self, cancel=None):
        return metrics()

    def area_names(self, ids, cancel=None):
        return {"names": {area_id: self.names[area_id] for area_id in ids if area_id in self.names}}

    def area_schools(self, area_id, cancel=None):
        self.calls.append(f"schools {area_id}")
        return recorded("area-schools")

    def get_property(self, uprn, cancel=None):
        from area_api import evidence
        if uprn != "100000000002":
            raise evidence.PropertyNotFound(uprn)
        return {"schemaVersion": "property.v2", "productReleaseId": "fixture-2026-06",
                "property": {"uprn": uprn, "addressId": "uk:addr:00000000000a", "displayAddress": "1 Fixture Street, NW1 0AA",
                             "geographyId": LSOA, "lastSale": None, "sourceVersion": "fixture"}}

    def school_card(self, urn, cancel=None):
        return recorded("school-card")


def context(reader=None) -> ToolContext:
    return ToolContext(reader=reader or Reader())


def standouts_for(area_id: str, safety: int = 100) -> dict:
    payload = recorded("area-standouts")
    payload["geographyId"] = area_id
    for tile in payload["tiles"]:
        if tile["id"] == "safety":
            tile["standing"] = safety
    return payload


def layers_for(area_id: str) -> dict:
    payload = recorded("area-layers")
    payload["areaId"] = area_id
    payload["layers"] = [*payload["layers"],
                         {"id": "census-tenure-owned", "label": "Owned", "section": None, "topic": None, "available": True,
                          "value": 41.0, "display": "41%", "standing": None, "regionPercentile": None, "extreme": None,
                          "detail": None, "trend": None, "period": "2021-03", "coverage": None}]
    return payload


@contextlib.contextmanager
def fixture_routes(standouts=None, layers=None):
    """The route calls of the area sections and the scope helpers, on the recorded payloads."""
    patches = [
        mock.patch("area_api.evidence.in_scope", return_value=True),
        mock.patch("area_api.regions.rank_scope", return_value=LONDON),
        mock.patch("area_api.standouts.area_standouts",
                   side_effect=standouts or (lambda reader, area_id, cancel=None: standouts_for(area_id))),
        mock.patch("area_api.layers.area_layers",
                   side_effect=layers or (lambda reader, area_id, cancel=None, **kw: layers_for(area_id))),
        mock.patch("area_api.safety.area_safety", side_effect=lambda reader, area_id, cancel=None: recorded("area-safety")),
        mock.patch("area_api.area_pages.trail", side_effect=lambda reader, area_id, cancel=None: recorded("area-trail")),
    ]
    with contextlib.ExitStack() as stack:
        for patch in patches:
            stack.enter_context(patch)
        yield
