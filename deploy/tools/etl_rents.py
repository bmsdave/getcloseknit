"""ONS private rents (area_analytics.rents, migration 029) and the typical-rent layers, live in one release.

  AE_WORK=~/data/aework/rents python3 etl_rents.py build              read the workbook (area_analytics.rents)
  AE_WORK=~/data/aework/rents python3 etl_rents.py load <database-url>

load replaces borough_rent, rebuilds typical-rent (+ -1-bed, -3-bed) on it (rebuild_typical_rent) and the gross
yields (rebuild_gross_yield, migration 148), and stages a product release with the new PIPR source in place of the
earlier ones those tables held: the API reads both through the active release, so a source no release holds
answers nothing (2026-10-30).
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "pipelines/area-analytics-ingest"))
from area_analytics import rents  # noqa: E402

TYPICAL_RENT = ("typical-rent", "typical-rent-1-bed", "typical-rent-3-bed")
# Asked first: Postgres resolves a function a SELECT names before any CASE could skip it.
HAS_GROSS_YIELD_SQL = "SELECT to_regproc('public.rebuild_gross_yield') IS NOT NULL AS present"
GROSS_YIELD_SQL = "SELECT rebuild_gross_yield(%s)"
EARLIER_SQL = """SELECT source_release_id AS id FROM borough_rent
UNION SELECT source_release_id FROM metric_definition WHERE id = ANY(%s)"""


def publish(cur) -> str:
    """Load, rebuild and stage on an open cursor (dict rows); returns the staged release."""
    import stage_release

    earlier = {row["id"] for row in cur.execute(EARLIER_SQL, (list(TYPICAL_RENT),))}
    source_id = rents.write(cur)
    cur.execute("SELECT rebuild_typical_rent(%s)", (source_id,))
    # gross-yield (+ -flat) per LAD, rent over the active sales' median price (migration 148).
    if (next(iter(cur.execute(HAS_GROSS_YIELD_SQL)), None) or {}).get("present"):
        cur.execute(GROSS_YIELD_SQL, (source_id,))
    return stage_release.stage(cur, "rents", [source_id], replace=tuple(sorted(earlier - {source_id})))


def load(url: str) -> None:
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(url, row_factory=dict_row) as conn, conn.cursor() as cur:
        publish(cur)


if __name__ == "__main__":
    if sys.argv[1:] == ["build"]:
        rents.build()
    elif len(sys.argv) == 3 and sys.argv[1] == "load":
        load(sys.argv[2])
    else:
        sys.exit(__doc__)
