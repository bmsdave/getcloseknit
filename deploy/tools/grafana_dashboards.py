#!/usr/bin/env python3
"""Build the analytics UI's dashboards (deploy/grafana/dashboards/*.json) from the queries here.

  python3 deploy/tools/grafana_dashboards.py          rewrite the JSON files
  python3 deploy/tools/grafana_dashboards.py --check  fail if they are out of date (tests run this)

Metric definitions: docs/product-analytics.md. "People" are distinct anonymous browser ids on the
web; click-outs and the north star also count MCP conversations (a session tag) as people.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "grafana" / "dashboards"
# Every control the site names (api/area_api/ui_controls.json), so one nobody pressed still has a row.
UI_CONTROLS = Path(__file__).resolve().parents[2] / "api" / "area_api" / "ui_controls.json"
DS = {"type": "grafana-postgresql-datasource", "uid": "close-knit-analytics"}
PERSON = "coalesce(visitor_id::text, session_id)"
ACTED = "name IN ('portal_click', 'watch_open', 'brief_share')"
# Every usage query reads only the traffic ticked in the dashboard's Traffic box (default: live people).
# area_api.usage.traffic sets it: live, team (our own checks and visits) or tech (scanners, scripts).
USAGE_TABLES = ("product_event", "mcp_call_note", "mcp_feedback", "profile_analytics_event", "site_feedback",
                "usage_daily", "mcp_call_daily", "feedback_daily")
LIVE = {table: "traffic IN ($traffic)" for table in USAGE_TABLES} | {"product_event": "coalesce(props->>'traffic', 'live') IN ($traffic)"}
FILTERED = re.compile(rf"FROM ({'|'.join(USAGE_TABLES)})((?: LEFT JOIN area_label l ON l\.geography_id = props->>'area'|, unnest\(tags\) AS reason)?) WHERE ")
TRAFFIC_VARIABLE = {
    "name": "traffic", "label": "Traffic", "type": "custom", "multi": True, "includeAll": False,
    "description": "Live = people and their assistants; Team = our own checks and visits; Tech = scanners and scripts.",
    "query": "Live : live, Team : team, Tech : tech",
    "current": {"text": ["Live"], "value": ["live"]},
    "options": [{"text": text, "value": value, "selected": value == "live"}
                for text, value in (("Live", "live"), ("Team", "team"), ("Tech", "tech"))],
}


def live_only(sql: str) -> str:
    """The query with its usage tables narrowed to the ticked traffic; a table read without WHERE fails here."""
    sql = FILTERED.sub(lambda m: f"FROM {m.group(1)}{m.group(2)} WHERE {LIVE[m.group(1)]} AND ", sql)
    unfiltered = len(re.findall(rf"FROM (?:{'|'.join(USAGE_TABLES)})\b", sql)) - sql.count("IN ($traffic)")
    assert unfiltered == 0, f"usage table read without the traffic filter: {sql}"
    return sql


def target(sql: str, fmt: str = "table") -> dict:
    return {"refId": "A", "datasource": DS, "editorMode": "code", "rawQuery": True, "format": fmt,
            "rawSql": live_only(" ".join(sql.split()))}


def panel(kind: str, title: str, sql: str, x: int, y: int, w: int, h: int, *, fmt: str = "table",
          description: str = "", unit: str | None = None, options: dict | None = None,
          overrides: list | None = None, minimum: float | None = None) -> dict:
    defaults: dict = {}
    if unit:
        defaults["unit"] = unit
    if minimum is not None:
        defaults["min"] = minimum
    return {"type": kind, "title": title, "description": description, "datasource": DS,
            "gridPos": {"x": x, "y": y, "w": w, "h": h}, "targets": [target(sql, fmt)],
            "fieldConfig": {"defaults": defaults, "overrides": overrides or []}, "options": options or {}}


def stat(title: str, sql: str, x: int, y: int, description: str, unit: str | None = None, w: int = 4) -> dict:
    return panel("stat", title, sql, x, y, w, 4, description=description, unit=unit, options={
        "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
        "colorMode": "none", "graphMode": "none", "textMode": "value"})


def series(title: str, sql: str, x: int, y: int, w: int, description: str, unit: str | None = None,
           bars: bool = False) -> dict:
    p = panel("timeseries", title, sql, x, y, w, 8, fmt="time_series", description=description, unit=unit,
              options={"legend": {"displayMode": "list", "placement": "bottom"}, "tooltip": {"mode": "multi"}})
    p["fieldConfig"]["defaults"]["custom"] = {"drawStyle": "bars" if bars else "line", "fillOpacity": 30 if bars else 10,
                                              "lineWidth": 2, "pointSize": 5, "showPoints": "auto"}
    return p


def table(title: str, sql: str, x: int, y: int, w: int, h: int, description: str) -> dict:
    return panel("table", title, sql, x, y, w, h, description=description,
                 options={"showHeader": True, "cellHeight": "sm"})


def bars(title: str, sql: str, x: int, y: int, w: int, h: int, description: str) -> dict:
    # Bars start at zero: the default (the smallest value) would draw the smallest step empty.
    p = panel("bargauge", title, sql, x, y, w, h, description=description, minimum=0, options={
        "orientation": "horizontal", "displayMode": "basic", "showUnfilled": True, "valueMode": "text",
        "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": True}})
    # One calm colour: a count is not good or bad (Grafana's default thresholds turn bars red at 80).
    p["fieldConfig"]["defaults"]["color"] = {"mode": "fixed", "fixedColor": "blue"}
    return p


def row(title: str, y: int) -> dict:
    return {"type": "row", "title": title, "collapsed": False, "gridPos": {"x": 0, "y": y, "w": 24, "h": 1}, "panels": []}


def dashboard(uid: str, title: str, description: str, panels: list[dict], time_from: str) -> dict:
    for index, item in enumerate(panels, 1):
        item["id"] = index
    filtered = any("$traffic" in t["rawSql"] for item in panels for t in item.get("targets", []))
    return {"uid": uid, "title": title, "description": description, "tags": ["close-knit"], "editable": False,
            "timezone": "browser", "schemaVersion": 41, "version": 1, "refresh": "",
            "time": {"from": time_from, "to": "now"}, "templating": {"list": [TRAFFIC_VARIABLE] if filtered else []}, "annotations": {"list": []},
            "links": [{"type": "dashboards", "tags": ["close-knit"], "asDropdown": False, "title": "Dashboards"}],
            "panels": panels}


WEB = "channel = 'web'"
# The anonymous daily counts (migration 150, api/area_api/rollups.py) outlive the raw rows: long-range panels read
# them, so they keep working past the raw retention. Distinct counts (people, visits, conversations) are per day.
DAILY = "FROM usage_daily WHERE"
SINCE_LAUNCH = "Since launch, whatever the time picker says: anonymous daily counts kept for good."


def since_launch_usage(y: int) -> list[dict]:
    """The site since launch, from usage_daily and feedback_daily (no time filter)."""
    event = "slice = 'event' AND name ="
    return [
        row("Since launch: anonymous daily counts, kept for good", y),
        stat("Page views", f"SELECT sum(events) {DAILY} {event} 'page_view'", 0, y + 1, SINCE_LAUNCH),
        stat("Visits", f"SELECT sum(sessions) {DAILY} slice = 'all' AND {WEB}", 4, y + 1,
             SINCE_LAUNCH + " A visit is counted on each day it spans."),
        stat("Click-outs", f"SELECT sum(events) {DAILY} {event} 'portal_click'", 8, y + 1,
             SINCE_LAUNCH + " Portal links followed, site and Claude."),
        stat("Tool calls", f"SELECT sum(events) {DAILY} {event} 'tool_call' AND {MCP}", 12, y + 1,
             SINCE_LAUNCH + " MCP and /api/v2/tools."),
        stat("Reviews", "SELECT sum(items) FROM feedback_daily WHERE channel = 'web' AND kind = 'review'", 16, y + 1,
             SINCE_LAUNCH),
        stat("Average rating", """SELECT round(sum(rating * items)::numeric / nullif(sum(items), 0), 2)
             FROM feedback_daily WHERE channel = 'web' AND kind = 'review'""", 20, y + 1, SINCE_LAUNCH + " 1-5 stars."),
        table("Per month since launch", f"""SELECT to_char(day, 'YYYY-MM') AS month,
              sum(visitors) FILTER (WHERE slice = 'all' AND {WEB}) AS "people (summed per day)",
              sum(sessions) FILTER (WHERE slice = 'all' AND {WEB}) AS visits,
              sum(events) FILTER (WHERE {event} 'page_view') AS "page views",
              sum(events) FILTER (WHERE {event} 'portal_click') AS "click-outs",
              sum(events) FILTER (WHERE {event} 'tool_call' AND {MCP}) AS "tool calls",
              sum(sessions) FILTER (WHERE {event} 'tool_call' AND channel = 'mcp') AS "conversations (summed per day)"
              {DAILY} slice IN ('all', 'event') GROUP BY 1 ORDER BY 1 DESC""",
              0, y + 5, 16, 9, SINCE_LAUNCH + " People and conversations are distinct per day, then summed: someone "
              "back on three days counts three times."),
        table("Countries since launch", f"""SELECT country, sum(visitors) AS "people (summed per day)",
              sum(events) AS "page views" {DAILY} slice = 'country' GROUP BY 1 ORDER BY 2 DESC LIMIT 30""",
              16, y + 5, 8, 9, SINCE_LAUNCH + " other = countries fewer than 3 people came from on a day."),
    ]


def product() -> dict:
    p = [
        row("Now", 0),
        stat("People today", f"SELECT count(DISTINCT visitor_id) FROM product_event WHERE {WEB} AND occurred_at >= now() - interval '1 day'",
             0, 1, "People (anonymous browser ids) with any web event in the last 24 hours."),
        stat("People, 7 days", f"SELECT count(DISTINCT visitor_id) FROM product_event WHERE {WEB} AND occurred_at >= now() - interval '7 days'",
             4, 1, "WAU: people in the last 7 days."),
        stat("People, 30 days", f"SELECT count(DISTINCT visitor_id) FROM product_event WHERE {WEB} AND occurred_at >= now() - interval '30 days'",
             8, 1, "MAU: people in the last 30 days."),
        stat("DAU ÷ MAU", f"""SELECT count(DISTINCT visitor_id) FILTER (WHERE occurred_at >= now() - interval '1 day')::float
             / nullif(count(DISTINCT visitor_id), 0) FROM product_event WHERE {WEB} AND occurred_at >= now() - interval '30 days'""",
             12, 1, "DAU ÷ MAU.", unit="percentunit"),
        stat("Acted ★, 7 days", f"SELECT count(DISTINCT {PERSON}) FROM product_event WHERE {ACTED} AND occurred_at >= now() - interval '7 days'",
             16, 1, "North star: people or MCP conversations that followed a portal link, opened the listing watch or shared a brief."),
        stat("Clicked out, 7 days", f"SELECT count(DISTINCT {PERSON}) FROM product_event WHERE name = 'portal_click' AND occurred_at >= now() - interval '7 days'",
             20, 1, "People or MCP conversations who followed at least one portal link (site and Claude)."),
        row("Use over time (the time picker applies from here)", 5),
        series("Active people and sessions per day", f"""SELECT day::timestamptz AS time, sum(visitors) AS "people",
               sum(sessions) AS "sessions" {DAILY} slice = 'all' AND {WEB} AND $__timeFilter(day) GROUP BY 1 ORDER BY 1""",
               0, 6, 12, "Distinct anonymous ids and visits (a visit ends after 30 idle minutes) per UTC day, from the "
               "daily counts kept for good: any range back to launch."),
        series("Acted ★ per week", f"""SELECT $__timeGroupAlias(occurred_at, 7d), count(DISTINCT {PERSON}) FILTER (WHERE channel = 'web') AS "site",
               count(DISTINCT {PERSON}) FILTER (WHERE channel <> 'web') AS "Claude / agents"
               FROM product_event WHERE {ACTED} AND $__timeFilter(occurred_at) GROUP BY 1 ORDER BY 1""",
               12, 6, 12, "North star by week: people (site) and conversations (Claude) that acted.", bars=True),
        bars("Funnel: people in the chosen period", f"""WITH people AS (
               SELECT visitor_id, bool_or(name = 'page_view') AS visited, bool_or(name IN ('search', 'match_run')) AS searched,
                      bool_or(name = 'area_open' OR (name = 'page_view' AND props->>'path' ~ '^/(area|property|postcode)/')) AS found,
                      bool_or(name = 'portal_click') AS clicked_out, bool_or({ACTED}) AS acted
               FROM product_event WHERE {WEB} AND visitor_id IS NOT NULL AND $__timeFilter(occurred_at) GROUP BY 1)
             SELECT '1 visited' AS step, count(*) FILTER (WHERE visited) AS people FROM people
             UNION ALL SELECT '2 searched', count(*) FILTER (WHERE searched) FROM people
             UNION ALL SELECT '3 found an area or home', count(*) FILTER (WHERE found) FROM people
             UNION ALL SELECT '4 clicked out to a portal', count(*) FILTER (WHERE clicked_out) FROM people
             UNION ALL SELECT '5 acted ★', count(*) FILTER (WHERE acted) FROM people ORDER BY 1""",
             0, 14, 12, 8, "Happy path: visit → search → find → portal. Each step counts people who did it at least once."),
        series("Engaged time per visit (median, minutes)", """SELECT $__timeGroupAlias(day, 1d), percentile_cont(0.5) WITHIN GROUP (ORDER BY seconds) / 60 AS "median",
               percentile_cont(0.9) WITHIN GROUP (ORDER BY seconds) / 60 AS "p90"
               FROM (SELECT session_id, min(occurred_at) AS day, sum((props->>'seconds')::numeric) AS seconds FROM product_event
                     WHERE name = 'engagement' AND $__timeFilter(occurred_at) GROUP BY 1) visits GROUP BY 1 ORDER BY 1""",
               12, 14, 12, "Seconds with the tab visible and the reader active in the last 30 s, summed per visit.", unit="m"),
        row("Click-outs to the portals", 22),
        table("By portal and channel", """SELECT channel, props->>'portal' AS portal, props->>'kind' AS kind, props->>'from' AS "from",
              count(DISTINCT coalesce(visitor_id::text, session_id, id::text)) AS people, count(*) AS clicks
              FROM product_event WHERE name = 'portal_click' AND $__timeFilter(occurred_at) GROUP BY 1, 2, 3, 4 ORDER BY people DESC""",
              0, 23, 12, 8, "listings = homes for sale or to rent; sold = Rightmove sold prices (research, not intent)."),
        table("Areas people clicked out from", """SELECT coalesce(props->>'area', '-') AS area, props->>'outcode' AS district,
              count(DISTINCT coalesce(visitor_id::text, session_id)) AS people, count(*) AS clicks
              FROM product_event WHERE name = 'portal_click' AND $__timeFilter(occurred_at) GROUP BY 1, 2 ORDER BY people DESC LIMIT 20""",
              12, 23, 12, 8, "Area ids are LSOAs (open /area/lsoa/<code> on the site)."),
        row("Retention and sources", 31),
        table("Weekly retention (share of each week's new people back later)", f"""WITH firsts AS (
              SELECT visitor_id, date_trunc('week', min(occurred_at)) AS cohort FROM product_event
              WHERE {WEB} AND visitor_id IS NOT NULL GROUP BY 1),
            weeks AS (SELECT DISTINCT visitor_id, date_trunc('week', occurred_at) AS week FROM product_event
              WHERE {WEB} AND visitor_id IS NOT NULL)
            SELECT f.cohort::date AS "week of", count(DISTINCT f.visitor_id) AS "new people",
              round(100.0 * count(DISTINCT w.visitor_id) FILTER (WHERE w.week = f.cohort + interval '1 week') / count(DISTINCT f.visitor_id)) AS "week 1 %",
              round(100.0 * count(DISTINCT w.visitor_id) FILTER (WHERE w.week = f.cohort + interval '2 weeks') / count(DISTINCT f.visitor_id)) AS "week 2 %",
              round(100.0 * count(DISTINCT w.visitor_id) FILTER (WHERE w.week = f.cohort + interval '4 weeks') / count(DISTINCT f.visitor_id)) AS "week 4 %"
            FROM firsts f JOIN weeks w USING (visitor_id) WHERE f.cohort >= now() - interval '12 weeks' GROUP BY 1 ORDER BY 1 DESC""",
              0, 32, 12, 8, "A home search lasts weeks to months: someone who clicked out and left may be a success, not churn."),
        bars("Where people come from", """SELECT coalesce(props->>'source', 'direct') AS source, count(DISTINCT visitor_id) AS people
             FROM product_event WHERE name = 'page_view' AND (props->>'landing' = 'true' OR props ? 'source')
             AND $__timeFilter(occurred_at) GROUP BY 1 ORDER BY people DESC LIMIT 10""",
             12, 32, 6, 8, "First page of a visit: invite, a utm_source, the referring site's name, or direct (none of them)."),
        bars("Devices", f"""SELECT coalesce(device, 'unknown') AS device, count(DISTINCT visitor_id) AS people FROM product_event
             WHERE {WEB} AND $__timeFilter(occurred_at) GROUP BY 1 ORDER BY people DESC""",
             18, 32, 6, 8, "By screen width: mobile < 640 px, tablet < 1024 px."),
        row("Where people visit from", 40),
        countries("Countries (from the IP address)", f"""SELECT props->>'country' AS country, count(DISTINCT {PERSON}) AS people
                  FROM product_event WHERE name = 'page_view' AND props ? 'country' AND $__timeFilter(occurred_at)
                  GROUP BY 1 ORDER BY people DESC""",
                  0, 41, 16, 10, COUNTRY_NOTE),
        table("People by country", f"""SELECT coalesce(props->>'country', 'unknown') AS country, count(DISTINCT {PERSON}) AS people,
              count(*) AS "page views" FROM product_event WHERE name = 'page_view' AND $__timeFilter(occurred_at)
              GROUP BY 1 ORDER BY people DESC LIMIT 30""",
              16, 41, 8, 10, "unknown: before CLOSE_KNIT_VISITOR_COUNTRY was on, or a range DB-IP does not place."),
        uk_regions("UK regions (from the IP address)", f"""SELECT r.region, r.lat, r.lng, count(DISTINCT e.person) AS people
                   FROM (VALUES {UK_REGION_VALUES}) AS r(region, lat, lng)
                   JOIN (SELECT props->>'region' AS region, {PERSON} AS person FROM product_event
                         WHERE name = 'page_view' AND props->>'country' = 'GB' AND $__timeFilter(occurred_at)) e USING (region)
                   GROUP BY 1, 2, 3 ORDER BY people DESC""",
                   0, 51, 16, 10, COUNTRY_NOTE + " The region comes from DB-IP's IP to City Lite: an IP address often "
                   "places a phone or a VPN at its network's hub, so London reads high."),
        table("People by UK region", f"""SELECT coalesce(props->>'region', 'unknown') AS region, count(DISTINCT {PERSON}) AS people,
              count(*) AS "page views" FROM product_event WHERE name = 'page_view' AND props->>'country' = 'GB'
              AND $__timeFilter(occurred_at) GROUP BY 1 ORDER BY people DESC""",
              16, 51, 8, 10, "UK page views only. unknown: before regions were looked up, or a range DB-IP does not place."),
        row("What people look for", 61),
        table("Searches that found nothing", """SELECT props->>'query' AS query, count(*) AS times FROM product_event
              WHERE name = 'search_empty' AND $__timeFilter(occurred_at) GROUP BY 1 ORDER BY times DESC LIMIT 20""",
              0, 62, 8, 9, "Words as typed; a postcode keeps its district; anything else with digits is not kept."),
        table("Search quality", f"""SELECT count(*) FILTER (WHERE name = 'search') AS "results chosen",
              count(*) FILTER (WHERE name = 'search_empty') AS "searches with nothing",
              count(*) FILTER (WHERE name = 'match_run') AS "area matches",
              count(*) FILTER (WHERE name = 'match_run' AND (props->>'results')::int = 0) AS "matches with no area"
              FROM product_event WHERE {WEB} AND $__timeFilter(occurred_at)""",
              8, 62, 8, 4, "Zero-result rates show where search or matching lets people down."),
        table("Searches by kind", """SELECT props->>'kind' AS kind, count(*) AS chosen FROM product_event
              WHERE name = 'search' AND $__timeFilter(occurred_at) GROUP BY 1 ORDER BY chosen DESC""",
              8, 66, 8, 5, "What people pick from the search box: a home, a postcode page, an area level."),
        table("Searches people opted to share (budget bands)", """SELECT market, budget_band AS "budget up to", bedrooms, count(*) AS searches
              FROM profile_analytics_event WHERE $__timeFilter(created_at) GROUP BY 1, 2, 3 ORDER BY searches DESC LIMIT 20""",
              16, 62, 8, 9, "Only from people who ticked 'Share redacted usage data' under Your search."),
        row("Errors", 71),
        table("Pages that failed to load", """SELECT props->>'path' AS path, props->>'digest' AS digest, count(*) AS times,
              max(occurred_at) AS "last" FROM product_event WHERE name = 'client_error' AND $__timeFilter(occurred_at)
              GROUP BY 1, 2 ORDER BY times DESC LIMIT 20""",
              0, 72, 24, 6, "The digest matches the server's log line for the same failure."),
        *since_launch_usage(78),
    ]
    return dashboard("close-knit-product", "Close Knit · Product",
                     "How the site is used, never who uses it (docs/product-analytics.md).", p, "now-30d")


MCP = "channel IN ('mcp', 'api')"


def agents() -> dict:
    p = [
        row("Claude and the agent API", 0),
        stat("Conversations, 7d", "SELECT count(DISTINCT session_id) FROM product_event WHERE channel = 'mcp' AND name = 'tool_call' AND occurred_at >= now() - interval '7 days'",
             0, 1, "Distinct MCP sessions (one-way tags) with a tool call."),
        stat("Tool calls, 7d", f"SELECT count(*) FROM product_event WHERE name = 'tool_call' AND {MCP} AND occurred_at >= now() - interval '7 days'",
             4, 1, "MCP and /api/v2/tools."),
        stat("Errors, 7d", f"""SELECT count(*) FILTER (WHERE (props->>'ok')::boolean IS FALSE)::float / nullif(count(*), 0)
             FROM product_event WHERE name = 'tool_call' AND {MCP} AND occurred_at >= now() - interval '7 days'""",
             8, 1, "Share of tool calls that returned an error code.", unit="percentunit"),
        stat("Clicked out, 7d", "SELECT count(DISTINCT coalesce(session_id, id::text)) FROM product_event WHERE name = 'portal_click' AND channel <> 'web' AND occurred_at >= now() - interval '7 days'",
             12, 1, "Conversations whose listing links (through /go) someone opened."),
        stat("Feedback, 30d", "SELECT count(*) FROM mcp_feedback WHERE created_at >= now() - interval '30 days'",
             16, 1, "Items sent with send_feedback."),
        stat("Median rating", "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY rating) FROM mcp_feedback WHERE rating IS NOT NULL AND created_at >= now() - interval '90 days'",
             20, 1, "1–5, last 90 days."),
        series("Tool calls per day", f"""SELECT day::timestamptz AS time, tool AS metric, sum(events) AS value
               {DAILY} slice = 'tool' AND {MCP} AND $__timeFilter(day) GROUP BY 1, 2 ORDER BY 1""",
               0, 5, 12, "By tool, from the daily counts kept for good: any range back to launch.", bars=True),
        series("Conversations and click-outs per day", """SELECT $__timeGroupAlias(occurred_at, 1d),
               count(DISTINCT session_id) FILTER (WHERE name = 'tool_call' AND channel = 'mcp') AS "conversations",
               count(DISTINCT coalesce(session_id, id::text)) FILTER (WHERE name = 'portal_click' AND channel <> 'web') AS "clicked out"
               FROM product_event WHERE $__timeFilter(occurred_at) GROUP BY 1 ORDER BY 1""",
               12, 5, 12, "Conversations that used a tool, and those that led someone to a portal."),
        table("Tools", f"""SELECT props->>'tool' AS tool, count(*) AS calls, count(DISTINCT session_id) AS conversations,
              count(*) FILTER (WHERE (props->>'ok')::boolean IS FALSE) AS errors,
              count(*) FILTER (WHERE props->>'confidence' = 'none') AS "empty answers",
              round(percentile_cont(0.5) WITHIN GROUP (ORDER BY (props->>'ms')::int)) AS "median ms",
              round(percentile_cont(0.95) WITHIN GROUP (ORDER BY (props->>'ms')::int)) AS "p95 ms"
              FROM product_event WHERE name = 'tool_call' AND {MCP} AND $__timeFilter(occurred_at) GROUP BY 1 ORDER BY calls DESC""",
              0, 13, 16, 9, "Empty answers: confidence 'none' (nothing found)."),
        table("Clients", f"""SELECT channel, coalesce(props->>'client', 'unknown') AS client, count(DISTINCT session_id) AS conversations,
              count(*) AS calls FROM product_event WHERE name = 'tool_call' AND {MCP} AND $__timeFilter(occurred_at)
              GROUP BY 1, 2 ORDER BY calls DESC""",
              16, 13, 8, 9, "The client name from MCP initialize (e.g. claude-ai)."),
        table("Errors by tool and code", f"""SELECT props->>'tool' AS tool, props->>'code' AS code, count(*) AS times, max(occurred_at) AS "last"
              FROM product_event WHERE name = 'tool_call' AND {MCP} AND (props->>'ok')::boolean IS FALSE AND $__timeFilter(occurred_at)
              GROUP BY 1, 2 ORDER BY times DESC LIMIT 20""",
              0, 22, 10, 8, "Codes as the REST mirror returns them."),
        table("Feedback from assistants", """SELECT created_at AS "when", kind, rating, array_to_string(tools, ', ') AS tools, client, message
              FROM mcp_feedback WHERE $__timeFilter(created_at) ORDER BY created_at DESC LIMIT 50""",
              10, 22, 14, 8, "send_feedback items: about the product, contact details removed before storing."),
        table("Requests and ratings from agents", """SELECT created_at AS "when", tool, client, ok, intent, rating, bad, fix, good
              FROM mcp_call_note WHERE $__timeFilter(created_at) AND (intent IS NOT NULL OR rating IS NOT NULL)
              ORDER BY created_at DESC LIMIT 100""",
              0, 30, 18, 10, "CLOSE_KNIT_MCP_REQUEST_NOTES: the agent's intent for a call and its rating of the answer."),
        table("Ratings by tool", """SELECT tool, sum(calls) FILTER (WHERE rating IS NOT NULL) AS rated, sum(calls) AS calls,
              round(sum(rating * calls)::numeric / nullif(sum(calls) FILTER (WHERE rating IS NOT NULL), 0), 1) AS "avg rating",
              sum(calls) FILTER (WHERE rating <= 2) AS "rated 1-2" FROM mcp_call_daily WHERE $__timeFilter(day)
              GROUP BY 1 ORDER BY calls DESC""",
              18, 30, 6, 10, "Agents' 1-5 ratings of answers (rate_previous, rate_answer), from the daily counts kept "
              "for good: any range back to launch."),
        table("Repeat calls and cache hits", f"""SELECT props->>'tool' AS tool, count(*) AS calls,
              count(*) - count(DISTINCT props->>'repeat') AS repeats,
              round(100.0 * (count(*) - count(DISTINCT props->>'repeat')) / count(*), 1) AS "repeat %",
              count(*) FILTER (WHERE props->>'hit' = 'true') AS hits,
              round(100.0 * count(*) FILTER (WHERE props->>'hit' = 'true')
                    / nullif(count(*) FILTER (WHERE props->>'hit' IS NOT NULL), 0), 1) AS "hit %"
              FROM product_event WHERE name = 'tool_call' AND {MCP} AND props->>'repeat' IS NOT NULL
              AND $__timeFilter(occurred_at) GROUP BY 1 ORDER BY calls DESC""",
              0, 40, 24, 8, "Repeat: the same tool, arguments and release as an earlier call in the range (a salted "
              "tag, never the arguments). Hit: answered from the mcp service's memory (answer_cache.py); empty for "
              "tools it does not keep. Hits stay below repeats: entries last a day and a restart empties them."),
        table("Errors followed by a success", f"""WITH calls AS (SELECT props->>'tool' AS tool, (props->>'ok')::boolean AS ok,
              bool_or((props->>'ok')::boolean) OVER (PARTITION BY session_id, props->>'tool' ORDER BY occurred_at, id
                  ROWS BETWEEN 1 FOLLOWING AND UNBOUNDED FOLLOWING) AS later_success
              FROM product_event WHERE name = 'tool_call' AND {MCP} AND session_id IS NOT NULL AND $__timeFilter(occurred_at))
              SELECT tool, count(*) FILTER (WHERE NOT ok) AS errors, count(*) FILTER (WHERE NOT ok AND later_success) AS recovered,
              round(100.0 * count(*) FILTER (WHERE NOT ok AND later_success) / nullif(count(*) FILTER (WHERE NOT ok), 0), 1) AS "recovered %"
              FROM calls GROUP BY 1 HAVING count(*) FILTER (WHERE NOT ok) > 0 ORDER BY errors DESC""",
              0, 48, 24, 8, "How often an error is followed by a successful call of the same tool in the same session, "
              "any time later: whether errors teach the next call. From tool_call events, no arguments stored. Calls "
              "with no session (most of /api/v2/tools) are left out."),
        *since_launch_agents(56),
        *geo(67),
    ]
    return dashboard("close-knit-agents", "Close Knit · Claude and agents",
                     "MCP and agent API use: tools, conversations, errors, click-outs and feedback; "
                     "AI assistants and crawlers (GEO).", p, "now-30d")


def since_launch_agents(y: int) -> list[dict]:
    """Tools and clients since launch, from usage_daily (no time filter)."""
    return [
        row("Since launch: anonymous daily counts, kept for good", y),
        table("Tools since launch", f"""SELECT tool, sum(events) AS calls, sum(events) FILTER (WHERE ok IS FALSE) AS errors,
              round(sum(events) FILTER (WHERE ok IS FALSE)::numeric / nullif(sum(events), 0), 3) AS "error share",
              count(DISTINCT day) AS "days used", min(day) AS "first used"
              {DAILY} slice = 'tool_code' AND {MCP} GROUP BY 1 ORDER BY calls DESC""",
              0, y + 1, 10, 10, SINCE_LAUNCH),
        table("Tool speed since launch (daily medians)", f"""SELECT tool, percentile_cont(0.5) WITHIN GROUP (ORDER BY ms_p50) AS "median of daily p50 ms",
              max(ms_p95) AS "worst daily p95 ms", sum(events) AS calls
              {DAILY} slice = 'tool' AND {MCP} GROUP BY 1 ORDER BY calls DESC""",
              10, y + 1, 8, 10, SINCE_LAUNCH + " A median is kept per day, so this is the median of those."),
        table("Clients since launch", f"""SELECT family AS client, sum(events) FILTER (WHERE name = 'mcp_connect') AS connects,
              sum(events) FILTER (WHERE name = 'tool_call') AS "tool calls"
              {DAILY} slice = 'client' GROUP BY 1 ORDER BY 3 DESC NULLS LAST""",
              18, y + 1, 6, 10, SINCE_LAUNCH + " One family per client (area_api.usage.client_family)."),
    ]


AI_VISIT = "name = 'page_view' AND props->>'source_group' = 'ai'"
CRAWLERS = "crawler_daily WHERE $__timeFilter(day)"
TRAP_VISITS = "crawler_trap_daily WHERE $__timeFilter(day)"


def geo(y: int) -> list[dict]:
    """How AI assistants find and send people to Close Knit: their visits, MCP connects through to click-outs, and
    crawler fetches (crawler_daily, counted from the access log without our own requests; the Traffic box does
    not apply to it)."""
    return [
        row("GEO: AI assistants and crawlers", y),
        stat("Visits from AI, 7d", f"""SELECT count(DISTINCT {PERSON}) FROM product_event WHERE {AI_VISIT}
             AND occurred_at >= now() - interval '7 days'""",
             0, y + 1, "People who arrived from an AI assistant's answer (chatgpt, claude, perplexity, gemini, copilot…) "
             "or a link one of our MCP tools gave (utm_source=mcp).", w=6),
        stat("MCP connects, 7d", "SELECT count(*) FROM product_event WHERE name = 'mcp_connect' AND occurred_at >= now() - interval '7 days'",
             6, y + 1, "MCP initialize requests the server accepted: an assistant added or reopened Close Knit.", w=6),
        bars("Connect → tool call → visit → click-out", """SELECT '1 connected' AS step, count(DISTINCT session_id) AS count
             FROM product_event WHERE name = 'mcp_connect' AND $__timeFilter(occurred_at)
             UNION ALL SELECT '2 called a tool', count(DISTINCT session_id) FROM product_event
             WHERE name = 'tool_call' AND channel = 'mcp' AND $__timeFilter(occurred_at)
             UNION ALL SELECT '3 visited from an MCP link', count(DISTINCT coalesce(visitor_id::text, session_id)) FROM product_event
             WHERE name = 'page_view' AND props->>'source' = 'mcp' AND $__timeFilter(occurred_at)
             UNION ALL SELECT '4 clicked out', count(DISTINCT coalesce(session_id, id::text)) FROM product_event
             WHERE name = 'portal_click' AND channel = 'mcp' AND $__timeFilter(occurred_at)""",
             12, y + 1, 12, 12, "Not a strict funnel: MCP sessions that connected and that called a tool, people who opened a "
             "site link a tool gave, and conversations whose listing links someone opened."),
        series("Visits from AI per day", f"""SELECT day::timestamptz AS time, source AS metric, sum(people) AS value
               {DAILY} slice = 'source' AND source_group = 'ai' AND {WEB} AND $__timeFilter(day) GROUP BY 1, 2 ORDER BY 1""",
               0, y + 5, 12, "People per day by assistant (one name per engine; mcp = links from our tools), from the "
               "daily counts kept for good: any range back to launch.", bars=True),
        series("Crawler requests per day", f"""SELECT day::timestamptz AS time, kind AS metric, sum(requests) AS value
               FROM {CRAWLERS} GROUP BY 1, 2 ORDER BY 1""",
               0, y + 13, 24, "search = a search engine's index, ai-search = an AI answer engine's, assistant = a fetch "
               "for someone's question, training = collecting pages for a model, seo, preview, mcp-registry, other "
               "(any other bot); unnamed = browsers and scripts at the trap or given a 403. Every category: "
               "Close Knit · Traffic and bots. From the access log, our own requests left out.", bars=True),
        table("Crawlers by bot and page", f"""SELECT bot, kind, target AS page, sum(requests) AS requests,
              sum(requests) FILTER (WHERE status_class = '2xx') AS "2xx", sum(requests) FILTER (WHERE status_class = '3xx') AS "3xx",
              sum(requests) FILTER (WHERE status_class = '4xx') AS "4xx", sum(requests) FILTER (WHERE status_class = '5xx') AS "5xx"
              FROM {CRAWLERS} GROUP BY 1, 2, 3 ORDER BY requests DESC LIMIT 50""",
              0, y + 21, 24, 10, "A 5xx or 4xx on a data page is a page an assistant or index could not read."),
    ]


# ---- Traffic and bots: all site traffic by category (docs/product-analytics.md "AI assistants and crawlers") ----

# crawler_daily (migrations 145, 149) holds our own requests left out already, so the Traffic box applies only to
# the product_event panels. A shell is a data page answered 2xx so small it is the "didn't load" page.
DATA_PAGES = "('area', 'property', 'postcode', 'sector', 'school')"
SHELL_SHARE = f"sum(shells)::float / nullif(sum(requests) FILTER (WHERE status_class = '2xx' AND target IN {DATA_PAGES}), 0)"
MEGABYTES = "round(sum(bytes) / 1e6, 1)"
REFUSED = "kind IN ('training', 'seo')"
# traffic_hourly (migration 154): every visitor per hour, our own requests left out already.
HEALTH = "traffic_hourly WHERE $__timeFilter(hour)"
# What Caddy sends past nginx (deploy/Caddyfile) can never be a hit, so it is not in a hit rate's sum.
CACHED = "target NOT IN ('mcp', 'well-known', 'openapi', 'go')"
BAD_BOTS = f"{HEALTH} AND audience = 'bad-bots'"
BAD_SECTIONS = ("training and seo (named crawlers), refused-search, spoofed-bots (a bot naming an operator that publishes "
                "its addresses, from outside them), other-bots (any other named bot), scanners (over 20% 404s), "
                "disguised-browsers (a browser's user agent, page never ran), scripts (no bot named, not on MCP).")
GROUPS = ("people (browsers whose page ran), mcp-clients (scripts on /mcp that name no bot), good-bots (search, AI "
          "search, assistants, previews, MCP directories, monitors), bad-bots (training, SEO, refused search, spoofers, other "
          "named bots, scanners, browsers that never ran the page, scripts anywhere else), unknown (browsers that loaded the "
          "assets and sent no usage batch, perhaps a person with analytics off).")
SUCCESS = "sum(ok)::float / nullif(sum(ok + failed + refused), 0)"
SERVED = "target NOT IN ('asset', 'other', 'go', 'trap', 'robots-txt', 'well-known', 'sitemap', 'llms-txt', 'openapi')"
# The upper limit of the time bucket that holds the 95th percentile (the buckets are all the table keeps).
P95 = f"""CASE WHEN sum(ms_100) >= 0.95 * sum(requests) THEN 100
          WHEN sum(ms_100 + ms_300) >= 0.95 * sum(requests) THEN 300
          WHEN sum(ms_100 + ms_300 + ms_1000) >= 0.95 * sum(requests) THEN 1000
          WHEN sum(ms_100 + ms_300 + ms_1000 + ms_3000) >= 0.95 * sum(requests) THEN 3000
          WHEN sum(ms_100 + ms_300 + ms_1000 + ms_3000 + ms_10000) >= 0.95 * sum(requests) THEN 10000
          ELSE 30000 END"""


def kinds(*names: str) -> str:
    return f"kind IN ({', '.join(repr(name) for name in names)})"


def status_columns() -> str:
    """Requests per status class, with the 403s inside 4xx and the 503s inside 5xx."""
    classes = {status: f"sum(requests) FILTER (WHERE status_class = '{status}') AS \"{status}\"" for status in ("2xx", "3xx", "4xx", "5xx")}
    return ", ".join([classes["2xx"], classes["3xx"], classes["4xx"], 'sum(forbidden) AS "403"', classes["5xx"],
                      'sum(unavailable) AS "503"'])


def bot_category(title: str, where: str, y: int, about: str, *, search: bool = False) -> list[dict]:
    """One bot category: totals, requests per day by bot and by status (shares for search), the top bots and the
    kinds of page they read, each with status classes, MB downloaded and the share of shells."""
    rows = f"{CRAWLERS} AND {where}"
    if search:
        third = stat("503 share", f"SELECT sum(unavailable)::float / nullif(sum(requests), 0) FROM {rows}", 12, y + 1,
                     "503s (come back later) of all their requests: a good bot getting them means the limiter is "
                     "hurting indexing.", unit="percentunit", w=6)
        by_status = series("2xx, 5xx and 503 shares per day", f"""SELECT day::timestamptz AS time,
            sum(requests) FILTER (WHERE status_class = '2xx')::float / nullif(sum(requests), 0) AS "2xx",
            sum(requests) FILTER (WHERE status_class = '5xx')::float / nullif(sum(requests), 0) AS "5xx",
            sum(unavailable)::float / nullif(sum(requests), 0) AS "503"
            FROM {rows} GROUP BY 1 ORDER BY 1""",
            12, y + 5, 12, "Shares of their requests per day. 503s rising: the limiter is slowing an index down.",
            unit="percentunit")
    else:
        third = stat("403 share", f"SELECT sum(forbidden)::float / nullif(sum(requests), 0) FROM {rows}", 12, y + 1,
                     "403s of all their requests: refused by robots rules (flags CLOSE_KNIT_AI_TRAINING_CRAWL, "
                     "CLOSE_KNIT_SEO_CRAWL) or banned by the crawler trap.", unit="percentunit", w=6)
        by_status = series("Requests per day by status", f"""SELECT day::timestamptz AS time, status_class AS metric,
            sum(requests) AS value FROM {rows} GROUP BY 1, 2 ORDER BY 1""",
            12, y + 5, 12, "Status classes of their requests per day.", bars=True)
    return [
        row(title, y),
        stat("Requests", f"SELECT sum(requests) FROM {rows}", 0, y + 1, f"{about} In the chosen period.", w=6),
        stat("MB downloaded", f"SELECT {MEGABYTES} FROM {rows}", 6, y + 1, "Bytes served to them (as sent, compressed "
             "or not), in MB.", w=6),
        third,
        stat("Shell share", f"SELECT {SHELL_SHARE} FROM {rows}", 18, y + 1, "Data pages (area, property, postcode, "
             "sector, school) answered 2xx so small they are the \"didn't load\" page, not the page.",
             unit="percentunit", w=6),
        series("Requests per day by bot", f"""SELECT day::timestamptz AS time, bot AS metric, sum(requests) AS value
               FROM {rows} GROUP BY 1, 2 ORDER BY 1""", 0, y + 5, 12, "One name per bot.", bars=True),
        by_status,
        table("Top bots", f"""SELECT bot, kind, sum(requests) AS requests, {status_columns()}, {MEGABYTES} AS "MB",
              round(({SHELL_SHARE})::numeric, 3) AS "shell share" FROM {rows} GROUP BY 1, 2 ORDER BY requests DESC LIMIT 30""",
              0, y + 13, 16, 9, "403 and 503 are within 4xx and 5xx. Shell share: of their 2xx data pages."),
        table("Pages they read", f"""SELECT target AS page, sum(requests) AS requests, sum(forbidden) AS "403",
              sum(unavailable) AS "503", sum(shells) AS shells, {MEGABYTES} AS "MB" FROM {rows}
              GROUP BY 1 ORDER BY requests DESC""",
              16, y + 13, 8, 9, "The kind of page, never its address (trap = the crawler trap's hidden link)."),
    ]


def health(y: int) -> list[dict]:
    """Are people and good bots being served: requests, success rate, speed and the page cache's hit rate per group
    (traffic_hourly, migrations 154 and 156)."""
    success = series("Success rate by group, every 3 hours", f"""SELECT $__timeGroup(hour, '3h') AS time,
                     audience AS metric, {SUCCESS} AS value
                     FROM {HEALTH} AND audience <> 'bad-bots' GROUP BY 1, 2 ORDER BY 1""", 0, y + 9, 12,
                     "Answered, of answered + failed + refused, one point per 3 hours: an hour alone has too few "
                     "requests to read. Failed: 5xx, the \"didn't load\" page, a client that gave up after 10 s. "
                     "Refused: 403, 429. 404s, other 4xx and quick cancels are left out. Bad bots are left out: "
                     "refusing them is the block working.", unit="percentunit")
    success["fieldConfig"]["defaults"].update(min=0, max=1)
    cache = series("Page cache hit rate by group, every 3 hours", f"""SELECT $__timeGroup(hour, '3h') AS time,
                   audience AS metric, sum(cache_hits)::float / nullif(sum(requests), 0) AS value
                   FROM {HEALTH} AND {CACHED} GROUP BY 1, 2 ORDER BY 1""", 12, y + 9, 12,
                   "Of the requests that pass nginx, the share it answered from its copy (X-Cache HIT, STALE or "
                   "UPDATING, migration 156). Hours before that column hold 0. The rest rendered or read the API. "
                   "Warm-up runs are not here: they go straight to nginx. docs/edge-cache.md, tools/cache-report.sh.",
                   unit="percentunit")
    cache["fieldConfig"]["defaults"].update(min=0, max=1)
    through = series("Bad bots: success rate by section, every 3 hours", f"""SELECT $__timeGroup(hour, '3h') AS time,
                     section AS metric, {SUCCESS} AS value FROM {BAD_BOTS} GROUP BY 1, 2 ORDER BY 1""", 12, y + 28, 12,
                     "What they got of what they asked for. Here lower is better: a refusal is the block working.",
                     unit="percentunit")
    through["fieldConfig"]["defaults"].update(min=0, max=1)
    return [
        row("Health: requests, success rate and speed by group", y),
        series("Requests per hour by group", f"""SELECT hour AS time, audience AS metric, sum(requests) AS value
               FROM {HEALTH} GROUP BY 1, 2 ORDER BY 1""", 0, y + 1, 12,
               f"{GROUPS} From the access log, our own requests left out.", bars=True),
        series("p95 response time by group", f"""SELECT hour AS time, audience AS metric, {P95} AS value
               FROM {HEALTH} AND {SERVED} GROUP BY 1, 2 ORDER BY 1""", 12, y + 1, 12,
               "Pages, API and MCP: the upper limit of the time bucket holding the 95th percentile, so an estimate "
               "(30 s = over 10 s).", unit="ms"),
        success,
        cache,
        table("What is failing", f"""SELECT audience AS "group", target AS page, sum(requests) AS requests,
              sum(failed) AS failed, sum(shells) AS "didn't load", sum(refused) AS refused, sum(not_found) AS "404",
              CASE WHEN audience <> 'bad-bots' THEN round(({SUCCESS})::numeric, 4) END AS success, {P95} AS "p95 ms"
              FROM {HEALTH} GROUP BY 1, 2
              ORDER BY audience = 'bad-bots', sum(failed + refused) DESC, requests DESC LIMIT 40""", 0, y + 17, 24, 10,
              "Worst first, people and good bots above bad bots (they have no success rate). didn't load is inside "
              "failed. Which bot: the bot rows below."),
        row("Bad bots: what they are and how much gets through", y + 27),
        series("Bad bots: requests per hour by section", f"""SELECT hour AS time, section AS metric, sum(requests) AS value
               FROM {BAD_BOTS} GROUP BY 1, 2 ORDER BY 1""", 0, y + 28, 12, BAD_SECTIONS, bars=True),
        through,
        table("Bad bots by section", f"""SELECT section, sum(requests) AS requests, sum(ok) AS served,
              sum(refused) AS refused, sum(failed) AS failed, sum(not_found) AS "404",
              round(({SUCCESS})::numeric, 4) AS success, {P95} AS "p95 ms"
              FROM {BAD_BOTS} GROUP BY 1 ORDER BY requests DESC""", 0, y + 36, 24, 8,
              "Success is what they got: a training bot near 0 means the block works, near 100% means it does not."),
    ]


def traffic() -> dict:
    trap = f"{CRAWLERS} AND target = 'trap'"
    p = [
        row("All traffic: bots and people by kind", 0),
        series("Bot requests per day by kind", f"""SELECT day::timestamptz AS time, kind AS metric, sum(requests) AS value
               FROM {CRAWLERS} GROUP BY 1, 2 ORDER BY 1""",
               0, 1, 12, "training, seo, search, ai-search, assistant, preview, mcp-registry, other (any other bot); "
               "unnamed = browsers and scripts, counted only at the crawler trap and for 403s. From the access log, "
               "our own requests left out.", bars=True),
        series("MB downloaded per day by kind", f"""SELECT day::timestamptz AS time, kind AS metric, sum(bytes) / 1e6 AS value
               FROM {CRAWLERS} GROUP BY 1, 2 ORDER BY 1""",
               12, 1, 12, "Bytes served to each kind of bot per day, in MB.", unit="decmbytes", bars=True),
        row("Bans: the crawler trap and 403s", 9),
        stat("Trap visits", f"SELECT sum(requests) FROM {trap}", 0, 10,
             "Requests for the hidden link robots.txt disallows (/full-index), by anyone but us.", w=6),
        stat("Banned at the trap", f"SELECT sum(forbidden) FROM {trap}", 6, 10,
             "Trap visits answered 403: the visitor was banned for 24 h (or already was). A browser or a bot that names "
             "itself is never banned (FLAGS.md CLOSE_KNIT_TRAP_FREE_CRAWL).", w=6),
        stat("403s to refused bots", f"SELECT sum(forbidden) FROM {CRAWLERS} AND {REFUSED}", 12, 10,
             "Training and SEO crawlers refused by flags CLOSE_KNIT_AI_TRAINING_CRAWL and CLOSE_KNIT_SEO_CRAWL.", w=6),
        stat("403s to banned clients", f"SELECT sum(forbidden) FROM {CRAWLERS} AND NOT {REFUSED} AND target <> 'trap'",
             18, 10, "Pages, API and MCP answered 403 to anyone else: mostly clients the trap banned.", w=6),
        series("Trap and 403s per day", f"""SELECT day::timestamptz AS time,
               sum(requests) FILTER (WHERE target = 'trap') AS "trap visits",
               sum(forbidden) FILTER (WHERE target = 'trap') AS "banned at the trap",
               sum(forbidden) FILTER (WHERE {REFUSED}) AS "403 refused bots",
               sum(forbidden) FILTER (WHERE NOT {REFUSED} AND target <> 'trap') AS "403 banned clients"
               FROM {CRAWLERS} GROUP BY 1 ORDER BY 1""",
               0, 14, 12, "From the access log. Why each trap visit was or was not banned: the API's counts below."),
        series("403s per day by kind", f"""SELECT day::timestamptz AS time, kind AS metric, sum(forbidden) AS value
               FROM {CRAWLERS} AND forbidden > 0 GROUP BY 1, 2 ORDER BY 1""",
               12, 14, 12, "unnamed = a browser or a script (its user agent names no bot).", bars=True),
        table("Who met the trap or a 403", f"""SELECT bot, kind, sum(requests) FILTER (WHERE target = 'trap') AS "trap visits",
              sum(forbidden) FILTER (WHERE target = 'trap') AS "banned at the trap",
              sum(forbidden) FILTER (WHERE target <> 'trap') AS "403 elsewhere", {MEGABYTES} AS "MB"
              FROM {CRAWLERS} AND (target = 'trap' OR forbidden > 0) GROUP BY 1, 2 ORDER BY 3 DESC NULLS LAST, 5 DESC LIMIT 30""",
              0, 22, 16, 9, "By bot name; browser and script for user agents that name none. MB: served to these rows."),
        table("Where the 403s landed", f"""SELECT target AS page, sum(forbidden) AS "403", count(DISTINCT bot) AS bots
              FROM {CRAWLERS} AND forbidden > 0 GROUP BY 1 ORDER BY 2 DESC""",
              16, 22, 8, 9, "The kind of page, API or MCP that answered 403."),
        series("Trap visits per day by outcome", f"""SELECT day::timestamptz AS time, outcome AS metric, sum(visits) AS value
               FROM {TRAP_VISITS} GROUP BY 1, 2 ORDER BY 1""",
               0, 31, 12, "Counted by the API (migration 152): banned = a new 24 h ban, banned-again = a ban renewed, "
               "trap-off = flag CLOSE_KNIT_TRAP_FREE_CRAWL or a private preview; the rest were never banned: team, "
               "verified-crawler, assistant-range, own-network, browser, named-bot (FLAGS.md).", bars=True),
        stat("New bans", f"SELECT sum(visits) FROM {TRAP_VISITS} AND outcome = 'banned'", 12, 31,
             "Clients the trap banned for 24 h that were not banned already, as the API counted them.", w=4),
        stat("Never banned", f"""SELECT sum(visits) FROM {TRAP_VISITS}
             AND outcome NOT IN ('banned', 'banned-again', 'trap-off')""", 12, 35,
             "Trap visits from clients the trap never bans (by reason in the table).", w=4),
        table("Trap visits by outcome and network", f"""SELECT outcome, network, sum(visits) AS visits
              FROM {TRAP_VISITS} GROUP BY 1, 2 ORDER BY 3 DESC""",
              16, 31, 8, 8, "network: the address's family (ipv4, ipv6; none = no address). Counts only, no addresses."),
        *bot_category("AI training bots: GPTBot, ClaudeBot, Amazonbot…", kinds("training"), 39,
                      "Crawlers collecting pages to train a model (web/src/lib/ai-crawlers.ts AI_TRAINING_CRAWLERS)."),
        *bot_category("SEO bots: QlyzeBot, DataForSeoBot, AhrefsBot…", kinds("seo"), 61,
                      "SEO tools' crawlers (web/src/lib/ai-crawlers.ts SEO_CRAWLERS)."),
        *bot_category("Search bots: search engines and AI search", kinds("search", "ai-search"), 83,
                      "Googlebot, Bingbot, Applebot… (search) and Claude-SearchBot, OAI-SearchBot, PerplexityBot, "
                      "meta-webindexer (ai-search). Only those on their operator's published addresses, where it has any.",
                      search=True),
        *useful(105),
        *live(139),
        *bot_category("Other bots: link previews, MCP registries, spoofers, the rest",
                      kinds("preview", "mcp-registry", "spoofed-bots", "other"), 161,
                      "Link previews (Slack, LinkedIn…), MCP directories (Smithery, Glama, mcpbeat…), spoofers (kind "
                      "spoofed-bots, under the name they claim, outside its operator's published addresses) and any "
                      "other bot under its own name."),
    ]
    top = health(0)
    below = max(item["gridPos"]["y"] + item["gridPos"]["h"] for item in top)
    for item in p:
        item["gridPos"]["y"] += below
    return dashboard("close-knit-traffic", "Close Knit · Traffic and bots",
                     "All site traffic by category: health by group, bans, AI training, SEO and search bots, assistants "
                     "and MCP, and people (docs/product-analytics.md).", [*top, *p], "now-30d")


def useful(y: int) -> list[dict]:
    """Traffic that serves a person: assistants fetching for one, MCP connects and tool calls, visits from AI."""
    return [
        *bot_category("Useful traffic: assistants, MCP and AI-referred visits", kinds("assistant"), y,
                      "Assistants fetching a page for one person's question (Claude-User, ChatGPT-User, Perplexity-User…)."),
        stat("MCP connects", "SELECT count(*) FROM product_event WHERE name = 'mcp_connect' AND $__timeFilter(occurred_at)",
             0, y + 22, "MCP initialize requests the server accepted, in the chosen period (Traffic box).", w=6),
        stat("Tool calls", f"SELECT count(*) FROM product_event WHERE name = 'tool_call' AND {MCP} AND $__timeFilter(occurred_at)",
             6, y + 22, "MCP and /api/v2/tools calls, in the chosen period (Traffic box).", w=6),
        stat("People from AI answers", f"""SELECT count(DISTINCT {PERSON}) FROM product_event WHERE {AI_VISIT}
             AND $__timeFilter(occurred_at)""",
             12, y + 22, "People who arrived from an assistant's answer or a link one of our MCP tools gave.", w=6),
        stat("MCP conversations", "SELECT count(DISTINCT session_id) FROM product_event WHERE name = 'tool_call' "
             "AND channel = 'mcp' AND $__timeFilter(occurred_at)",
             18, y + 22, "Distinct MCP sessions with a tool call.", w=6),
        series("MCP and AI-referred visits per day", f"""SELECT $__timeGroupAlias(occurred_at, 1d),
               count(*) FILTER (WHERE name = 'mcp_connect') AS "MCP connects",
               count(*) FILTER (WHERE name = 'tool_call' AND {MCP}) AS "tool calls",
               count(DISTINCT {PERSON}) FILTER (WHERE {AI_VISIT}) AS "people from AI"
               FROM product_event WHERE name IN ('mcp_connect', 'tool_call', 'page_view') AND $__timeFilter(occurred_at)
               GROUP BY 1 ORDER BY 1""",
               0, y + 26, 16, "Live traffic by default (the Traffic box)."),
        table("AI-referred visits by source", f"""SELECT props->>'source' AS source, count(DISTINCT {PERSON}) AS people,
              count(*) AS "page views" FROM product_event WHERE {AI_VISIT} AND $__timeFilter(occurred_at)
              GROUP BY 1 ORDER BY people DESC""",
              16, y + 26, 8, 8, "One name per engine; mcp = links from our tools."),
    ]


def live(y: int) -> list[dict]:
    """People on the web: live traffic only by default (the Traffic box)."""
    views = f"{WEB} AND name = 'page_view' AND $__timeFilter(occurred_at)"
    return [
        row("Live users: people on the web", y),
        stat("People", f"SELECT count(DISTINCT visitor_id) FROM product_event WHERE {WEB} AND $__timeFilter(occurred_at)",
             0, y + 1, "Distinct anonymous browser ids in the chosen period.", w=6),
        stat("Visits", f"SELECT count(DISTINCT session_id) FROM product_event WHERE {WEB} AND $__timeFilter(occurred_at)",
             6, y + 1, "A visit ends after 30 idle minutes.", w=6),
        stat("Page views", f"SELECT count(*) FROM product_event WHERE {views}", 12, y + 1, "Pages people opened.", w=6),
        stat("Pages per visit", f"SELECT count(*)::float / nullif(count(DISTINCT session_id), 0) FROM product_event WHERE {views}",
             18, y + 1, "Page views per visit.", w=6),
        series("People and visits per day", f"""SELECT $__timeGroupAlias(occurred_at, 1d), count(DISTINCT visitor_id) AS "people",
               count(DISTINCT session_id) AS "visits" FROM product_event WHERE {WEB} AND $__timeFilter(occurred_at)
               GROUP BY 1 ORDER BY 1""", 0, y + 5, 12, "Live people by default (the Traffic box)."),
        series("People per day by where they came from", f"""SELECT $__timeGroupAlias(occurred_at, 1d),
               coalesce(props->>'source_group', 'direct or other') AS metric, count(DISTINCT visitor_id) AS value
               FROM product_event WHERE {views} GROUP BY 1, 2 ORDER BY 1""",
               12, y + 5, 12, "ai = an assistant's answer or our MCP links; search = a search engine.", bars=True),
        table("Pages people open", f"""SELECT coalesce(nullif(split_part(props->>'path', '/', 2), ''), 'home') AS page,
              count(*) AS "page views", count(DISTINCT visitor_id) AS people FROM product_event WHERE {views}
              GROUP BY 1 ORDER BY 2 DESC LIMIT 20""",
              0, y + 13, 12, 9, "The first part of the path: area, postcode, property, agents…"),
        table("Where people come from", f"""SELECT coalesce(props->>'source', 'direct') AS source,
              coalesce(props->>'source_group', '') AS "group", count(DISTINCT visitor_id) AS people, count(*) AS "page views"
              FROM product_event WHERE {views} GROUP BY 1, 2 ORDER BY people DESC LIMIT 20""",
              12, y + 13, 12, 9, "One name per source (web/src/lib/usage.ts sourceName)."),
    ]


# ---- Critical user journeys (docs/critical-user-journeys.md) ---------------------------------------------

FOUND = ("name = 'area_open' OR (name = 'match_run' AND (props->>'results')::int > 0) "
         "OR (name = 'page_view' AND props->>'path' ~ '^/(area|property|postcode)/')")
SHORTLISTED = "name = 'match_run' AND (props->>'results')::int > 0"
# Journey 1 on My match (docs/critical-user-journeys.md): each step also reads the removed wizard's old
# event, so a period before the change keeps its numbers.
MATCH_OPENED = "name IN ('match_open', 'wizard_open')"
CRITERIA_SET = "name IN ('match_edit', 'wizard_review')"
AREA_OPENED = "name = 'area_open' AND coalesce(props->>'from', 'shortlist') = 'shortlist'"


def funnel_sql(key: str, where: str, steps: list[tuple[str, str]]) -> str:
    """A strict funnel: each step counts the people (or conversations) who did it and every step before it
    in the chosen period, with the share of the start and of the step before."""
    flags = ", ".join(f"bool_or({condition}) AS s{index}" for index, (_, condition) in enumerate(steps, 1))
    rows = " UNION ALL ".join(
        f"SELECT {index} AS n, '{label}' AS step, count(*) FILTER (WHERE {' AND '.join(f's{i}' for i in range(1, index + 1))}) AS people FROM f"
        for index, (label, _) in enumerate(steps, 1))
    return (f"WITH f AS (SELECT {key} AS who, {flags} FROM product_event WHERE {where} AND $__timeFilter(occurred_at) GROUP BY 1), "
            f"steps AS ({rows}) "
            "SELECT step, people, round(100.0 * people / nullif(first_value(people) OVER (ORDER BY n), 0)) AS \"% of start\", "
            "round(100.0 * people / nullif(lag(people) OVER (ORDER BY n), 0)) AS \"% of previous\" FROM steps ORDER BY n")


# One calm colour for every bar: a share of the start is not good or bad by itself (Grafana's default
# thresholds would paint 100 % red).
PERCENT_COLUMNS = [
    {"matcher": {"id": "byName", "options": "step"}, "properties": [{"id": "custom.width", "value": 230}]},
    {"matcher": {"id": "byName", "options": "people"}, "properties": [{"id": "custom.width", "value": 80}]},
    {"matcher": {"id": "byName", "options": "% of start"},
     "properties": [{"id": "custom.width", "value": 170},
                    {"id": "custom.cellOptions", "value": {"type": "gauge", "mode": "basic", "valueDisplayMode": "text"}},
                    {"id": "color", "value": {"mode": "fixed", "fixedColor": "blue"}},
                    {"id": "min", "value": 0}, {"id": "max", "value": 100}, {"id": "unit", "value": "percent"}]},
    {"matcher": {"id": "byName", "options": "% of previous"},
     "properties": [{"id": "unit", "value": "percent"}, {"id": "custom.align", "value": "left"}]},
]


def funnel(title: str, sql: str, x: int, y: int, w: int, h: int, description: str) -> dict:
    return panel("table", title, sql, x, y, w, h, description=description, overrides=PERCENT_COLUMNS,
                 options={"showHeader": True, "cellHeight": "md"})


def journeys() -> dict:
    web = f"{WEB} AND visitor_id IS NOT NULL"
    p = [
        row("1 · My match: open → criteria → shortlist → an area → act", 0),
        funnel("My match", funnel_sql("visitor_id", web, [
            ("1 opened My match", MATCH_OPENED),
            ("2 set criteria", CRITERIA_SET),
            ("3 got a shortlist", SHORTLISTED),
            ("4 opened an area from it", AREA_OPENED),
            ("5 acted ★", ACTED)]),
            0, 1, 12, 11, "The main happy path. Strict: each step counts people who also did every step before it."),
        funnel("Look up a place: search → area page → portal", funnel_sql("visitor_id", web, [
            ("1 searched for a place", "name = 'search' AND props->>'kind' <> 'home'"),
            ("2 opened an area or postcode page", "name = 'page_view' AND props->>'path' ~ '^/(area|postcode)/'"),
            ("3 clicked out to a portal", "name = 'portal_click'")]),
            12, 1, 12, 6, "For people who already have a place in mind."),
        funnel("Check a home: home → portal or sold prices", funnel_sql("visitor_id", web, [
            ("1 opened a home", "(name = 'search' AND props->>'kind' = 'home') OR (name = 'page_view' AND props->>'path' = '/property/:id')"),
            ("2 followed its portal links", "name = 'portal_click' AND props->>'from' = 'home'")]),
            12, 7, 12, 5, "Someone weighing up a particular home."),
        row("2 · Claude: a conversation from shortlist to listings", 12),
        funnel("Claude conversation", funnel_sql("session_id", "channel = 'mcp' AND session_id IS NOT NULL", [
            ("1 used a tool", "name = 'tool_call'"),
            ("2 shortlisted areas", "name = 'tool_call' AND props->>'tool' IN ('find_areas', 'match_areas', 'find_similar_areas', 'open_shared_search') AND (props->>'ok')::boolean"),
            ("3 looked closer at an area", "name = 'tool_call' AND props->>'tool' = 'get_area_overview'"),
            ("4 got listing links", "name = 'tool_call' AND props->>'tool' = 'get_listing_search_links'"),
            ("5 someone opened a listing ★", "name = 'portal_click'")]),
            0, 13, 12, 9, "Per MCP conversation (a session tag). Step 5 comes from /go links opened by a person."),
        funnel("Share and come back", f"""WITH f AS (SELECT visitor_id AS who, bool_or(name = 'brief_share') AS shared,
              bool_or(name = 'page_view' AND props ? 'shared') AS opened_shared,
              bool_or({ACTED}) AS acted, count(DISTINCT occurred_at::date) AS days
              FROM product_event WHERE {web} AND $__timeFilter(occurred_at) GROUP BY 1),
            steps AS (SELECT 1 AS n, 'people in the period' AS step, count(*) AS people FROM f
              UNION ALL SELECT 2, 'shared a link', count(*) FILTER (WHERE shared) FROM f
              UNION ALL SELECT 3, 'arrived through a shared link', count(*) FILTER (WHERE opened_shared) FROM f
              UNION ALL SELECT 4, '…and then acted ★', count(*) FILTER (WHERE opened_shared AND acted) FROM f
              UNION ALL SELECT 5, 'came back on another day', count(*) FILTER (WHERE days > 1) FROM f)
            SELECT step, people, round(100.0 * people / nullif(first_value(people) OVER (ORDER BY n), 0)) AS "% of start"
            FROM steps ORDER BY n""",
            12, 13, 12, 9, "Not a strict funnel: each line is its own share of everyone in the period."),
        row("3 · Time to value and entry channels", 22),
        stat("New people who found an area or home", f"""WITH v AS (SELECT visitor_id, min(occurred_at) AS first_seen,
             min(occurred_at) FILTER (WHERE {FOUND}) AS found_at FROM product_event WHERE {web} GROUP BY 1)
             SELECT count(*) FILTER (WHERE found_at IS NOT NULL)::float / nullif(count(*), 0) FROM v WHERE $__timeFilter(first_seen)""",
             0, 23, "People first seen in the period who opened an area, home or postcode page, or got a shortlist.", unit="percentunit", w=8),
        stat("Median time to first area", f"""WITH v AS (SELECT visitor_id, min(occurred_at) AS first_seen,
             min(occurred_at) FILTER (WHERE {FOUND}) AS found_at FROM product_event WHERE {web} GROUP BY 1)
             SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM found_at - first_seen))
             FROM v WHERE $__timeFilter(first_seen) AND found_at IS NOT NULL""",
             8, 23, "From a new person's first page to their first area, home or shortlist.", unit="s", w=8),
        stat("New people who clicked out", f"""WITH v AS (SELECT visitor_id, min(occurred_at) AS first_seen,
             min(occurred_at) FILTER (WHERE name = 'portal_click') AS out_at FROM product_event WHERE {web} GROUP BY 1)
             SELECT count(*) FILTER (WHERE out_at IS NOT NULL)::float / nullif(count(*), 0) FROM v WHERE $__timeFilter(first_seen)""",
             16, 23, "People first seen in the period who followed a portal link (so far).", unit="percentunit", w=8),
        stat("Median time to first click-out", f"""WITH v AS (SELECT visitor_id, min(occurred_at) AS first_seen,
             min(occurred_at) FILTER (WHERE name = 'portal_click') AS out_at FROM product_event WHERE {web} GROUP BY 1)
             SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM out_at - first_seen))
             FROM v WHERE $__timeFilter(first_seen) AND out_at IS NOT NULL""",
             0, 27, "From a new person's first page to their first portal click: minutes means one sitting, days means they came back.", unit="s", w=8),
        stat("Opened My match but set nothing", f"""WITH f AS (SELECT visitor_id, bool_or({MATCH_OPENED}) AS opened,
             bool_or(name IN ('match_edit', 'wizard_show')) AS asked
             FROM product_event WHERE {web} AND $__timeFilter(occurred_at) GROUP BY 1)
             SELECT count(*) FILTER (WHERE opened AND NOT asked)::float / nullif(count(*) FILTER (WHERE opened), 0) FROM f""",
             8, 27, "Opened My match but never changed its list (before 2026-10-18: opened Find my area, never asked).", unit="percentunit", w=8),
        stat("Shortlists with no area", f"""SELECT count(*) FILTER (WHERE (props->>'results')::int = 0)::float / nullif(count(*), 0)
             FROM product_event WHERE name = 'match_run' AND $__timeFilter(occurred_at)""",
             16, 27, "Area matches that ranked nothing: the search was too strict.", unit="percentunit", w=8),
        table("By entry channel: where people drop off", f"""WITH entry AS (
              SELECT DISTINCT ON (visitor_id) visitor_id, coalesce(props->>'source', 'direct') AS source FROM product_event
              WHERE name = 'page_view' AND visitor_id IS NOT NULL ORDER BY visitor_id, occurred_at),
            f AS (SELECT visitor_id, bool_or(name IN ('search', 'match_run', 'match_open', 'wizard_open')) AS searched, bool_or({FOUND}) AS found,
              bool_or(name = 'portal_click') AS clicked_out, bool_or({ACTED}) AS acted
              FROM product_event WHERE {web} AND $__timeFilter(occurred_at) GROUP BY 1)
            SELECT e.source AS "came from", count(*) AS people,
              round(100.0 * count(*) FILTER (WHERE searched) / count(*)) AS "searched %",
              round(100.0 * count(*) FILTER (WHERE found) / count(*)) AS "found %",
              round(100.0 * count(*) FILTER (WHERE clicked_out) / count(*)) AS "clicked out %",
              round(100.0 * count(*) FILTER (WHERE acted) / count(*)) AS "acted ★ %"
            FROM f JOIN entry e USING (visitor_id) GROUP BY 1 ORDER BY people DESC""",
              0, 31, 24, 8, "Each person's channel is where their very first visit came from (invite, claude, google, direct…)."),
    ]
    return dashboard("close-knit-journeys", "Close Knit · Journeys",
                     "Critical user journeys as funnels (docs/critical-user-journeys.md).", p, "now-30d")


FEEDBACK = "site_feedback WHERE $__timeFilter(created_at)"


def feedback() -> dict:
    p = [
        row("Reviews and votes in the chosen period", 0),
        stat("Reviews", f"SELECT count(*) FROM {FEEDBACK} AND kind = 'review'", 0, 1,
             "Star reviews sent from /feedback or the prompt after a first action."),
        stat("Average rating", f"SELECT round(avg(rating), 2) FROM {FEEDBACK} AND kind = 'review'", 4, 1,
             "Mean of 1-5 stars (CSAT). Read it with the count: a handful of reviews swing it."),
        stat("Rated 4-5", f"SELECT avg((rating >= 4)::int) FROM {FEEDBACK} AND kind = 'review'", 8, 1,
             "Share of reviews with 4 or 5 stars.", unit="percentunit"),
        stat("Votes", f"SELECT count(*) FROM {FEEDBACK} AND kind = 'vote'", 12, 1,
             "Thumbs up or down on area-page cards and Find my area shortlists (a changed vote counts once)."),
        stat("Thumbs up", f"SELECT avg((vote = 1)::int) FROM {FEEDBACK} AND kind = 'vote'", 16, 1,
             "Share of votes that were thumbs up.", unit="percentunit"),
        series("Rating per week", f"""SELECT $__timeGroupAlias(created_at, 7d), round(avg(rating), 2) AS "average rating",
               count(*) AS "reviews" FROM {FEEDBACK} AND kind = 'review' GROUP BY 1 ORDER BY 1""",
               0, 5, 12, "Weekly average stars and the number of reviews behind it."),
        bars("Ratings 1-5", f"""SELECT rating || CASE WHEN rating = 1 THEN ' star' ELSE ' stars' END AS rating, count(*) AS reviews
             FROM {FEEDBACK} AND kind = 'review' GROUP BY rating ORDER BY rating DESC""",
             12, 5, 12, 8, "How many reviews gave each number of stars."),
        row("What people find useful", 13),
        bars("Area cards: share of thumbs up", f"""SELECT target || ' (' || count(*) || ' votes)' AS card,
             round(100 * avg((vote = 1)::int)) AS "% thumbs up" FROM {FEEDBACK} AND surface = 'area_card'
             GROUP BY target ORDER BY 2, count(*) DESC""",
             0, 14, 12, 9, "Per area-page card, worst first: the share of votes that were thumbs up, with the number of votes."),
        series("Shortlist: share of thumbs up by week", f"""SELECT $__timeGroupAlias(created_at, 7d),
               avg((vote = 1)::int) FILTER (WHERE target = 'buy') AS "buy", avg((vote = 1)::int) FILTER (WHERE target = 'rent') AS "rent"
               FROM {FEEDBACK} AND surface = 'shortlist' GROUP BY 1 ORDER BY 1""",
               12, 14, 12, "Are Find my area's shortlists a good fit? The weekly share of thumbs up, by market.", unit="percentunit"),
        table("Top reasons", f"""SELECT surface, CASE WHEN kind = 'vote' THEN 'thumbs down'
              WHEN rating >= 4 THEN 'worked (4-5 stars)' ELSE 'got in the way (1-3 stars)' END AS feeling,
              reason, count(*) AS times FROM site_feedback, unnest(tags) AS reason WHERE $__timeFilter(created_at)
              GROUP BY 1, 2, 3 ORDER BY times DESC""",
              0, 23, 12, 9, "The reasons people tapped: after a thumbs down, and with a star review."),
        table("Areas with the most thumbs down", f"""SELECT area, target AS card, count(*) AS "thumbs down"
              FROM {FEEDBACK} AND surface = 'area_card' AND vote = -1 AND area IS NOT NULL
              GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 25""",
              12, 23, 12, 9, "Area pages whose cards people found least useful."),
        row("What people wrote", 32),
        table("Latest comments", f"""SELECT updated_at AS "time", surface || coalesce(':' || target, '') AS about,
              coalesce(rating || '/5', CASE vote WHEN 1 THEN 'up' WHEN -1 THEN 'down' END) AS score,
              array_to_string(tags, ', ') AS reasons, message, path, device
              FROM {FEEDBACK} AND message IS NOT NULL ORDER BY updated_at DESC LIMIT 100""",
              0, 33, 24, 10, "Free text, newest first. Contact details were removed before storing; there is no way to reply."),
    ]
    return dashboard("close-knit-feedback", "Close Knit · Feedback",
                     "Votes and reviews people chose to send (docs/superpowers/specs/2026-10-14-user-feedback-design.md).",
                     p, "now-30d")


# ---- What people look at: time, analytics, places, searches -------------------------------------------

LAYER_NAME = ("CASE WHEN props->>'layer' = 'custom' THEN 'custom: ' || coalesce(props->>'preset', 'own · ' || coalesce(props->>'label', '?')) "
              "ELSE props->>'layer' END")
AREA_TITLE = "coalesce(l.friendly_name || coalesce(' · ' || l.postcode_district, ''), v.area)"


COUNTRY_NOTE = ("The server looks up the country of each page view's IP address in DB-IP's IP to Country Lite "
                "(IP Geolocation by DB-IP, https://db-ip.com, CC BY 4.0) and keeps only the country; only while "
                "CLOSE_KNIT_VISITOR_COUNTRY is on.")


def markers(title: str, sql: str, x: int, y: int, w: int, h: int, description: str, location: dict, view: dict) -> dict:
    """A geomap with one circle per place, sized and labelled by its people."""
    p = panel("geomap", title, sql, x, y, w, h, description=description)
    p["options"] = {
        "view": {"id": "coords", **view},
        "controls": {"showZoom": True, "mouseWheelZoom": True, "showAttribution": True},
        "basemap": {"type": "osm-standard", "name": "OpenStreetMap"},
        "layers": [{"type": "markers", "name": "People", "tooltip": True, "location": location,
                    "config": {"showLegend": True,
                               "style": {"size": {"field": "people", "fixed": 5, "min": 6, "max": 36},
                                         "color": {"fixed": "blue"}, "opacity": 0.6,
                                         "text": {"mode": "field", "field": "people", "fixed": ""},
                                         "textConfig": {"fontSize": 11, "textAlign": "center", "textBaseline": "middle"}}}}],
    }
    return p


def countries(title: str, sql: str, x: int, y: int, w: int, h: int, description: str) -> dict:
    # Grafana's own country gazetteer: two-letter codes, as DB-IP gives them.
    return markers(title, sql, x, y, w, h, description,
                   {"mode": "lookup", "lookup": "country", "gazetteer": "public/gazetteer/countries.json"},
                   {"lat": 35, "lon": 0, "zoom": 1.4})


# Where a UK region's circle sits: roughly its middle (the names ip_uk_region keeps, migration 142).
UK_REGIONS = (("North East", 55.0, -1.9), ("North West", 54.0, -2.6), ("Yorkshire and The Humber", 53.95, -1.25),
              ("East Midlands", 52.95, -0.85), ("West Midlands", 52.5, -2.3), ("East of England", 52.2, 0.45),
              ("London", 51.5, -0.12), ("South East", 51.25, -0.7), ("South West", 50.9, -3.4),
              ("Wales", 52.3, -3.75), ("Scotland", 56.8, -4.2), ("Northern Ireland", 54.65, -6.7))
UK_REGION_VALUES = ", ".join(f"('{name}', {lat}, {lng})" for name, lat, lng in UK_REGIONS)


def uk_regions(title: str, sql: str, x: int, y: int, w: int, h: int, description: str) -> dict:
    return markers(title, sql, x, y, w, h, description,
                   {"mode": "coords", "latitude": "lat", "longitude": "lng"}, {"lat": 54.3, "lon": -2.5, "zoom": 4.8})


def heatmap(title: str, sql: str, x: int, y: int, w: int, h: int, description: str) -> dict:
    p = panel("geomap", title, sql, x, y, w, h, description=description)
    p["options"] = {
        "view": {"id": "coords", "lat": 51.505, "lon": -0.11, "zoom": 10.2},
        "controls": {"showZoom": True, "mouseWheelZoom": True, "showAttribution": True},
        # OpenStreetMap raster tiles: Grafana's default CARTO basemap now needs an API key.
        "basemap": {"type": "osm-standard", "name": "OpenStreetMap"},
        "layers": [{"type": "heatmap", "name": "Map views", "tooltip": True,
                    "location": {"mode": "coords", "latitude": "lat", "longitude": "lng"},
                    "config": {"blur": 22, "radius": 12, "weight": {"field": "views", "fixed": 1, "min": 0, "max": 1}}}],
    }
    return p


def content() -> dict:
    web = f"{WEB} AND visitor_id IS NOT NULL"
    p = [
        row("Time spent", 0),
        stat("Engaged hours, 7 days", "SELECT sum((props->>'seconds')::numeric) / 3600 FROM product_event WHERE name = 'engagement' AND occurred_at >= now() - interval '7 days'",
             0, 1, "Hours with the tab visible and the reader active in the last 30 s, all people.", unit="h", w=6),
        stat("Minutes a person spends a day", """SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY seconds) / 60 FROM (
             SELECT visitor_id, occurred_at::date, sum((props->>'seconds')::numeric) AS seconds FROM product_event
             WHERE name = 'engagement' AND visitor_id IS NOT NULL AND occurred_at >= now() - interval '7 days' GROUP BY 1, 2) d""",
             6, 1, "Median engaged minutes per person on the days they came, last 7 days.", unit="m", w=6),
        stat("Visit length", """SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM last - first)) FROM (
             SELECT session_id, min(occurred_at) AS first, max(occurred_at) AS last FROM product_event
             WHERE channel = 'web' AND session_id IS NOT NULL AND occurred_at >= now() - interval '7 days' GROUP BY 1
             HAVING count(*) > 1) v""",
             12, 1, "Median time from a visit's first to last event (wall-clock, idle included), last 7 days.", unit="s", w=6),
        stat("Map views, 7 days", "SELECT count(*) FROM product_event WHERE name = 'map_view' AND occurred_at >= now() - interval '7 days'",
             18, 1, "Pans and zooms people made (at most one counted every 2 s).", w=6),
        series("Engaged hours per day", """SELECT $__timeGroupAlias(occurred_at, 1d), sum((props->>'seconds')::numeric) / 3600 AS "hours"
               FROM product_event WHERE name = 'engagement' AND $__timeFilter(occurred_at) GROUP BY 1 ORDER BY 1""",
               0, 5, 8, "Total engaged time across everyone.", bars=True),
        bars("Time by page (minutes)", """SELECT props->>'path' AS page, round(sum((props->>'seconds')::numeric) / 60) AS minutes
             FROM product_event WHERE name = 'engagement' AND $__timeFilter(occurred_at) GROUP BY 1 ORDER BY minutes DESC LIMIT 12""",
             8, 5, 8, 8, "Where the time goes: / is the map; homes and postcodes are templates."),
        bars("Time by map layer (minutes)", """SELECT props->>'layer' AS layer, round(sum((props->>'seconds')::numeric) / 60) AS minutes
             FROM product_event WHERE name = 'layer_time' AND $__timeFilter(occurred_at) GROUP BY 1 ORDER BY minutes DESC LIMIT 15""",
             16, 5, 8, 8, "Engaged time on the map, split by the layer on screen. custom:<slug> is a ready-made criterion, custom:own one people built."),
        row("Analytics people open", 13),
        table("Top analytics (map layers)", f"""SELECT {LAYER_NAME} AS analytic,
              count(DISTINCT {PERSON}) FILTER (WHERE NOT coalesce((props->>'initial')::boolean, false)) AS "people who chose it",
              count(*) FILTER (WHERE NOT coalesce((props->>'initial')::boolean, false)) AS "times chosen",
              count(*) FILTER (WHERE (props->>'initial')::boolean) AS "opened with the page"
              FROM product_event WHERE name = 'layer_view' AND $__timeFilter(occurred_at) GROUP BY 1 ORDER BY 2 DESC, 4 DESC LIMIT 25""",
              0, 14, 12, 10, "Built-in metrics, My match (personal-match) and custom criteria. 'Opened with the page' is the layer a link or the default showed."),
        table("Custom criteria: ready-made and people's own", """SELECT props->>'custom' AS kind, coalesce(props->>'preset', props->>'label', '?') AS criterion,
              count(DISTINCT coalesce(visitor_id::text, session_id)) AS people, count(*) AS times
              FROM product_event WHERE name = 'layer_view' AND props->>'layer' = 'custom' AND $__timeFilter(occurred_at)
              GROUP BY 1, 2 ORDER BY people DESC LIMIT 20""",
              12, 14, 12, 10, "preset = one of the ready-made criteria (by slug); own = built by the reader from neutral place types (its label)."),
        table("Sub-views inside a topic", """SELECT props->>'layer' AS topic, props->>'view' AS view, count(DISTINCT visitor_id) AS people, count(*) AS times
              FROM product_event WHERE name = 'layer_subview' AND $__timeFilter(occurred_at) GROUP BY 1, 2 ORDER BY times DESC LIMIT 20""",
              0, 24, 12, 8, "Views and scales picked within a map topic."),
        bars("Area page cards opened", """SELECT props->>'section' AS card, count(DISTINCT visitor_id) AS people FROM product_event
             WHERE name = 'section_open' AND $__timeFilter(occurred_at) GROUP BY 1 ORDER BY people DESC""",
             12, 24, 12, 8, "Cards on the full area page (price, sales, living, schools, around, environment, planning, council, home); 'all' is Open all."),
        row("Places people look at", 32),
        heatmap("Where people look on the map", """SELECT (props->>'lat')::float AS lat, (props->>'lng')::float AS lng, count(*) AS views
                FROM product_event WHERE name = 'map_view' AND props ? 'lat' AND $__timeFilter(occurred_at) GROUP BY 1, 2""",
                0, 33, 14, 14, "Centres of the map after people's own pans and zooms, to about a kilometre."),
        table("Top areas", f"""WITH v AS (
              SELECT props->>'area' AS area, {PERSON} AS who FROM product_event
              WHERE name IN ('area_select', 'area_open', 'section_open') AND props ? 'area' AND $__timeFilter(occurred_at)
              UNION ALL
              SELECT 'uk:lsoa:' || substring(props->>'path' FROM '^/area/lsoa/([A-Z0-9]+)'), {PERSON} FROM product_event
              WHERE name = 'page_view' AND props->>'path' ~ '^/area/lsoa/' AND $__timeFilter(occurred_at))
            SELECT {AREA_TITLE} AS area, v.area AS id, count(DISTINCT who) AS people, count(*) AS looks
            FROM v LEFT JOIN area_label l ON l.geography_id = v.area GROUP BY 1, 2 ORDER BY people DESC, looks DESC LIMIT 25""",
              14, 33, 10, 14, "Areas selected on the map, the ranking or search, opened from a shortlist, or read on their page."),
        bars("Zoom levels people use", """SELECT 'zoom ' || lpad(floor((props->>'zoom')::float)::int::text, 2, '0') AS zoom, count(*) AS views FROM product_event
             WHERE name = 'map_view' AND $__timeFilter(occurred_at) GROUP BY 1 ORDER BY 1""",
             0, 47, 8, 9, "10 ≈ all London, 13 ≈ a neighbourhood, 16 ≈ streets."),
        bars("How areas get selected", """SELECT props->>'from' AS "from", count(*) AS times FROM product_event
             WHERE name = 'area_select' AND $__timeFilter(occurred_at) GROUP BY 1 ORDER BY times DESC""",
             8, 47, 6, 9, "map = a click on the map; ranking = My match list; search; match_map = shortlist pins; panel = a neighbouring area link."),
        table("Zones people set in Find my area", """SELECT props->>'kind' AS kind, coalesce(props->>'place', CASE WHEN props ? 'lat' THEN 'drawn near ' || (props->>'lat') || ', ' || (props->>'lng') END) AS place,
              count(*) FILTER (WHERE props->>'action' = 'add') AS added, count(*) FILTER (WHERE props->>'action' = 'remove') AS removed,
              count(DISTINCT visitor_id) AS people FROM product_event WHERE name = 'zone_change' AND $__timeFilter(occurred_at)
              GROUP BY 1, 2 ORDER BY added DESC LIMIT 20""",
              14, 47, 10, 9, "Stations, boroughs and neighbourhoods by name; a drawn shape by its rough centre."),
        table("Pages people open", """WITH v AS (
              SELECT props->>'path' AS path, coalesce(visitor_id::text, session_id) AS who FROM product_event
              WHERE name = 'page_view' AND props->>'path' <> '/' AND $__timeFilter(occurred_at))
            SELECT split_part(v.path, '/', 2) AS kind,
              coalesce(l.friendly_name || coalesce(' · ' || l.postcode_district, ''), v.path) AS page,
              count(DISTINCT who) AS people, count(*) AS views
            FROM v LEFT JOIN area_label l ON v.path ~ '^/area/(lad|msoa|lsoa)/'
              AND l.geography_id = regexp_replace(v.path, '^/area/(lad|msoa|lsoa)/([A-Z0-9]+).*$', 'uk:\\1:\\2')
            GROUP BY 1, 2 ORDER BY people DESC, views DESC LIMIT 30""",
              0, 56, 24, 10, "Every page but the map (/), area pages by name. A postcode or a home is only its template "
              "(/postcode/:code, /property/:id): the page never sends which one (web/src/lib/usage.ts pagePath)."),
        row("Searches", 66),
        table("What people type", """SELECT props->>'query' AS query, count(*) AS times, count(DISTINCT visitor_id) AS people,
              mode() WITHIN GROUP (ORDER BY props->>'kind') AS "usually chose"
              FROM product_event WHERE name = 'search' AND props ? 'query' AND $__timeFilter(occurred_at) GROUP BY 1 ORDER BY times DESC LIMIT 25""",
              0, 67, 8, 10, "Typed text that led to a chosen result: words as typed, a postcode as its district, anything with a house number as [with digits]."),
        table("What they chose", f"""SELECT props->>'kind' AS kind, coalesce(props->>'label', {AREA_TITLE.replace('v.area', "props->>'area'")}, props->>'district') AS place,
              count(*) AS times FROM product_event LEFT JOIN area_label l ON l.geography_id = props->>'area'
              WHERE name = 'search' AND $__timeFilter(occurred_at) GROUP BY 1, 2 ORDER BY times DESC LIMIT 25""",
              8, 67, 8, 10, "An area by name; a home, street or postcode only by its district."),
        table("Searches that found nothing", """SELECT props->>'query' AS query, count(*) AS times FROM product_event
              WHERE name = 'search_empty' AND $__timeFilter(occurred_at) GROUP BY 1 ORDER BY times DESC LIMIT 25""",
              16, 67, 8, 10, "Where search lets people down."),
        row("Saved images", 77),
        table("Save image and Save story", f"""SELECT props->>'page' AS page, props->>'format' AS format, props->>'method' AS method,
              count(DISTINCT {PERSON}) AS people, count(*) AS saves FROM product_event
              WHERE name = 'share_save' AND $__timeFilter(occurred_at) GROUP BY 1, 2, 3 ORDER BY saves DESC""",
              0, 78, 24, 8, "download = the PNG downloaded; sheet = a phone's share sheet took it; fallback = the picture opened to save by hand; cancelled = the sheet was closed."),
        *controls_row(86),
    ]
    return dashboard("close-knit-content", "Close Knit · What people look at",
                     "Time spent, the analytics and places people open, map use, searches, controls and panels (docs/product-analytics.md).", p, "now-30d")


# Who could have pressed a control, by its surface (the first part of its id): people on that kind of page, people who
# opened that panel, or who opened an area. Without this a zero says nothing: nobody may have seen the page.
SURFACE_OF_PAGE = """CASE WHEN props->>'path' = '/' THEN 'map' WHEN props->>'path' LIKE '/area/%' THEN 'area'
    WHEN props->>'path' LIKE '/school%' THEN 'school' WHEN props->>'path' LIKE '/rankings%' THEN 'rankings'
    WHEN props->>'path' LIKE '/agents%' THEN 'agents' WHEN props->>'path' LIKE '/guide%' THEN 'guide' END"""


def controls_row(y: int) -> list[dict]:
    catalogue = json.loads(UI_CONTROLS.read_text())
    values = ", ".join(f"('{control}', '{control.split('.')[0]}')" for control in catalogue)
    return [
        row("Controls and panels", y),
        table("Panels opened vs used", f"""WITH visits AS (SELECT props->>'panel' AS panel, session_id,
              bool_or((props->>'used')::boolean) AS used FROM product_event
              WHERE name = 'panel_close' AND props->>'from' <> 'auto' AND $__timeFilter(occurred_at) GROUP BY session_id, props->>'panel'),
              lengths AS (SELECT props->>'panel' AS panel, percentile_cont(0.5) WITHIN GROUP (ORDER BY (props->>'seconds')::numeric) AS seconds
              FROM product_event WHERE name = 'panel_close' AND props->>'from' <> 'auto' AND $__timeFilter(occurred_at) GROUP BY 1),
              map AS (SELECT count(DISTINCT session_id) AS visits FROM product_event
              WHERE name = 'page_view' AND props->>'path' = '/' AND $__timeFilter(occurred_at))
              SELECT v.panel, (SELECT visits FROM map) AS "map visits", count(*) AS opened,
              round(100.0 * count(*) / nullif((SELECT visits FROM map), 0), 1) AS "% of map visits",
              count(*) FILTER (WHERE used) AS used, count(*) FILTER (WHERE NOT used) AS "chose nothing",
              round(100.0 * count(*) FILTER (WHERE NOT used) / count(*), 1) AS "% chose nothing",
              round(max(l.seconds)) AS "median seconds open"
              FROM visits v JOIN lengths l ON l.panel = v.panel GROUP BY v.panel ORDER BY opened DESC""",
              0, y + 1, 24, 6, "Per visit, panels a person opened (not ones the page opened from an address). Low % of map visits: the button may be hard to find. "
              "High % chose nothing: people look in and find nothing to do. A visit that came back to a panel counts once; seconds are per stretch on screen, wall clock."),
        table("Clicks per control", f"""SELECT props->>'control' AS control, count(DISTINCT {PERSON}) AS people, count(*) AS clicks
              FROM product_event WHERE name = 'ui_click' AND $__timeFilter(occurred_at) GROUP BY 1 ORDER BY people DESC, clicks DESC LIMIT 60""",
              0, y + 7, 8, 12, "Controls by their fixed id (api/area_api/ui_controls.json), never the words on them."),
        table("Choices inside a control", f"""SELECT props->>'control' AS control, props->>'value' AS choice, count(DISTINCT {PERSON}) AS people, count(*) AS clicks
              FROM product_event WHERE name = 'ui_click' AND props ? 'value' AND $__timeFilter(occurred_at) GROUP BY 1, 2 ORDER BY clicks DESC LIMIT 60""",
              8, y + 7, 8, 12, "Which layer, tab or chip: a code's id, never its label."),
        table("Controls with no clicks", f"""WITH catalogue AS (SELECT * FROM (VALUES {values}) AS c(control, surface)),
              clicked AS (SELECT DISTINCT props->>'control' AS control FROM product_event WHERE name = 'ui_click' AND $__timeFilter(occurred_at)),
              reached AS (SELECT {PERSON} AS person, {SURFACE_OF_PAGE} AS surface FROM product_event WHERE name = 'page_view' AND $__timeFilter(occurred_at)
              UNION ALL SELECT {PERSON}, 'site' FROM product_event WHERE name = 'page_view' AND $__timeFilter(occurred_at)
              UNION ALL SELECT {PERSON}, props->>'panel' FROM product_event WHERE name = 'panel_open' AND $__timeFilter(occurred_at)
              UNION ALL SELECT {PERSON}, 'area' FROM product_event WHERE name = 'area_open' AND $__timeFilter(occurred_at))
              SELECT c.control, c.surface, count(DISTINCT r.person) AS "people who could have" FROM catalogue c
              LEFT JOIN reached r ON r.surface = c.surface WHERE c.control NOT IN (SELECT control FROM clicked)
              GROUP BY 1, 2 ORDER BY 3 DESC, 1""",
              16, y + 7, 8, 12, "Controls in the catalogue nobody pressed in the period. Read the last column first: 0 people means nobody reached that page or panel, so the zero says nothing about the control. Some show only in some states (a phone, an area with data)."),
    ]


def rendered() -> dict[str, str]:
    return {f"{name}.json": json.dumps(build(), indent=2, ensure_ascii=False) + "\n"
            for name, build in (("product", product), ("agents", agents), ("journeys", journeys), ("content", content),
                                ("feedback", feedback), ("traffic", traffic))}


def main(argv: list[str]) -> int:
    files = rendered()
    if "--check" in argv:
        stale = [name for name, text in files.items() if not (OUT / name).exists() or (OUT / name).read_text() != text]
        if stale:
            print(f"grafana_dashboards: out of date: {', '.join(stale)} (run without --check)", file=sys.stderr)
            return 1
        return 0
    OUT.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (OUT / name).write_text(text)
    print(f"wrote {', '.join(files)} to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
