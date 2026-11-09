"""A nearby metric never stands in for the one asked (persona runs 2026-10-31 r5 and x1).

x1 crime-explorer: no per-type metric, no Leeds rate, no England comparison; Leeds read 83.5 (the median of its LSOAs)
where its own rate is 113.4. green-explorer: "green" was a city park. city-ranker: "best value" was £/m². These
tests hold the fixes: a metric holding its own rows at a level is read there (storedLevels), its England and region
figures travel in defs (references), every metric says what it measures and what it is not, and the guidance and
skills tell the agent to name the metric and check the top rows against the person's intent.
"""
import unittest
from pathlib import Path
from unittest import mock

from area_api import data_catalogue, data_query, guidance, scope

from tests.data_fakes import CATALOGUE, FakeConnection, context, metric

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / "agents" / "claude" / "plugin" / "skills"
REFS = {"period": "2026-06", "basis": "offences over residents", "England": 81.2,
        "regions": {"E12000007": 95.0, "E12000003": 94.4}}
CRIME = metric("crime", label="Recorded crime", storedLevels=["lsoa", "msoa", "lad", "region", "nation"],
               references=REFS)
THEFT = metric("crime-theft-from-the-person", label="Recorded theft from the person",
               shortLabel="Theft from the person", storedLevels=["lsoa", "msoa", "lad", "region", "nation"],
               references={**REFS, "England": 1.79})
LADS = [{"id": "uk:lad:E09000007", "m0": 113.4, "q0": 79, "s0": 21, "total": 1, "rnk": 1}]
# Every metric on production (2026-10-31, census aside) and the ones this change adds.
PROD_METRICS = """air-no2 broadband-gigabit build-age council-tax-band-mean crime deprivation flood-risk food-hygiene
future-station-distance good-schools-nearby good-schools-nearby-secondary gp-walk hmo-per-1000 hpi-change-10y
hpi-change-5y income mobile-4g-indoor mobile-5g-outdoor nature-score noise pipeline-homes-per-1000 planning-home-works
planning-refusal-rate planning-renovation price-per-square-metre rent-change-1y rent-change-5y road-collisions
short-lets-per-1000 social-renting station-access stock-value-per-square-metre student-share supermarket-walk
typical-price typical-price-detached typical-price-flat typical-price-semi typical-price-terraced typical-rent
typical-rent-1-bed typical-rent-3-bed wildlife-bats wildlife-deer wildlife-fox wildlife-frog wildlife-hedgehog
wildlife-heron wildlife-house-sparrow wildlife-kingfisher wildlife-newt wildlife-owl wildlife-swift wildlife-woodpecker
gross-yield gross-yield-flat green-share woodland-share rural-share rural-urban crime-anti-social-behaviour
crime-bicycle-theft crime-burglary crime-criminal-damage-and-arson crime-drugs crime-other-crime crime-other-theft
crime-possession-of-weapons crime-public-order crime-robbery crime-shoplifting crime-theft-from-the-person
crime-vehicle-crime crime-violence-and-sexual-offences census-tenure-owned""".split()


def run(args, rows=LADS, catalogue=None):
    connection = FakeConnection({"data-query:rows": rows})
    data_query.clear_cache()
    cat = catalogue or {**CATALOGUE, "metrics": [CRIME, THEFT, *CATALOGUE["metrics"][1:]]}
    with mock.patch.object(scope, "current", return_value=scope.ENGLAND):
        answer = data_query.query(context(connection, catalogue=cat), data_query.QueryInput.model_validate(args))
    return answer, connection


class ReadLevelTests(unittest.TestCase):
    def test_a_metric_with_its_own_lad_rows_is_read_at_the_lad(self):
        self.assertEqual(data_query.read_level(CRIME, "lad"), "lad")
        self.assertEqual(data_query.read_level(CRIME, "borough"), "lad")
        self.assertEqual(data_query.read_level(CRIME, "msoa"), "msoa")

    def test_a_metric_without_them_keeps_its_carrier(self):
        plain = metric("broadband-gigabit")
        self.assertEqual(data_query.read_level(plain, "lad"), "lsoa")
        self.assertEqual(data_query.read_level(CRIME, "rgn"), "lsoa")  # regions are groups; refs carry their figure
        self.assertEqual(data_query.read_level(CRIME, None), "lsoa")

    def test_query_at_lad_reads_the_lads_own_rows_not_a_median_of_lsoas(self):
        answer, connection = run({"level": "lad", "scope": "uk:lad:E09000007", "fields": ["crime"]})
        sql, params = connection.ran("data-query:rows")[0]
        self.assertEqual(params["carrier"], "lad")
        self.assertNotIn("percentile_cont(0.5) WITHIN GROUP (ORDER BY f.m0)", sql)
        self.assertEqual(answer["value"]["items"][0]["f"]["crime"][0], 113)  # _num: whole numbers from 100
        self.assertEqual(answer["defs"]["crime"]["level"], "lad")


class DefsTests(unittest.TestCase):
    def test_query_defs_say_what_the_metric_measures_and_is_not_with_england_and_the_region(self):
        answer, _ = run({"level": "lad", "scope": "uk:lad:E09000007", "fields": ["crime-theft-from-the-person"]})
        defs = answer["defs"]["crime-theft-from-the-person"]
        self.assertIn("theft from the person", defs["measures"])
        self.assertIn("British Transport Police (on police.uk)", defs["not"])
        self.assertEqual(defs["refs"]["England"], 1.79)
        self.assertEqual(defs["refs"]["London"], 95.0)

    def test_references_carry_the_gaps_england_leaves_out(self):
        refs = data_catalogue.references({"references": {**REFS, "gaps": "22 of 296 local authorities have no figure"}},
                                         ["E12000003"])
        self.assertEqual(refs["gaps"], "22 of 296 local authorities have no figure")
        self.assertEqual(refs["Yorkshire and The Humber"], 94.4)

    def test_every_metric_has_a_measures_and_a_not_line(self):
        by_id = {row["id"]: row for row in [CRIME, THEFT, *CATALOGUE["metrics"]]}
        for metric_id in PROD_METRICS:
            with self.subTest(metric_id):
                entry = by_id.get(metric_id) or {"id": metric_id, "label": metric_id,
                                                 "descriptiveOnly": metric_id.startswith("census-")}
                measures, not_ = data_catalogue.texts(entry)
                self.assertTrue(measures and not_, metric_id)
                self.assertLessEqual(len(measures) + len(not_), 220, metric_id)

    def test_every_police_uk_category_reads_lower_is_better(self):
        import re
        from area_api import layers
        categories = ["anti-social-behaviour", "Bicycle theft", "Burglary", "Criminal damage and arson", "Drugs",
                      "Other crime", "Other theft", "Possession of weapons", "Public order", "Robbery", "Shoplifting",
                      "Theft from the person", "Vehicle crime", "Violence and sexual offences"]  # police.uk's, on prod
        slugs = [re.sub(r"[^a-z0-9]+", "-", category.lower()).strip("-") for category in categories]  # crime_type_slug
        self.assertEqual(tuple(slugs), layers.CRIME_TYPES)
        self.assertTrue(all(f"crime-{slug}" in layers.LOWER_IS_BETTER for slug in slugs))
        self.assertEqual(data_query.better_end(THEFT), "lower")

    def test_the_proxies_personas_were_given_say_so(self):
        self.assertIn("not rent", data_catalogue.TEXTS["price-per-square-metre"][1])
        self.assertIn("London only", data_catalogue.TEXTS["nature-score"][1])
        self.assertIn("median of LSOAs", data_catalogue.TEXTS["broadband-gigabit"][1])
        self.assertIn("British Transport Police is on police.uk", data_catalogue.TEXTS["crime"][1])

    def test_describe_data_full_defs_carry_own_rows_and_references(self):
        row = data_catalogue.metric_def({**THEFT, "methodologyPath": "/guide/crime"}, full=True)
        self.assertEqual(row["ownRows"], ["lsoa", "msoa", "lad", "region", "nation"])
        self.assertEqual(row["refs"]["England"], 1.79)
        self.assertEqual(row["refs"]["Yorkshire and The Humber"], 94.4)
        self.assertTrue(row["measures"] and row["not"])


class GuidanceTests(unittest.TestCase):
    PHRASES = ("Name the metric behind every figure", "never let a nearby metric stand in",
               "check the top rows against what the person asked", "green-share or rural-share",
               "typical-rent", "crime-<category>", "British Transport Police")

    def test_the_server_instructions_name_the_metric_and_check_the_top_rows(self):
        for served in (scope.LONDON, scope.ENGLAND):
            text = guidance.instructions(True, served)
            for phrase in self.PHRASES:
                with self.subTest(phrase=phrase):
                    self.assertIn(phrase, text)

    def test_the_server_instructions_quote_the_gaps_beside_england(self):
        self.assertIn("defs.refs.gaps", guidance.instructions(True, scope.ENGLAND))

    def test_the_explore_crime_prompt_reads_the_crime_theme_and_types(self):
        text = guidance.explore_crime("Leeds")
        self.assertIn('describe_data(theme: "crime")', text)
        self.assertIn("crime-<category>", text)

    def test_both_skills_carry_the_metric_rule(self):
        for name in ("explore-places", "find-a-home"):
            text = (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
            with self.subTest(name):
                self.assertIn("Name the metric", text)
                self.assertIn("never substitute a proxy silently", text)
                self.assertIn("check the top rows", text)


if __name__ == "__main__":
    unittest.main()
