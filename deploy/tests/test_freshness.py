"""Freshness (deploy/tools/freshness.py): the active release's period of each key source against the publisher's.

The x1 explorer run answered from UK HPI July 2026 although August was out, and called KS4 2024/25 the latest year
although DfE had published 2025/26 school-level results: both must show as behind, and two periods behind fails.
"""
import json
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import freshness  # noqa: E402

TODAY = date(2026, 10, 31)

# The prod release's members for these sources at the x1 run (abridged).
X1_MEMBERS = [
    "src-hmlr-uk-hpi-2026-07-england", "src-hmlr-pp-complete-2026-08", "src-hmlr-pp-sales-2026-08-england",
    "src-ons-pipr-2026-09-england", "src-ons-pipr-2026-10-england", "src-ons-pipr-series-2026-09-england",
    "src-dfe-cscp-ks2-2023-24", "src-dfe-cscp-ks2-2024-25", "src-dfe-cscp-ks4-2024-25", "src-dfe-cscp-ks5-2024-25",
    "src-dfe-ks4-destinations-2024-25", "src-dfe-ks4-2024-25-provisional",
    "src-ofsted-mi-ytd-2025-10-31", "src-ofsted-mi-ytd-2026-09-30",
    "src-police-uk-crime-12m-2025-09-2026-08-england",
    "src-ofcom-connected-nations-2026-spring-england-0ddc33723e34", "src-ofcom-mobile-2026-spring-england-7ba092c147bf",
]


def data_sets(*periods):
    """An EES data-sets page: one data set per (end, levels)."""
    return json.dumps({"paging": {"page": 1, "totalPages": 1}, "results": [
        {"title": f"set {i}", "latestVersion": {"timePeriods": {"start": "2018/19", "end": end},
                                                "geographicLevels": levels}}
        for i, (end, levels) in enumerate(periods)]})


def publishers(hpi="2026-08"):
    """A fake web as the publishers answered on 2026-10-31."""
    pages = {
        freshness.PPD_PAGE: json.dumps({"details": {"body": '<h2 id="x">September 2026 data (current month)</h2>'}}),
        freshness.PIPR_PAGE: json.dumps({"description": {"releaseDate": "2026-10-20T23:00:00.000Z"}}),
        freshness.OFSTED_PAGE: json.dumps({"details": {"attachments": [
            {"title": "Management information - state-funded schools - all inspections - year to date published by "
                      "31 August 2026"},
            {"title": "Management information - state-funded schools - all inspections - year to date published by "
                      "30 Sep 2026"},
            {"title": "Management information - state-funded schools - latest inspections as at 30 Sep 2026"}]}}),
        freshness.POLICE_LAST_UPDATED: json.dumps({"date": "2026-08-01"}),
        freshness.EES_DATA_SETS.format(publication=freshness.EES_PUBLICATIONS["ks2"], page=1): data_sets(
            ("2025/26", ["National", "Local authority"]), ("2024/25", ["School"])),
        freshness.EES_DATA_SETS.format(publication=freshness.EES_PUBLICATIONS["ks4"], page=1): data_sets(
            ("2025/26", ["National"]), ("2025/26", ["School"])),
        freshness.EES_DATA_SETS.format(publication=freshness.EES_PUBLICATIONS["ks5"], page=1): data_sets(
            ("2024/25", ["School"])),
        freshness.OFCOM_PAGE + "connected-nations-update-spring-2026": "<html>",
        freshness.OFCOM_PAGE + "connected-nations-2025": "<html>",
    }
    for month in ("2026-06", "2026-07", hpi):
        pages[freshness.HPI_FILE.format(month=month)] = ""

    def get(url, method="GET"):
        return (200, pages[url]) if url in pages else (404, "")
    return get


class FreshnessTests(unittest.TestCase):
    def rows(self, members=X1_MEMBERS, **kwargs):
        get = publishers(**kwargs)
        return {s.key: freshness.assess(s, members, get=get, today=TODAY) for s in freshness.SOURCES}

    def test_x1_hpi_july_and_ks4_2024_25_are_one_period_behind(self):
        rows = self.rows()
        self.assertEqual((rows["hpi"].ours, rows["hpi"].publisher, rows["hpi"].lag, rows["hpi"].status),
                         ("2026-07", "2026-08", 1, "behind"))
        self.assertEqual((rows["ks4"].ours, rows["ks4"].publisher, rows["ks4"].lag, rows["ks4"].status),
                         ("2024/25", "2025/26", 1, "behind"))
        self.assertIn("schools.ks4-schools", rows["ks4"].load)

    def test_the_other_sources_read_as_their_publishers_had_them(self):
        rows = self.rows()
        self.assertEqual({key: (row.ours, row.publisher, row.status) for key, row in rows.items()
                          if key not in ("hpi", "ks4")}, {
            "price-paid": ("2026-08", "2026-09", "behind"),
            "pipr": ("2026-10", "2026-10", "current"),
            "ks2": ("2024/25", "2024/25", "current"),   # 2025/26 is national and LA level only
            "ks5": ("2024/25", "2024/25", "current"),
            "ofsted": ("2026-09", "2026-09", "current"),
            "police": ("2026-08", "2026-08", "current"),
            "ofcom": ("2026-spring", "2026-spring", "current"),
        })

    def test_more_than_one_period_behind_is_stale_and_fails(self):
        members = [m.replace("uk-hpi-2026-07", "uk-hpi-2026-06") for m in X1_MEMBERS]
        row = self.rows(members)["hpi"]
        self.assertEqual((row.lag, row.status), (2, "stale"))
        self.assertIn("2 months behind", row.detail)

    def test_loaded_periods_are_current(self):
        members = [m.replace("uk-hpi-2026-07", "uk-hpi-2026-08") for m in X1_MEMBERS] + ["src-dfe-ks4-schools-2025-26"]
        rows = self.rows(members)
        self.assertEqual((rows["hpi"].status, rows["ks4"].status, rows["ks4"].ours), ("current", "current", "2025/26"))

    def test_destinations_and_london_provisional_ids_are_not_ks4_results(self):
        self.assertIsNone(freshness.BY_KEY["ks4"].ours(["src-dfe-ks4-destinations-2025-26",
                                                        "src-dfe-ks4-2025-26-provisional"]))

    def test_pipr_takes_the_older_table_as_a_release_month(self):
        self.assertEqual(freshness.ours_pipr(["src-ons-pipr-2026-10-england", "src-ons-pipr-series-2026-08-england"]),
                         freshness.month(2026, 9))
        self.assertEqual(freshness.ours_pipr(["src-ons-pipr-series-2026-12"]), freshness.month(2027, 1))

    def test_an_unreadable_publisher_or_missing_source_is_unknown_and_fails_only_strict(self):
        def down(url, method="GET"):
            raise OSError("network down")
        rows, failed = freshness.report(X1_MEMBERS, ["police"], get=down, today=TODAY)
        self.assertEqual((rows[0].status, failed), ("unknown", False))
        self.assertIn("publisher not read", rows[0].detail)
        self.assertTrue(freshness.report([], ["police"], strict=True, get=publishers())[1])

    def test_report_fails_on_stale_only(self):
        get = publishers()
        self.assertFalse(freshness.report(X1_MEMBERS, ["ks4", "police"], get=get, today=TODAY)[1])
        self.assertTrue(freshness.report(X1_MEMBERS, ["ks4"], max_lag=0, get=get, today=TODAY)[1])


if __name__ == "__main__":
    unittest.main()
