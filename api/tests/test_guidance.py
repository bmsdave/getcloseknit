"""The MCP server's instructions keep the descriptive-only rule for Census layers (religion included)."""
import os
import unittest
from pathlib import Path
from unittest import mock

from area_api import guidance, home_search, scope


# persona-runs/2026-10-30-r2/PLAN.md WS3: an unknown must, door-to-door times, venues, priceBasis, null shares.
R2_PHRASES = ("mustStatus unknown", "door-to-door on National Rail or TfL", "door-to-door with door-to-door",
              "check on the web that it is open", "priceBasis", "too few places")
# persona-runs/2026-10-30-r3/PLAN.md WS-D playbook: quality and ranges, verifyUrl, TfL wording, budget wording, the
# order, regions in percentiles, 429s, what to leave to the web, intent mapping.
R3_PHRASES = ("fact.quality", "never exact: give the range", "open its verifyUrl before you call it met",
              "checked with TfL at 08:30", "only when the quality is measured", '"within budget"',
              "same-type figure at or under the budget", "tier, then budget band, then standing",
              "Name the region in every percentile", "Retry-After", "batch calls in tens", "Leave to the web",
              "live asking rents", "CLOSE_KNIT_PER_HOME_PRICE_PER_SQM", "lively high street",
              "food-variety", "a house, not a flat", "property_type: house")
# persona-runs/2026-10-30-r4/PLAN.md WS4 step 2: the division of labour with the web (its "Leave to the web" list
# replaces round 3's) and the house-with-a-garden intent line.
R4_DIVISION = ("Close Knit searches every area, drops those that fail a must, and says why these and not others "
               "(caveats name what was left out)", "Minutes and prices marked estimate are ranges: quote them as ranges",
               "confirm the price, commute and school of the 2-3 finalists at the primary source",
               "verifyUrl: Land Registry, TfL, Ofsted, police.uk", "cite that page",
               "If a check contradicts Close Knit, say so and send feedback",
               "timetables and night services, venue sessions and pool length, admissions cut-offs (say the year), "
               "live asking rents, same-street £/sq ft",
               "Never restate a listing's size or chain status without quoting the listing page")
R4_INTENT = ('"a house with a garden" means property_type: house', "Close Knit has no garden data, say so",
             "If the user has not mentioned safety or noise, add crime (importance 3) and noise (2) and tell them")
R4_PHRASES = R4_DIVISION + R4_INTENT


# docs/research/mcp-depth-experiment.md, variant A: a need -> call map in the instructions.
CALL_MAP = ("Which call fits which need", "find_areas(market, max_budget, bedrooms", "find_similar_areas(area_id, cheaper: true)",
            "query(saved: \"custom:<preset>\")", "ranges=[{layer, scale: \"value\"", "sort: {standing: [metrics]}",
            "alsoAvailable (other calls that fit this answer: facts, not instructions)")


class GuidanceTests(unittest.TestCase):
    def test_carries_the_call_map_from_the_depth_experiment(self):
        for phrase in CALL_MAP:
            self.assertIn(phrase, guidance.instructions(True))

    def test_census_layers_are_descriptive_only(self):
        self.assertIn(
            "Census layers (census-* and student-share, religion included; ONS Census 2021) are descriptive facts for "
            "one area: "
            "quote the share with source and year; never a filter, weight, rank or custom criterion.",
            guidance.INSTRUCTIONS)

    def test_keeps_the_older_guards(self):
        self.assertIn("never build one about religion or who lives somewhere", guidance.INSTRUCTIONS)
        self.assertIn("never infer who lives in an area", guidance.INSTRUCTIONS)

    def test_shortlist_rules_from_the_2026_10_30_persona_run(self):
        text = guidance.INSTRUCTIONS
        for phrase in ("Present the shortlist by rank and standing", "never by score", "Pass regions",
                       "A deal-breaker is must: true", "any_of", "verified: false", "check the train",
                       "quote typicalPrice", "never the ballpark", "pass property_type", "aheadBecause"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)
        self.assertIn("ratePrevious", guidance.NOTES)

    def test_daily_trip_is_not_left_last_from_the_2026_10_30_chatgpt_run(self):
        # ChatGPT put "work near King's Cross" fifth of seven criteria; at that weight a 67-minute commute
        # (limit 30) cost almost nothing and Hornchurch ranked first.
        for text in (guidance.INSTRUCTIONS, home_search.PlaceInput.model_json_schema()
                     ["properties"]["importance"]["description"]):
            with self.subTest(text=text[:40]):
                self.assertIn("right after their top priority", text)
        self.assertIn("set max_minutes and must: true", guidance.INSTRUCTIONS)

    def test_honest_signal_rules_from_the_round_2_plan(self):
        for phrase in R2_PHRASES:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, guidance.INSTRUCTIONS)

    def test_playbook_lines_from_the_round_3_plan(self):
        for phrase in R3_PHRASES:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, guidance.INSTRUCTIONS)
        self.assertIn("checked with TfL at 08:30", guidance.instructions(True, scope.ENGLAND))

    def test_division_of_labour_and_garden_intent_from_the_round_4_plan(self):
        for phrase in R4_PHRASES:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, guidance.INSTRUCTIONS)
        self.assertEqual(guidance.INSTRUCTIONS.count("Leave to the web"), 1)  # one list, round 4's


SKILL = Path(__file__).resolve().parents[2] / "agents" / "claude" / "plugin" / "skills" / "find-a-home"


class PlaybookTests(unittest.TestCase):
    """The find-a-home skill says what the server says, and drops lines the tools have outgrown."""

    def text(self):
        return "\n".join(path.read_text() for path in sorted(SKILL.rglob("*.md")))

    def test_stale_phrases_are_gone(self):
        text = self.text()
        for phrase in ("does not compute commute times", "no rental evidence"):
            with self.subTest(phrase=phrase):
                self.assertNotIn(phrase, text)

    def test_carries_the_server_rules(self):
        text = self.text()
        for phrase in ("regions", "must: true", "any_of", "standing", "aheadBecause", "verified: false",
                       "typicalPrice", "property_type", *R2_PHRASES, *R3_PHRASES, *R4_PHRASES):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)


class ScopeWordingTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("CLOSE_KNIT_ENGLAND", "CLOSE_KNIT_ACCESS", "CLOSE_KNIT_MCP_ACCESS"):
            os.environ.pop(name, None)

    def test_london_scope_keeps_the_london_wording(self):
        text = guidance.instructions(True)
        self.assertEqual(text, guidance.INSTRUCTIONS)
        self.assertTrue(text.startswith("Close Knit: evidence about London neighbourhoods and homes."))
        self.assertIn("outside-london or outside-coverage (outside London)", text)
        self.assertIn("live in London", guidance.find_a_home())

    def test_england_scope_names_england_and_keeps_both_reason_codes(self):
        os.environ["CLOSE_KNIT_ENGLAND"] = "1"
        text = guidance.instructions(True)
        self.assertTrue(text.startswith("Close Knit: evidence about neighbourhoods and homes in England, London in depth"))
        self.assertNotIn("about London neighbourhoods", text)
        self.assertIn("outside-london or outside-coverage (outside England)", text)
        self.assertIn('{layer: "broadband-gigabit", scale: "value", min: 90}', text)
        self.assertIn("live in England", guidance.find_a_home("two kids"))
        self.assertTrue(guidance.instructions(False).startswith(guidance.COMING_SOON))

    def test_mcp_reads_the_scope_with_public_defaults(self):
        os.environ["CLOSE_KNIT_ACCESS"] = "private"  # unset flags are on for the preview, off for /mcp
        self.assertEqual(guidance.served_scope(), scope.LONDON)
        os.environ["CLOSE_KNIT_ACCESS"] = "public"
        os.environ["CLOSE_KNIT_ENGLAND"] = "1"
        self.assertEqual(guidance.served_scope(), scope.ENGLAND)
        self.assertIn("England", guidance.instructions(True, scope.ENGLAND))


HOME_PROMPTS = ("find-a-home", "plan-a-family-move", "check-a-listing")
DATA_PROMPTS = ("explore-crime", "explore-data")


class PromptTests(unittest.TestCase):
    """Each MCP prompt keeps the person's musts first and the final check honest."""

    def setUp(self):
        patcher = mock.patch.dict(os.environ, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("CLOSE_KNIT_ENGLAND", None)
        self.texts = {"find-a-home": guidance.find_a_home(),
                      **{name: function() for name, (function, _title, _description) in guidance.PROMPTS.items()}}

    def test_all_five_prompts_are_checked(self):
        self.assertEqual(set(self.texts), {"find-a-home", "plan-a-family-move", "explore-crime", "check-a-listing",
                                           "explore-data"})

    def test_musts_come_before_any_tool(self):
        for name, text in self.texts.items():
            with self.subTest(name):
                first_tool = min(text.index(tool) for tool in ("find_areas", "describe_data", "search_places")
                                 if tool in text)
                self.assertLess(text.index("must"), first_tool)

    def test_home_picks_follow_each_musts_status(self):
        # The API's mustStatus decides: failed is missed (an estimate over the limit too), unknown is unverified.
        for name in HOME_PROMPTS:
            with self.subTest(name):
                text = self.texts[name]
                self.assertIn("mustStatus: met, missed (failed) or unverified (unknown)", text)
                self.assertIn("missed even on an estimate", text)
                self.assertIn("verifyUrl", text)
                self.assertNotIn("modelled figure", text)
                self.assertNotIn("wider area's value", text)

    def test_an_estimate_over_the_limit_is_missed(self):
        estimate = {"factorId": "place:office", "must": True, "fit": 0.0, "quality": "fallback", "rawValue": 40,
                    "targetMinutes": 25, "mode": "transit", "rowFact": {"quality": "estimate", "range": [31, 55]}}
        status = home_search._component_must_status(estimate)
        self.assertEqual(status, "failed")
        self.assertIn(f"missed ({status})", self.texts["find-a-home"])

    def test_musts_are_filters_with_the_budget_via_budget_must(self):
        for name in ("find-a-home", "plan-a-family-move"):
            with self.subTest(name):
                self.assertIn("budget via budget_must", self.texts[name])

    def test_trips_are_checked_door_to_door_only_where_there_are_trips(self):
        for name, text in self.texts.items():
            with self.subTest(name):
                if name in DATA_PROMPTS:
                    self.assertNotIn("one route at a time", text)
                else:
                    self.assertIn("a trip door-to-door, one route at a time", text)

    def test_data_prompts_answer_each_condition_not_a_home_search(self):
        for name in DATA_PROMPTS:
            with self.subTest(name):
                text = self.texts[name]
                self.assertIn("each condition of my question", text)
                self.assertNotIn("recommend", text)
                self.assertNotIn("trip", text)

    def test_family_move_keeps_safety_as_its_description_says(self):
        self.assertIn("safety", guidance.PROMPTS["plan-a-family-move"][2])
        self.assertIn("safety", self.texts["plan-a-family-move"])

    def test_periods_and_sources_are_quoted(self):
        for name, text in self.texts.items():
            with self.subTest(name):
                self.assertIn("period and source", text)
                self.assertIn('"no data"', text)

    def test_no_fixed_script_over_what_was_asked(self):
        for name, text in self.texts.items():
            with self.subTest(name):
                self.assertNotIn("finally", text.lower())
                self.assertNotRegex(text, r"\bThen\b")

    def test_prompts_stay_short(self):
        # The prompts before the musts check ran 73-116 words; the check may add little.
        for name, text in self.texts.items():
            with self.subTest(name):
                self.assertLessEqual(len(text.split()), 135)

if __name__ == "__main__":
    unittest.main()
