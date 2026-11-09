"""find_areas big to small (docs/architecture/find-areas-levels.md): levels, standouts, facts, defs, nearby."""
import json
import os
import unittest
from unittest import mock

from tests.test_home_search import CRIME, PRICES, RELEASE, StubReader, _row

from area_api import area_levels, home_search

try:
    from area_api import tools
except ImportError:  # pragma: no cover - dependency-free environments
    tools = None

LONDON = "E12000007"
SOUTH_EAST = "E12000008"


def _ids(kind, n):
    return {"lsoa": f"uk:lsoa:E01{n:06d}", "msoa": f"uk:msoa:E02{n:06d}", "lad": f"uk:lad:E09{n:06d}"}[kind]


class Tree:
    """A small geography: boroughs of MSOAs of LSOAs, each LSOA with a crime value (and a price level)."""

    def __init__(self):
        self.places = {}  # lsoa -> area_levels.Place
        self.crime = {}
        self.price = {}
        self.names = {}
        self._n = {"lsoa": 0, "msoa": 0, "lad": 0}

    def next(self, kind):
        self._n[kind] += 1
        return _ids(kind, self._n[kind])

    def borough(self, name, msoas, region=LONDON, price=5000, outcode="E1"):
        """msoas: a list of lists of crime values (one list per MSOA)."""
        lad = self.next("lad")
        self.names[lad] = name
        for index, crimes in enumerate(msoas):
            msoa = self.next("msoa")
            for crime in crimes:
                lsoa = self.next("lsoa")
                self.places[lsoa] = area_levels.Place(msoa, f"{name} {index + 1:03d}", outcode, lad, name, region,
                                                      outcode)
                self.crime[lsoa] = crime
                self.price[lsoa] = price
        return lad

    def rows(self, profile, served=None):
        out = []
        for lsoa, crime in self.crime.items():
            out.append(_row(lsoa, "range:crime", crime, crime, CRIME))
            out.append(_row(lsoa, "market-level", self.price[lsoa], 50, PRICES))
            out.append({**_row(lsoa, "affordability", self.price[lsoa], 50, PRICES), "quality": "fallback"})
        return out

    def reader(self):
        tree = self

        class Reader(StubReader):
            def area_lookup(self, area_ids, cancel=None):
                places = {}
                for area_id in area_ids:
                    place = tree.places.get(area_id)
                    if place is not None:
                        places[area_id] = {"geographyId": area_id, "kind": "lsoa", "name": f"Area {area_id[-4:]}",
                                           "parentId": place.msoa, "borough": place.lad_name,
                                           "center": [-0.1, 51.5], "outcodes": [place.outcode],
                                           "title": f"{place.msoa_name} · {place.outcode}"}
                    elif area_id in tree.names:
                        places[area_id] = {"geographyId": area_id, "kind": "lad", "name": tree.names[area_id],
                                           "parentId": None, "borough": tree.names[area_id], "center": [-0.1, 51.5],
                                           "outcodes": [], "title": tree.names[area_id]}
                return {"schemaVersion": "area-lookup.v1", "productReleaseId": RELEASE, "places": places}
        return Reader()


def _context(tree, fact_values=None, rows=None):
    def zone_lsoas(zones):
        lads = {zone["id"] for zone in zones if zone.get("kind") == "borough"}
        return {area for area, place in tree.places.items() if place.lad in lads} or None
    return tools.ToolContext(reader=tree.reader(), load_match_rows=rows or tree.rows,
                             load_zone_lsoas=zone_lsoas, load_zone_distances=lambda inside, soft: None,
                             load_fact_values=fact_values or (lambda layers, served=None: {}))


def _standout_tree():
    """Six good boroughs (10 LSOAs each, their own MSOAs of 2) and one weak borough with one great LSOA."""
    tree = Tree()
    for i in range(1, 7):
        tree.borough(f"Good {i}", [[i + 10 * j, i + 10 * j + 5] for j in range(5)])
    weak = tree.borough("Weak", [[2.5, 95]] + [[95, 96] for _ in range(9)])
    return tree, weak


@unittest.skipIf(tools is None, "pydantic is not installed")
class LevelsTests(unittest.TestCase):
    def tearDown(self):
        area_levels.clear_cache()

    def find(self, tree, fact_values=None, rows=None, **arguments):
        area_levels.set_hierarchy_for_tests(tree.places)
        arguments = {"max_budget": 600_000, "bedrooms": 2,
                     "priorities": [{"factor": "crime", "importance": 4}], **arguments}
        return tools.call_tool("find_areas", _context(tree, fact_values, rows), arguments)

    def test_a_group_scores_its_best_tenth_so_size_gives_no_edge(self):
        tree = Tree()
        values = [5 + 4 * i for i in range(20)]
        small = tree.borough("Small", [[value] for value in values])
        big = tree.borough("Big", [[value] * 10 for value in values])
        lads = {item["id"]: item for item in self.find(tree)["value"]["levels"][0]["items"]}
        self.assertEqual(lads[small]["score"], lads[big]["score"])
        self.assertEqual(lads[big]["fits"], 10 * lads[small]["fits"])
        self.assertEqual(lads[small]["total"], 20)
        self.assertEqual(lads[big]["share"], lads[small]["share"])

    def test_a_near_tie_goes_to_the_higher_score_not_the_bigger_group(self):
        # 74.9 and 74.6 both read 75: the order must follow the score, never the bigger group's fits.
        places, classes, standing = {}, {}, {}
        for lad, size, best in (("uk:lad:E09000001", 40, 74.6), ("uk:lad:E09000002", 20, 74.9)):
            for i in range(size):
                lsoa = f"{lad}-{i}"
                places[lsoa] = area_levels.Place(lad + "m", "M", None, lad, lad, LONDON, None)
                classes[lsoa] = ("fit", {})
                standing[lsoa] = best if i < 4 else 10.0
        ranked, _ = area_levels._groups("lad", list(places), places, classes, standing)
        self.assertEqual([group["id"] for group in ranked], ["uk:lad:E09000002", "uk:lad:E09000001"])

    def test_fit_class_follows_the_design_table(self):
        from area_api import decision
        cases = {("met", "within"): "fit", (None, "within"): "fit", ("unverified", "within"): "near",
                 ("met", "stretch"): "near", ("unverified", "unknown"): "near", ("met", "unknown"): None,
                 ("failed", "within"): None, ("unverified", "over"): None, (None, "over"): None}
        for (tier, band), expected in cases.items():
            self.assertEqual(decision.fit_class(tier, band), expected, (tier, band))

    def test_london_lists_boroughs_then_neighbourhoods_then_the_areas(self):
        tree, _ = _standout_tree()
        value = self.find(tree)["value"]
        self.assertEqual([level["level"] for level in value["levels"]], ["lad", "msoa", "lsoa"])
        self.assertEqual(value["levels"][2], {"level": "lsoa", "label": "Areas", "in": "areas"})
        self.assertEqual(value["factScope"], "London")
        for level in value["levels"][:2]:
            self.assertLessEqual(len(level["items"]), 5)
            self.assertEqual(level["groups"], 7 if level["level"] == "lad" else 40)
            for item in level["items"]:
                self.assertLessEqual(item["fits"], item["total"])
                self.assertTrue(item["name"])
        first = value["levels"][0]["items"][0]
        self.assertEqual(first["name"], "Good 1")
        self.assertEqual(set(first["best"]), {"id", "name"})
        self.assertEqual(first["band"], [10, 0])
        self.assertEqual(first["price"][0], first["price"][1])
        msoa = value["levels"][1]["items"][0]
        self.assertEqual((msoa["lad"], msoa["outcode"]), ("Good 1", "E1"))

    def test_the_best_area_of_a_weak_borough_is_a_standout(self):
        tree, weak = _standout_tree()
        value = self.find(tree, top_n=2)["value"]
        listed = [item["id"] for item in value["levels"][0]["items"]]
        self.assertNotIn(weak, listed)
        standout = value["standouts"][0]
        self.assertEqual(standout["lad"], "Weak")
        self.assertEqual(standout["groupRank"], [7, 7])
        self.assertLessEqual(standout["areaRank"], 4)
        self.assertNotIn(standout["id"], [area["geographyId"] for area in value["areas"]])
        self.assertIn("f", standout)

    def test_fits_leave_out_a_failed_must_over_budget_and_a_budget_must_stretch(self):
        tree = Tree()
        lad = tree.borough("Mixed", [[5], [6], [7], [95]])
        lsoas = list(tree.places)
        tree.price[lsoas[1]] = 20000  # over budget: 1.4m for a 600k max
        tree.price[lsoas[2]] = 9000  # a stretch: 630k
        crime_must = [{"factor": "crime", "importance": 4, "must": True}]  # 95 fails it
        item = self.find(tree, priorities=crime_must)["value"]["levels"][0]["items"][0]
        self.assertEqual(item["id"], lad)
        self.assertEqual((item["fits"], item["total"], item["band"]), (1, 4, [1, 1]))
        must = self.find(tree, priorities=crime_must, budget_must=True)["value"]["levels"][0]["items"][0]
        self.assertEqual((must["fits"], must["band"]), (1, [1, 0]))

    def test_a_house_search_counts_no_flat_market(self):
        tree = Tree()
        tree.borough("Flats", [[5], [6]])
        lsoas = list(tree.places)
        typed = {**dict.fromkeys(("budgetFit", "budgetBand"), "within"), "priceBasis": "type-36m"}
        with mock.patch("area_api.home_search._house_shares", return_value={lsoas[0]: 0.1, lsoas[1]: 0.9}), \
                mock.patch("area_api.home_search._with_connection", return_value={}), \
                mock.patch("area_api.home_search._typed_estimate",
                           side_effect=lambda estimate, *args: {**estimate, **typed}):
            item = self.find(tree, property_type="house")["value"]["levels"][0]["items"][0]
        self.assertEqual((item["fits"], item["total"]), (1, 2))

    def test_an_area_that_fails_live_tfl_leaves_its_groups_fits(self):
        tree = Tree()
        lad = tree.borough("One", [[5], [6], [7]])
        before = self.find(tree)["value"]["levels"][0]["items"][0]

        def fail_first(context, pack, chosen, *args, **kwargs):
            return chosen[1:], {chosen[0][0]["geographyId"]}, home_search._standing_scores(pack)
        with mock.patch("area_api.home_search._live_items", return_value={"place:x": {}}), \
                mock.patch("area_api.home_search._live_check", side_effect=fail_first), \
                mock.patch("area_api.home_search._live_caveats", return_value=[]):
            after = self.find(tree)["value"]["levels"][0]["items"][0]
        self.assertEqual(after["id"], lad)
        self.assertEqual(after["fits"], before["fits"] - 1)

    def test_lists_follow_the_scope(self):
        tree = Tree()
        one = tree.borough("One", [[5, 6], [7]])
        two = tree.borough("Two", [[8], [9]])
        tree.borough("Kent One", [[10], [11]], region=SOUTH_EAST)
        with mock.patch.dict(os.environ, {"CLOSE_KNIT_ENGLAND": "1", "CLOSE_KNIT_ACCESS": "public"}):
            england = self.find(tree)["value"]
            south_east = self.find(tree, regions=["south east"])["value"]
        self.assertEqual([level["level"] for level in england["levels"]], ["region", "lad", "lsoa"])
        self.assertEqual(england["factScope"], "England")
        self.assertEqual(england["levels"][0]["items"][0]["name"], "London")
        self.assertEqual([level["level"] for level in south_east["levels"]], ["lad", "msoa", "lsoa"])
        with mock.patch("area_api.home_search._validate_find_references", return_value={}):
            borough = self.find(tree, boroughs=[one])["value"]
            pair = self.find(tree, boroughs=[one, two])["value"]
        self.assertEqual([level["level"] for level in borough["levels"]], ["msoa", "lsoa"])
        self.assertEqual(borough["levels"][0]["groups"], 2)
        self.assertEqual([level["level"] for level in pair["levels"]], ["lad", "msoa", "lsoa"])

    def test_a_better_borough_outside_the_zone_is_nearby(self):
        tree = Tree()
        inside = tree.borough("Inside", [[40], [45], [50]])
        outside = tree.borough("Outside", [[5], [6], [7]])
        with mock.patch("area_api.home_search._validate_find_references", return_value={}):
            value = self.find(tree, boroughs=[inside], only_in_zones=False)["value"]
        self.assertEqual(value["nearby"]["id"], outside)
        self.assertEqual(value["nearby"]["level"], "lad")
        self.assertEqual(value["nearby"]["name"], "Outside")
        self.assertTrue(all(item["id"] != outside for level in value["levels"][:-1] for item in level["items"]))


def _facts(tree):
    """Fact values per layer for every LSOA: station walk (lower better), broadband (higher better), a price trend
    (no better end)."""
    lsoas = list(tree.places)

    def load(layers, served=None):
        table = {"station-access": {area: 2 + i % 15 for i, area in enumerate(lsoas)},
                 "broadband-gigabit": {area: 40 + i % 60 for i, area in enumerate(lsoas)},
                 "hpi-change-5y": {area: 10.0 + i % 7 for i, area in enumerate(lsoas)}}
        return {layer: {"values": table[layer], "level": "lsoa", "release": "src-test-2026-09"}
                for layer in layers if layer in table}
    return load


@unittest.skipIf(tools is None, "pydantic is not installed")
class FactsTests(unittest.TestCase):
    def tearDown(self):
        area_levels.clear_cache()

    def find(self, tree, **arguments):
        area_levels.set_hierarchy_for_tests(tree.places)
        arguments = {"max_budget": 600_000, "bedrooms": 2,
                     "priorities": [{"factor": "crime", "importance": 4}], **arguments}
        return tools.call_tool("find_areas", _context(tree, _facts(tree)), arguments)

    def test_ratings_point_to_the_better_end_and_every_key_is_defined(self):
        tree, _ = _standout_tree()
        value = self.find(tree)["value"]
        defs = value["defs"]
        self.assertEqual(defs["cr"]["better"], "low")
        self.assertEqual(defs["cr"]["from"], "user")
        self.assertEqual(defs["bb"]["better"], "high")
        self.assertNotIn("better", defs["pt"])
        items = [item for level in value["levels"][:2] for item in level["items"]] + value["standouts"] + value["areas"]
        for item in items:
            for key, fact in item["f"].items():
                self.assertIn(key, defs)
                self.assertIsNotNone(fact[0])
                if len(fact) > 1:
                    self.assertIn("better", defs[key])
                    self.assertTrue(1 <= fact[1] <= 10)
        best = value["areas"][0]["f"]
        self.assertEqual(best["cr"][1], 10)  # the lowest crime in London
        self.assertEqual(len(best["pt"]), 1)
        ref = defs["cr"]["ref"]
        self.assertLess(best["cr"][0], ref)
        # bb: higher is better, so its highest value rates 10.
        top = max(items, key=lambda item: item["f"].get("bb", [0])[0])
        self.assertGreaterEqual(top["f"]["bb"][1], 9)

    def test_fact_order_is_criteria_then_segment_defaults_then_extras(self):
        tree, _ = _standout_tree()
        value = self.find(tree, segment="first-time-buyer")["value"]
        order = value["factOrder"]
        self.assertEqual(order[0], "cr")
        sources = [value["defs"][key]["from"] for key in order]
        self.assertEqual(sources, sorted(sources, key=["user", "segment", "extra"].index))
        self.assertIn("pt", order[:3])
        self.assertEqual(value["defs"]["pt"]["from"], "segment")

    def test_a_rent_search_defaults_to_the_renter_segment(self):
        tree, _ = _standout_tree()
        value = self.find(tree, market="rent", max_budget=3000)["value"]
        self.assertEqual(value["segment"], "renter")

    def test_compact_and_full_stay_inside_the_byte_budget(self):
        tree, _ = _standout_tree()
        sizes = {}
        for detail in ("compact", "full"):
            value = self.find(tree, detail=detail)["value"]
            added = {key: value.get(key) for key in area_levels.ADDED_KEYS}
            areas_f = [area.get("f") for area in value["areas"]]
            sizes[detail] = len(json.dumps([added, areas_f], separators=(",", ":")))
        self.assertLessEqual(sizes["compact"], 12_000)
        self.assertLessEqual(sizes["full"], 18_000)

    def test_area_rows_keep_their_keys_and_gain_f(self):
        tree, _ = _standout_tree()
        with mock.patch("area_api.area_levels.answer", return_value={}):
            plain = self.find(tree)["value"]["areas"][0]
        area = self.find(tree)["value"]["areas"][0]
        self.assertEqual(set(area) - {"f"}, set(plain))
        self.assertIn("f", area)

    def test_the_cut_order_drops_extras_before_criteria(self):
        tree, _ = _standout_tree()
        with mock.patch.object(area_levels, "LIMITS", {"compact": 2_500, "full": 2_500}):
            value = self.find(tree)["value"]
        item = value["levels"][0]["items"][0]
        self.assertIn("cr", item["f"])
        self.assertNotIn("bb", value["levels"][0]["items"][4]["f"])
        self.assertTrue(value["standouts"] == [] or len(value["standouts"]) == 1)

    def test_a_withheld_layer_is_never_a_fact(self):
        tree, _ = _standout_tree()
        load = _facts(tree)

        def with_air(layers, served=None):
            out = load(layers, served)
            if "air-no2" in layers:
                out["air-no2"] = {"values": {area: 20.0 for area in tree.places}, "level": "lsoa"}
            return out
        area_levels.set_hierarchy_for_tests(tree.places)
        arguments = {"max_budget": 600_000, "bedrooms": 2, "priorities": [{"factor": "crime", "importance": 4}]}
        with mock.patch("area_api.feature_flags.hidden_metrics", return_value=frozenset({"air-no2"})):
            off = tools.call_tool("find_areas", _context(tree, with_air), arguments)["value"]
        with mock.patch("area_api.feature_flags.hidden_metrics", return_value=frozenset()):
            on = tools.call_tool("find_areas", _context(tree, with_air), arguments)["value"]
        self.assertNotIn("no2", off["factOrder"])
        self.assertNotIn("no2", off["defs"])
        self.assertIn("no2", on["factOrder"])

    def test_a_failure_in_the_levels_leaves_the_shortlist_standing(self):
        tree, _ = _standout_tree()
        with mock.patch("area_api.area_levels._groups", side_effect=RuntimeError("boom")), \
                self.assertLogs("area_api.area_levels", level="ERROR"):
            value = self.find(tree)["value"]
        self.assertTrue(value["areas"])
        self.assertNotIn("levels", value)
        self.assertTrue(all("f" not in area for area in value["areas"]))

    def test_decile_reads_toward_the_better_end(self):
        pool = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
        self.assertEqual(area_levels.decile(1, sorted(pool), "low"), 10)
        self.assertEqual(area_levels.decile(10, sorted(pool), "low"), 1)
        self.assertEqual(area_levels.decile(10, sorted(pool), "high"), 10)
        self.assertIsNone(area_levels.decile(5, sorted(pool), None))


@unittest.skipIf(tools is None, "pydantic is not installed")
class CopyTests(unittest.TestCase):
    def test_the_description_and_the_playbook_explain_levels_facts_and_standouts(self):
        from pathlib import Path

        from area_api import guidance, home_search

        description = next(spec.description for spec in home_search.TOOLS if spec.name == "find_areas")
        for words in ("value.levels", "value.standouts", "value.nearby", "value.defs", "factScope", "near and outcode",
                      "detail='full'"):
            self.assertIn(words, description)
        for words in ("levels[0]", "standout", "nearby", "\"N of M fit\" counts areas"):
            self.assertIn(words, guidance.INSTRUCTIONS)
        skill = (Path(__file__).resolve().parents[2] / "agents" / "claude" / "plugin" / "skills" / "find-a-home"
                 / "SKILL.md").read_text()
        self.assertIn("**Big to small**", skill)

    def test_find_areas_takes_segment_and_detail(self):
        from area_api import home_search

        self.assertEqual(home_search.FindAreasInput(max_budget=1).detail, "compact")
        with self.assertRaises(Exception):
            home_search.FindAreasInput(max_budget=1, segment="student")


if __name__ == "__main__":
    unittest.main()
