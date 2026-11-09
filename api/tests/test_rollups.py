"""Anonymous daily counts kept for good (migration 150, area_api.rollups): every raw row is rolled up before it is
purged, the counts hold no id, address or free text, rare countries and regions fold into "other", and a day is
never replaced by fewer rows or events than are stored for it unless asked.

The database tests run against the PostGIS fixture (CLOSE_KNIT_TEST_DATABASE_URL, deploy/tests/postgis-fixture.sh)
inside a transaction that is rolled back.
"""
import json
import os
import re
import subprocess
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from area_api import call_notes, feedback, rollups, site_feedback, usage

ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "deploy" / "migrations" / "150-permanent-rollups.sql"
TEST_DATABASE_URL = os.environ.get("CLOSE_KNIT_TEST_DATABASE_URL")
DAY = date(2020, 3, 2)  # long past any retention, so a purge removes the raw rows
NOON = datetime(2020, 3, 2, 12, 0, tzinfo=timezone.utc)
# Anything that could single a person out or that someone typed: never a rollup column.
FORBIDDEN = {"visitor_id", "session_id", "call_id", "client_id", "client", "person", "props", "path", "area", "query",
             "intent", "message", "good", "bad", "fix", "tags", "address", "ip", "user_agent", "outcode", "lat", "lng"}


class Recording:
    """A connection that records the marker of each statement and answers nothing."""

    def __init__(self, fail_on=None):
        self.markers = []
        self.fail_on = fail_on

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=()):
        marker = sql.split("\n", 1)[0]
        self.markers.append(marker)
        if marker == self.fail_on:
            raise RuntimeError("rollup failed")
        if marker.endswith(":purge"):
            return [{"purged": 0}]
        if marker == "-- feedback:insert":
            return [{"id": 1}]
        return []


class SchemaTests(unittest.TestCase):
    def test_the_rollup_tables_hold_only_dimensions_and_counts(self):
        sql = MIGRATION.read_text()
        for table in ("usage_daily", "mcp_call_daily", "feedback_daily"):
            with self.subTest(table=table):
                body = re.search(rf"CREATE TABLE IF NOT EXISTS {table} \((.*?)\n\);", sql, re.S).group(1)
                columns = {line.split()[0] for line in body.strip().splitlines() if line.strip() and not line.strip().startswith("--")}
                self.assertIn("day", columns)
                self.assertFalse(columns & FORBIDDEN, columns & FORBIDDEN)
        self.assertRegex(sql, r"GRANT SELECT ON usage_daily, mcp_call_daily, feedback_daily TO close_knit_analytics;")
        self.assertNotRegex(sql, r"GRANT (ALL|INSERT|UPDATE|DELETE)")

    def test_every_raw_table_has_a_rollup_and_its_retention_is_unchanged(self):
        self.assertEqual(set(rollups.ROLLUPS), {"product_event", "mcp_call_note", "mcp_feedback", "site_feedback"})
        self.assertEqual((usage.RETENTION_DAYS, call_notes.RETENTION_DAYS, feedback.RETENTION_DAYS,
                          site_feedback.RETENTION_DAYS), (180, 90, 365, 365))

    def test_client_families_are_the_usage_modules(self):
        sql = rollups.family_sql("c")
        for family, pattern in usage.CLIENT_FAMILIES:
            self.assertIn(f"WHEN c ~* '{pattern.pattern}' THEN '{family}'", sql)
        self.assertTrue(sql.endswith("ELSE 'other' END"))


class PurgeOrderTests(unittest.TestCase):
    """Each purge path rolls the days it is about to delete up first, in the same transaction."""

    def assert_rolled_before_purged(self, markers, purge_marker):
        self.assertIn("-- rollups:lock", markers)
        self.assertIn(purge_marker, markers)
        self.assertLess(markers.index("-- rollups:lock"), markers.index(purge_marker))
        self.assertLess(markers.index("-- rollups:days"), markers.index(purge_marker))

    def test_the_purge_commands_roll_up_first(self):
        for module, marker in ((usage, "-- usage:purge"), (call_notes, "-- call_notes:purge"),
                               (feedback, "-- feedback:purge"), (site_feedback, "-- site_feedback:purge")):
            with self.subTest(module=module.__name__):
                connection = Recording()
                module.purge(lambda: connection)
                self.assert_rolled_before_purged(connection.markers, marker)

    def test_the_automatic_purges_roll_up_first(self):
        connection = Recording()
        with mock.patch.object(usage, "_last_purge", 0.0), mock.patch.object(usage.time, "monotonic", return_value=1e9):
            usage.store(lambda: connection, [("web", "page_view", None, "s" * 8, None, "{}")])
        self.assert_rolled_before_purged(connection.markers, "-- usage:purge")

        connection = Recording()
        with mock.patch.object(call_notes, "_last_purge", 0.0), \
                mock.patch.object(call_notes.time, "monotonic", return_value=1e9):
            call_notes.record_call(lambda: connection, "0" * 16, tool="find_areas", ok=True)
        self.assert_rolled_before_purged(connection.markers, "-- call_notes:purge")

        connection = Recording()
        feedback.store(lambda: connection, feedback.FeedbackInput(kind="idea", message="A map of the quiet streets."))
        self.assert_rolled_before_purged(connection.markers, "-- feedback:purge")

        connection = Recording()
        site_feedback.store(lambda: connection, site_feedback.clean(
            {"client_id": "2f1c7a4e-8b3d-4c6e-9a1f-0d2e3c4b5a69", "kind": "vote", "surface": "area_card",
             "target": "schools", "vote": 1}))
        self.assert_rolled_before_purged(connection.markers, "-- site_feedback:purge")

    def test_a_failed_rollup_purges_nothing_and_keeps_the_new_row(self):
        connection = Recording(fail_on="-- rollups:days")
        with mock.patch.object(usage, "_last_purge", 0.0), mock.patch.object(usage.time, "monotonic", return_value=1e9), \
                self.assertLogs("area_api.usage", "WARNING"):
            self.assertEqual(usage.store(lambda: connection, [("web", "page_view", None, "s" * 8, None, "{}")]), 1)
        self.assertIn("-- usage:insert", connection.markers)
        self.assertNotIn("-- usage:purge", connection.markers)

        connection = Recording(fail_on="-- rollups:days")
        with self.assertLogs("area_api.feedback", "WARNING"):
            feedback.store(lambda: connection, feedback.FeedbackInput(kind="idea", message="A map of the quiet streets."))
        self.assertIn("-- feedback:insert", connection.markers)
        self.assertNotIn("-- feedback:purge", connection.markers)


class Borrowed:
    """The test's connection, lent without committing: the test rolls everything back."""

    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        return self.connection

    def __exit__(self, *exc):
        return False


@unittest.skipUnless(TEST_DATABASE_URL, "set CLOSE_KNIT_TEST_DATABASE_URL to the PostGIS fixture")
class RollupDatabaseTests(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg.rows import dict_row

        self.db = psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row)
        self.addCleanup(self.db.close)
        self.addCleanup(self.db.rollback)
        self.connect = lambda: Borrowed(self.db)

    def event(self, channel, name, visitor=None, session=None, device=None, at=NOON, **props):
        self.db.execute("INSERT INTO product_event (occurred_at, channel, name, visitor_id, session_id, device, props) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)",
                        (at, channel, name, visitor, session, device, json.dumps(props)))

    def visitor(self, number):
        return f"00000000-0000-4000-8000-{number:012d}"

    def seed_usage(self):
        # Four people in London, one in Leeds, one in France; one team visit.
        for number in range(1, 5):
            self.event("web", "page_view", self.visitor(number), f"session-{number:04d}", "mobile",
                       path="/area/lsoa/E01000900", source="chatgpt", source_group="ai", country="GB", region="London")
        self.event("web", "page_view", self.visitor(5), "session-0005", "desktop", path="/jane-smith-flat",
                   source="janes-blog.example", country="GB", region="Leeds")
        self.event("web", "page_view", self.visitor(6), "session-0006", "desktop", path="/", country="FR")
        self.event("web", "page_view", self.visitor(7), "session-0007", "desktop", path="/", traffic="team")
        for ms, ok in ((100, True), (200, True), (300, True), (1000, False)):
            self.event("mcp", "tool_call", session="conv-000001", tool="find_areas", ok=ok, ms=ms,
                       code=None if ok else "timeout", client="claude-ai")
        self.event("mcp", "mcp_connect", session="conv-000001", client="Cursor", family="cursor")

    def stored(self, sql, params=()):
        return [dict(row) for row in self.db.execute(sql, params)]

    def roll(self, source, force=False):
        return rollups.roll_day(self.db, rollups.ROLLUPS[source], DAY, force=force)

    def test_usage_counts_people_visits_and_tool_calls_per_day(self):
        self.seed_usage()
        result = self.roll("product_event")
        self.assertTrue(result["replaced"])
        web = self.stored("SELECT traffic, events, visitors, sessions FROM usage_daily "
                          "WHERE day = %s AND slice = 'all' AND channel = 'web' ORDER BY traffic", (DAY,))
        self.assertEqual(web, [{"traffic": "live", "events": 6, "visitors": 6, "sessions": 6},
                               {"traffic": "team", "events": 1, "visitors": 1, "sessions": 1}])
        tool = self.stored("SELECT events, sessions, ms_p50, ms_p95 FROM usage_daily WHERE day = %s AND slice = 'tool' "
                           "AND tool = 'find_areas'", (DAY,))
        self.assertEqual(tool, [{"events": 4, "sessions": 1, "ms_p50": 250, "ms_p95": 895}])
        codes = self.stored("SELECT ok, code, events FROM usage_daily WHERE day = %s AND slice = 'tool_code' "
                            "ORDER BY ok", (DAY,))
        self.assertEqual(codes, [{"ok": False, "code": "timeout", "events": 1}, {"ok": True, "code": None, "events": 3}])
        families = self.stored("SELECT name, family FROM usage_daily WHERE day = %s AND slice = 'client' ORDER BY name",
                               (DAY,))
        self.assertEqual(families, [{"name": "mcp_connect", "family": "cursor"}, {"name": "tool_call", "family": "claude"}])

    def test_rare_countries_regions_pages_and_sources_fold_into_other(self):
        self.seed_usage()
        self.roll("product_event")

        def values(slice_, column):
            return {row[column]: row["visitors"] for row in self.stored(
                f"SELECT {column}, sum(visitors)::int AS visitors FROM usage_daily WHERE day = %s AND slice = %s "
                f"AND traffic = 'live' GROUP BY 1", (DAY, slice_))}

        self.assertEqual(values("country", "country"), {"GB": 5, "other": 1})
        self.assertEqual(values("region", "region"), {"London": 4, "other": 1})
        self.assertEqual(values("page", "page"), {"area": 4, "other": 2})
        # A known assistant keeps its name however few came; a rare unknown site does not.
        self.assertEqual(values("source", "source"), {"chatgpt": 4, "other": 1, None: 1})
        text = json.dumps(self.stored("SELECT * FROM usage_daily WHERE day = %s", (DAY,)), default=str)
        for secret in ("Leeds", "FR", "jane", "janes-blog", "session-", "00000000-"):
            self.assertNotIn(secret, text)

    def test_a_second_run_changes_nothing(self):
        self.seed_usage()
        self.roll("product_event")
        first = self.stored("SELECT * FROM usage_daily WHERE day = %s ORDER BY 2, 3, 4, 5, 6, 7, 8, 9, 10, 11", (DAY,))
        self.assertTrue(self.roll("product_event")["replaced"])
        self.assertEqual(self.stored("SELECT * FROM usage_daily WHERE day = %s ORDER BY 2, 3, 4, 5, 6, 7, 8, 9, 10, 11",
                                     (DAY,)), first)

    def test_a_day_is_never_replaced_by_fewer_events_unless_forced(self):
        self.seed_usage()
        self.roll("product_event")
        self.db.execute("DELETE FROM product_event WHERE occurred_at >= %s AND occurred_at < %s AND name = 'tool_call'",
                        (NOON - timedelta(hours=12), NOON + timedelta(hours=12)))
        kept = self.roll("product_event")
        self.assertFalse(kept["replaced"])
        self.assertLess(kept["events"], kept["stored_events"])
        self.assertEqual(self.stored("SELECT sum(events)::int AS n FROM usage_daily WHERE day = %s AND slice = 'all'",
                                     (DAY,)), [{"n": 12}])
        self.assertTrue(self.roll("product_event", force=True)["replaced"])
        self.assertEqual(self.stored("SELECT sum(events)::int AS n FROM usage_daily WHERE day = %s AND slice = 'all'",
                                     (DAY,)), [{"n": 8}])

    def test_an_empty_day_never_wipes_its_counts_even_when_forced(self):
        self.seed_usage()
        self.roll("product_event")
        self.db.execute("DELETE FROM product_event WHERE occurred_at < %s", (NOON + timedelta(days=1),))
        self.assertFalse(self.roll("product_event", force=True)["replaced"])
        self.assertTrue(self.stored("SELECT 1 FROM usage_daily WHERE day = %s", (DAY,)))

    def test_purging_keeps_the_counts_of_every_purged_day(self):
        self.seed_usage()
        self.db.execute("INSERT INTO mcp_call_note (call_id, created_at, session_id, client, tool, ok, intent, rating, "
                        "traffic) VALUES ('00000000000000a1', %s, 'conv-000001', 'claude-ai', 'find_areas', true, "
                        "'2-bed rental near Kings Cross', 4, 'live')", (NOON,))
        self.db.execute("INSERT INTO mcp_feedback (kind, message, rating, client, traffic, created_at) "
                        "VALUES ('idea', 'Please add quiet streets.', 5, 'claude-ai', 'live', %s)", (NOON,))
        self.db.execute("INSERT INTO site_feedback (client_id, created_at, kind, surface, target, vote, message, traffic) "
                        "VALUES ('2f1c7a4e-8b3d-4c6e-9a1f-0d2e3c4b5a69', %s, 'vote', 'area_card', 'schools', 1, "
                        "'jane@example.com was here', 'live')", (NOON,))
        for module in (usage, call_notes, feedback, site_feedback):
            self.assertGreater(module.purge(self.connect), 0)
        self.assertEqual(self.stored("SELECT sum(events)::int AS n FROM usage_daily WHERE day = %s AND slice = 'all'",
                                     (DAY,)), [{"n": 12}])
        self.assertEqual(self.stored("SELECT tool, family, ok, rating, calls, sessions, intents FROM mcp_call_daily "
                                     "WHERE day = %s", (DAY,)),
                         [{"tool": "find_areas", "family": "claude", "ok": True, "rating": 4, "calls": 1, "sessions": 1,
                           "intents": 1}])
        self.assertEqual(self.stored("SELECT channel, kind, surface, target, rating, vote, items FROM feedback_daily "
                                     "WHERE day = %s ORDER BY channel", (DAY,)),
                         [{"channel": "mcp", "kind": "idea", "surface": None, "target": None, "rating": 5, "vote": None,
                           "items": 1},
                          {"channel": "web", "kind": "vote", "surface": "area_card", "target": "schools", "rating": None,
                           "vote": 1, "items": 1}])
        text = json.dumps(self.stored("SELECT * FROM mcp_call_daily WHERE day = %s", (DAY,)), default=str)
        self.assertNotIn("Kings Cross", text)

    def test_the_analytics_role_can_read_the_rollups(self):
        for table in ("usage_daily", "mcp_call_daily", "feedback_daily"):
            with self.subTest(table=table):
                granted = self.stored("SELECT has_table_privilege('close_knit_analytics', %s, 'SELECT') AS ok", (table,))
                self.assertEqual(granted, [{"ok": True}])

    def loader(self, table, csv_text):
        """Loads `csv_text` into `table` (crawler_daily or crawler_trap_daily) with deploy/tools/crawler-daily.sh's
        statements for it, run as the script runs them; returns a load function taking with_guard."""
        script = (ROOT / "deploy" / "tools" / "crawler-daily.sh").read_text()
        load_table = table.replace("_daily", "_load")
        statements = [sql for sql in re.findall(r'-c "([^"]+)"', script) if re.search(rf"\b{load_table}\b", sql)]
        guard = next(sql for sql in statements if "kept" in sql)
        # psql runs it where its "${...guard[@]}" stands: right after the COPY (deploy/tests/test_crawler_daily.py).
        statements = [sql for sql in statements if sql != guard]
        statements.insert(next(i for i, sql in enumerate(statements) if sql.startswith("COPY")) + 1, guard)

        def load(with_guard):
            for sql in statements:
                if sql == guard and not with_guard:
                    continue
                if sql.startswith("COPY"):
                    with self.db.cursor().copy(sql) as copy:
                        copy.write(csv_text)
                else:
                    self.db.execute(sql)
            self.db.execute(f"DROP TABLE {load_table}")
        return load

    def test_the_crawler_loader_never_replaces_a_day_with_a_partial_one(self):
        """deploy/tools/crawler-daily.sh's statements, run as the script runs them, without and with --force."""
        self.db.execute("INSERT INTO crawler_daily (day, bot, kind, target, status_class, requests) VALUES "
                        "(%s, 'googlebot', 'search', 'area', '2xx', 50), (%s, 'gptbot', 'training', 'area', '4xx', 9)",
                        (DAY, DAY))
        partial = "day,bot,kind,target,status_class,requests,bytes,forbidden,unavailable,shells\n" \
                  f"{DAY},googlebot,search,area,2xx,7,0,0,0,0\n"
        load = self.loader("crawler_daily", partial)
        stored = lambda: self.stored("SELECT bot, requests FROM crawler_daily WHERE day = %s ORDER BY bot", (DAY,))
        load(with_guard=True)
        self.assertEqual(stored(), [{"bot": "googlebot", "requests": 50}, {"bot": "gptbot", "requests": 9}])
        load(with_guard=False)
        self.assertEqual(stored(), [{"bot": "googlebot", "requests": 7}])

    def test_the_trap_counts_loader_never_replaces_a_day_with_fewer_visits(self):
        """A reboot empties the ban store's counts: a day counted again from it keeps what is stored."""
        self.db.execute("INSERT INTO crawler_trap_daily (day, outcome, network, visits) VALUES "
                        "(%s, 'banned', 'ipv4', 40), (%s, 'named-bot', 'ipv6', 3)", (DAY, DAY))
        stored = lambda: self.stored("SELECT outcome, visits FROM crawler_trap_daily WHERE day = %s ORDER BY 1", (DAY,))
        self.loader("crawler_trap_daily", f"day,outcome,network,visits\n{DAY},banned,ipv4,5\n")(with_guard=True)
        self.assertEqual(stored(), [{"outcome": "banned", "visits": 40}, {"outcome": "named-bot", "visits": 3}])
        more = f"day,outcome,network,visits\n{DAY},banned,ipv4,41\n{DAY},browser,ipv4,2\n{DAY},named-bot,ipv6,3\n"
        self.loader("crawler_trap_daily", more)(with_guard=True)
        self.assertEqual(stored(), [{"outcome": "banned", "visits": 41}, {"outcome": "browser", "visits": 2},
                                    {"outcome": "named-bot", "visits": 3}])
        self.loader("crawler_trap_daily", f"day,outcome,network,visits\n{DAY},banned,ipv4,5\n")(with_guard=False)
        self.assertEqual(stored(), [{"outcome": "banned", "visits": 5}])


class CommandTests(unittest.TestCase):
    def test_run_and_backfill_roll_each_day_in_its_own_transaction(self):
        opened = []

        def connect():
            connection = Recording()
            opened.append(connection)
            return connection

        with mock.patch.object(rollups, "held_days", return_value=[DAY, DAY + timedelta(days=1)]), \
                mock.patch.object(rollups, "roll_day", return_value={"replaced": True}) as roll:
            rollups.backfill(connect)
        self.assertEqual(roll.call_count, 2 * len(rollups.ROLLUPS))
        self.assertEqual(sum("-- rollups:lock" in connection.markers for connection in opened), roll.call_count)

    def test_the_cli_names_backfill_run_and_force(self):
        help_text = subprocess.run([sys.executable, "-m", "area_api.rollups", "--help"], capture_output=True,
                                   text=True, cwd=ROOT / "api", check=True).stdout
        for word in ("backfill", "run"):
            self.assertIn(word, help_text)
        run_help = subprocess.run([sys.executable, "-m", "area_api.rollups", "run", "--help"], capture_output=True,
                                  text=True, cwd=ROOT / "api", check=True).stdout
        self.assertIn("--force", run_help)


if __name__ == "__main__":
    unittest.main()
