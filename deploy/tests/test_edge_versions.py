"""The versions in the page cache's key (deploy/tools/edge_versions.py): a route's hash moves only with its own code, and
a data release moves only the groups it touched."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "deploy" / "tools"))
import cache_report  # noqa: E402
import edge_versions as ev  # noqa: E402


def build(folder: Path, build_id="BUILD-A", school_chunk="school code", shared="shared code", changelog="entry"):
    """The files of a small Next build: two pages sharing one chunk, one with its own, and a route handler."""
    app = folder / ".next" / "server" / "app"
    chunks = folder / ".next" / "server" / "chunks"
    for path in (app / "about", app / "school" / "[urn]", app / "robots.txt", app / "api" / "v1" / "x", chunks,
                 folder / "content", folder / "public" / "maplibre"):
        path.mkdir(parents=True, exist_ok=True)
    (folder / ".next" / "BUILD_ID").write_text(build_id)
    (chunks / "shared.js").write_text(f"{shared} {build_id}")
    (chunks / "school.js").write_text(school_chunk)
    (chunks / "shared.js.map").write_text(f"map {build_id} {school_chunk}")
    (folder / "content" / "note.md").write_text(changelog)
    (folder / "public" / "icon.svg").write_text("icon")
    (folder / "public" / "maplibre" / "worker.js").write_text("worker")
    outside = "../../../../../node_modules/next/index.js"

    def entry(directory: Path, name: str, traced: list[str]):
        (directory / name).write_text(f"entry of {directory.name} {build_id}")
        Path(f"{directory / name}.nft.json").write_text(json.dumps({"files": traced}))

    (app / "about" / "page_client-reference-manifest.js").write_text("about manifest")
    entry(app / "about", "page.js", ["../../chunks/shared.js", "../../chunks/shared.js.map", "../../../../content/note.md", outside])
    entry(app / "school" / "[urn]", "page.js", ["../../../chunks/shared.js", "../../../chunks/school.js"])
    entry(app / "robots.txt", "route.js", [])
    entry(app / "api" / "v1" / "x", "route.js", [])
    entry(app, "page.js", ["../chunks/shared.js"])
    return folder


LIVE_SOURCES_ONCE_UNNAMED = """src-defra-noise-layer-eea261d6 src-defra-noise-round4-2022 src-democracy-club-2026-10-22
src-dft-cgn0503-2025 src-ea-nafra2-flood-england-a774bd0ae5e5 src-fsa-fhrs-hygiene-2026-10-r2 src-future-transport-2026-10
src-gla-laei-2022 src-gla-laei-layer-8ee2bf41 src-gla-ldd-pipeline-4c7805e4a0be src-gla-opportunity-areas-12a1be9289dc
src-historic-england-listed-england-0aeca49afbf9 src-hmlr-inspire-2026-09 src-hmo-registers-2026-10
src-inside-airbnb-london-20260917-8017870734a9 src-nature-layers-354d6f5f src-ne-nature-sites-2026-10-d988f691
src-osm-greater-london-2026-09 src-osm-green-share-england-2026-10 src-osm-routing-network-2026-09-r4
src-osm-station-access-england-2026-10 src-tfl-timetables-2026-10-05-r4 src-uk-parliament-members-2026-10-22""".split()


class RouteHashTests(unittest.TestCase):
    def hashes(self, **change):
        with tempfile.TemporaryDirectory() as folder:
            return ev.route_hashes(build(Path(folder), **change))

    def test_routes_are_pages_and_handlers_but_never_the_api(self):
        self.assertEqual(sorted(self.hashes()), ["/", "/about", "/robots.txt", "/school/[urn]"])

    def test_two_builds_of_the_same_code_agree(self):
        self.assertEqual(self.hashes(), self.hashes(build_id="BUILD-B"))

    def test_an_edit_to_one_page_moves_only_that_page(self):
        first, second = self.hashes(), self.hashes(school_chunk="changed")
        self.assertEqual([route for route in first if first[route] != second[route]], ["/school/[urn]"])

    def test_a_shared_chunk_moves_every_page_that_traces_it(self):
        first, second = self.hashes(), self.hashes(shared="changed")
        self.assertEqual(sorted(route for route in first if first[route] != second[route]), ["/", "/about", "/school/[urn]"])

    def test_a_file_read_at_run_time_counts_for_the_page_that_traces_it(self):
        first, second = self.hashes(), self.hashes(changelog="a new entry")
        self.assertEqual([route for route in first if first[route] != second[route]], ["/about"])

    def test_public_files_hash_by_their_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            hashes = ev.public_hashes(build(Path(folder)))
        self.assertEqual(sorted(hashes), ["/icon.svg", "/maplibre/worker.js"])


class WebFilesTests(unittest.TestCase):
    def test_the_files_come_from_the_running_container_as_its_image_may_be_gone(self):
        code = Path(ev.__file__).read_text()
        self.assertIn('"exec", "-T", "web", "tar"', code)
        self.assertNotIn('"docker", "run"', code)


class MapTests(unittest.TestCase):
    def test_url_patterns(self):
        self.assertEqual(ev.url_pattern("/about"), "/about")
        self.assertEqual(ev.url_pattern("/"), "/")
        self.assertEqual(ev.url_pattern("/school/[urn]"), "~^/school/[^/]+$")
        self.assertEqual(ev.url_pattern("/area/[carrier]/[code]/places"), "~^/area/[^/]+/[^/]+/places$")
        self.assertEqual(ev.url_pattern("/(group)/x/[...rest]"), "~^/x/.+$")
        self.assertEqual(ev.url_pattern("/stories/[slug]/data.csv"), r"~^/stories/[^/]+/data\.csv$")

    def test_the_most_literal_regex_comes_first_and_the_default_covers_the_rest(self):
        text = ev.route_map({"/area/[carrier]/[code]": "aaa", "/area/sitemap/[id]": "bbb", "/about": "ccc"}, {"/icon.svg": "ddd"})
        self.assertLess(text.index("/area/sitemap/"), text.index("~^/area/[^/]+/[^/]+$"))
        self.assertIn('"/about" ccc;', text)
        self.assertIn('"/icon.svg" ddd;', text)
        self.assertRegex(text, r"default [0-9a-f]{12};")

    def test_the_default_moves_with_any_route(self):
        first, second = ev.route_map({"/a": "1"}, {}), ev.route_map({"/a": "2"}, {})
        self.assertNotEqual(first.splitlines()[2], second.splitlines()[2])

    def test_groups_cover_the_urls_people_ask_for(self):
        for uri, group in (("/area/lsoa/E01000001", "area"), ("/sector/W5-1", "area"), ("/rankings/x", "area"),
                           ("/api/v1/areas/uk:lsoa:E01000001", "area"), ("/school/100", "school"), ("/schools", "school"),
                           ("/api/v1/schools/points", "school"), ("/postcode/W5-1AA/homes", "postcode"),
                           ("/property/100", "property"), ("/api/v1/value-packs/a/2026-01", "value-packs"),
                           ("/api/v1/tiles/canopy/8/1/1.png", "tile-canopy"), ("/about", "other"), ("/", "other")):
            with self.subTest(uri=uri):
                self.assertEqual(ev.group_of(uri), group)

    def test_data_map_carries_each_groups_version(self):
        text = ev.data_map({"area": 3, "other": 2})
        self.assertIn("default 2;", text)
        self.assertRegex(text, r'"~\^/\(area\|sector.*" 3;')
        self.assertIn('"~^/api/v1/value-packs/" 1;', text)


class DataVersionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name)
        for name, value in (("DATA_STATE", base / "data.json"), ("DATA_MAP", base / "data.conf"), ("ROUTE_MAP", base / "routes.conf")):
            patcher = mock.patch.object(ev, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(ev, "reload_nginx")
        self.reload = patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(ev, "start_warm")
        self.warm = patcher.start()
        self.addCleanup(patcher.stop)

    def test_write_makes_both_maps_nginx_needs_and_keeps_a_real_route_map(self):
        ev.main(["write"])
        self.assertIn("default first;", ev.ROUTE_MAP.read_text())
        self.assertIn("$data_version", ev.DATA_MAP.read_text())
        ev.ROUTE_MAP.write_text("real")
        ev.main(["write"])
        self.assertEqual(ev.ROUTE_MAP.read_text(), "real")

    def test_a_bump_moves_only_its_groups_reloads_and_warms_them(self):
        ev.main(["bump", "school", "tile-canopy"])
        self.assertEqual(ev.read_state()["versions"], {"school": 2, "tile-canopy": 2})
        self.reload.assert_called_once()
        self.warm.assert_called_once_with(["school", "tile-canopy"])
        ev.main(["bump", "school", "--no-warm"])
        self.assertEqual(ev.read_state()["versions"]["school"], 3)
        self.warm.assert_called_once()

    def test_a_bump_of_all_moves_every_group_and_other(self):
        ev.main(["bump", "all", "--no-warm"])
        self.assertEqual(set(ev.read_state()["versions"]), {*ev.GROUPS, "other"})

    def test_a_group_nobody_knows_stops_before_anything_moves(self):
        with self.assertRaises(SystemExit):
            ev.main(["bump", "schools"])
        self.reload.assert_not_called()

    def test_sources_name_their_groups(self):
        self.assertEqual(ev.groups_of_sources({"src-ofsted-inspections-1"}), ["area", "school", "value-packs", "other"])
        self.assertEqual(ev.groups_of_sources({"src-dft-stats19-2026-01"}), ["area", "value-packs", "tile-collisions", "other"])
        self.assertIn("tile-sales", ev.groups_of_sources({"src-hmlr-pp-sales-2026-09"}))
        self.assertEqual(ev.groups_of_sources(set()), [])

    def test_every_named_source_reaches_what_no_group_of_its_own_holds(self):
        """The home page's release, stories and /civic are in "other": new data must not wait 30 days there."""
        for prefixes, groups in ev.SOURCE_GROUPS:
            with self.subTest(prefixes=prefixes):
                self.assertIn("other", groups)
        self.assertEqual(ev.group_of("/stories/rents/data.csv"), "other")
        self.assertIn("other", ev.groups_of_sources({"src-hmlr-pp-sales-2026-09"}))

    def test_the_active_sources_are_named_so_one_of_them_cannot_refresh_everything(self):
        for source in LIVE_SOURCES_ONCE_UNNAMED:
            with self.subTest(source=source):
                self.assertLess(len(ev.groups_of_sources({source})), len(ev.GROUPS))

    def test_places_and_green_streets_follow_openstreetmap(self):
        self.assertLessEqual({"tile-places", "tile-green-streets"}, set(ev.groups_of_sources({"src-osm-greater-london-2026-09"})))

    def test_a_source_no_rule_names_moves_everything(self):
        self.assertEqual(ev.groups_of_sources({"src-dfe-aar-1", "src-something-new"}), [*ev.GROUPS, "other"])

    def test_sync_records_first_then_bumps_only_a_change(self):
        with mock.patch.object(ev, "active_sources", return_value={"src-dfe-a", "src-epc-b"}):
            ev.main(["sync"])
            ev.main(["sync"])
        self.reload.assert_not_called()
        with mock.patch.object(ev, "active_sources", return_value={"src-dfe-a2", "src-epc-b"}):
            ev.main(["sync"])
        self.assertEqual(ev.read_state()["versions"], {"area": 2, "other": 2, "school": 2, "value-packs": 2})
        self.assertIn("src-dfe-a2", ev.read_state()["sources"])
        self.warm.assert_called_once_with(["area", "school", "value-packs", "other"])

    def test_a_hidden_home_bumps_every_group_that_can_show_one_at_once_and_warms_nothing(self):
        with mock.patch.object(ev, "hidden_homes", return_value="0|"):
            ev.main(["hidden"])
            ev.main(["hidden"])
        self.reload.assert_not_called()
        with mock.patch.object(ev, "hidden_homes", return_value="1|2026-11-04"):
            ev.main(["hidden"])
            ev.main(["hidden"])
        self.assertEqual(set(ev.read_state()["versions"]), set(ev.HOME_GROUPS))
        self.assertEqual(self.reload.call_count, 1)
        self.warm.assert_not_called()

    def test_a_failed_reload_tries_again_next_time(self):
        with mock.patch.object(ev, "hidden_homes", return_value="0|"):
            ev.main(["hidden"])
        self.reload.side_effect = [RuntimeError("nginx"), None]
        with mock.patch.object(ev, "hidden_homes", return_value="1|2026-11-04"):
            with self.assertRaises(RuntimeError):
                ev.main(["hidden"])
            ev.main(["hidden"])
        self.assertEqual(self.reload.call_count, 2)

    def test_a_dry_run_changes_nothing(self):
        with mock.patch.object(ev, "active_sources", return_value={"src-dfe-a"}):
            ev.main(["sync"])
        with mock.patch.object(ev, "active_sources", return_value={"src-dfe-b"}):
            ev.main(["sync", "--dry-run"])
        self.assertEqual(ev.read_state()["versions"], {})
        self.reload.assert_not_called()


class ReportTests(unittest.TestCase):
    def line(self, uri, state, method="GET", ts=100.0):
        headers = {"X-Cache": [state]} if state else {}
        return json.dumps({"ts": ts, "request": {"uri": uri, "method": method}, "resp_headers": headers})

    def test_hits_count_by_group_and_page_type_and_only_what_passed_nginx(self):
        tables = cache_report.tally([
            self.line("/school/1", "HIT"), self.line("/school/2", "MISS"), self.line("/school/3?_rsc=a", "STALE"),
            self.line("/mcp", ""), self.line("/school/4", "HIT", method="POST"), self.line("/school/5", "HIT", ts=1.0),
            "not json"], since=50.0)
        self.assertEqual(sum(tables["group"]["school"].values()), 3)
        self.assertEqual(sum(tables["page type"]["school"].values()), 2)
        self.assertEqual(sum(tables["page type"]["school (navigation)"].values()), 1)

    def test_the_rate_counts_a_stale_copy_as_served(self):
        text = cache_report.render({"group": {"school": cache_report.Counter(HIT=2, STALE=1, MISS=1)}})
        self.assertIn("75.0%", text)

    def test_page_types_never_name_an_address(self):
        self.assertEqual(cache_report.page_type("/postcode/W5-1AA/homes"), "home list")
        self.assertEqual(cache_report.page_type("/area/lsoa/E01000001"), "LSOA")
        self.assertEqual(cache_report.page_type("/api/v1/tiles/canopy/8/1/1.png"), "tiles")


if __name__ == "__main__":
    unittest.main()
