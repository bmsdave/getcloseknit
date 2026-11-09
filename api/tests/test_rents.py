"""Rent mode (stream G2, migration 029): borough rents reach matching as borough-carried rows."""
import contextlib
import unittest
from unittest import mock

from area_api import matching, repository, tools
from area_api.evidence import EvidenceReader

ROW = {"geography_id": "uk:lsoa:E01000907", "name": "Camden 001A", "factor_id": "affordability",
       "raw_value": 3112, "utility": None, "unit": "GBP/month", "bedrooms": "2 bedrooms",
       "carrier_geography_id": "uk:lad:E09000007", "quality": "fallback",
       "source_release_id": "src-ons-pipr-2026-09", "period": "2026-08-01", "product_release_id": "rel",
       "msoa_id": "uk:msoa:E02000166", "borough_name": "Camden"}


class FakeConnection:
    def __init__(self, loaded=True):
        self.loaded, self.statements = loaded, []

    def execute(self, sql, params=()):
        self.statements.append((sql.split("\n", 1)[0], params))
        if "-- evidence:rent-table" in sql:
            return [{"t": self.loaded}]
        if "-- evidence:borough-rent" in sql:
            return [ROW] if params[0] == ROW["bedrooms"] else []
        return []


def _profile(market="rent", bedrooms=2):
    return {"schemaVersion": "preference-profile.v1", "market": market, "targetBudget": 2500,
            "maximumBudget": 3500, "bedrooms": bedrooms, "commuteDestinations": [],
            "factors": [{"factorId": "affordability", "weight": 5, "direction": "target-range",
                         "minimumUtility": None, "maximumUtility": None}]}


class RentRowsTests(unittest.TestCase):
    def test_bedroom_cells_match_matching_and_studios_have_none(self):
        self.assertIsNone(repository.rent_cell(0))
        for bedrooms in range(1, 9):
            self.assertEqual(repository.rent_cell(bedrooms), matching._rent_bedroom_cell(bedrooms))

    def test_rows_are_read_for_the_cell_and_skipped_before_the_migration(self):
        connection = FakeConnection()
        self.assertEqual(repository.rent_rows(connection, 2, ["uk:lsoa:E01000907"]), [ROW])
        self.assertEqual(connection.statements[-1], ("-- evidence:borough-rent",
                                                     ("2 bedrooms", *[["uk:lsoa:E01000907"]] * 4)))
        self.assertEqual(repository.rent_rows(FakeConnection(loaded=False), 2), [])
        studio = FakeConnection()
        self.assertEqual(repository.rent_rows(studio, 0), [])
        self.assertEqual(studio.statements, [])

    def test_load_match_evidence_adds_rent_rows_only_for_rent_searches(self):
        connection = FakeConnection()
        pool = mock.Mock()
        pool.connection = lambda: contextlib.nullcontext(connection)
        with mock.patch.object(repository, "_pool", return_value=pool), \
                mock.patch.object(repository, "analytics_event", return_value=None):
            rows = repository.load_match_evidence(_profile())
            bought = repository.load_match_evidence(_profile(market="buy"))
        self.assertEqual(rows, [ROW])
        self.assertNotIn(ROW, bought)
        component = matching.build_match_pack(_profile(), rows)["values"][0]["components"][0]
        self.assertEqual((component["rawValue"], component["unit"], component["carrierGeographyId"]),
                         (3112, "GBP/month", "uk:lad:E09000007"))
        self.assertEqual(round(component["utility"]), 39)


class RentLevelsToolTests(unittest.TestCase):
    def _call(self, area_ids):
        reader = EvidenceReader(lambda: contextlib.nullcontext(FakeConnection()))
        return tools.call_tool("get_rent_levels", tools.ToolContext(reader=reader),
                               {"area_ids": area_ids, "bedrooms": 2})

    def test_lsoa_msoa_and_borough_ids_get_the_borough_rent(self):
        ids = ["uk:lsoa:E01000907", "uk:msoa:E02000166", "uk:lad:E09000007"]
        out = self._call(ids)
        # A borough's figure standing for an LSOA or MSOA is a fallback: medium.
        self.assertEqual(out["confidence"], "medium")
        for level, area_id in zip(out["value"], ids):
            self.assertEqual(level, {"geographyId": area_id, "averageMonthlyRent": 3112, "medianMonthlyRent": 3112,
                                     "carrier": "lad", "carrierGeographyId": "uk:lad:E09000007", "borough": "Camden",
                                     "month": "2026-08", "sourceVersion": "src-ons-pipr-2026-09"})
        self.assertEqual(self._call(["uk:lad:E09000007"])["confidence"], "high")

    def test_old_month_says_a_newer_edition_may_be_out(self):
        # Round 3 m2: get_rent_levels read August's rents at the end of October with no word that they were old.
        from datetime import date

        from area_api import area_rents
        for today, stale in ((date(2026, 10, 30), True), (date(2026, 10, 1), False)):
            with mock.patch.object(area_rents, "date", wraps=date) as patched:
                patched.today.return_value = today
                caveats = self._call(["uk:lad:E09000007"])["caveats"]
            self.assertEqual(area_rents.STALE_CAVEAT in caveats, stale, today)

    def test_an_area_without_rent_stays_empty(self):
        level = self._call(["uk:lsoa:E01000001"])["value"][0]
        self.assertIsNone(level["averageMonthlyRent"])


class StaleEditionTests(unittest.TestCase):
    """Round 3 m2: rents read August 2026 at the end of October. ONS publishes a month about seven weeks after it
    ends, so a month over STALE_DAYS past its end means a newer edition may be out."""

    def test_stale_edition_caveat(self):
        from datetime import date

        from area_api import area_rents
        self.assertEqual(area_rents.stale_caveat("2026-08", date(2026, 10, 30)), area_rents.STALE_CAVEAT)
        self.assertEqual(area_rents.STALE_CAVEAT, "ONS publishes monthly; a newer month may be out.")
        self.assertIsNone(area_rents.stale_caveat("2026-09", date(2026, 10, 30)))  # the 21 Oct edition
        self.assertIsNone(area_rents.stale_caveat("2026-09-01", date(2026, 11, 19)))
        self.assertIsNotNone(area_rents.stale_caveat("2026-09-01", date(2026, 11, 20)))
        self.assertIsNone(area_rents.stale_caveat(None, date(2026, 10, 30)))
        borough = {"id": "uk:lad:E09000007", "name": "Camden"}
        rows = [{"area_code": "E09000007", "period": "2026-08", "bedrooms": "all", "monthly_rent": 2950,
                 "annual_change_pct": None, "source_release_id": "src-ons-pipr-2026-09", "attribution": "ONS"}]
        with mock.patch.object(area_rents, "date", wraps=date) as today:
            today.today.return_value = date(2026, 10, 30)
            payload = area_rents.rents_payload("uk:lad:E09000007", "rel", borough, rows)
        self.assertIn(area_rents.STALE_CAVEAT, payload["caveats"])


if __name__ == "__main__":
    unittest.main()
