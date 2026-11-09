"""related facts on get (docs/architecture/mcp-data-api.md §9): what the user did not ask for, never people, at most 3."""
import unittest

from area_api import data_related, tools
from area_api.data_envelope import size

from data_api_fixture import LSOA, LSOA_B, context, fixture_routes, standouts_for


def get(standouts=None, **arguments):
    with fixture_routes(standouts=standouts):
        return tools.call_tool("get", context(), arguments)


def with_tiles(*extra):
    def payload(reader, area_id, cancel=None):
        out = standouts_for(area_id)
        out["tiles"] = [*out["tiles"], *extra]
        return out
    return payload


def tile(tile_id, standing, section="local-places"):
    return {"id": tile_id, "label": tile_id.title(), "section": section, "available": True, "value": 1,
            "display": "x", "standing": standing, "period": "2026-08"}


class RelatedTest(unittest.TestCase):
    def test_an_extreme_tile_the_user_did_not_ask_for_is_related(self):
        body = get(ids=[LSOA], select=["layers.crime"])
        keys = [row["key"] for row in body["related"]]
        self.assertEqual(keys[:2], ["safety", "noise"])  # the priority: safety, schools, flood, noise, ...
        self.assertEqual(body["related"][0], {"key": "safety", "id": LSOA,
                                              "fact": "Safety: better than 9 in 10 London areas (Safer than 99%)"})
        self.assertIn("safety", body["defs"])
        self.assertLessEqual(size(body), 30720)

    def test_what_the_answer_already_holds_is_not_related(self):
        body = get(ids=[LSOA], select=["safety.rate"])
        self.assertNotIn("safety", [row["key"] for row in body["related"]])

    def test_a_summary_has_nothing_related(self):
        self.assertEqual(get(ids=[LSOA])["related"], [])

    def test_never_people_and_at_most_three(self):
        extra = (tile("deprivation", 100), tile("families", 99), tile("gp", 2, "health"), tile("air", 98, "health"))
        body = get(standouts=with_tiles(*extra), ids=[LSOA, LSOA_B], select=["layers.crime"])
        keys = [row["key"] for row in body["related"]]
        self.assertNotIn("deprivation", keys)
        self.assertLessEqual(len(body["related"]), 3)
        self.assertEqual(len(keys), len(set(keys)))

    def test_words_are_facts_not_commands(self):
        self.assertEqual(data_related.words(tile("gp", 4), "London"), "Gp: worse than 9 in 10 London areas (x)")
        self.assertEqual(data_related.words(tile("gp", 95), None), "Gp: better than 9 in 10 areas in its region (x)")
        for word in ("should", "call ", "move", "buy"):
            self.assertNotIn(word, data_related.words(tile("gp", 95), "London").lower())


if __name__ == "__main__":
    unittest.main()
