"""Anonymous daily counts kept for good: usage_daily, mcp_call_daily and feedback_daily (migration 150).

Raw rows keep their retention (usage, call_notes, feedback and site_feedback RETENTION_DAYS). Each purge first
calls before_purge, which counts here every day it is about to delete and refreshes yesterday and today, in the
purge's own transaction: no day is purged unrolled, and a failed count purges nothing. These tables are never
purged. A day is replaced as a whole, but never by fewer rows or events than are stored for it (a partly purged
or partly read day) unless forced, and never by an empty one. docs/product-analytics.md "Daily counts kept for good".

  python -m area_api.rollups run [--force] [DAY ...]   yesterday and today (UTC), or these days
  python -m area_api.rollups backfill [--force]         every day the raw tables still hold
"""
from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable, Iterable

from . import usage

logger = logging.getLogger(__name__)

# A country, UK region, page kind or unknown referring site fewer people used in a day is counted as "other".
FEWEST_PEOPLE = 3
TRAFFIC_SQL = "CASE WHEN {value} IN ('team', 'tech') THEN {value} ELSE 'live' END"
# Referring sites named by area_api.usage: an assistant or a search engine never singles anyone out.
KNOWN_SOURCES = usage.AI_SOURCES + usage.SEARCH_SOURCES


def family_sql(column: str) -> str:
    """area_api.usage.client_family in SQL, from the same patterns."""
    cases = " ".join(f"WHEN {column} ~* '{pattern.pattern}' THEN '{family}'" for family, pattern in usage.CLIENT_FAMILIES)
    return f"CASE {cases} ELSE 'other' END"


def _quoted(values: Iterable[str]) -> str:
    return ", ".join(f"'{value}'" for value in values)


@dataclass(frozen=True)
class Rollup:
    source: str  # the raw table
    stamp: str  # its timestamp column
    table: str  # the daily table
    scope: str  # the daily table's rows this source owns
    columns: tuple[str, ...]
    total: str  # the day's events, over the daily table's rows
    select: str  # the day's rows, for %(day)s from %(start)s to %(end)s


# ---- product_event -> usage_daily ------------------------------------------------------------------------------

USAGE_DIMENSIONS = {"name": "text", "page": "text", "source": "text", "source_group": "text", "device": "text",
                    "country": "text", "region": "text", "tool": "text", "family": "text", "ok": "boolean",
                    "code": "text"}
# slice: (its dimensions, the events it counts)
USAGE_SLICES = {
    "all": ((), "true"),
    "event": (("name",), "true"),
    "device": (("device",), "channel = 'web'"),
    "source": (("source", "source_group"), "name = 'page_view'"),
    "country": (("country",), "country IS NOT NULL"),
    "region": (("region",), "region IS NOT NULL"),
    "page": (("page",), "page IS NOT NULL"),
    "tool": (("tool",), "name = 'tool_call'"),
    "tool_code": (("tool", "ok", "code"), "name = 'tool_call'"),
    "client": (("name", "family"), "family IS NOT NULL"),
}
USAGE_COUNTS = ("events", "visitors", "sessions", "people", "ms_p50", "ms_p95")

_EVENTS = f"""
e AS (
    SELECT channel, name, visitor_id, session_id, coalesce(visitor_id::text, session_id) AS person, device,
        {TRAFFIC_SQL.format(value="props->>'traffic'")} AS traffic,
        CASE WHEN name = 'page_view' THEN coalesce(nullif(split_part(props->>'path', '/', 2), ''), 'home') END AS page,
        CASE WHEN name = 'page_view' THEN lower(props->>'source') END AS source,
        CASE WHEN name = 'page_view' AND props->>'source_group' IN ('ai', 'search') THEN props->>'source_group' END
            AS source_group,
        CASE WHEN name = 'page_view' AND props->>'country' ~ '^[A-Z]{{2}}$' THEN props->>'country' END AS country,
        CASE WHEN name = 'page_view' AND props->>'country' = 'GB' AND char_length(props->>'region') BETWEEN 2 AND 40
            THEN props->>'region' END AS region,
        CASE WHEN name = 'tool_call' AND props->>'tool' ~ '^[a-z_]{{2,40}}$' THEN props->>'tool' END AS tool,
        CASE WHEN name IN ('tool_call', 'mcp_connect') THEN {family_sql("props->>'client'")} END AS family,
        CASE WHEN name = 'tool_call' AND props->>'ok' IN ('true', 'false') THEN (props->>'ok')::boolean END AS ok,
        CASE WHEN name = 'tool_call' THEN left(props->>'code', 60) END AS code,
        CASE WHEN name = 'tool_call' AND props->>'ms' ~ '^[0-9]{{1,9}}$' THEN (props->>'ms')::int END AS ms
    FROM product_event WHERE occurred_at >= %(start)s AND occurred_at < %(end)s),
kept AS (
    SELECT dim, value FROM (
        SELECT 'page' AS dim, page AS value, person FROM e WHERE page ~ '^[a-z0-9-]{{1,30}}$'
        UNION ALL SELECT 'source', source, person FROM e WHERE source ~ '^[a-z0-9][a-z0-9.-]{{0,39}}$'
        UNION ALL SELECT 'country', country, person FROM e WHERE country IS NOT NULL
        UNION ALL SELECT 'region', region, person FROM e WHERE region IS NOT NULL) seen
    GROUP BY dim, value HAVING count(DISTINCT person) >= {FEWEST_PEOPLE}),
f AS (
    SELECT e.channel, e.traffic, e.name, e.visitor_id, e.session_id, e.person, e.device, e.source_group, e.tool,
        e.family, e.ok, e.code, e.ms,
        CASE WHEN e.page IS NULL THEN NULL WHEN kp.value IS NOT NULL THEN e.page ELSE 'other' END AS page,
        CASE WHEN e.source IS NULL THEN NULL WHEN e.source IN ({_quoted(KNOWN_SOURCES)}) OR ks.value IS NOT NULL
            THEN e.source ELSE 'other' END AS source,
        CASE WHEN e.country IS NULL THEN NULL WHEN kc.value IS NOT NULL THEN e.country ELSE 'other' END AS country,
        CASE WHEN e.region IS NULL THEN NULL WHEN kr.value IS NOT NULL THEN e.region ELSE 'other' END AS region
    FROM e
    LEFT JOIN kept kp ON kp.dim = 'page' AND kp.value = e.page
    LEFT JOIN kept ks ON ks.dim = 'source' AND ks.value = e.source
    LEFT JOIN kept kc ON kc.dim = 'country' AND kc.value = e.country
    LEFT JOIN kept kr ON kr.dim = 'region' AND kr.value = e.region)"""


def _usage_slice(slice_: str, dimensions: tuple[str, ...], where: str) -> str:
    columns = ", ".join(name if name in dimensions else f"NULL::{kind} AS {name}" for name, kind in USAGE_DIMENSIONS.items())
    return (f"SELECT %(day)s::date AS day, '{slice_}' AS slice, channel, traffic, {columns}, count(*) AS events, "
            "count(DISTINCT visitor_id) AS visitors, count(DISTINCT session_id) AS sessions, "
            "count(DISTINCT person) AS people, round(percentile_cont(0.5) WITHIN GROUP (ORDER BY ms))::int AS ms_p50, "
            "round(percentile_cont(0.95) WITHIN GROUP (ORDER BY ms))::int AS ms_p95 "
            f"FROM f WHERE {where} GROUP BY {', '.join(('channel', 'traffic') + dimensions)}")


USAGE_SELECT = f"WITH {_EVENTS.strip()}\n" + "\nUNION ALL ".join(
    _usage_slice(name, dimensions, where) for name, (dimensions, where) in USAGE_SLICES.items())

# ---- mcp_call_note -> mcp_call_daily, mcp_feedback and site_feedback -> feedback_daily --------------------------

CALL_SELECT = f"""SELECT %(day)s::date AS day, {TRAFFIC_SQL.format(value="traffic")} AS traffic, tool,
    {family_sql("client")} AS family, ok, left(code, 60) AS code, rating, count(*) AS calls,
    count(DISTINCT session_id) AS sessions, count(intent) AS intents
FROM mcp_call_note WHERE created_at >= %(start)s AND created_at < %(end)s GROUP BY 2, 3, 4, 5, 6, 7"""
MCP_FEEDBACK_SELECT = f"""SELECT %(day)s::date AS day, 'mcp' AS channel, {TRAFFIC_SQL.format(value="traffic")} AS traffic,
    kind, NULL::text AS surface, NULL::text AS target, rating, NULL::smallint AS vote, count(*) AS items
FROM mcp_feedback WHERE created_at >= %(start)s AND created_at < %(end)s GROUP BY 3, 4, 7"""
SITE_FEEDBACK_SELECT = f"""SELECT %(day)s::date AS day, 'web' AS channel, {TRAFFIC_SQL.format(value="traffic")} AS traffic,
    kind, surface, target, rating, vote, count(*) AS items
FROM site_feedback WHERE created_at >= %(start)s AND created_at < %(end)s GROUP BY 3, 4, 5, 6, 7, 8"""
FEEDBACK_COLUMNS = ("day", "channel", "traffic", "kind", "surface", "target", "rating", "vote", "items")

ROLLUPS: dict[str, Rollup] = {
    "product_event": Rollup("product_event", "occurred_at", "usage_daily", "true",
                            ("day", "slice", "channel", "traffic", *USAGE_DIMENSIONS, *USAGE_COUNTS),
                            "sum(events) FILTER (WHERE slice = 'all')", USAGE_SELECT),
    "mcp_call_note": Rollup("mcp_call_note", "created_at", "mcp_call_daily", "true",
                            ("day", "traffic", "tool", "family", "ok", "code", "rating", "calls", "sessions", "intents"),
                            "sum(calls)", CALL_SELECT),
    "mcp_feedback": Rollup("mcp_feedback", "created_at", "feedback_daily", "channel = 'mcp'", FEEDBACK_COLUMNS,
                           "sum(items)", MCP_FEEDBACK_SELECT),
    "site_feedback": Rollup("site_feedback", "created_at", "feedback_daily", "channel = 'web'", FEEDBACK_COLUMNS,
                            "sum(items)", SITE_FEEDBACK_SELECT),
}


# ---- Rolling a day --------------------------------------------------------------------------------------------

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _bounds(day: date) -> dict[str, Any]:
    start = datetime.combine(day, time(), timezone.utc)
    return {"day": day, "start": start, "end": start + timedelta(days=1)}


def lock(connection: Any, rollup: Rollup) -> None:
    """One roller per source at a time (several API processes purge), until the transaction ends."""
    connection.execute("-- rollups:lock\nSELECT pg_advisory_xact_lock(hashtext(%s))", (f"rollups:{rollup.source}",))


def held_days(connection: Any, rollup: Rollup, before: datetime, since: datetime | None = None) -> list[date]:
    """The UTC days with raw rows before `before` or from `since` on."""
    rows = connection.execute(
        f"-- rollups:days\nSELECT DISTINCT ({rollup.stamp} AT TIME ZONE 'UTC')::date AS day FROM {rollup.source} "
        f"WHERE {rollup.stamp} < %(before)s OR {rollup.stamp} >= %(since)s ORDER BY 1",
        {"before": before, "since": since or before})
    return [row["day"] for row in rows]


def roll_day(connection: Any, rollup: Rollup, day: date, force: bool = False) -> dict[str, Any]:
    """Count one UTC day of the raw table into its daily table, replacing that day's rows unless the new count has
    fewer rows or events than the stored one (force overrides that) or is empty. The caller's transaction holds
    the whole replacement."""
    params = _bounds(day)
    columns = ", ".join(rollup.columns)
    connection.execute("-- rollups:drop\nDROP TABLE IF EXISTS pg_temp.rollup_fresh")
    connection.execute(f"-- rollups:fresh\nCREATE TEMP TABLE rollup_fresh (LIKE {rollup.table}) ON COMMIT DROP")
    connection.execute(f"-- rollups:count\nINSERT INTO rollup_fresh ({columns}) {rollup.select}", params)
    counts = dict(list(connection.execute(
        f"""-- rollups:compare
        SELECT (SELECT count(*) FROM rollup_fresh) AS rows,
               (SELECT coalesce({rollup.total}, 0) FROM rollup_fresh) AS events,
               (SELECT count(*) FROM {rollup.table} WHERE day = %(day)s AND {rollup.scope}) AS stored_rows,
               (SELECT coalesce({rollup.total}, 0) FROM {rollup.table} WHERE day = %(day)s AND {rollup.scope})
                   AS stored_events""", params))[0])
    shrinks = counts["rows"] < counts["stored_rows"] or counts["events"] < counts["stored_events"]
    replaced = counts["rows"] > 0 and (force or not shrinks)
    if replaced:
        connection.execute(f"-- rollups:delete\nDELETE FROM {rollup.table} WHERE day = %(day)s AND {rollup.scope}",
                           params)
        connection.execute(f"-- rollups:insert\nINSERT INTO {rollup.table} ({columns}) SELECT {columns} FROM rollup_fresh")
    connection.execute("-- rollups:drop\nDROP TABLE IF EXISTS pg_temp.rollup_fresh")
    return {"table": rollup.table, "source": rollup.source, "day": day, "replaced": replaced, **counts}


def before_purge(connection: Any, source: str, cutoff: datetime) -> list[dict[str, Any]]:
    """Count every day a purge of rows before `cutoff` touches, and yesterday and today, before it runs. Call it in
    the purge's transaction: it raises rather than let a day go uncounted."""
    rollup = ROLLUPS[source]
    lock(connection, rollup)
    through = datetime.combine(cutoff.astimezone(timezone.utc).date() + timedelta(days=1), time(), timezone.utc)
    recent = datetime.combine(_now().date() - timedelta(days=1), time(), timezone.utc)
    results = [roll_day(connection, rollup, day) for day in held_days(connection, rollup, through, recent)]
    for result in results:
        if not result["replaced"]:
            logger.debug("%s %s kept as stored: %s", rollup.table, result["day"], result)
    return results


def run(connect: Callable[[], Any], days: Iterable[date] | None = None, force: bool = False) -> list[dict[str, Any]]:
    """Count the given days (default: every day the raw tables hold), each day and source in its own transaction."""
    wanted = sorted(set(days)) if days is not None else None
    results = []
    for rollup in ROLLUPS.values():
        if wanted is None:
            with connect() as connection:
                held = held_days(connection, rollup, _now() + timedelta(days=1))
        for day in wanted if wanted is not None else held:
            with connect() as connection:
                lock(connection, rollup)
                results.append(roll_day(connection, rollup, day, force))
    return results


def backfill(connect: Callable[[], Any], force: bool = False) -> list[dict[str, Any]]:
    """Every day still held in the raw tables (the first time, after migration 150)."""
    return run(connect, None, force)


def _report(results: list[dict[str, Any]]) -> None:
    for result in results:
        verdict = "replaced" if result["replaced"] else "kept as stored"
        print(f"{result['table']} {result['day']} ({result['source']}): {verdict}; counted {result['rows']} rows, "
              f"{result['events']} events; stored {result['stored_rows']} rows, {result['stored_events']} events")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m area_api.rollups", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    running = commands.add_parser("run", help="count yesterday and today (UTC), or the days given")
    running.add_argument("days", nargs="*", type=date.fromisoformat, metavar="DAY")
    filling = commands.add_parser("backfill", help="count every day the raw tables still hold")
    for command in (running, filling):
        command.add_argument("--force", action="store_true",
                             help="replace a day even with fewer rows or events than are stored for it")
    args = parser.parse_args(argv)

    from .repository import close_pool, evidence_connection

    try:
        if args.command == "backfill":
            _report(backfill(evidence_connection, args.force))
        else:
            today = _now().date()
            _report(run(evidence_connection, args.days or [today - timedelta(days=1), today], args.force))
        return 0
    finally:
        close_pool()


if __name__ == "__main__":
    raise SystemExit(main())
