"""get (docs/architecture/mcp-data-api.md §5): summary + index, select, sections, layers, compare, nav, caps, budgets."""
import unittest
from unittest import mock

from area_api import data_get, data_sections
from area_api.data_envelope import DataError, size
from area_api.data_get import GetInput

from data_api_fixture import LAD, LSOA, LSOA_B, Reader, context, fixture_routes, standouts_for


def get(reader=None, **kwargs):
    with fixture_routes(standouts=lambda r, area_id, cancel=None: standouts_for(area_id, 100 if area_id == LSOA else 40)):
        return data_get.get(context(reader), GetInput(**kwargs))


class SummaryTest(unittest.TestCase):
    def test_summary_index_and_nav(self):
        body = get(ids=[LSOA])
        self.assertEqual(body["schemaVersion"], "tool-get.v2")
        item = body["value"]["items"][0]
        self.assertEqual((item["id"], item["name"], item["kind"]), (LSOA, "Camden 001A", "lsoa"))
        self.assertTrue(item["url"].endswith("/area/lsoa/E01000900"))
        self.assertEqual(item["summary"]["facts"]["safety"], [60.0, 10])
        self.assertEqual(item["summary"]["pros"][0], "Safer than 99% of London")
        self.assertIn("safety", item["index"])
        self.assertNotIn("card", item["index"])
        self.assertEqual(body["defs"]["safety"]["label"], "Safety")
        self.assertEqual(item["nav"]["up"][0], {"id": "uk:msoa:E02000166", "name": "Camden 001"})
        self.assertEqual(item["nav"]["up"][-1], {"id": "uk:rgn:E12000007", "name": "London"})
        self.assertTrue(all(len(entries) <= 3 for entries in item["nav"].values()))
        self.assertIn({"call": {"tool": "query", "args": {"level": "lsoa", "scope": LAD}}, "label": "its ranking"},
                      item["nav"]["nearby"])
        self.assertEqual(body["related"], [])
        self.assertLessEqual(size(body), 8192)

    def test_a_bare_code_is_read_and_said(self):
        body = get(ids=["E01000900"])
        self.assertEqual(body["value"]["items"][0]["id"], LSOA)
        self.assertIn("E01000900 read as uk:lsoa:E01000900", body["caveats"])


class SelectTest(unittest.TestCase):
    def test_select_returns_exactly_those_paths(self):
        item = get(ids=[LSOA], select=["safety.rate", "layers.crime", "schools.schools.phase"])["value"]["items"][0]
        self.assertEqual(item["safety"], {"rate": 60.0})
        self.assertEqual(item["layers"], {"crime": [60.0, 10]})
        self.assertEqual(item["schools"]["schools.phase"][0]["phase"], "primary")
        self.assertNotIn("summary", item)

    def test_a_people_metric_reads_as_one_areas_value(self):
        item = get(ids=[LSOA], select=["layers.census-tenure-owned"])["value"]["items"][0]
        self.assertEqual(item["layers"], {"census-tenure-owned": [41.0]})

    def test_unknown_path_is_unknown_field_with_did_you_mean(self):
        with fixture_routes():
            with self.assertRaises(DataError) as raised:
                data_get.get(context(), GetInput(ids=[LSOA], select=["safety.rates"]))
        self.assertEqual(raised.exception.body["didYouMean"][0], "safety.rate")
        with self.assertRaises(DataError) as raised:
            data_get.get(context(), GetInput(ids=[LSOA], select=["safty.rate"]))
        # An unknown section teaches the next call: the whole path corrected, and the kind's sections.
        self.assertEqual(raised.exception.body["error"], "unknown-field")
        self.assertEqual(raised.exception.body["field"], "safty.rate")
        self.assertEqual(raised.exception.body["didYouMean"][0], "safety.rate")
        self.assertIn("safety", raised.exception.body["valid"])

    def test_a_section_the_kind_lacks_is_unsupported(self):
        with self.assertRaises(DataError) as raised:
            data_get.get(context(), GetInput(ids=[LSOA], select=["card.school.name"]))
        self.assertEqual(raised.exception.body, {"error": "unsupported", "id": LSOA, "section": "card",
                                                 "kinds": ["school"]})

    def test_flag_withheld_keys_stay_null(self):
        call = lambda reader, named, cancel: {"withheld": ["homeValue"], "estimate": None, "homes": 3}
        with mock.patch.dict(data_sections.REGISTRY, {"home": data_sections.Section("home", {"lsoa": call})}):
            body = get(ids=[LSOA], sections=["home"])
        self.assertEqual(body["value"]["items"][0]["home"], {"estimate": None, "homes": 3})
        self.assertEqual(body["withheld"], ["homeValue"])


class SectionsTest(unittest.TestCase):
    def test_layers_are_the_headline_layers_census_only_with_theme_or_query(self):
        item = get(ids=[LSOA], sections=["layers"])["value"]["items"][0]
        self.assertEqual(set(item["layers"]), {"crime", "price-per-square-metre", "short-lets-per-1000"})
        census = get(ids=[LSOA], sections=["layers"], theme="census")["value"]["items"][0]
        self.assertEqual(census["layers"], {"census-tenure-owned": [41.0]})
        self.assertEqual(set(get(ids=[LSOA], sections=["layers"], query="tenure")["value"]["items"][0]["layers"]),
                         {"census-tenure-owned"})
        full = get(ids=[LSOA], sections=["layers"], detail="full")["value"]["items"][0]["layers"]
        self.assertNotIn("census-tenure-owned", full)
        self.assertIn("crime", full)
        self.assertTrue(any(key.startswith("presets.") for key in full))  # presets and chips with full

    def test_sections_all_and_full_within_budgets(self):
        big = lambda reader, named, cancel: {"rows": [{"id": f"r{n}", "name": "x" * 400} for n in range(20)]}
        registry = {name: data_sections.REGISTRY[name] for name in ("standouts", "layers", "safety", "schools")}
        registry.update({name: data_sections.Section(name, {"lsoa": big}) for name in ("big-a", "big-b", "big-c", "big-d")})
        with mock.patch.dict(data_sections.REGISTRY, registry, clear=True):
            compact = get(ids=[LSOA], sections="all")
            full = get(ids=[LSOA], sections="all", detail="full")
        item = compact["value"]["items"][0]
        self.assertTrue({"standouts", "layers", "safety", "schools", "big-a"} <= set(item))
        self.assertEqual(len(item["big-a"]["rows"]), 3)  # headline lists: 3 items
        self.assertLessEqual(size(compact), 24576)
        self.assertIn("trend.points", full["value"]["items"][0]["safety"])  # series only in full
        self.assertEqual(len(full["value"]["items"][0]["big-a"]["rows"]), 20)
        self.assertLessEqual(size(full), 61440)

    def test_over_budget_cuts_lists_then_sections_and_says_so(self):
        big = lambda reader, named, cancel: {"rows": [{"id": f"r{n}", "name": "x" * 3000} for n in range(3)]}
        registry = {name: data_sections.Section(name, {"lsoa": big}) for name in "abcdefghij"}
        with mock.patch.dict(data_sections.REGISTRY, registry, clear=True):
            body = get(ids=[LSOA], sections="all")
        self.assertTrue(body["truncated"])
        self.assertLessEqual(size(body), 24576)
        self.assertTrue(any(caveat.startswith("section j left out") for caveat in body["caveats"]))
        # A list the size cut leaves at one item still says how long it is (r5: 31 homes read as the few shown).
        kept = body["value"]["items"][0]["a"]
        self.assertEqual((len(kept["rows"]), kept["rows.total"]), (1, 3))


class CompareTest(unittest.TestCase):
    def test_two_ids_add_rows_scope_and_leaders(self):
        body = get(ids=[LSOA, LSOA_B])
        compare = body["value"]["compare"]
        self.assertEqual(compare["ids"], {"A": LSOA, "B": LSOA_B})
        rows = {row[0]: row for row in compare["rows"]}
        self.assertEqual(rows["standouts.safety"], ["standouts.safety", 60.0, 60.0, "rated in London", "A"])
        self.assertEqual(rows["standouts.price"][-1], "")  # a price is never better
        self.assertEqual(compare["leads"], {"A": ["standouts"]})
        self.assertEqual(body["value"]["items"][0]["nav"]["act"][0]["call"], {"tool": "get", "args": {"ids": [LSOA, LSOA_B]}})

    def test_select_rows_and_people_never_lead(self):
        compare = get(ids=[LSOA, LSOA_B], select=["layers.crime", "layers.census-tenure-owned"])["value"]["compare"]
        rows = {row[0]: row for row in compare["rows"]}
        self.assertEqual(rows["layers.crime"][-1], "≈")
        self.assertEqual(rows["layers.census-tenure-owned"][-1], "")

    def test_mixed_kinds_compare_only_within_a_kind(self):
        body = get(ids=[LSOA, LAD])
        self.assertNotIn("compare", body["value"])


class LimitsTest(unittest.TestCase):
    def test_at_most_ten_ids(self):
        with self.assertRaises(DataError) as raised:
            data_get.get(context(), GetInput(ids=[f"uk:lsoa:E0100{n:04d}" for n in range(11)]))
        self.assertEqual(raised.exception.body, {"error": "too-many-ids", "max": 10})

    def test_unknown_and_out_of_scope_ids_are_not_found(self):
        with fixture_routes(), self.assertRaises(DataError) as raised:
            data_get.get(context(), GetInput(ids=["uk:lsoa:E01009999"]))
        self.assertEqual(raised.exception.body["error"], "not-found")
        with fixture_routes(), mock.patch("area_api.evidence.in_scope", return_value=False), \
                self.assertRaises(DataError) as raised:
            data_get.get(context(), GetInput(ids=[LSOA]))
        self.assertEqual(raised.exception.body["id"], LSOA)

    def test_an_unknown_id_among_several_is_an_error_of_its_own(self):
        body = get(ids=[LSOA, "uk:lsoa:E01009999", "not an id", LSOA_B])
        self.assertEqual([item["id"] for item in body["value"]["items"]], [LSOA, LSOA_B])
        self.assertEqual([(entry["id"], entry["error"]) for entry in body["errors"]],
                         [("uk:lsoa:E01009999", "not-found"), ("not an id", "bad-id")])
        self.assertIn("Answered 2 of 4 ids; not answered: uk:lsoa:E01009999 (not-found), not an id (bad-id): "
                      "see errors.", body["caveats"])
        self.assertEqual(body["value"]["compare"]["ids"], {"A": LSOA, "B": LSOA_B})

    def test_every_id_unknown_is_still_the_first_error(self):
        with fixture_routes(), self.assertRaises(DataError) as raised:
            data_get.get(context(), GetInput(ids=["uk:lsoa:E01009999", "uk:lsoa:E01009998"]))
        self.assertEqual((raised.exception.body["error"], raised.exception.body["id"]),
                         ("not-found", "uk:lsoa:E01009999"))

    def test_ten_ids_with_select_within_budget(self):
        names = {f"uk:lsoa:E0100{n:04d}": f"Area {n}" for n in range(10)}
        body = get(Reader(names=names), ids=list(names), select=["standouts.safety", "safety.rate", "layers.crime"])
        self.assertEqual(len(body["value"]["items"]), 10)
        self.assertEqual(len(body["value"]["compare"]["ids"]), 10)
        self.assertLessEqual(size(body), 30720)

    def test_many_ids_with_sections_all_read_at_most_the_cap_and_name_the_rest(self):
        reads = []

        def small(reader, named, cancel):
            reads.append(named.ref.public_id)
            return {"rate": 1}
        registry = {name: data_sections.Section(name, {"lsoa": small}) for name in "abcdefgh"}
        names = {f"uk:lsoa:E0100{n:04d}": f"Area {n}" for n in range(10)}
        with mock.patch.dict(data_sections.REGISTRY, registry, clear=True):
            body = get(Reader(names=names), ids=list(names), sections="all", select=["h.rate"])
        self.assertLessEqual(len(reads), data_get.MAX_SECTION_READS)
        items = body["value"]["items"]
        self.assertTrue(all("h" in item and "a" in item for item in items))  # select first, then card order
        self.assertTrue(all("d" not in item for item in items))  # a section is read for every id or none
        self.assertTrue(body["truncated"])
        self.assertTrue(any(caveat.startswith("at most 40 sections per call (10 ids): left out d, e, f, g")
                            for caveat in body["caveats"]))

    def test_past_the_deadline_the_rest_is_named_not_read(self):
        reads = []

        def slow(reader, named, cancel):
            reads.append(named.ref.public_id)
            return {"rate": 1}
        ticks = iter(range(0, 1000, 4))  # each clock read is 4 s later: the deadline (10 s) passes on the 3rd check
        registry = {"a": data_sections.Section("a", {"lsoa": slow})}
        names = {f"uk:lsoa:E0100{n:04d}": f"Area {n}" for n in range(5)}
        with mock.patch.dict(data_sections.REGISTRY, registry, clear=True), \
                mock.patch.object(data_get, "_clock", lambda: next(ticks)):
            body = get(Reader(names=names), ids=list(names), sections=["a"])
        self.assertEqual(len(reads), 2)
        self.assertTrue(body["truncated"])
        late = next(caveat for caveat in body["caveats"] if caveat.startswith("not read within 10 s"))
        self.assertIn("uk:lsoa:E01000004: a", late)
        self.assertEqual(len(body["value"]["items"]), 5)  # every id still answers, with its name and nav


if __name__ == "__main__":
    unittest.main()
