"""The page cache's warm-up (deploy/tools/warm-cache.py): it must fill the cache without hurting the site, so what is
tested is the brake, the order and the resume, against a fake site and a fake clock."""
import importlib.util
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "deploy" / "tools"
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location("warm_cache", TOOLS / "warm-cache.py")
warm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(warm)

GB = 10**9


def brake(**overrides):
    naps = []
    kept = {"sleep": naps.append, "clock": lambda: 0.0, "load": lambda: 0.1, "free_bytes": lambda: 20 * GB, **overrides}
    return warm.Brake(**kept), naps


class FakeSite:
    def __init__(self, cached=(), status=200, seconds=0.2, size=0):
        self.cached, self.status, self.seconds, self.size, self.asked = set(cached), status, seconds, size, []

    def get(self, path):
        self.asked.append(path)
        hit = path in self.cached
        self.cached.add(path)
        return warm.Answer(self.status, "HIT" if hit else "MISS", self.seconds, size=self.size)


def place(folder):
    return warm.Place(Path(folder) / "warm.json", "stamp")


class BrakeTests(unittest.TestCase):
    def test_a_hit_costs_nothing_and_a_render_rests_as_long_as_it_took(self):
        limiter, naps = brake()
        limiter.after(warm.Answer(200, "HIT", 0.01))
        self.assertEqual(naps, [])
        limiter.after(warm.Answer(200, "MISS", 0.5))
        self.assertEqual(naps, [0.5])

    def test_a_slow_site_backs_off_doubling_and_recovers(self):
        limiter, naps = brake()
        for _ in range(3):
            limiter.after(warm.Answer(200, "MISS", warm.SLOW_SECONDS + 1))
        self.assertEqual(naps, [warm.FIRST_BACK_OFF, warm.FIRST_BACK_OFF * 2, warm.FIRST_BACK_OFF * 4])
        limiter.after(warm.Answer(200, "MISS", 0.5))
        self.assertEqual(naps[-1], 0.5)

    def test_a_site_slower_than_its_own_median_backs_off(self):
        limiter, naps = brake()
        for _ in range(warm.RECENT):
            limiter.after(warm.Answer(200, "MISS", 0.5))
        limiter.after(warm.Answer(200, "MISS", 2.0))
        self.assertEqual(naps[-1], warm.FIRST_BACK_OFF)

    def test_a_cheap_page_after_cheaper_ones_is_not_a_slow_site(self):
        """Text pages render in 20 ms and an area in 200: a mix of them was backing off 30 s a page."""
        limiter, naps = brake()
        for _ in range(warm.RECENT):
            limiter.after(warm.Answer(200, "MISS", 0.02))
        limiter.after(warm.Answer(200, "MISS", 0.2))
        self.assertEqual(naps[-1], 0.2)

    def test_failures_back_off_and_a_run_of_them_stops(self):
        limiter, naps = brake()
        for status in (500, 429, 0):
            limiter.after(warm.Answer(status, "", 0.1))
        self.assertEqual(naps[0], warm.FIRST_BACK_OFF)
        for _ in range(warm.MAX_FAILURES):
            limiter.after(warm.Answer(503, "", 0.1))
        self.assertIn("failures in a row", limiter.stopped)

    def test_a_loaded_host_waits(self):
        loads = iter([0.9, 0.9, 0.1])
        limiter, naps = brake(load=lambda: next(loads))
        self.assertTrue(limiter.before())
        self.assertEqual(naps, [warm.LOAD_WAIT, warm.LOAD_WAIT])

    def test_it_stops_under_10_gb_of_free_disk(self):
        limiter, _ = brake(free_bytes=lambda: 9 * GB)
        self.assertFalse(limiter.before())
        self.assertIn("9.0 GB free", limiter.stopped)


class OutputTests(unittest.TestCase):
    def test_a_run_writes_its_progress_as_it_goes_to_a_file(self):
        self.assertIn("line_buffering=True", (TOOLS / "warm-cache.py").read_text())
        self.assertIn("line_buffering=True", (TOOLS / "edge_versions.py").read_text())


class WalkTests(unittest.TestCase):
    def test_it_stops_and_the_next_run_picks_up_where_it_was(self):
        paths = [f"/p/{n}" for n in range(10)]
        with tempfile.TemporaryDirectory() as folder:
            site, (limiter, _) = FakeSite(), brake()
            original = limiter.before
            limiter.before = lambda: len(site.asked) < 4 and original()
            warm.walk(site, limiter, "key", paths, place(folder), log=lambda _: None)
            self.assertEqual(len(site.asked), 4)
            second = FakeSite()
            warm.walk(second, brake()[0], "key", paths, place(folder), log=lambda _: None)
            self.assertEqual(second.asked, paths[4:])

    def test_a_new_version_starts_over(self):
        with tempfile.TemporaryDirectory() as folder:
            first = place(folder)
            first.done["key"] = 5
            first.save()
            self.assertEqual(warm.Place(first.path, "other").done, {})

    def test_two_workers_ask_each_url_once(self):
        paths = [f"/p/{n}" for n in range(50)]
        with tempfile.TemporaryDirectory() as folder:
            site = FakeSite()
            warm.walk(site, brake()[0], "key", paths, place(folder), workers=2, log=lambda _: None)
        self.assertEqual(sorted(site.asked), sorted(paths))

    def test_a_finished_run_leaves_no_place_and_a_stopped_one_says_why(self):
        lists = warm.Lists(lambda _: b"")
        lists.key = lambda: ["/a", "/b"]
        lines = []
        with tempfile.TemporaryDirectory() as folder:
            spot = place(folder)
            self.assertEqual(warm.run(FakeSite(), brake()[0], lists, ["key"], None, spot, log=lines.append), 0)
            self.assertFalse(spot.path.exists())
            stopped, _ = brake(free_bytes=lambda: GB)
            self.assertEqual(warm.run(FakeSite(), stopped, lists, ["key"], None, place(folder), log=lines.append), 1)
        self.assertIn("1.0 GB free", lines[-1])


class FullZoneTests(unittest.TestCase):
    """nginx evicts at max_size, so a zone full of what bots or an older version left says nothing: a run stops for a zone
    only when it has written that zone's size itself, and only a fill, as a key or group run must always go through."""

    def setUp(self):
        self.lists = warm.Lists(lambda _: b"")
        self.lists.key = lambda: ["/k1", "/k2"]
        self.lists.layers = lambda: ["/l1", "/l2"]
        self.lists.pages = lambda: ["/p1", "/p2", "/p3"]
        self.lines = []

    def run_tiers(self, folder, tiers, fill, size, groups=None):
        site = FakeSite(size=size)
        code = warm.run(site, brake()[0], self.lists, tiers, groups, place(folder), log=self.lines.append, fill=fill)
        return site, code

    def test_a_key_run_goes_through_whatever_the_zones_hold(self):
        with tempfile.TemporaryDirectory() as folder:
            site, code = self.run_tiers(folder, ["key"], False, warm.ZONES["pages"])
        self.assertEqual((site.asked, code), (["/k1", "/k2"], 0))

    def test_a_group_run_goes_through_whatever_the_zones_hold(self):
        with tempfile.TemporaryDirectory() as folder:
            site, code = self.run_tiers(folder, ["key", "layers"], False, warm.ZONES["data"], groups={"other"})
        self.assertEqual((len(site.asked), code), (4, 0))

    def test_a_fill_stops_a_tier_once_it_wrote_that_zones_size_and_goes_on_to_the_other_zone(self):
        with tempfile.TemporaryDirectory() as folder:
            site, code = self.run_tiers(folder, ["key", "layers", "pages"], True, warm.ZONES["pages"])
        self.assertEqual(site.asked, ["/k1", "/l1"], "layers go to data, which the key tier did not fill")
        self.assertEqual(code, 1)
        self.assertIn("pages and data zone is full", self.lines[-1])

    def test_a_hit_or_a_refused_page_writes_nothing(self):
        spot = warm.Place(Path("/nonexistent/warm.json"), "stamp")
        spot.count("pages", warm.Answer(200, "HIT", 0.1, size=warm.ZONES["pages"]))
        spot.count("pages", warm.Answer(404, "MISS", 0.1, size=warm.ZONES["pages"]))
        self.assertFalse(spot.full("pages"))
        spot.count("pages", warm.Answer(200, "MISS", 0.1, size=warm.ZONES["pages"]))
        self.assertTrue(spot.full("pages"))

    def test_what_a_stopped_fill_wrote_counts_after_a_resume(self):
        with tempfile.TemporaryDirectory() as folder:
            first = place(folder)
            first.count("data", warm.Answer(200, "MISS", 0.1, size=warm.ZONES["data"]))
            first.save()
            self.assertTrue(place(folder).full("data"))

    def test_a_tier_writes_one_zone(self):
        self.assertEqual({warm.TIER_ZONES[tier] for tier in warm.TIERS}, set(warm.ZONES))


SITEMAP = """<urlset><url><loc>https://x.test/</loc></url><url><loc>https://x.test/about</loc></url>
<url><loc>https://x.test/rankings/price</loc></url><url><loc>https://x.test/area/lad/E09000001</loc></url>
<url><loc>https://x.test/area/msoa/E02000001</loc></url><url><loc>https://x.test/area/lsoa/E01000001</loc></url>
<url><loc>https://x.test/area/lsoa/E01000001/places</loc></url><url><loc>https://x.test/school/100</loc></url></urlset>"""
PAGES = {
    "/sitemap.xml": SITEMAP,
    "/sitemap-index.xml": """<sitemapindex><sitemap><loc>https://x.test/sitemap.xml</loc></sitemap>
<sitemap><loc>https://x.test/area/sitemap/sectors.xml</loc></sitemap>
<sitemap><loc>https://x.test/area/sitemap/north-east.xml</loc></sitemap>
<sitemap><loc>https://x.test/postcode/sitemap/W5-1.xml</loc></sitemap></sitemapindex>""",
    "/area/sitemap/sectors.xml": "<loc>https://x.test/sector/W5-1</loc>",
    "/area/sitemap/north-east.xml": "<loc>https://x.test/area/lad/E06000001</loc><loc>https://x.test/area/lsoa/E01000002</loc>",
    "/postcode/sitemap/W5-1.xml": "<loc>https://x.test/postcode/W5-1AA</loc><loc>https://x.test/postcode/W5-1AA/homes</loc>"
                                  "<loc>https://x.test/property/100</loc>",
    "/rankings/price": '<a href="/area/msoa/E02000009">x</a><a href="/school/7">y</a><a href="/about">z</a>',
    "/api/v1/metrics": json.dumps({"productReleaseId": "rel-1", "metrics": [
        {"id": "a", "defaultPeriod": "2026-01"}, {"id": "b", "periods": ["2025-01", "2025-12"]}, {"id": "c", "periods": []}]}),
}


class ListTests(unittest.TestCase):
    def setUp(self):
        self.lists = warm.Lists(lambda path: PAGES[path].encode())

    def test_key_pages_are_the_text_every_council_and_what_rankings_link_to(self):
        self.assertEqual(self.lists.key(), ["/", "/about", "/rankings/price", "/area/lad/E09000001", "/area/lad/E06000001",
                                            "/area/msoa/E02000009", "/school/7"])

    def test_layers_are_the_url_the_map_paints_first(self):
        paths = self.lists.layers()
        self.assertEqual(paths[0], "/api/v1/value-packs/a/2026-01?mode=real&release=rel-1&chunk=E12000007&format=compact&v=rel-1")
        self.assertIn("/b/2025-12?", paths[1])
        self.assertEqual(len(paths), 2)

    def test_pages_leave_out_a_neighbourhoods_places_and_pack(self):
        self.assertEqual(self.lists.pages(), ["/area/lad/E09000001", "/area/msoa/E02000001", "/area/lsoa/E01000001",
                                              "/sector/W5-1", "/area/lad/E06000001", "/area/lsoa/E01000002", "/school/100"])

    def test_postcodes_have_their_home_lists_and_no_homes(self):
        self.assertEqual(self.lists.postcodes(), ["/postcode/W5-1AA", "/postcode/W5-1AA/homes"])

    def test_a_group_keeps_only_its_urls(self):
        self.assertTrue(warm.in_groups("/school/7", {"school"}))
        self.assertTrue(warm.in_groups("/api/v1/value-packs/a/2026-01?v=1", {"value-packs"}))
        self.assertFalse(warm.in_groups("/about", {"school"}))

    def test_a_group_reads_only_the_tiers_that_can_hold_it(self):
        """Listing a tier reads its sitemaps, 1,141 of them for postcodes: a tile bump has no need of them."""
        self.assertEqual(warm.tiers_of({"tile-collisions"}), ["tiles"])
        self.assertEqual(warm.tiers_of({"value-packs", "postcode"}), ["layers", "postcodes"])
        self.assertEqual(warm.tiers_of({"school"}), ["key", "pages"])
        self.assertEqual(warm.tiers_of({"property"}), [], "home pages are never warmed")

    def test_every_group_that_holds_a_warmed_url_has_its_tier(self):
        held = {group for groups in warm.TIER_GROUPS.values() for group in groups}
        self.assertLessEqual(held, {*warm.edge_versions.GROUPS, warm.edge_versions.OTHER})
        self.assertEqual({warm.edge_versions.group_of(path.split("?")[0]) for path in warm.tile_paths()},
                         warm.TIER_GROUPS["tiles"])

    def test_the_order_is_key_layers_tiles_then_the_rest(self):
        self.assertEqual(warm.TIERS, ("key", "layers", "tiles", "pages", "postcodes"))


class TileTests(unittest.TestCase):
    def test_london_at_zoom_14_is_the_box_the_map_asks_for(self):
        left, top, right, bottom = warm.tile_range(14, *warm.LONDON_BOX)
        self.assertEqual((left, top), (8168, 5433))
        self.assertLess(right - left, 45)
        self.assertLess(bottom - top, 45)

    def test_each_layers_zooms_are_the_maps(self):
        web = ROOT / "web" / "src" / "lib"
        def constant(file, name):
            return int(re.search(rf"\b{name} = (\d+)", (web / file).read_text()).group(1))
        zooms = {layer: (low, high) for layer, low, high, _ in warm.TILE_LAYERS}
        self.assertEqual(zooms["places"], (constant("map-place-layers.ts", "PLACE_MIN_ZOOM"),
                                           constant("map-place-layers.ts", "PLACE_TILE_MAX_ZOOM")))
        self.assertEqual(zooms["canopy"], (constant("map-street-trees.ts", "CANOPY_MIN_ZOOM"),
                                           constant("map-street-trees.ts", "CANOPY_TILE_MAX_ZOOM")))
        self.assertEqual(zooms["street-trees"], (constant("map-street-trees.ts", "TREE_MIN_ZOOM"),
                                                 constant("map-street-trees.ts", "TILE_MAX_ZOOM")))
        self.assertEqual(zooms["green-streets"], (constant("map-street-trees.ts", "GREEN_STREET_MIN_ZOOM"),
                                                  constant("map-street-trees.ts", "TILE_MAX_ZOOM")))
        self.assertEqual(zooms["cycle-lanes"], (constant("map-cycle-lanes.ts", "CYCLE_MIN_ZOOM"),
                                                constant("map-cycle-lanes.ts", "CYCLE_TILE_MAX_ZOOM")))
        self.assertEqual(zooms["collisions"], (constant("map-collisions.ts", "COLLISION_MIN_ZOOM"),
                                               constant("map-collisions.ts", "COLLISION_TILE_MAX_ZOOM")))
        self.assertEqual(zooms["planning-controls"], (constant("map-planning-controls.ts", "CONTROL_MIN_ZOOM"),
                                                      constant("map-planning-controls.ts", "CONTROL_MAX_ZOOM")))


class SiteTests(unittest.TestCase):
    def test_it_looks_like_a_named_run_and_never_the_team_header_that_bypasses_the_cache(self):
        headers = warm.Site("http://127.0.0.1:4181", "example.test", "secret").headers
        self.assertEqual(headers["User-Agent"], "ck-warm")
        self.assertEqual(headers["X-Close-Knit-Team-User"], "ck-warm")
        self.assertEqual(headers["Host"], "example.test")
        self.assertNotIn("X-Close-Knit-Team", headers)

    def test_a_redirect_is_not_followed_to_the_public_door(self):
        self.assertIsNone(warm.NoRedirect().redirect_request(None, None, 301, "", {}, "https://example.test/x"))

    def test_env_reads_without_a_shell(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            path.write_text("# note\nCLOSE_KNIT_DOMAIN=example.test\nCLOSE_KNIT_TEAM_KEY='a=b'\n")
            self.assertEqual(warm.read_env(path), {"CLOSE_KNIT_DOMAIN": "example.test", "CLOSE_KNIT_TEAM_KEY": "a=b"})


if __name__ == "__main__":
    unittest.main()
