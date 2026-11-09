"""find_areas and schools (agent feedback 2026-11-05, items 25, 29, 32, 33; persona run r6): a top_school rule says what
kind of school it found, can leave grammars or an intake out, and a family can weigh good primaries."""
import unittest
from unittest import mock

from area_api import area_levels, home_search, market_depth, matching, personal_places, repository, schools, share_links

MAX = {"max_budget": 800_000, "bedrooms": 3}
RANKED = [("grammar", 95.0), ("girls", 90.0), ("mixed", 85.0), ("faith", 80.0)]
POINTS = [{"urn": "grammar", "selective": True, "intake": "Boys"},
          {"urn": "girls", "intake": "Girls · mixed sixth form"},
          {"urn": "mixed", "intake": None},
          {"urn": "faith", "intake": None, "faith": "Roman Catholic"}]


class Connection:
    """The nearest of the given URNs is always the first."""

    def execute(self, sql, params=None):
        if "evidence:nearest-top-school" in sql:
            return [{"geography_id": "uk:lsoa:E01000001", "urn": params["urns"][0], "name": "School", "metres": 400}]
        return [{"release_id": "rel"}]


def place(**fields):
    return home_search.PlaceInput(label="School", top_school=10, **fields)


class TopSchoolTraits(unittest.TestCase):
    def setUp(self):
        for name, value in (("_ranked_schools", lambda *_: [(urn, score, None) for urn, score in RANKED]),
                            ("school_points", lambda *_: POINTS)):
            patcher = mock.patch.object(personal_places, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(repository.regions, "area_regions_on", lambda _: {})
        patcher.start()
        self.addCleanup(patcher.stop)

    def nearest(self, **rule):
        return repository.nearest_top_schools(Connection(), ["uk:lsoa:E01000001"], "secondary", 10, **rule)[
            "uk:lsoa:E01000001"]

    def test_the_nearest_top_school_says_it_selects_and_its_intake(self):
        school = self.nearest()
        self.assertEqual((school["urn"], school["selective"], school["gender"], school["faith"]),
                         ("grammar", True, "boys", None))

    def test_top_schools_can_leave_grammars_out(self):
        self.assertEqual(self.nearest(selective=False)["urn"], "girls")

    def test_top_schools_can_keep_one_intake(self):
        school = self.nearest(selective=False, gender="mixed")
        self.assertEqual((school["urn"], school["selective"], school["gender"], school["rank"]),
                         ("mixed", False, "mixed", 1))

    def test_a_mixed_sixth_form_is_still_a_girls_school(self):
        self.assertEqual(self.nearest(selective=False)["gender"], "girls")

    def test_the_rule_reaches_the_distance_and_its_cache(self):
        with mock.patch.object(personal_places, "area_points", lambda *_: []), \
                mock.patch.object(personal_places, "_stored", lambda _c, _r, key, load: key):
            personal_places.clear_cache()
            self.addCleanup(personal_places.clear_cache)
            plain = personal_places._nearest_school(Connection(), "rel", "secondary", 10)
            ruled = personal_places._nearest_school(Connection(), "rel", "secondary", 10, selective=False, gender="mixed")
        self.assertNotEqual(plain, ruled)


class TopSchoolRuleInProfile(unittest.TestCase):
    def test_the_filters_reach_the_target(self):
        target = home_search._place(place(school_selective=False, school_gender="mixed"), set())["target"]
        self.assertEqual((target["selective"], target["gender"]), (False, "mixed"))

    def test_no_filter_keeps_the_old_target(self):
        self.assertEqual(home_search._place(place(), set())["target"],
                         {"kind": "school", "phase": "secondary", "top": 10})

    def test_the_filters_need_top_school(self):
        with self.assertRaisesRegex(home_search.evidence.MalformedQuery, "top_school"):
            home_search._place(home_search.PlaceInput(label="Park", category="park", school_gender="girls"), set())

    def test_a_bad_rule_is_refused_like_a_link_would_be(self):
        profile = self.profile()
        profile["criteria"][0]["target"]["gender"] = "other"
        with self.assertRaisesRegex(matching.InvalidMatchRequest, "invalid school rule"):
            matching.validate_match_request(profile)

    def test_selective_must_be_a_boolean(self):
        profile = self.profile()
        profile["criteria"][0]["target"]["selective"] = 1
        with self.assertRaisesRegex(matching.InvalidMatchRequest, "invalid school rule"):
            matching.validate_match_request(profile)

    def profile(self):
        args = home_search.FindAreasInput(**MAX, budget_importance=1, places=[
            place(school_selective=False, school_gender="girls", importance=5)])
        return home_search.build_profile(args)

    def test_a_shared_link_keeps_the_filters(self):
        target = next(item for item in self.profile()["criteria"] if item["kind"] == "place")["target"]
        found = next(item for item in share_links.profile_from_link(share_links.encode_profile(self.profile()))["criteria"]
                     if item["kind"] == "place")["target"]
        self.assertEqual(found, target)

    def test_a_v1_link_keeps_the_filters(self):
        target = {"kind": "school", "phase": "primary", "top": 5, "selective": False, "gender": "girls"}
        packed = share_links._pack_place({"id": "s", "label": "S", "target": target, "mode": "walk", "targetMinutes": 15,
                                          "weight": 3, "must": False})
        self.assertEqual(share_links._unpack_target(packed), target)


class TopSchoolMixCaveat(unittest.TestCase):
    """Items 29, 32: proximity to a grammar or a single-sex school reads as a family fit unless the answer counts them."""

    AREAS = [{"nearestTopSchool": {"urn": "a", "selective": True, "gender": "boys", "faith": None}},
             {"nearestTopSchool": {"urn": "a", "selective": True, "gender": "boys", "faith": None}},
             {"nearestTopSchool": {"urn": "b", "selective": False, "gender": "girls", "faith": None}},
             {"nearestTopSchool": {"urn": "c", "selective": False, "gender": "mixed", "faith": "Roman Catholic"}},
             {"nearestTopSchool": {"urn": "d", "selective": False, "gender": "mixed", "faith": None}},
             {"nearestTopSchool": None}, {}]

    def test_it_counts_each_school_once(self):
        [caveat] = home_search._top_school_mix_caveats(self.AREAS)
        self.assertIn("Of the 4 top schools nearest these areas", caveat)
        self.assertIn("1 selective", caveat)
        self.assertIn("2 single-sex", caveat)
        self.assertIn("1 faith", caveat)

    def test_it_names_the_way_out(self):
        [caveat] = home_search._top_school_mix_caveats(self.AREAS)
        self.assertIn("school_selective: false", caveat)
        self.assertIn("school: {filter:", caveat)

    def test_it_leaves_out_what_it_did_not_find(self):
        [caveat] = home_search._top_school_mix_caveats(self.AREAS[3:5])
        self.assertIn("1 faith", caveat)
        self.assertNotIn("selective ", caveat.split(".")[0])
        self.assertNotIn("single-sex", caveat.split(".")[0])

    def test_plain_schools_need_no_caveat(self):
        self.assertEqual(home_search._top_school_mix_caveats(self.AREAS[4:]), [])

    def test_the_shortlist_says_it(self):
        connect = mock.MagicMock()
        context = mock.Mock(reader=mock.Mock(_connect=connect))
        profile = home_search.build_profile(home_search.FindAreasInput(**MAX, places=[place(school_selective=False)]))
        areas = [{"geographyId": "uk:lsoa:E01000001", "factors": []}]
        found = {"uk:lsoa:E01000001": {"urn": "a", "name": "A", "rank": 1, "metres": 300, "selective": True,
                                       "gender": "boys", "faith": None}}
        with mock.patch.object(repository, "nearest_top_schools", return_value=found) as nearest:
            home_search._add_nearest_top_schools(context, profile, areas)
        self.assertEqual(nearest.call_args.args[-2:], (False, None))
        self.assertIn("1 selective", home_search._top_school_mix_caveats(areas)[0])


class GoodPrimaries(unittest.TestCase):
    """Item 25: a family's default school question, weighed from the map's own layer, without a rule to invent."""

    def criterion(self, **priority):
        args = home_search.FindAreasInput(**MAX, budget_importance=1, priorities=[
            {"factor": "good-primaries", "importance": 4, **priority}])
        return next(item for item in home_search.build_profile(args)["criteria"] if item["kind"] != "budget")

    def test_it_ranks_on_the_good_schools_layer_with_a_soft_edge(self):
        self.assertEqual(self.criterion(), {"kind": "range", "layer": "good-schools-nearby", "scale": "value", "min": 2,
                                            "max": None, "softMin": 0, "softMax": None, "must": False})

    def test_a_must_asks_for_one_with_no_soft_edge(self):
        criterion = self.criterion(must=True)
        self.assertEqual((criterion["min"], criterion["softMin"], criterion["must"]), (1, None, True))

    def test_the_priority_order_holds(self):
        args = home_search.FindAreasInput(**MAX, budget_importance=1, priorities=[
            {"factor": "crime", "importance": 3}, {"factor": "good-primaries", "importance": 5}])
        self.assertEqual(home_search.build_profile(args)["criteria"][0]["layer"], "good-schools-nearby")

    def test_it_cannot_be_given_twice(self):
        args = home_search.FindAreasInput(**MAX, priorities=[{"factor": "good-primaries", "importance": 4}],
                                          ranges=[{"layer": "good-schools-nearby", "min": 50}])
        with self.assertRaisesRegex(home_search.evidence.MalformedQuery, "given twice"):
            home_search.build_profile(args)

    def test_the_profile_is_valid_and_survives_a_link(self):
        args = home_search.FindAreasInput(**MAX, priorities=[{"factor": "good-primaries", "importance": 4}])
        profile = home_search.build_profile(args)
        matching.validate_match_request(profile)
        back = share_links.profile_from_link(share_links.encode_profile(profile))
        self.assertIn(self.criterion(), back["criteria"])

    def test_it_marks_a_family_search(self):
        args = home_search.FindAreasInput(**MAX, priorities=[{"factor": "good-primaries", "importance": 4}])
        self.assertEqual(area_levels.segment_of(None, home_search.build_profile(args)), "family")

    def test_the_answer_says_what_a_good_primary_is(self):
        args = home_search.FindAreasInput(**MAX, priorities=[{"factor": "good-primaries", "importance": 4}])
        [caveat] = home_search._school_rule_caveats(home_search.build_profile(args))
        self.assertIn("top 25%", caveat)
        self.assertIn("not a place", caveat)

    def test_the_answer_no_longer_says_schools_are_not_scored(self):
        self.assertTrue(any("Schools and price growth are not scored" in text
                            for text in home_search._find_caveats("buy")))
        self.assertFalse(any("Schools" in text and "not scored" in text
                             for text in home_search._find_caveats("buy", schools_scored=True)))

    def test_the_family_fact_names_the_measure(self):
        self.assertIn("top 25%", area_levels.FACTS["sch"].what)
        self.assertNotIn("outstanding", area_levels.FACTS["sch"].what.lower())


class InspectionDates(unittest.TestCase):
    """URN 117467: visited 3 July 2024, published that September, then a report card in July 2026."""

    VISIT = {"kind": "inspection-legacy", "measure": "Ungraded inspection", "academicYear": "2024/25",
             "value": "School remains Outstanding"}
    CARD = {"kind": "inspection-current", "measure": "Achievement", "academicYear": "2025/26", "value": "Expected standard"}
    GRADE = {"kind": "inspection-legacy", "measure": "Overall effectiveness", "academicYear": "2018/19", "value": "Outstanding"}
    STANDING = {"grade": "Outstanding", "framework": "legacy-overall", "year": "2018", "inspectionDate": "2018-09-26"}

    def test_a_visit_is_dated_by_the_day_it_happened(self):
        attached = {**self.STANDING, "latestVisitDate": "2024-07-03", "latestVisitOutcome": "School remains Outstanding"}
        standing = market_depth._standing_inspection({"standingInspection": attached,
                                                      "observations": [self.GRADE, self.VISIT]})
        self.assertEqual(standing["ungradedVisit"], {"year": "2023/24", "outcome": "School remains Outstanding"})

    def test_a_later_inspection_supersedes_the_visit(self):
        attached = {"grade": None, "framework": "report-card", "year": "2026", "inspectionDate": "2026-07-14"}
        standing = market_depth._standing_inspection({"standingInspection": attached,
                                                      "observations": [self.CARD, self.GRADE, self.VISIT]})
        self.assertIsNone(standing["ungradedVisit"])

    def test_a_visit_missing_from_the_history_stays_while_it_is_newer(self):
        standing = market_depth._standing_inspection({"standingInspection": self.STANDING,
                                                      "observations": [self.GRADE, self.VISIT]})
        self.assertEqual(standing["ungradedVisit"], {"year": "2024/25", "outcome": "School remains Outstanding"})

    def test_without_an_inspection_row_a_later_inspection_still_supersedes_it(self):
        self.assertIsNone(schools.newest_ungraded([self.CARD, self.GRADE, self.VISIT]))

    def test_without_an_inspection_row_the_visit_after_the_grade_stays(self):
        self.assertEqual(schools.newest_ungraded([self.GRADE, self.VISIT]),
                         {"year": "2024/25", "outcome": "School remains Outstanding"})

    def test_academic_years_start_in_september(self):
        self.assertEqual([schools.academic_year(day) for day in ("2024-08-31", "2024-09-01")], ["2023/24", "2024/25"])


if __name__ == "__main__":
    unittest.main()
