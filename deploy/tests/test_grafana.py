"""The internal analytics UI: dashboards built from the generator, read-only access to the usage
tables only, and Grafana reachable on the host's loopback alone."""
import importlib.util
import json
import re
import unittest
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("grafana_dashboards", DEPLOY / "tools" / "grafana_dashboards.py")
grafana_dashboards = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(grafana_dashboards)
USAGE_TABLES = {"product_event", "profile_analytics_event", "mcp_feedback", "mcp_call_note", "site_feedback"}
# Their anonymous daily counts, kept for good (migration 150, api/area_api/rollups.py).
ROLLUP_TABLES = {"usage_daily", "mcp_call_daily", "feedback_daily"}
# Public place names, granted by migration 052 so areas show by name; crawler counts (145) and the crawler trap's
# (152) hold no traffic column.
READABLE_TABLES = USAGE_TABLES | ROLLUP_TABLES | {"area_label", "crawler_daily", "crawler_trap_daily", "traffic_hourly"}


class DashboardTests(unittest.TestCase):
    def test_the_json_files_match_the_generator(self):
        self.assertEqual(grafana_dashboards.main(["--check"]), 0)

    def test_every_panel_reads_only_the_usage_tables_through_the_provisioned_source(self):
        source = (DEPLOY / "grafana" / "provisioning" / "datasources" / "close-knit.yaml").read_text()
        uid = re.search(r"uid: (\S+)", source).group(1)
        for name, text in grafana_dashboards.rendered().items():
            for panel in json.loads(text)["panels"]:
                if panel["type"] == "row":
                    continue
                with self.subTest(dashboard=name, panel=panel["title"]):
                    self.assertEqual(panel["datasource"]["uid"], uid)
                    sql = panel["targets"][0]["rawSql"].replace("extract(epoch FROM", "extract(epoch of")
                    tables = set(re.findall(r"\b(?:FROM|JOIN)\s+([a-z_]+)", sql))
                    ctes = set(re.findall(r"\b([a-z_]+) AS \(", sql))
                    self.assertTrue(tables - ctes, sql)
                    self.assertLessEqual(tables - ctes, READABLE_TABLES)


    def test_the_feedback_dashboard_reads_site_feedback_in_the_chosen_period(self):
        board = json.loads(grafana_dashboards.rendered()["feedback.json"])
        self.assertEqual(board["uid"], "close-knit-feedback")
        panels = [panel for panel in board["panels"] if panel["type"] != "row"]
        titles = {panel["title"] for panel in panels}
        for title in ("Average rating", "Area cards: share of thumbs up", "Shortlist: share of thumbs up by week",
                      "Top reasons", "Areas with the most thumbs down", "Latest comments"):
            self.assertIn(title, titles)
        for panel in panels:
            with self.subTest(panel=panel["title"]):
                sql = panel["targets"][0]["rawSql"]
                self.assertIn("site_feedback", sql)
                self.assertIn("$__timeFilter(created_at)", sql)

    def test_the_controls_row_reads_live_clicks_and_panels_by_default(self):
        board = json.loads(grafana_dashboards.rendered()["content.json"])
        self.assertEqual(board["templating"]["list"][0]["current"]["value"], ["live"])
        panels = {panel["title"]: panel for panel in board["panels"] if panel["type"] != "row"}
        for title, event in (("Clicks per control", "ui_click"), ("Choices inside a control", "ui_click"),
                             ("Panels opened vs used", "panel_close"), ("Controls with no clicks", "ui_click")):
            with self.subTest(panel=title):
                sql = panels[title]["targets"][0]["rawSql"]
                self.assertIn(f"name = '{event}'", sql)
                self.assertIn("$__timeFilter(occurred_at)", sql)
                self.assertEqual(sql.count("FROM product_event"), sql.count("coalesce(props->>'traffic', 'live') IN ($traffic)"))

    def test_opened_vs_used_counts_visits_and_leaves_out_panels_nobody_opened_by_hand(self):
        board = json.loads(grafana_dashboards.rendered()["content.json"])
        sql = next(panel for panel in board["panels"] if panel["title"] == "Panels opened vs used")["targets"][0]["rawSql"]
        self.assertIn("bool_or((props->>'used')::boolean)", sql)
        self.assertIn("GROUP BY session_id, props->>'panel'", sql)
        self.assertIn("props->>'from' <> 'auto'", sql)

    def test_controls_with_no_clicks_lists_the_whole_catalogue_with_who_could_have_clicked(self):
        catalogue = json.loads((DEPLOY.parent / "api" / "area_api" / "ui_controls.json").read_text())
        board = json.loads(grafana_dashboards.rendered()["content.json"])
        sql = next(panel for panel in board["panels"] if panel["title"] == "Controls with no clicks")["targets"][0]["rawSql"]
        for control in catalogue:
            self.assertIn(f"('{control}', '{control.split('.')[0]}')", sql)
        self.assertIn("name = 'panel_open'", sql)
        self.assertIn("name = 'page_view'", sql)

    def test_the_agents_board_counts_errors_followed_by_a_success(self):
        board = json.loads(grafana_dashboards.rendered()["agents.json"])
        panel = next(panel for panel in board["panels"] if panel["title"] == "Errors followed by a success")
        sql = panel["targets"][0]["rawSql"]
        self.assertIn("PARTITION BY session_id, props->>'tool'", sql)
        self.assertIn("IN ($traffic)", sql)
        self.assertIn("$__timeFilter(occurred_at)", sql)

    def test_the_geo_row_has_six_panels_on_live_traffic_by_default(self):
        board = json.loads(grafana_dashboards.rendered()["agents.json"])
        panels = board["panels"]
        start = next(index for index, panel in enumerate(panels) if panel["title"].startswith("GEO"))
        geo = panels[start + 1:]
        self.assertEqual(len(geo), 6)
        self.assertEqual(board["templating"]["list"][0]["current"]["value"], ["live"])
        sql = " ".join(panel["targets"][0]["rawSql"] for panel in geo)
        for needed in ("mcp_connect", "source_group' = 'ai'", "crawler_daily", "props->>'source' = 'mcp'"):
            self.assertIn(needed, sql)
        self.assert_no_overlap(panels)

    def test_long_range_panels_read_the_anonymous_daily_counts_on_live_traffic(self):
        boards = {name: json.loads(text) for name, text in grafana_dashboards.rendered().items()}

        def sql(board, title):
            return next(p["targets"][0]["rawSql"] for p in boards[board]["panels"] if p["title"] == title)

        for board, title, table in (("product.json", "Active people and sessions per day", "usage_daily"),
                                    ("agents.json", "Tool calls per day", "usage_daily"),
                                    ("agents.json", "Ratings by tool", "mcp_call_daily"),
                                    ("agents.json", "Visits from AI per day", "usage_daily")):
            with self.subTest(board=board, panel=title):
                text = sql(board, title)
                self.assertIn(f"FROM {table} WHERE traffic IN ($traffic) AND ", text)
                self.assertIn("$__timeFilter(day)", text)
                self.assertNotRegex(text, r"FROM (product_event|mcp_call_note)\b")
        for board in ("product.json", "agents.json"):
            panels = boards[board]["panels"]
            start = next(i for i, p in enumerate(panels) if p["type"] == "row" and p["title"].startswith("Since launch"))
            end = next((i for i, p in enumerate(panels) if i > start and p["type"] == "row"), len(panels))
            self.assertGreaterEqual(end - start - 1, 3)
            for panel in panels[start + 1:end]:
                with self.subTest(board=board, panel=panel["title"]):
                    text = panel["targets"][0]["rawSql"]
                    tables = set(re.findall(r"\bFROM\s+([a-z_]+)", text))
                    self.assertLessEqual(tables, ROLLUP_TABLES)
                    self.assertNotIn("$__timeFilter", text)  # since launch, whatever the time picker says
                    self.assertIn("IN ($traffic)", text)
            self.assert_no_overlap(panels)

    def assert_no_overlap(self, panels):
        # Panels sit side by side or below each other, never on top of one another.
        boxes = [panel["gridPos"] for panel in panels]
        for index, a in enumerate(boxes):
            for b in boxes[index + 1:]:
                overlap = (a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"]
                           and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"])
                self.assertFalse(overlap, (a, b))

    def test_the_content_board_names_every_page_people_open_but_keeps_homes_as_templates(self):
        board = json.loads(grafana_dashboards.rendered()["content.json"])
        panel = next(panel for panel in board["panels"] if panel["title"] == "Pages people open")
        sql = panel["targets"][0]["rawSql"]
        for needed in ("name = 'page_view'", "area_label", "(lad|msoa|lsoa)", "<> '/'", "IN ($traffic)"):
            self.assertIn(needed, sql)
        self.assert_no_overlap(board["panels"])

    def test_the_traffic_board_opens_on_health_by_group(self):
        board = json.loads(grafana_dashboards.rendered()["traffic.json"])
        self.assertEqual(board["panels"][0]["title"].split(":")[0], "Health")
        health = {panel["title"]: panel["targets"][0]["rawSql"] for panel in board["panels"][1:6]}
        self.assertEqual(list(health), ["Requests per hour by group", "p95 response time by group",
                                        "Success rate by group, every 3 hours", "Page cache hit rate by group, every 3 hours",
                                        "What is failing"])
        self.assertIn("sum(cache_hits)", health["Page cache hit rate by group, every 3 hours"])
        self.assertIn("target NOT IN ('mcp'", health["Page cache hit rate by group, every 3 hours"], "those never pass nginx")
        for sql in health.values():
            self.assertIn("FROM traffic_hourly WHERE $__timeFilter(hour)", sql)
        rate = health["Success rate by group, every 3 hours"]
        self.assertIn("$__timeGroup(hour, '3h') AS time", rate)
        chart = next(panel for panel in board["panels"] if panel["title"] == "Success rate by group, every 3 hours")
        self.assertEqual(chart["type"], "timeseries")
        self.assertEqual(chart["gridPos"]["w"], 12)
        self.assertEqual((chart["fieldConfig"]["defaults"]["min"], chart["fieldConfig"]["defaults"]["max"]), (0, 1))
        self.assertIn("sum(ok)::float / nullif(sum(ok + failed + refused), 0)", rate)
        self.assertIn("audience <> 'bad-bots'", rate, "a refusal is the block working, not a failure")
        self.assertIn("target NOT IN", health["p95 response time by group"], "pages, API and MCP, not assets")
        failing = health["What is failing"]
        for needed in ("shells", "refused", "not_found", "ORDER BY audience = 'bad-bots'"):
            self.assertIn(needed, failing)
        self.assertEqual(board["panels"][6]["title"].split(":")[0], "Bad bots")
        sections = {panel["title"]: panel["targets"][0]["rawSql"] for panel in board["panels"][7:10]}
        self.assertEqual(list(sections), ["Bad bots: requests per hour by section", "Bad bots: success rate by section, every 3 hours",
                                          "Bad bots by section"])
        for sql in sections.values():
            self.assertIn("audience = 'bad-bots'", sql)
            self.assertIn("section", sql)
        self.assertIn("$__timeGroup(hour, '3h') AS time", sections["Bad bots: success rate by section, every 3 hours"])
        self.assertEqual(board["panels"][10]["gridPos"]["y"], 44, "the rows below moved down")

    def test_the_traffic_board_has_a_row_per_category_with_series_tops_and_details(self):
        board = json.loads(grafana_dashboards.rendered()["traffic.json"])
        self.assertEqual((board["uid"], board["title"]), ("close-knit-traffic", "Close Knit · Traffic and bots"))
        self.assertEqual(board["templating"]["list"][0]["current"]["value"], ["live"])
        rows: dict[str, list] = {}
        for panel in board["panels"]:
            if panel["type"] == "row":
                rows[panel["title"].split(":")[0]] = []
            elif rows:
                rows[list(rows)[-1]].append(panel)
        for title in ("Bans", "AI training bots", "SEO bots", "Search bots", "Useful traffic", "Live users"):
            with self.subTest(row=title):
                self.assertIn(title, rows)
                types = [panel["type"] for panel in rows[title]]
                self.assertIn("timeseries", types)
                self.assertIn("table", types)
        sql = {title: " ".join(panel["targets"][0]["rawSql"] for panel in panels) for title, panels in rows.items()}
        for title, kinds in (("AI training bots", "kind IN ('training')"), ("SEO bots", "kind IN ('seo')"),
                             ("Search bots", "kind IN ('search', 'ai-search')"), ("Useful traffic", "kind IN ('assistant')")):
            with self.subTest(row=title):
                for needed in (kinds, "sum(bytes)", "sum(shells)", "status_class", "target", "GROUP BY 1, 2"):
                    self.assertIn(needed, sql[title])
        # A good bot getting 503s means the limiter hurts indexing: its 2xx, 5xx and 503 shares by day.
        self.assertIn("sum(unavailable)", sql["Search bots"])
        self.assertIn("percentunit", json.dumps(rows["Search bots"]))
        for needed in ("target = 'trap'", "sum(forbidden)", "kind IN ('training', 'seo')"):
            self.assertIn(needed, sql["Bans"])
        # Why each trap visit was or was not banned, counted by the API (migration 152).
        for needed in ("FROM crawler_trap_daily", "outcome", "network", "outcome = 'banned'"):
            self.assertIn(needed, sql["Bans"])
        for needed in ("mcp_connect", "tool_call", "source_group' = 'ai'"):
            self.assertIn(needed, sql["Useful traffic"])
        self.assertIn("channel = 'web'", sql["Live users"])
        self.assertIn("IN ($traffic)", sql["Live users"])
        self.assert_no_overlap(board["panels"])


class AccessTests(unittest.TestCase):
    def test_the_role_is_read_only_and_granted_the_usage_tables_only(self):
        sql = (DEPLOY / "migrations" / "050-analytics-reader.sql").read_text()
        # Later production-only tables grant the role in their own migration (053 site_feedback, 130 mcp_call_note,
        # 145 crawler_daily, 150 the daily counts, 152 crawler_trap_daily, 154 traffic_hourly).
        later = "".join((DEPLOY / "migrations" / name).read_text()
                        for name in ("053-site-feedback.sql", "130-mcp-call-note.sql", "145-geo-analytics.sql",
                                     "150-permanent-rollups.sql", "152-crawler-trap-daily.sql",
                                     "154-traffic-hourly.sql"))
        grants = re.findall(r"GRANT SELECT ON ([^;]+) TO close_knit_analytics", sql + later)
        self.assertEqual({table.strip() for grant in grants for table in grant.split(",")},
                         USAGE_TABLES | ROLLUP_TABLES | {"crawler_daily", "crawler_trap_daily", "traffic_hourly"})
        self.assertIn("default_transaction_read_only = on", sql)
        self.assertNotRegex(sql + later, r"GRANT (ALL|INSERT|UPDATE|DELETE)")

    def test_grafana_is_opt_in_on_loopback_with_its_own_login(self):
        prod = (DEPLOY / "docker-compose.prod.yml").read_text()
        block = prod.split("  grafana:\n", 1)[1].split("\nvolumes:", 1)[0]
        self.assertIn('ports: ["127.0.0.1:3300:3000"]', block)
        self.assertIn('profiles: ["analytics"]', block)
        for setting in ("GF_AUTH_ANONYMOUS_ENABLED: \"false\"", "GF_USERS_ALLOW_SIGN_UP: \"false\"",
                        "GF_SNAPSHOTS_EXTERNAL_ENABLED: \"false\"", "GF_PUBLIC_DASHBOARDS_ENABLED: \"false\"",
                        "GF_ANALYTICS_REPORTING_ENABLED: \"false\""):
            self.assertIn(setting, block)
        # The auth proxy (a private site's login) stays off unless deploy/.env turns it on.
        self.assertIn("GF_AUTH_PROXY_ENABLED: ${CLOSE_KNIT_GRAFANA_PROXY_AUTH:-false}", block)
        # Grafana's default admin password must never be the one in use.
        self.assertIn("-ge 16", block)
        self.assertNotIn("/grafana", (DEPLOY / "Caddyfile").read_text())


if __name__ == "__main__":
    unittest.main()
