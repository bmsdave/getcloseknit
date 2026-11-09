"""The section registry (docs/architecture/mcp-data-api.md §6): each call equals the web route's body, kinds pinned."""
import json
import unittest

from area_api import data_ids, data_sections, tools  # noqa: F401 - tools wires the place and rgn providers (W3)
from area_api.contract_aliases import with_aliases

from data_api_fixture import LSOA, Reader, fixture_routes

try:
    import area_api.app as app_module
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover - fastapi is not installed
    TestClient = None

KINDS = {
    "standouts": ("lsoa", "msoa", "lad"), "profile": ("lsoa", "msoa", "lad", "uprn"), "layers": ("lsoa", "msoa", "lad", "rgn"),
    "market-by-type": ("lsoa", "msoa", "lad"), "market": ("lsoa", "msoa"), "recent-sales": ("lsoa", "msoa"),
    "pack": ("lsoa", "msoa"), "safety": ("lsoa", "msoa", "lad"), "schools": ("lsoa", "msoa", "lad"),
    "noise": ("lsoa", "msoa", "pc", "uprn"), "nature": ("lsoa", "msoa", "lad", "uprn"),
    "people": ("lsoa", "msoa", "lad"), "places": ("lsoa", "msoa", "uprn"), "civic": ("lsoa", "msoa", "lad", "pc"),
    "flood": ("lsoa", "msoa", "pc", "uprn"), "similar": ("lsoa", "msoa"), "trail": ("lsoa", "msoa", "lad"),
    "inside": ("rgn", "lad"), "sector": ("sector",), "homes": ("pc",), "property": ("uprn",), "history": ("uprn",),
    "nearby-sales": ("uprn",), "school": ("school",), "card": ("school",), "place": ("place",),
}
AREA_ONLY = ("rents", "rent-trend", "hpi", "kids", "health", "location", "mobile", "pipeline", "future-transport",
             "council-tax", "build-age", "planning-trends", "home", "ownership", "short-lets", "hmo")


class RegistryTest(unittest.TestCase):
    def test_kinds_per_section_are_what_each_route_accepts(self):
        expected = {**KINDS, **{name: ("lsoa", "msoa", "lad") for name in AREA_ONLY}}
        self.assertEqual({name: section.kinds for name, section in data_sections.REGISTRY.items()}, expected)

    @unittest.skipIf(TestClient is None, "fastapi test client is not installed")
    def test_every_area_section_is_a_web_route(self):
        paths = {getattr(route, "path", None) for route in app_module.app.routes}
        for section in data_sections.SECTIONS:
            if set(section.kinds) & {"lsoa", "msoa", "lad"} and section.name not in ("inside",):
                self.assertIn(f"/api/v1/areas/{{area_id}}/{section.name}", paths, section.name)

    def test_register_provider_adds_a_kind(self):
        before = data_sections.REGISTRY["layers"]
        try:
            data_sections.register_provider("layers", "rgn", lambda reader, named, cancel: {"medians": {}})
            self.assertIn("rgn", data_sections.REGISTRY["layers"].kinds)
            self.assertEqual(data_sections.REGISTRY["layers"].headline, before.headline)
        finally:
            data_sections.REGISTRY["layers"] = before


@unittest.skipIf(TestClient is None, "fastapi test client is not installed")
class ParityTest(unittest.TestCase):
    """One number: the registry's call answers what the site's route answers (after the route's alias fields)."""

    def setUp(self):
        self.reader = Reader()
        self._previous = app_module._reader
        app_module._reader = self.reader
        self.client = TestClient(app_module.app)

    def tearDown(self):
        app_module._reader = self._previous

    def test_area_sections_equal_the_route_bodies(self):
        named = data_ids.Named(data_ids.parse(LSOA), "Camden 001A", LSOA)
        with fixture_routes():
            for name in ("standouts", "layers", "safety", "schools"):
                route = self.client.get(f"/api/v1/areas/{LSOA}/{name}")
                self.assertEqual(route.status_code, 200, name)
                registry = json.loads(json.dumps(with_aliases(data_sections.run(name, self.reader, named))))
                self.assertEqual(registry, route.json(), name)

    def test_scoped_routes_add_the_rank_scope(self):
        named = data_ids.Named(data_ids.parse(LSOA), "Camden 001A", LSOA)
        with fixture_routes():
            self.assertEqual(data_sections.run("standouts", self.reader, named)["rankScope"]["name"], "London")
            self.assertNotIn("rankScope", data_sections.run("schools", self.reader, named))


if __name__ == "__main__":
    unittest.main()
