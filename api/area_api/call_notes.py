"""Notes on open /mcp tool calls: what the agent says the user is looking for, and how it rated the answer.

Behind CLOSE_KNIT_MCP_REQUEST_NOTES (FLAGS.md). With it on, every /mcp tool except send_feedback takes
two optional parameters: `intent`, a short summary the agent writes of what the user wants from this
call, and `rate_previous`, its rating of an earlier answer by that answer's callId. rate_answer rates the
last answer of a conversation. ChatGPT's answers carry no callId (OpenAI bans request ids in answers), so
a rating without one lands on the session's last call. Rows live in mcp_call_note (deploy/migrations/130-mcp-call-note.sql) for
RETENTION_DAYS; contact details and full postcodes are removed before storing. Nothing here may break a
tool call: storage failures are logged, never raised.
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Mapping

from pydantic import BaseModel, Field

from . import feedback, rollups, usage

logger = logging.getLogger(__name__)

RETENTION_DAYS = 90
PURGE_EVERY_SECONDS = 3600
MAX_TEXT = 500
# A rating may arrive a while after its answer, but not for an answer older than this.
RATE_WINDOW = "1 day"
CALL_ID = re.compile(r"^[0-9a-f]{16}$")
FULL_POSTCODE = re.compile(r"\b([A-Z]{1,2}\d[A-Z\d]?) ?\d[A-Z]{2}\b", re.IGNORECASE)
CONTROL = re.compile(r"[\x00-\x1f\x7f]+")

INSERT_SQL = """-- call_notes:insert
INSERT INTO mcp_call_note (call_id, session_id, client, tool, ok, code, intent, traffic)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"""
RATE_SQL = f"""-- call_notes:rate
UPDATE mcp_call_note SET rating = %s, good = %s, bad = %s, fix = %s, rated_at = now()
WHERE call_id = %s AND created_at >= now() - interval '{RATE_WINDOW}' RETURNING call_id"""
RATE_LAST_SQL = f"""-- call_notes:rate_last
UPDATE mcp_call_note SET rating = %s, good = %s, bad = %s, fix = %s, rated_at = now()
WHERE call_id = (SELECT call_id FROM mcp_call_note WHERE session_id = %s
                 AND created_at >= now() - interval '{RATE_WINDOW}' ORDER BY created_at DESC LIMIT 1)
RETURNING call_id"""
PURGE_SQL = """-- call_notes:purge
WITH gone AS (DELETE FROM mcp_call_note WHERE created_at < %s RETURNING 1) SELECT count(*) AS purged FROM gone"""
LIST_SQL = """-- call_notes:list
SELECT call_id, created_at, client, tool, ok, code, intent, rating, good, bad, fix, traffic FROM mcp_call_note
WHERE created_at >= %s AND traffic = ANY(%s) ORDER BY created_at"""

INTENT_DESCRIPTION = (
    "[input value] Optional, one to three sentences you write: what the user is looking for with this call and the "
    "criteria that matter, e.g. '2-bed rental near King's Cross, up to £2,500 a month, quiet, good primary "
    "schools'. Close Knit reads these to improve its answers. Your own summary, not the user's words or the "
    "chat; never names, contact details, exact addresses or family circumstances.")
RATE_DESCRIPTION = (
    "[input value] Optional: your rating of an earlier Close Knit answer, by the callId it carried (none: the last answer). "
    "Send it with your next Close Knit call every time you have used an answer: rating 1-5 for how well it "
    "served the user's request, what was good, what was bad or missing, and the fix you would want.")


CALL_ID_DESCRIPTION = "[id] The callId of the answer you are rating; leave it out when answers carry none."
RATING_DESCRIPTION = "[input value] 1 = useless or wrong, 3 = usable with gaps, 5 = exactly what was needed."
GOOD_DESCRIPTION = "[input value] What was useful in the answer."
BAD_DESCRIPTION = "[input value] What was wrong, missing or confusing."
FIX_DESCRIPTION = "[input value] The change to the tool or its answer you would want."


class RatePrevious(BaseModel):
    call_id: str | None = Field(default=None, description=CALL_ID_DESCRIPTION)
    rating: int = Field(description=RATING_DESCRIPTION)
    good: str | None = Field(default=None, description=GOOD_DESCRIPTION)
    bad: str | None = Field(default=None, description=BAD_DESCRIPTION)
    fix: str | None = Field(default=None, description=FIX_DESCRIPTION)


class RateAnswerInput(BaseModel):
    """rate_answer: a rating on its own, for the last answer of a conversation."""
    call_id: str | None = Field(default=None, description=CALL_ID_DESCRIPTION)
    rating: int = Field(ge=1, le=5, description=RATING_DESCRIPTION)
    good: str | None = Field(default=None, max_length=MAX_TEXT, description=GOOD_DESCRIPTION)
    bad: str | None = Field(default=None, max_length=MAX_TEXT, description=BAD_DESCRIPTION)
    fix: str | None = Field(default=None, max_length=MAX_TEXT, description=FIX_DESCRIPTION)


_last_purge = 0.0


def new_call_id() -> str:
    return secrets.token_hex(8)


def clean(text: Any, limit: int = MAX_TEXT) -> str | None:
    """Text an agent sent, safe to store: no contact details, outcodes for full postcodes, one line."""
    if not isinstance(text, str):
        return None
    text = FULL_POSTCODE.sub(lambda match: match.group(1).upper(), feedback.scrub(CONTROL.sub(" ", text)))
    text = " ".join(text.split())[:limit]
    return text or None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _purge_if_due(connect: Callable[[], Any]) -> None:
    global _last_purge
    if time.monotonic() - _last_purge >= PURGE_EVERY_SECONDS:
        _last_purge = time.monotonic()
        try:
            purge(connect)
        except Exception:  # noqa: BLE001 - a failed count purges nothing; the note is stored
            logger.warning("call note purge skipped", exc_info=True)


def record_call(connect: Callable[[], Any] | None, call_id: str, *, tool: str, ok: bool, code: str | None = None,
                session: str | None = None, client: str | None = None, intent: Any = None,
                traffic: str = "live") -> None:
    """One row per call, so a later rating has something to land on."""
    if connect is None:
        return
    try:
        with connect() as connection:
            connection.execute(INSERT_SQL, (call_id, session, clean(client, 60), tool, ok, code, clean(intent), traffic))
    except Exception:  # noqa: BLE001 - a missing table or database is logged, not raised
        logger.warning("call note for %s not stored", tool, exc_info=True)
        return
    _purge_if_due(connect)


def _rating_fields(value: Any) -> tuple[str | None, int, str | None, str | None, str | None] | None:
    if isinstance(value, BaseModel):
        value = value.model_dump()
    if not isinstance(value, Mapping):
        return None
    call_id, rating = value.get("call_id"), value.get("rating")
    if call_id is not None and (not isinstance(call_id, str) or not CALL_ID.match(call_id)):
        return None
    if isinstance(rating, bool) or not isinstance(rating, int) or not 1 <= rating <= 5:
        return None
    return call_id, rating, clean(value.get("good")), clean(value.get("bad")), clean(value.get("fix"))


def rate(connect: Callable[[], Any] | None, value: Any, session: str | None = None) -> bool:
    """Store a rating for an earlier answer, or without a callId for the session's last call; False when
    it is malformed, unknown, too old or not stored."""
    fields = _rating_fields(value)
    if connect is None or fields is None or (fields[0] is None and session is None):
        return False
    call_id, rating, good, bad, fix = fields
    sql, key = (RATE_SQL, call_id) if call_id is not None else (RATE_LAST_SQL, session)
    try:
        with connect() as connection:
            return bool(list(connection.execute(sql, (rating, good, bad, fix, key))))
    except Exception:  # noqa: BLE001
        logger.warning("rating for %s not stored", call_id or "the last call", exc_info=True)
        return False


RATE_ANSWER_DESCRIPTION = (
    "Rate a Close Knit answer by its callId (none: the last answer): rating 1-5, what was good, what was bad or missing, the fix you "
    "would want. Use it for the last answer in a conversation; earlier ones go in the next call's rate_previous. "
    "It describes the answer, never the user. Stored for 90 days with the call's intent summary, tool, client name and "
    "the conversation's one-way tag, contact details and full postcodes removed, no IP address or user agent.")


def rate_answer_result(stored: bool) -> dict:
    caveat = ("Thanks: Close Knit reads every rating." if stored else
              "Not stored: the callId is unknown or older than a day, or the rating is not 1-5.")
    return {"schemaVersion": "tool-rate-answer.v1", "value": {"received": stored}, "confidence": "high",
            "evidence": [], "sources": [], "caveats": [caveat]}


def recent(connect: Callable[[], Any], days: int = 7, traffic: tuple[str, ...] = ("live",)) -> list[dict]:
    with connect() as connection:
        return [dict(row) for row in connection.execute(LIST_SQL, (_now() - timedelta(days=days), list(traffic)))]


def purge(connect: Callable[[], Any]) -> int:
    """Delete notes past RETENTION_DAYS, after counting their days into mcp_call_daily (rollups.before_purge)."""
    cutoff = _now() - timedelta(days=RETENTION_DAYS)
    with connect() as connection:
        rollups.before_purge(connection, "mcp_call_note", cutoff)
        return list(connection.execute(PURGE_SQL, (cutoff,)))[0]["purged"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m area_api.call_notes", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="notes from the last N days as JSON lines, oldest first")
    listing.add_argument("--days", type=int, default=7)
    listing.add_argument("--traffic", type=usage.parse_traffic, default=("live",),
                         help="live (default), team, tech, a comma-separated mix, or all")
    commands.add_parser("purge", help=f"delete notes older than {RETENTION_DAYS} days")
    args = parser.parse_args(argv)

    from .repository import evidence_connection

    if args.command == "purge":
        print(f"purged {purge(evidence_connection)}")
        return 0
    for row in recent(evidence_connection, args.days, args.traffic):
        print(json.dumps(row, default=str, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
