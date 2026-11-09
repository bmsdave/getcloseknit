"""Green share and rural-urban layers (deploy/tools/etl_green_rural.py), and the loaders that rebuild the per-level
metrics of migration 148 (crime-<category>, gross-yield): x1 green-explorer read a city park as countryside."""
import json
import sys
import unittest
from collections import Counter
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEPLOY / "tools"))
import etl_crime_release  # noqa: E402
import etl_green_rural as gr  # noqa: E402
import etl_rents  # noqa: E402

MIGRATION = (DEPLOY / "migrations" / "148-metric-levels.sql").read_text()


class ClassifyTests(unittest.TestCase):
    def test_woods_natural_land_and_public_green_count(self):
        self.assertEqual(gr.classify({"natural": "wood"}), gr.WOOD)
        self.assertEqual(gr.classify({"landuse": "forest"}), gr.WOOD)
        self.assertEqual(gr.classify({"natural": "heath"}), gr.NATURAL)
        self.assertEqual(gr.classify({"leisure": "park", "name": "Roundhay Park"}), gr.PUBLIC)
        self.assertEqual(gr.classify({"leisure": "common"}), gr.PUBLIC)

    def test_private_gardens_farmland_and_closed_land_do_not(self):
        self.assertIsNone(gr.classify({"leisure": "garden"}))  # most are back gardens
        self.assertIsNone(gr.classify({"leisure": "garden", "name": "Rose Cottage", "garden:type": "residential"}))
        self.assertEqual(gr.classify({"leisure": "garden", "name": "Botanic Garden"}), gr.PUBLIC)
        self.assertIsNone(gr.classify({"leisure": "park", "access": "private"}))
        self.assertIsNone(gr.classify({"landuse": "meadow"}))
        self.assertIsNone(gr.classify({"boundary": "national_park"}))

    def test_features_read_an_osmium_geojsonseq(self):
        line = "\x1e" + json.dumps({"type": "Feature", "properties": {"natural": "wood"},
                                    "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}})
        skipped = json.dumps({"type": "Feature", "properties": {"landuse": "grass"}, "geometry": {"type": "Polygon"}})
        rows = list(gr.features([line, skipped, ""]))
        self.assertEqual([cls for cls, _ in rows], [gr.WOOD])
        self.assertEqual(json.loads(rows[0][1])["type"], "Polygon")


class RuralTests(unittest.TestCase):
    def test_each_output_area_counts_once_and_an_lsoa_takes_the_class_most_have(self):
        rows = [{"oa21cd": "E00000001", "lsoa21cd": "E01000001", "ruc21ind": "RSF1"},
                {"oa21cd": "E00000001", "lsoa21cd": "E01000001", "ruc21ind": "RSF1"},  # a second postcode
                {"oa21cd": "E00000002", "lsoa21cd": "E01000001", "ruc21ind": "RSF1"},
                {"oa21cd": "E00000003", "lsoa21cd": "E01000001", "ruc21ind": "UN1"},
                {"oa21cd": "W00000001", "lsoa21cd": "W01000001", "ruc21ind": "UN1"},  # Wales: out
                {"oa21cd": "E00000004", "lsoa21cd": "E01000002", "ruc21ind": ""}]
        classes = gr.onspd_classes(rows)
        self.assertEqual(classes, {"E01000001": Counter({6: 2, 1: 1})})
        self.assertEqual(gr.lsoa_class(classes["E01000001"]), 6)
        self.assertEqual(gr.lsoa_class(Counter({2: 2, 5: 2})), 2)  # a tie goes to the more urban class

    def test_ruc_classes_run_urban_to_rural_as_ons_lists_them(self):
        self.assertEqual(gr.RUC_CLASSES, {"UN1": 1, "UF1": 2, "RLN1": 3, "RLF1": 4, "RSN1": 5, "RSF1": 6})
        self.assertEqual(gr.RURAL, {3, 4, 5, 6})


class RollUpTests(unittest.TestCase):
    PARENTS = {"uk:lsoa:A": "uk:msoa:M", "uk:lsoa:B": "uk:msoa:M", "uk:msoa:M": "uk:lad:L"}
    REGIONS = {"uk:lsoa:A": "uk:region:R", "uk:lsoa:B": "uk:region:R", "uk:msoa:M": "uk:region:R",
               "uk:lad:L": "uk:region:R"}

    def test_coarser_areas_sum_their_lsoas_land_never_a_median(self):
        out = gr.roll_up({"uk:lsoa:A": (100.0, 90.0), "uk:lsoa:B": (900.0, 0.0)}, self.PARENTS, self.REGIONS)
        for area in ("uk:msoa:M", "uk:lad:L", "uk:region:R", gr.NATION):
            self.assertEqual(out[area], (1000.0, 90.0))  # 9 %, where the median LSOA reads 45 %

    def test_percentiles_rank_within_kind_and_region(self):
        kinds = {"uk:lsoa:A": "lsoa", "uk:lsoa:B": "lsoa", "uk:msoa:M": "msoa", "uk:region:R": "region"}
        ranks = gr.percentiles({"uk:lsoa:A": 90.0, "uk:lsoa:B": 0.0, "uk:msoa:M": 9.0, "uk:region:R": 9.0},
                               kinds, self.REGIONS, within_region=True)
        self.assertEqual(ranks, {"uk:lsoa:B": 0, "uk:lsoa:A": 100, "uk:msoa:M": 0})

    def test_legends_are_strictly_ascending(self):
        stops = gr.legend([0.0] * 50 + [0.0, 1.0, 5.0], gr.GREEN_COLOURS)
        values = [stop["value"] for stop in stops]
        self.assertTrue(all(a < b for a, b in zip(values, values[1:])), values)

    def test_definitions_name_sources_levels_and_what_is_not_counted(self):
        refs = {"period": "2026-10", "England": 19.6, "regions": {}}
        defs = gr.definitions({"green-share": refs, "woodland-share": refs, "rural-share": refs})
        self.assertEqual(set(defs), {"green-share", "woodland-share", "rural-share", "rural-urban"})
        source, green = defs["green-share"]
        self.assertEqual(source, gr.OSM_SOURCE)
        self.assertEqual(green["storedLevels"], gr.LEVELS)
        self.assertIn("Farmland, private gardens", green["caveats"][0])
        self.assertIn("ODbL", green["caveats"][-1])
        self.assertIn("not who lives there", defs["rural-share"][1]["caveats"][0])
        self.assertEqual(defs["rural-urban"][1]["storedLevels"], ["lsoa"])


class LoaderTests(unittest.TestCase):
    def test_the_crime_load_rebuilds_the_per_category_metrics(self):
        self.assertIn("rebuild_crime_types()", etl_crime_release.CRIME_TYPES_SQL)
        self.assertIn("to_regproc", etl_crime_release.CRIME_TYPES_SQL)
        caveats = etl_crime_release.crime_definition("england", [1.0, 2.0], "2026-08", None)["caveats"]
        self.assertTrue(any("publishes on police.uk as its own force" in c for c in caveats))

    def test_the_rents_load_rebuilds_the_yields(self):
        self.assertIn("rebuild_gross_yield(%s)", etl_rents.GROSS_YIELD_SQL)

    def test_migration_writes_own_rows_and_references(self):
        for phrase in ("CREATE OR REPLACE FUNCTION public.rebuild_crime_types()",
                       "CREATE OR REPLACE FUNCTION public.rebuild_gross_yield(p_source_release_id text)",
                       "'storedLevels', levels", "'references', refs", "uk:nation:E92000001",
                       "An incident log, not recorded crime"):
            self.assertIn(phrase, MIGRATION)


if __name__ == "__main__":
    unittest.main()
