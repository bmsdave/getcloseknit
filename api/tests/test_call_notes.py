"""Call notes on /mcp: the agent's intent and its rating of an answer, behind CLOSE_KNIT_MCP_REQUEST_NOTES."""
import json
import os
import unittest
from unittest import mock

from area_api import call_notes, guidance

from tests.test_mcp_http import TestClient, McpHttpTests


class FakeNotesConnection:
    """Dispatches the module's marker comments over an in-memory table."""

    def __init__(self):
        self.rows = {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql, params=()):
        marker = sql.split("\n", 1)[0]
        if marker == "-- call_notes:insert":
            call_id, session, client, tool, ok, code, intent, traffic = params
            self.rows[call_id] = {"session": session, "client": client, "tool": tool, "ok": ok, "code": code,
                                  "intent": intent, "traffic": traffic, "rating": None}
            return []
        if marker == "-- call_notes:rate":
            rating, good, bad, fix, call_id = params
            if call_id not in self.rows:
                return []
            self.rows[call_id].update(rating=rating, good=good, bad=bad, fix=fix)
            return [{"call_id": call_id}]
        if marker == "-- call_notes:rate_last":
            rating, good, bad, fix, session = params
            mine = [call_id for call_id, row in self.rows.items() if row["session"] == session]
            if not session or not mine:
                return []
            self.rows[mine[-1]].update(rating=rating, good=good, bad=bad, fix=fix)
            return [{"call_id": mine[-1]}]
        if marker == "-- call_notes:purge":
            return [{"purged": 0}]
        if marker.startswith("-- rollups:"):  # rollups.before_purge: no raw day to count here
            return []
        raise AssertionError(marker)


class CallNotesTests(unittest.TestCase):
    def setUp(self):
        self.db = FakeNotesConnection()
        self.connect = lambda: self.db

    def test_clean_removes_contact_details_and_full_postcodes(self):
        text = call_notes.clean("2-bed near N1 9GU, mail a@b.co or call +44 20 7946 0958\nquiet street")
        self.assertEqual(text, "2-bed near N1, mail [email removed] or call [phone removed] quiet street")
        self.assertEqual(len(call_notes.clean("x" * 900)), call_notes.MAX_TEXT)
        self.assertIsNone(call_notes.clean("   "))
        self.assertIsNone(call_notes.clean(42))

    def test_a_rating_lands_on_its_call(self):
        call_id = call_notes.new_call_id()
        call_notes.record_call(self.connect, call_id, tool="find_areas", ok=True, session="s1", client="claude-ai",
                               intent="Family home to buy near Hackney, good schools")
        stored = call_notes.rate(self.connect, {"call_id": call_id, "rating": 4, "bad": "No rents for E8"})

        self.assertTrue(stored)
        row = self.db.rows[call_id]
        self.assertEqual((row["tool"], row["intent"], row["rating"], row["bad"]),
                         ("find_areas", "Family home to buy near Hackney, good schools", 4, "No rents for E8"))

    def test_malformed_or_unknown_ratings_are_not_stored(self):
        for value in (None, "great", {"call_id": "nope", "rating": 3}, {"call_id": "0" * 16, "rating": 6},
                      {"call_id": "0" * 16, "rating": True}, {"call_id": "0" * 16, "rating": 3}):
            self.assertFalse(call_notes.rate(self.connect, value), value)

    def test_storage_failures_never_raise(self):
        def broken():
            raise RuntimeError("no database")

        call_notes.record_call(broken, call_notes.new_call_id(), tool="find_areas", ok=True)
        self.assertFalse(call_notes.rate(broken, {"call_id": "0" * 16, "rating": 3}))

    def test_instructions_ask_for_intent_and_ratings_only_when_on(self):
        self.assertNotIn("rate_previous", guidance.instructions(True))
        self.assertIn("rate_previous", guidance.instructions(True, notes=True))


@unittest.skipIf(TestClient is None, "fastapi test client is not installed")
class McpCallNotesTests(McpHttpTests):
    """The /mcp side with the flag on; McpHttpTests' own tests are not rerun here."""

    def setUp(self):
        env = mock.patch.dict(os.environ, {"CLOSE_KNIT_MCP_REQUEST_NOTES": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.db = FakeNotesConnection()
        record, rate = call_notes.record_call, call_notes.rate
        for name, real in (("record_call", record), ("rate", rate)):
            patcher = mock.patch.object(call_notes, name, side_effect=lambda connect, *a, _real=real, **k:
                                        _real(lambda: self.db, *a, **k))
            patcher.start()
            self.addCleanup(patcher.stop)
        super().setUp()

    def _call(self, name, arguments):
        response = self._rpc("tools/call", {"name": name, "arguments": arguments}).json()
        self.assertFalse(response["result"].get("isError"), response)
        return response["result"]["structuredContent"]

    def test_noted_tools_take_intent_and_rate_previous(self):
        listed = {tool["name"]: tool for tool in self._rpc("tools/list").json()["result"]["tools"]}

        self.assertIn("rate_answer", listed)
        self.assertLessEqual({"intent", "rate_previous"}, set(listed["search_areas"]["inputSchema"]["properties"]))
        self.assertNotIn("intent", listed["send_feedback"]["inputSchema"]["properties"])
        self.assertFalse(listed["rate_answer"]["annotations"]["readOnlyHint"])

    def test_tools_list_says_what_is_stored_and_for_how_long(self):
        listed = {tool["name"]: tool for tool in self._rpc("tools/list").json()["result"]["tools"]}

        for text in ("90 days", "intent summary", "contact details and full postcodes removed", "no IP address"):
            self.assertIn(text, listed["rate_answer"]["description"])
        for text in ("12 months", "no reply channel"):
            self.assertIn(text, listed["send_feedback"]["description"])

    def test_answers_carry_a_call_id_that_the_next_call_rates(self):
        first = self._call("search_areas", {"q": "Hackney", "intent": "Flat to rent in Hackney, near E8 3PN"})
        call_id = first["callId"]
        self.assertEqual(self.db.rows[call_id]["intent"], "Flat to rent in Hackney, near E8")
        self.assertEqual(self.db.rows[call_id]["tool"], "search_areas")
        self.assertEqual(self.db.rows[call_id]["traffic"], "tech", "the test client is named test")

        second = self._call("search_areas", {"q": "Dalston", "rate_previous": {
            "call_id": call_id, "rating": 2, "bad": "Only boroughs came back", "fix": "Return wards too"}})
        self.assertNotEqual(second["callId"], call_id)
        self.assertEqual(second["ratePrevious"], "stored")
        self.assertNotIn("ratePrevious", first, "no rating sent, nothing to report")
        self.assertEqual((self.db.rows[call_id]["rating"], self.db.rows[call_id]["fix"]), (2, "Return wards too"))

        rated = self._call("rate_answer", {"call_id": second["callId"], "rating": 5, "good": "Right area"})
        self.assertTrue(rated["value"]["received"])
        self.assertEqual(self.db.rows[second["callId"]]["rating"], 5)

    def test_chatgpt_gets_no_call_id_and_rates_the_last_answer(self):
        # OpenAI's submission guidelines ban request ids in answers ("Response minimization").
        self._initialize("openai-mcp")
        response = self._rpc("tools/call", {"name": "search_areas", "arguments": {"q": "Hackney"}}).json()
        self.assertNotIn("callId", json.dumps(response["result"]))
        [first_id] = self.db.rows

        second = self._call("search_areas", {"q": "Dalston", "rate_previous": {"rating": 2, "bad": "Boroughs only"}})
        self.assertNotIn("callId", second)
        self.assertEqual(second["ratePrevious"], "stored")
        self.assertEqual((self.db.rows[first_id]["rating"], self.db.rows[first_id]["bad"]), (2, "Boroughs only"))

        rated = self._call("rate_answer", {"rating": 5, "good": "Right area"})
        self.assertTrue(rated["value"]["received"])
        self.assertEqual(self.db.rows[list(self.db.rows)[-1]]["rating"], 5)

    def test_chatgpt_ratings_stay_in_their_conversation(self):
        # ChatGPT sends no Mcp-Session-Id in prod (its calls got an address-based tag shared by every
        # ChatGPT user behind one egress IP); _meta["openai/session"] names the conversation.
        self._initialize("openai-mcp")

        def call(conversation, name, arguments):
            response = self._rpc("tools/call", {"name": name, "arguments": arguments,
                                                "_meta": {"openai/session": conversation}}).json()
            return response["result"]["structuredContent"]

        call("v1/conv-a", "search_areas", {"q": "Hackney"})
        call("v1/conv-b", "search_areas", {"q": "Dalston"})
        first_a, first_b = list(self.db.rows)
        self.assertNotEqual(self.db.rows[first_a]["session"], self.db.rows[first_b]["session"])

        answer = call("v1/conv-a", "search_areas", {"q": "Hoxton", "rate_previous": {"rating": 4}})
        self.assertEqual(answer["ratePrevious"], "stored")
        self.assertEqual((self.db.rows[first_a]["rating"], self.db.rows[first_b]["rating"]), (4, None))

    def test_other_clients_still_get_a_call_id(self):
        for client in ("claude-ai", "cursor"):
            self._initialize(client)
            self.assertIn("callId", self._call("search_areas", {"q": "Hackney"}), client)

    def test_a_bad_rating_never_fails_the_call(self):
        answer = self._call("search_areas", {"q": "Hackney", "rate_previous": {"call_id": "unknown", "rating": 9}})
        self.assertIn("callId", answer)
        self.assertEqual(answer["ratePrevious"], "not-stored")
        truncated = self._call("search_areas", {"q": "Hackney", "rate_previous": {"call_id": "abc", "rating": 4}})
        self.assertEqual(truncated["ratePrevious"], "not-stored")


# McpHttpTests' tests run in test_mcp_http; this module adds only its own.
for _name in [name for name in vars(McpHttpTests) if name.startswith("test_")]:
    setattr(McpCallNotesTests, _name, None)

if __name__ == "__main__":
    unittest.main()
