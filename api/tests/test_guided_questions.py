"""The guided search over MCP: agents ask the site's questions (describe_data(kind: "questions")) and hand the answers
to find_areas, so an answer means the same search on both. guided_questions.json is written from web/src/lib/guided-questions.ts."""
import unittest

from area_api import guided, home_search
from area_api.data_catalogue import DescribeDataInput, describe_data
from area_api.data_envelope import DataError
from area_api.home_search import FindAreasInput

from data_api_fixture import context


def find(**fields) -> FindAreasInput:
    return FindAreasInput(max_budget=600_000, **fields)


class QuestionsTest(unittest.TestCase):
    def body(self, **args):
        return describe_data(context(), DescribeDataInput(kind="questions", **args))

    def test_agents_read_the_questions_with_how_to_ask_them(self):
        value = self.body()["value"]
        self.assertEqual(value["kind"], "questions")
        self.assertIn("find_areas(answers", value["use"])
        ids = [question["id"] for question in value["questions"]]
        self.assertEqual(ids[0], "where")
        self.assertIn("street-trees", ids)
        self.assertIn("park", ids)
        self.assertEqual([answer["id"] for answer in value["questions"][0]["answers"]], ["london", "elsewhere"])

    def test_it_says_which_are_conditional_or_london_only(self):
        questions = {question["id"]: question for question in self.body()["value"]["questions"]}
        self.assertEqual(questions["schools"]["when"]["question"], "household")
        self.assertEqual(questions["street-trees"]["coverage"], "london")

    def test_the_agent_is_not_handed_the_arguments(self):
        self.assertNotIn('"find"', str(self.body()["value"]).replace("'", '"'))


class AnswersTest(unittest.TestCase):
    def test_every_answer_makes_a_valid_search(self):
        for question in guided.questions():
            for answer in question.get("answers") or []:
                with self.subTest(question=question["id"], answer=answer["id"]):
                    args = guided.apply(find(answers={question["id"]: [answer["id"]]}))
                    self.assertIsInstance(args, FindAreasInput)
                    self.assertEqual(args.answers, None)

    def test_answers_become_the_criteria_the_site_adds(self):
        args = guided.apply(find(answers={"where": ["london"], "market": ["rent"], "home": ["flat"], "street-trees": ["trees"],
                                          "park": ["park-must"], "pace": ["lively"]}))
        self.assertEqual(args.regions, ["london"])
        self.assertEqual((args.market, args.property_type), ("rent", "flat"))
        self.assertEqual([(item.layer, item.min) for item in args.ranges], [("green-streets", 50)])
        self.assertEqual([(item.category, item.must) for item in args.places], [("park", True)])
        self.assertEqual([item.preset_id for item in args.custom], ["nightlife"])

    def test_what_the_caller_said_stays_and_comes_first(self):
        args = guided.apply(find(answers={"green": ["leafy"]}, ranges=[{"layer": "noise", "max": 30}], market="rent"))
        self.assertEqual([item.layer for item in args.ranges], ["noise", "green-share"])
        self.assertEqual(args.market, "rent")

    def test_a_wrong_answer_teaches_the_right_one(self):
        with self.assertRaises(DataError) as caught:
            guided.apply(find(answers={"park": ["parks"]}))
        self.assertEqual(caught.exception.code, "not-found")
        self.assertIn("park-must", caught.exception.fields["didYouMean"])
        with self.assertRaises(DataError):
            guided.apply(find(answers={"parks": ["park-must"]}))

    def test_no_answers_is_the_same_call(self):
        args = find(ranges=[{"layer": "noise", "max": 30}])
        self.assertIs(guided.apply(args), args)


class OfferTest(unittest.TestCase):
    def test_a_thin_search_offers_the_questions_and_a_full_one_does_not(self):
        self.assertTrue(guided.offer(find()))
        self.assertIn('describe_data(kind: "questions")', guided.offer(find())[0])
        self.assertTrue(guided.offer(find(priorities=[{"factor": "crime", "importance": 3}])))
        full = find(priorities=[{"factor": "crime", "importance": 3}], ranges=[{"layer": "noise", "max": 30}],
                    places=[{"label": "Park", "category": "park", "max_minutes": 10}])
        self.assertEqual(guided.offer(full), [])

    def test_a_search_from_the_questions_is_not_offered_them_again(self):
        self.assertEqual(guided.offer(find(answers={"park": ["no-matter"]})), [])


class UsageMarkTest(unittest.TestCase):
    def test_reading_the_questions_and_running_the_answers_are_counted_never_their_content(self):
        self.assertEqual(guided.usage_mark("describe_data", {"kind": "questions"}), {"guided": "questions"})
        self.assertEqual(guided.usage_mark("find_areas", {"answers": {"park": ["park-must"]}}), {"guided": "answers"})
        self.assertEqual(guided.usage_mark("find_areas", {"max_budget": 1}), {})
        self.assertEqual(guided.usage_mark("describe_data", {"kind": "guide"}), {})


class ServerRulesTest(unittest.TestCase):
    def test_the_instructions_tell_agents_to_offer_the_questions_first(self):
        from area_api import guidance
        text = guidance.instructions(True)
        self.assertIn('describe_data(kind: "questions")', text)
        self.assertIn("find_areas(answers", text)
        self.assertIn("Offer", text)

    def test_the_offer_stands_alone_and_the_real_list_follows(self):
        from area_api import guidance
        text = guidance.instructions(True)
        self.assertIn("with no questions of your own", text)
        self.assertIn('call describe_data(kind: "questions") before asking anything', text)

    def test_street_trees_are_promised_for_london_only(self):
        from area_api import guidance
        self.assertIn("street trees in London", guidance.instructions(True))
        self.assertIn("street trees in London", guided.OFFER)


if __name__ == "__main__":
    unittest.main()
