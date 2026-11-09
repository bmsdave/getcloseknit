"""The crime ETL's gap rows (crime_gap, migration 151): why a force area has no figure, a partial-year estimate where a
force missed up to 2 months, and the last full 12-month window of a force with no recent months."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import crime_rates  # noqa: E402
import etl_crime_release as ecr  # noqa: E402

END = "2026-08"
# LAD, region, police force area, police.uk force (None: no force publishes there), offences per LSOA a month.
LADS = (("E08000021", "E12000001", "E23000007", "northumbria", 10),   # Newcastle: misses January 2026
        ("E06000047", "E12000001", "E23000008", "durham", 5),         # misses the last 3 months
        ("E08000003", "E12000002", "E23000005", None, 0),             # Manchester: nothing published
        ("E08000012", "E12000002", "E23000004", "merseyside", 8))     # Liverpool: every month
MISSING = {"northumbria": {"2026-01"}, "durham": {"2026-06", "2026-07", "2026-08"}}
NAMES = {"E23000007": "Northumbria", "E23000008": "Durham", "E23000005": "Greater Manchester",
         "E23000004": "Merseyside"}


def _fixture():
    geography, regions, population, lad_pfa = [], {}, {}, {}
    months = crime_rates.month_list(END, 23)
    monthly = {m: {} for m in months}
    forces = {m: {} for m in months}
    for lad, region, pfa, force, n in LADS:
        bid, mid = f"uk:lad:{lad}", f"uk:msoa:M{lad}"
        geography += [{"id": bid, "kind": "lad", "official_code": lad, "parent_id": f"uk:region:{region}"},
                      {"id": mid, "kind": "msoa", "official_code": f"M{lad}", "parent_id": bid}]
        regions.update({bid: region, mid: region})
        lad_pfa[lad] = pfa
        for i in range(2):
            code = f"L{lad}{i}"
            geography.append({"id": f"uk:lsoa:{code}", "kind": "lsoa", "official_code": code, "parent_id": mid})
            regions[f"uk:lsoa:{code}"] = region
            population[code] = 1000
            if force is None:
                continue
            for month in months:
                if month in MISSING.get(force, ()):
                    continue
                own = {"n": n, "asb": 1, "cats": {"Burglary": n}}
                monthly[month][code] = {**own, "f": {force: own}}
                forces[month][force] = forces[month].get(force, 0) + n
    return geography, regions, population, lad_pfa, monthly, forces


def _last_known(lsoas=2):
    """Greater Manchester's last full year (police.uk's 2019-09 archive): 9 offences per LSOA a month, in the first
    `lsoas` of its 2021 LSOAs (the others are 2021 codes the archive's 2011 codes never had)."""
    months = crime_rates.month_list("2019-06", 12)
    monthly = {m: {} for m in months}
    for month in months:
        for i in range(lsoas):
            own = {"n": 9, "asb": 2, "cats": {"Burglary": 9}}
            monthly[month][f"LE08000003{i}"] = {**own, "f": {"greater-manchester": own}}
    return {"force": "greater-manchester", "end": "2019-06", "monthly": monthly}


def _build(last_known=None):
    geography, regions, population, lad_pfa, monthly, forces = _fixture()
    with mock.patch.object(ecr, "load_population", return_value=population), \
         mock.patch.object(ecr, "load_months", return_value=(monthly, forces, {})):
        return ecr.build(END, geography, regions, lad_pfa, last_known=last_known, pfa_names=NAMES)


def _gaps(gaps, period=END):
    columns = ecr.GAP_COLUMNS[:-1]
    return {row[0]: dict(zip(columns, row)) for row in gaps if row[1] == f"{period}-01"}


class PartialYearTests(unittest.TestCase):
    def test_a_missing_month_keeps_the_area_suppressed_and_writes_an_estimate_beside_it(self):
        values, _, utility, _, record, _, gaps = _build()
        latest = {v[0]: v for v in values if v[2] == f"{END}-01"}
        self.assertEqual((latest["uk:lad:E08000021"][3], latest["uk:lad:E08000021"][6]), ("", "suppressed"))
        self.assertNotIn("uk:lad:E08000021", {row[0] for row in utility if row[2] == f"{END}-01"})
        gap = _gaps(gaps)["uk:lad:E08000021"]
        # 2 LSOAs x 10 offences x 11 months over 2,000 residents, scaled to 12 months: 120 per 1,000
        self.assertEqual(gap["estimate"], 120.0)
        self.assertEqual((gap["estimate_offences"], gap["months_present"]), (220, 11))
        self.assertEqual(gap["missing_months"], "{2026-01-01}")
        self.assertEqual((gap["reason"], gap["force"], gap["force_name"], gap["police_area_code"]),
                         ("missing-force-month", "northumbria", "Northumbria", "E23000007"))
        self.assertIsNone(gap["last_known"])
        self.assertEqual(record["crime_estimates_latest"], 4)  # the LAD, its MSOA and its 2 LSOAs

    def test_every_level_gets_the_estimate(self):
        gaps = _gaps(_build()[6])
        for gid in ("uk:msoa:ME08000021", "uk:lsoa:LE080000210", "uk:lsoa:LE080000211"):
            self.assertEqual(gaps[gid]["estimate"], 120.0, gid)

    def test_a_window_before_the_gap_has_no_gap_row(self):
        values, *_, gaps = _build()
        self.assertNotIn("uk:lad:E08000021", _gaps(gaps, "2025-12"))
        earlier = {v[0]: v for v in values if v[2] == "2025-12-01"}
        self.assertEqual(earlier["uk:lad:E08000021"][6], "observed")

    def test_three_missing_months_get_no_estimate_but_the_last_full_window_loaded(self):
        gap = _gaps(_build()[6])["uk:lad:E06000047"]
        self.assertIsNone(gap["estimate"])
        self.assertEqual(gap["missing_months"], "{2026-06-01,2026-07-01,2026-08-01}")
        # The window to May 2026 is the newest one Durham published in full: 2 x 5 x 12 over 2,000 residents.
        self.assertEqual((gap["last_known"], gap["last_known_offences"]), (60.0, 120))
        self.assertEqual((gap["last_known_from"], gap["last_known_to"]), ("2025-06-01", "2026-05-01"))

    def test_an_area_whose_force_publishes_every_month_has_no_gap(self):
        self.assertFalse({gid for gid in _gaps(_build()[6]) if "E08000012" in gid})


class LastKnownTests(unittest.TestCase):
    def test_a_force_area_with_no_data_names_its_force_area_and_has_no_figure_without_an_extract(self):
        gap = _gaps(_build()[6])["uk:lad:E08000003"]
        self.assertEqual((gap["reason"], gap["force"], gap["force_name"]),
                         ("no-force-data", None, "Greater Manchester"))
        self.assertEqual(gap["months_present"], 0)
        self.assertEqual(gap["missing_months"].count(","), 11)  # every month of the window
        self.assertIsNone(gap["last_known"])
        self.assertIsNone(gap["estimate"])

    def test_the_last_known_extract_gives_its_force_area_the_last_full_window(self):
        _, _, _, _, record, _, gaps = _build(_last_known())
        latest = _gaps(gaps)
        gap = latest["uk:lad:E08000003"]
        # 2 LSOAs x 9 offences x 12 months over 2,000 residents; anti-social behaviour stays out.
        self.assertEqual((gap["last_known"], gap["last_known_offences"]), (108.0, 216))
        self.assertEqual((gap["last_known_from"], gap["last_known_to"]), ("2018-07-01", "2019-06-01"))
        self.assertEqual(gap["force"], "greater-manchester")
        self.assertEqual(latest["uk:lsoa:LE080000030"]["last_known"], 108.0)
        self.assertEqual(record["crime_last_known_latest"], 4 + 4)  # Manchester's and Durham's areas
        # Only the latest window states a last-known figure: earlier ones keep their reason alone.
        self.assertIsNone(_gaps(gaps, "2026-07")["uk:lad:E08000003"]["last_known"])

    def test_a_2021_code_the_older_window_never_had_gets_no_figure_and_neither_do_its_parents(self):
        # LE080000031 is new in 2021 (a split or a merge): its offences sit under a retired 2011 code, while its
        # residents would count in its MSOA's and LAD's denominator. None of them gets a last-known figure.
        _, _, _, _, record, _, gaps = _build(_last_known(lsoas=1))
        latest = _gaps(gaps)
        for gid in ("uk:lsoa:LE080000031", "uk:msoa:ME08000003", "uk:lad:E08000003"):
            self.assertIsNone(latest[gid]["last_known"], gid)
            self.assertIsNone(latest[gid]["last_known_offences"], gid)
            self.assertEqual(latest[gid]["reason"], "no-force-data", gid)
        self.assertEqual(latest["uk:lsoa:LE080000030"]["last_known"], 108.0)
        self.assertEqual(record["crime_last_known_latest"], 1 + 4)  # LE080000030 and Durham's areas

    def test_the_extract_never_fills_an_area_whose_force_published(self):
        gaps = _gaps(_build(_last_known())[6])
        self.assertIsNone(gaps["uk:lad:E08000021"]["last_known"])


class BundleSourceTests(unittest.TestCase):
    def test_a_bundle_of_a_new_etl_version_is_a_new_source_release(self):
        # Production holds ...-2026-08-england at version 1: the bundle must not reuse it (ON CONFLICT DO NOTHING
        # would keep version 1's provenance over version 2's rows, and the release would not be restaged).
        source = "src-police-uk-crime-12m-2025-09-2026-08-england"
        with mock.patch.object(ecr, "ETL_VERSION", "close-knit-crime-12m-2"):
            self.assertEqual(ecr.bundle_source_id(source), source + "-r2")
        with mock.patch.object(ecr, "ETL_VERSION", "close-knit-crime-12m-1"):
            self.assertEqual(ecr.bundle_source_id(source), source)

    def test_the_bundle_id_still_reads_as_a_crime_source(self):
        import etl_quick_criteria
        self.assertRegex(ecr.bundle_source_id("src-police-uk-crime-12m-2025-09-2026-08-england"),
                         etl_quick_criteria.CRIME_SOURCE_RE)


if __name__ == "__main__":
    unittest.main()
