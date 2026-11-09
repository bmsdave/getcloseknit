"""etl_schools.py: which schools are kept and how they are placed (#225), report-card observations (#226)."""
import csv
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import etl_schools  # noqa: E402

COLUMNS = ["URN", "School name", "Ofsted phase", "Region", "Local authority", "Postcode",
           "Web Link (opens in new window)", "Safeguarding standards", "Safeguarding standards - date of grade",
           "Inclusion", "Inclusion - date of grade", "Leadership and governance",
           "Leadership and governance - date of grade", "Latest OEIF overall effectiveness",
           "Publication date of latest OEIF graded inspection"]

# Nonsuch High (LB Sutton) is filed under South East; Tatsfield Primary is in Surrey, 1.2 km from Bromley.
NONSUCH = {"URN": "136795", "School name": "Nonsuch High School for Girls", "Ofsted phase": "Secondary",
           "Region": "South East", "Local authority": "Surrey", "Postcode": "SM3 8AB",
           "Safeguarding standards": "Met", "Safeguarding standards - date of grade": "10/02/2026",
           "Inclusion": "Strong standard", "Inclusion - date of grade": "10/02/2026",
           "Leadership and governance": "Strong standard", "Leadership and governance - date of grade": "10/02/2026"}
TATSFIELD = {"URN": "144231", "School name": "Tatsfield Primary School", "Ofsted phase": "Primary",
             "Region": "South East", "Local authority": "Surrey", "Postcode": "TN16 2AH"}
LONDON = {"URN": "103100", "School name": "Willowfield School", "Ofsted phase": "Secondary", "Region": "London",
          "Local authority": "Waltham Forest", "Postcode": "E17 6ND",
          "Latest OEIF overall effectiveness": "2", "Publication date of latest OEIF graded inspection": "03/05/2022"}
NURSERY = {"URN": "100000", "School name": "A nursery", "Ofsted phase": "Nursery", "Region": "London",
           "Postcode": "E1 6AN"}


def write_rows(folder: str, rows: list[dict]) -> str:
    path = os.path.join(folder, "ofsted_latest_inspections_31Aug2026.csv")
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "NULL") for column in COLUMNS})
    return path


class SchoolRowsTests(unittest.TestCase):
    def test_schools_outside_the_ofsted_london_region_are_read(self):
        """#225: Ofsted's region is not the selection; location is (main, INSERT_SQL)."""
        with tempfile.TemporaryDirectory() as folder:
            rows = etl_schools.school_rows(write_rows(folder, [NONSUCH, TATSFIELD, LONDON, NURSERY]))
        self.assertEqual([row["URN"] for row in rows], ["136795", "144231", "103100"])


class PlacementTests(unittest.TestCase):
    GRID = {"E17 6ND": (537500.0, 189700.0)}
    POINTS = {"136795": (523900.0, 164400.0), "144231": (541700.0, 157200.0), "999999": (384000.0, 398000.0)}

    def test_a_london_postcode_takes_the_grid_point(self):
        self.assertEqual(etl_schools.locate(LONDON, self.GRID, self.POINTS), ((537500.0, 189700.0), True))

    def test_a_postcode_beyond_the_grid_takes_gias_point_and_is_not_in_london(self):
        self.assertEqual(etl_schools.locate(NONSUCH, self.GRID, self.POINTS), ((523900.0, 164400.0), False))
        self.assertEqual(etl_schools.locate(TATSFIELD, self.GRID, self.POINTS), ((541700.0, 157200.0), False))

    def test_a_school_nowhere_has_no_point(self):
        self.assertEqual(etl_schools.locate({"URN": "1", "Postcode": "ZZ1 1ZZ"}, self.GRID, self.POINTS), (None, False))

    def test_coverage_box_keeps_boundary_schools_and_drops_the_rest(self):
        with mock.patch.object(etl_schools.common, "COVERAGE", etl_schools.common.coverage.LONDON):
            self.assertTrue(etl_schools.near_coverage(self.POINTS["144231"]))
            self.assertFalse(etl_schools.near_coverage(self.POINTS["999999"]))
        self.assertTrue(etl_schools.near_coverage(self.POINTS["999999"]))  # England (Sheffield)
        self.assertFalse(etl_schools.near_coverage((300_000.0, 700_000.0)))  # Scotland

    def test_coverage_boroughs_are_the_lads_as_ids(self):
        ids = etl_schools.borough_ids(etl_schools.common.coverage.LONDON)
        self.assertEqual(len(ids), 33)
        self.assertIn("uk:lad:E09000001", ids)
        self.assertEqual(len(etl_schools.borough_ids(etl_schools.common.coverage.ENGLAND)), 296)

    def test_insert_keeps_london_postcodes_or_points_within_the_margin(self):
        sql = etl_schools.INSERT_SQL
        self.assertIn("st.in_london OR EXISTS", sql)
        self.assertIn("a.kind = 'lad' AND a.id = ANY(%(lads)s)", sql)
        self.assertIn("ST_DWithin(a.geometry::geography, st.point::geography, %(margin)s)", sql)
        self.assertIn("a.id = ANY(%(london)s)", sql)  # outsideLondon: beyond every London borough
        self.assertIn("jsonb_build_object('outsideLondon', NOT EXISTS", sql)
        # add-missing: only schools absent from the table.
        self.assertIn("NOT EXISTS (SELECT 1 FROM school s WHERE s.urn = st.urn)", sql)
        self.assertEqual(etl_schools.MARGIN_METRES, 2000)


class ReportCardObservationTests(unittest.TestCase):
    def test_safeguarding_follows_the_graded_areas(self):
        """#226: the report card is its graded areas plus the safeguarding outcome, each named."""
        observations = etl_schools.observations(NONSUCH, "src-ofsted-latest-inspections-2026-08")
        self.assertEqual([(o["measure"], o["value"]) for o in observations],
                         [("Inclusion", "Strong standard"), ("Leadership and governance", "Strong standard"),
                          ("Safeguarding", "Met")])
        self.assertTrue(all(o["kind"] == "inspection-current" and o["academicYear"] == "2025/26"
                            for o in observations))

    def test_a_legacy_only_school_has_no_safeguarding_observation(self):
        observations = etl_schools.observations(LONDON, "src-ofsted-latest-inspections-2026-08")
        self.assertEqual([(o["kind"], o["measure"], o["value"]) for o in observations],
                         [("inspection-legacy", "Overall effectiveness", "Good")])


def final_row(urn, period, attainment8, grade5, pupils="180", breakdown="Total"):
    return {"school_urn": urn, "time_period": period, "breakdown_topic": "Total", "breakdown": breakdown,
            "attainment8_average": attainment8, "engmath_95_percent": grade5, "pupil_count": pupils}


class UngradedVisitTests(unittest.TestCase):
    def year(self, **dates):
        row = {**LONDON, "Ungraded inspection overall outcome": "School remains Outstanding", **dates}
        [visit] = [o for o in etl_schools.observations(row, "src") if o["measure"] == "Ungraded inspection"]
        return visit["academicYear"]

    def test_a_visit_counts_in_the_year_it_took_place(self):
        self.assertEqual(self.year(**{"Date of latest ungraded inspection": "03/07/2024",
                                      "Ungraded inspection publication date": "18/09/2024"}), "2023/24")

    def test_the_publication_date_stands_in_when_the_visit_has_no_date(self):
        self.assertEqual(self.year(**{"Date of latest ungraded inspection": "NULL",
                                      "Ungraded inspection publication date": "18/09/2024"}), "2024/25")


class FinalKs4Tests(unittest.TestCase):
    """A full run labels GCSE results from DfE's final 2024/25 school table, not the provisional file."""

    def test_the_final_years_whole_cohort_rows(self):
        results = etl_schools.ks4_results([
            final_row("1", "202425", "52.1", "61.0"), final_row("1", "202324", "50.0", "58.0"),
            final_row("2", "202425", "40.0", "30.0", breakdown="Boys")])
        self.assertEqual(list(results), ["1"])
        self.assertEqual(results["1"]["attainment8_average"], "52.1")

    def test_observations_name_the_final_release(self):
        observations = etl_schools.ks4_observations(final_row("1", "202425", "52.1", "z"))
        self.assertEqual([(o["measure"], o["value"], o["suppressed"], o["cohortSize"]) for o in observations],
                         [("Attainment 8", 52.1, False, 180), ("Grade 5+ in English and maths (%)", None, True, 180)])
        self.assertTrue(all(o["academicYear"] == "2024/25" and o["sourceRelease"] == "src-dfe-ks4-2024-25-final"
                            for o in observations))
        self.assertNotIn("provisional", etl_schools.KS4_RELEASE)


class LatestKs4Tests(unittest.TestCase):
    """`etl_schools.py ks4`: the attributes the map card and REST ranking read take the newest KS4 year the
    active release holds in school_observation, with that year's own release (provisional or final)."""
    RELEASE = "src-dfe-ks4-schools-2025-26-provisional"
    URL = "https://api.education.gov.uk/statistics/v1/data-sets/x/csv"
    ATTRIBUTES = {"observations": [
        {"kind": "performance", "academicYear": "2024/25", "measure": "Attainment 8", "value": 50.0,
         "sourceRelease": "src-dfe-ks4-2024-25-provisional"},
        {"kind": "performance", "academicYear": "2023/24", "measure": "Progress 8", "value": 0.4},
        {"kind": "inspection-legacy", "measure": "Overall effectiveness", "value": "Good"}],
        "missingObservations": ["Progress 8 for 2024/25 (not published; 2023/24 shown)", "Other"]}

    def rows(self):
        def row(urn, kind, year, value, release, cohort=180):
            return {"urn": urn, "observation_kind": kind, "academic_year": year, "cohort_size": cohort,
                    "value": {"value": value, "suppressed": value is None}, "source_release_id": release,
                    "source_url": self.URL}
        return [row("1", "ks4-attainment8", "2025/26", 51.5, self.RELEASE),
                row("1", "ks4-em-grade5", "2025/26", None, self.RELEASE),
                row("1", "ks4-attainment8", "2024/25", 50.2, "src-dfe-cscp-ks4-2024-25"),
                row("2", "ks4-attainment8", "2024/25", 44.0, "src-dfe-cscp-ks4-2024-25")]

    def test_only_the_newest_year(self):
        year, results = etl_schools.latest_ks4(self.rows())
        self.assertEqual(year, "2025/26")
        self.assertEqual(sorted(results), ["1"])
        self.assertEqual(sorted(results["1"]), ["ks4-attainment8", "ks4-em-grade5"])

    def test_replaces_the_gcse_observations_and_rewrites_the_notes(self):
        year, results = etl_schools.latest_ks4(self.rows())
        updated = etl_schools.with_ks4(self.ATTRIBUTES, results["1"], year)
        gcse = [(o["measure"], o["academicYear"], o["value"], o["suppressed"], o["sourceRelease"], o["sourceUrl"])
                for o in updated["observations"] if o["measure"] in ("Attainment 8", "Grade 5+ in English and maths (%)")]
        self.assertEqual(gcse, [("Attainment 8", "2025/26", 51.5, False, self.RELEASE, self.URL),
                                ("Grade 5+ in English and maths (%)", "2025/26", None, True, self.RELEASE, self.URL)])
        self.assertIn({"kind": "inspection-legacy", "measure": "Overall effectiveness", "value": "Good"},
                      updated["observations"])
        self.assertEqual(updated["missingObservations"],
                         ["Other", "Progress 8 for 2024/25 and 2025/26 (not published; 2023/24 shown)"])

    def test_a_school_without_the_newest_year_says_so(self):
        updated = etl_schools.with_ks4(self.ATTRIBUTES, {}, "2025/26")
        self.assertFalse([o for o in updated["observations"] if o["measure"] == "Attainment 8"])
        self.assertIn("GCSE results 2025/26 (no published school-level figures)", updated["missingObservations"])

    def test_reads_only_the_active_releases_ks4_measures(self):
        sql = etl_schools.LATEST_KS4_SQL
        self.assertIn("active_product_release", sql)
        self.assertIn("observation_kind = ANY(%(kinds)s)", sql)


if __name__ == "__main__":
    unittest.main()
