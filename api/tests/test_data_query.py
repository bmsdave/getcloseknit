"""query(kind: area) contract (docs/architecture/mcp-data-api.md §7): validation, guards, answer shape, pages, sizes."""
import base64
import json
import unittest
from unittest import mock

from area_api import data_query, scope
from area_api.data_envelope import DataError, size
from area_api.toolspec import InvalidToolArguments

from tests.data_fakes import FakeConnection, context

ROWS = [{"id": "uk:lsoa:E01000001", "m0": 12.0, "q0": 3, "s0": 97, "total": 41, "rnk": 1},
        {"id": "uk:lsoa:E01000002", "m0": 12.0, "q0": 3, "s0": 97, "total": 41, "rnk": 1},
        {"id": "uk:lsoa:E01000003", "m0": 15.5, "q0": 9, "s0": 91, "total": 41, "rnk": 3}]
GROUPS = [{"id": "uk:lad:E09000007", "fit": 112, "grp_n": 191, "g0": 52.0, "gq0": 20, "best": "uk:lsoa:E01000001",
           "total": 2, "rnk": 1},
          {"id": "uk:lad:E09000019", "fit": 80, "grp_n": 120, "g0": 60.0, "gq0": 80, "best": "uk:lsoa:E01000003",
           "total": 2, "rnk": 2}]


def run(args, routes=None, served=scope.ENGLAND, connection=None, **reader):
    connection = connection or FakeConnection(routes if routes is not None else {"data-query:rows": ROWS})
    with mock.patch.object(scope, "current", return_value=served):
        answer = data_query.query(context(connection, **reader), data_query.QueryInput.model_validate(args))
    return answer, connection


def error(args, **kwargs) -> dict:
    with unittest.TestCase().assertRaises(DataError) as caught:
        run(args, **kwargs)
    return caught.exception.body


class SetUp(unittest.TestCase):
    def setUp(self):
        data_query.clear_cache()


class ValidationTests(SetUp):
    def test_an_unknown_metric_names_the_close_ones_and_where_the_list_is(self):
        payload = error({"filters": [{"metric": "crimes", "max": 10}]})

        self.assertEqual(payload["error"], "unknown-field")
        self.assertEqual(payload["field"], "crimes")
        self.assertIn("crime", payload["didYouMean"])
        self.assertIn("describe_data", payload["valid"])

    def test_request_text_never_reaches_sql_an_odd_metric_id_stops_before_any_statement(self):
        connection = FakeConnection()
        with self.assertRaises(DataError):
            run({"sort": {"metric": "crime'; DROP TABLE place; --"}}, connection=connection)
        self.assertEqual(connection.ran("data-query"), [])

    def test_a_census_metric_is_never_filtered_sorted_or_listed(self):
        for args in ({"filters": [{"metric": "census-ethnicity-white", "min": 50}]},
                     {"sort": {"metric": "census-ethnicity-white"}},
                     {"fields": ["crime", "census-ethnicity-white"]}):
            payload = error(args)
            self.assertEqual((payload["error"], payload["metric"]), ("people", "census-ethnicity-white"), args)

    def test_a_london_only_metric_with_england_scope_is_a_coverage_error(self):
        payload = error({"scope": "england", "sort": {"metric": "air-no2"}})

        self.assertEqual(payload, {"error": "coverage", "metric": "air-no2", "coverage": "London",
                                   "hint": "use scope: 'london', or a metric covering England"})

    def test_a_london_only_metric_reads_in_london(self):
        answer, _ = run({"scope": "london", "sort": {"metric": "air-no2"}})
        self.assertEqual(answer["value"]["scope"], "London")

    def test_england_scope_where_only_london_is_served_is_a_coverage_error(self):
        payload = error({"scope": "england", "sort": {"metric": "crime"}}, served=scope.LONDON)
        self.assertEqual((payload["error"], payload["coverage"]), ("coverage", "London"))

    def test_a_level_below_the_carrier_is_unsupported(self):
        payload = error({"level": "lsoa", "sort": {"metric": "stock-value"}})
        self.assertEqual((payload["error"], payload["levels"]), ("unsupported", ["lad", "rgn"]))

    def test_group_filters_need_a_level_above_the_carrier(self):
        payload = error({"sort": {"metric": "crime"}, "group_filters": [{"stat": "median", "metric": "crime", "max": 5}]})
        self.assertEqual(payload["error"], "unsupported")

    def test_a_change_before_the_first_period_is_no_period(self):
        payload = error({"filters": [{"metric": "crime", "change": {"years": 8, "max": 0}}]})
        self.assertEqual((payload["error"], payload["metric"]), ("no-period", "crime"))
        self.assertIn("2021-06", payload["periods"])

    def test_a_value_filter_needs_a_bound(self):
        with self.assertRaises(InvalidToolArguments):
            run({"filters": [{"metric": "crime"}]})

    def test_the_grammar_is_strict(self):
        with self.assertRaises(InvalidToolArguments):
            run({"filters": [{"metric": "crime", "pct_min": 120}]})
        with self.assertRaises(InvalidToolArguments):
            run({"sort": {"metric": "crime", "dir": "sideways"}})

    def test_an_unknown_place_category_names_the_close_ones(self):
        routes = {"data-catalogue:place-categories": [{"category": "gym", "n": 9}, {"category": "cafe", "n": 8}], "data-query:rows": ROWS}
        payload = error({"sort": {"metric": "crime"}, "filters": [{"places": {"category": "gyms", "min": 1}}]},
                        routes=routes)
        self.assertEqual((payload["error"], payload["didYouMean"]), ("unknown-field", ["gym"]))

    def test_a_value_stat_without_a_metric_says_what_it_needs_before_any_sql(self):
        for args in ({"level": "lad", "fields": ["crime"], "sort": {"stat": "median"}},
                     {"level": "lad", "fields": [{"stat": "mean"}], "sort": {"metric": "crime"}},
                     {"level": "lad", "fields": ["crime"], "group_filters": [{"stat": "best10", "min": 5}]}):
            connection = FakeConnection()
            with self.assertRaises(InvalidToolArguments) as caught:
                run(args, connection=connection)
            self.assertIn("needs a metric", str(caught.exception), args)
            self.assertEqual(connection.ran("data-query"), [], args)

    def test_a_count_stat_needs_no_metric(self):
        groups = {"data-query:groups": GROUPS}
        answer, connection = run({"level": "lad", "fields": ["crime", {"stat": "count"}], "sort": {"stat": "count"}},
                                 routes=groups)
        self.assertEqual(len(answer["value"]["items"]), 2)
        self.assertNotIn("None", connection.ran("data-query:groups")[0][0])

    def test_a_stat_sort_on_rows_is_unsupported(self):
        payload = error({"fields": ["crime"], "sort": {"stat": "count"}})
        self.assertEqual((payload["error"], payload["section"]), ("unsupported", "sort"))

    def test_in_takes_served_area_ids_only(self):
        payload = error({"sort": {"metric": "crime"}, "filters": [{"in": ["pc:E17 4PP"]}]})
        self.assertEqual((payload["error"], payload["id"]), ("unsupported", "pc:E17 4PP"))
        payload = error({"sort": {"metric": "crime"}, "filters": [{"not_in": ["uk:lad:E09000099"]}]})
        self.assertEqual((payload["error"], payload["id"]), ("not-found", "uk:lad:E09000099"))
        payload = error({"sort": {"metric": "crime"}, "filters": [{"in": ["uk:lad:E07000072"]}]}, served=scope.LONDON)
        self.assertEqual(payload["error"], "not-found")

    def test_an_england_reference_where_only_london_is_served_is_a_coverage_error(self):
        payload = error({"filters": [{"metric": "crime", "vs": "above", "ref": "england"}]}, served=scope.LONDON)
        self.assertEqual((payload["error"], payload["ref"], payload["coverage"]), ("coverage", "england", "London"))
        answer, _ = run({"filters": [{"metric": "crime", "vs": "above", "ref": "london"}]}, served=scope.LONDON)
        self.assertEqual(answer["value"]["level"], "lsoa")

    def test_a_lower_is_better_metric_reads_as_the_site_layers_do(self):
        entry = {"id": "road-collisions", "direction": "higher-is-better"}
        self.assertEqual(data_query.better_end(entry), "lower")

    def test_the_cache_never_serves_a_hidden_metric_to_a_call_that_hides_it(self):
        from area_api import feature_flags
        with mock.patch.object(feature_flags, "hidden_metrics", return_value=frozenset()):  # the flag on: shown
            run({"scope": "london", "sort": {"metric": "air-no2"}})
        with mock.patch.object(feature_flags, "hidden_metrics", return_value=frozenset({"air-no2"})):
            key = data_query._cache_key(data_query.QueryInput.model_validate(
                {"scope": "london", "sort": {"metric": "air-no2"}}), "rel-2026-10", scope.ENGLAND)
        self.assertNotIn(key, data_query._cache)

    def test_a_place_of_worship_is_never_a_filter(self):
        payload = error({"sort": {"metric": "crime"}, "filters": [{"places": {"category": "place_of_worship"}}]})
        self.assertEqual(payload["error"], "people")


class RowAnswerTests(SetUp):
    def test_rows_carry_public_ids_names_competition_ranks_and_facts_with_ratings(self):
        answer, connection = run({"sort": {"metric": "crime"}})
        items = answer["value"]["items"]

        self.assertEqual(answer["schemaVersion"], "tool-query.v1")
        self.assertEqual([item["rank"] for item in items], [1, 1, 3])
        self.assertEqual(items[0]["id"], "uk:lsoa:E01000001")
        self.assertEqual(items[0]["name"], "Somers Town · NW1")
        self.assertEqual(items[0]["f"], {"crime": [12, 10]})
        self.assertTrue(items[0]["url"].endswith("/area/lsoa/E01000001"))
        self.assertEqual(answer["value"]["level"], "lsoa")
        self.assertEqual(answer["total"], 41)
        self.assertEqual(answer["page"], [1, 10])
        self.assertEqual(answer["next"], {"page": 2, "release": "rel-2026-10"})
        self.assertEqual(set(answer["defs"]), {"crime"})
        self.assertEqual(answer["defs"]["crime"]["better"], "lower")
        self.assertEqual(answer["sources"], [{"name": "crime source", "url": "https://example.org/crime",
                                              "release": "src-crime-2026-06"}])
        # Default sort: the better end first (lower crime ascending).
        _, params = connection.ran("data-query:rows")[0]
        self.assertEqual((params["m0"], params["p0"], params["release"]), ("crime", "2026-06", "rel-2026-10"))
        self.assertIn("ORDER BY f.m0 ASC", connection.ran("data-query:rows")[0][0])

    def test_fields_alone_sort_by_the_first_better_end_first(self):
        _, connection = run({"fields": ["broadband-gigabit", "crime"]})
        self.assertIn("rank() OVER (ORDER BY f.m0 DESC)", connection.ran("data-query:rows")[0][0])

    def test_runs_read_only_under_the_statement_timeout(self):
        _, connection = run({"sort": {"metric": "crime"}})
        first = [text for text, _ in connection.statements[:2]]
        self.assertEqual(first, ["SET TRANSACTION READ ONLY", "SET LOCAL statement_timeout = 8000"])

    def test_the_last_page_has_no_next(self):
        rows = [{**row, "total": 3} for row in ROWS]
        answer, _ = run({"sort": {"metric": "crime"}}, routes={"data-query:rows": rows})
        self.assertNotIn("next", answer)

    def test_page_size_is_clamped_with_a_caveat(self):
        answer, connection = run({"sort": {"metric": "crime"}, "page": 2, "page_size": 80})
        _, params = connection.ran("data-query:rows")[0]
        self.assertEqual((params["limit"], params["offset"]), (50, 50))
        self.assertEqual(answer["page"], [2, 50])
        self.assertTrue(any("50" in caveat for caveat in answer["caveats"]))

    def test_a_new_release_between_pages_says_so(self):
        answer, _ = run({"sort": {"metric": "crime"}, "page": 2, "release": "rel-2026-09"})
        self.assertTrue(any("release" in caveat for caveat in answer["caveats"]))

    def test_the_download_link_carries_the_normalised_query_without_the_page(self):
        answer, _ = run({"sort": {"metric": "crime"}, "page": 3})
        url = answer["download"]
        self.assertIn("/api/v2/query.csv?q=", url)
        encoded = url.split("q=", 1)[1]
        decoded = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
        self.assertEqual(decoded, {"kind": "area", "sort": {"metric": "crime"}})

    def test_a_page_of_ten_stays_under_its_budget(self):
        rows = [{"id": f"uk:lsoa:E0100000{n % 3 + 1}", "m0": 10.0 + n, "q0": n, "s0": 100 - n, "m1": 5000.0, "q1": 50,
                 "s1": 50, "total": 900, "rnk": n + 1} for n in range(10)]
        answer, _ = run({"sort": {"metric": "crime"}, "fields": ["price-per-square-metre"]},
                        routes={"data-query:rows": rows})
        self.assertLess(size(answer), data_query.BUDGET)
        self.assertEqual(answer["value"]["items"][0]["f"]["price-per-square-metre"], [5000])  # neutral: no rating

    def test_fields_cut_to_fit_the_budget_are_named(self):
        rows = [{"id": f"uk:lsoa:E0100000{n % 3 + 1}", "m0": 10.0 + n, "q0": n, "s0": 100 - n, "m1": 5000.0, "q1": 50,
                 "s1": 50, "total": 900, "rnk": n + 1} for n in range(10)]
        with mock.patch.object(data_query, "BUDGET", 600):
            answer, _ = run({"sort": {"metric": "crime"}, "fields": ["price-per-square-metre"]},
                            routes={"data-query:rows": rows})
        self.assertTrue(answer["truncated"])
        self.assertNotIn("price-per-square-metre", answer["value"]["items"][0]["f"])
        self.assertIn("crime", answer["value"]["items"][0]["f"])
        self.assertIn("Left out to keep the page small: price-per-square-metre (the filters' and sort's facts "
                      "stay); fewer fields or a smaller page_size keep them.", answer["caveats"])

    def test_filters_compile_to_parameters(self):
        _, connection = run({"filters": [{"metric": "crime", "pct_max": 20},
                                         {"metric": "broadband-gigabit", "min": 90},
                                         {"metric": "price-per-square-metre", "vs": "below", "ref": "london"},
                                         {"in": ["uk:lad:E09000007"]}]})
        text, params = connection.ran("data-query:rows")[0]
        self.assertIn("t.q0 <= %(f0b)s", text)
        self.assertIn("t.m1 >= %(f1a)s", text)
        self.assertEqual((params["f0b"], params["f1a"], params["f3ids"]), (20, 90, ["uk:lad:E09000007"]))
        self.assertEqual(params["london"], "uk:region:E12000007")

    def test_a_change_filter_reads_the_period_n_years_before(self):
        rows = [{**row, "d0": -1.5} for row in ROWS]
        answer, connection = run({"filters": [{"metric": "crime", "change": {"years": 3, "max": 0}}]},
                                 routes={"data-query:rows": rows})
        _, params = connection.ran("data-query:rows")[0]
        self.assertEqual(params["cp0"], "2023-06")
        self.assertIn("crime.change3y", answer["defs"])

    def test_a_typed_scope_is_looked_up_and_ranks_within_it(self):
        _, connection = run({"scope": "uk:lad:E09000007", "sort": {"metric": "crime"}})
        text, params = connection.ran("data-query:rows")[0]
        self.assertEqual(params["scope_ids"], ["uk:lad:E09000007"])
        self.assertIn("percent_rank()", text)  # a LAD scope is not what the stored percentile ranks within

    def test_an_unknown_scope_id_is_not_found(self):
        payload = error({"scope": "uk:lad:E09000099", "sort": {"metric": "crime"}})
        self.assertEqual((payload["error"], payload["id"]), ("not-found", "uk:lad:E09000099"))

    def test_a_statement_timeout_is_the_timeout_error(self):
        payload = error({"sort": {"metric": "crime"}}, connection=FakeConnection(fail="data-query:rows"))
        self.assertEqual((payload["error"], payload["ms"]), ("timeout", 8000))

    def test_a_place_filter_within_metres_over_too_many_candidates_is_too_broad(self):
        routes = {"data-catalogue:place-categories": [{"category": "gym", "n": 9}], "data-query:count": [{"n": 33755}]}
        payload = error({"sort": {"metric": "crime"}, "filters": [{"places": {"category": "gym", "within_m": 500,
                                                                               "min": 1}}]}, routes=routes)
        self.assertEqual((payload["error"], payload["rows"]), ("too-broad", 33755))

    def test_a_brand_alone_counts_through_its_categories(self):
        routes = {"data-catalogue:place-brands": [{"brand": "Waitrose", "category": "supermarket", "n": 400}],
                  "data-query:rows": ROWS}
        _, connection = run({"sort": {"metric": "crime"}, "filters": [{"places": {"brand": "waitrose", "min": 1}}]},
                            routes=routes)
        text, params = connection.ran("data-query:rows")[0]
        self.assertIn("p.category = ANY(%(pk0)s::text[])", text)
        self.assertEqual((params["pk0"], params["pb0"]), (["supermarket"], "waitrose"))
        payload = error({"sort": {"metric": "crime"}, "filters": [{"places": {"brand": "Waitroze", "min": 1}}]},
                        routes=routes)
        self.assertEqual((payload["error"], payload["didYouMean"]), ("unknown-field", ["Waitrose"]))

    def test_a_scope_outside_the_served_regions_is_not_found(self):
        payload = error({"scope": "uk:lad:E07000072", "sort": {"metric": "crime"}}, served=scope.LONDON)
        self.assertEqual((payload["error"], payload["id"]), ("not-found", "uk:lad:E07000072"))

    def test_answers_are_cached_per_release_and_query(self):
        connection = FakeConnection({"data-query:rows": ROWS})
        run({"sort": {"metric": "crime"}}, connection=connection)
        run({"sort": {"metric": "crime"}}, connection=connection)
        self.assertEqual(len(connection.ran("data-query:rows")), 1)


class GroupAnswerTests(SetUp):
    def test_groups_carry_fit_best_row_and_standouts_from_other_groups(self):
        routes = {"data-query:groups": GROUPS,
                  "data-query:standouts": [{"id": "uk:lsoa:E01000002", "grp": "uk:lad:E07000072"}]}
        answer, connection = run({"level": "lad", "filters": [{"metric": "crime", "max": 80}]}, routes=routes)
        value = answer["value"]

        self.assertEqual(value["level"], "lad")
        first = value["items"][0]
        self.assertEqual((first["id"], first["name"], first["fit"]), ("uk:lad:E09000007", "Camden", "112/191"))
        self.assertEqual(first["best"], {"id": "uk:lsoa:E01000001", "name": "Somers Town · NW1"})
        # the median, rated within the groups (lower is better), as data_envelope.rating gives a 0-100 standing
        self.assertEqual(first["f"]["crime"], [52, 9])
        self.assertEqual(value["standouts"], [{"id": "uk:lsoa:E01000002", "name": "Somers Town · NW1",
                                               "parent": {"id": "uk:lad:E07000072", "name": "Epping Forest"}}])
        _, params = connection.ran("data-query:standouts")[0]
        self.assertEqual(params["exclude"], ["uk:lad:E09000007", "uk:lad:E09000019"])

    def test_group_stats_and_group_filters_compile_to_having(self):
        answer, connection = run({"level": "lad", "fields": [{"stat": "best10", "metric": "crime"}],
                                  "group_filters": [{"stat": "fit_share", "min": 0.5}],
                                  "filters": [{"metric": "broadband-gigabit", "min": 90}],
                                  "sort": {"stat": "median", "metric": "price-per-square-metre", "dir": "asc"},
                                  "standouts": False},
                                 routes={"data-query:groups": []})
        text, params = connection.ran("data-query:groups")[0]
        self.assertIn("HAVING count(*)::float8 / nullif(max(f.grp_n), 0) >= %(h0a)s", text)
        self.assertEqual(params["h0a"], 0.5)
        self.assertIn("percentile_cont(0.5) WITHIN GROUP (ORDER BY f.m", text)
        self.assertEqual(connection.ran("data-query:standouts"), [])
        self.assertEqual(answer["value"]["items"], [])

    def test_region_groups_use_the_public_region_id(self):
        groups = [{"id": "uk:region:E12000007", "fit": 4835, "grp_n": 4994, "g0": 70.0, "gq0": 100, "best": None,
                   "total": 1, "rnk": 1}]
        answer, _ = run({"level": "rgn", "sort": {"metric": "crime"}, "standouts": False},
                        routes={"data-query:groups": groups})
        self.assertEqual(answer["value"]["items"][0]["id"], "uk:rgn:E12000007")
        self.assertEqual(answer["value"]["items"][0]["name"], "London")
        self.assertEqual(answer["value"]["items"][0]["f"], {"crime": [70]})  # one group: a median, no rating

    def test_group_row_gives_a_regions_own_figures_with_their_method_for_get(self):
        groups = [{"id": "uk:region:E12000007", "fit": 4835, "grp_n": 4994, "g0": 70.0, "gn0": 4990, "go0": False,
                   "gq0": 0, "total": 1, "rnk": 1}]
        connection = FakeConnection({"data-query:groups": groups})
        with mock.patch.object(scope, "current", return_value=scope.ENGLAND):
            row = data_query.group_row(context(connection), "uk:rgn:E12000007", ["crime"])
        self.assertEqual((row["f"], row["fit"], set(row["defs"])), ({"crime": [70]}, "4835/4994", {"crime"}))
        self.assertEqual(row["method"], {"crime": "weighted mean of 4,990 LSOAs by residents"})
        self.assertIn("residents", row["defs"]["crime"]["method"])  # crimes per resident
        _, params = connection.ran("data-query:groups")[0]
        self.assertEqual(params["scope_ids"], ["uk:region:E12000007"])


class GroupValueTests(SetUp):
    """x1 green-explorer and price-analyst: a council's or region's figure is the publisher's own, else a weighted
    mean of its rows, never a plain median of LSOAs presented as the council's number."""

    def test_a_councils_figure_is_a_weighted_mean_and_an_asked_median_keeps_its_own_key(self):
        groups = [{"id": "uk:lad:E06000057", "fit": 200, "grp_n": 200, "g0": 83.88, "gn0": 200, "go0": False,
                   "gq0": 0, "g1": 94.8, "gq1": 0, "best": None, "total": 2, "rnk": 2},
                  {"id": "uk:lad:E09000007", "fit": 133, "grp_n": 133, "g0": 97.1, "gn0": 133, "go0": False,
                   "gq0": 100, "g1": 98.0, "gq1": 100, "best": None, "total": 2, "rnk": 1}]
        answer, connection = run({"level": "lad", "fields": ["broadband-gigabit",
                                                             {"stat": "median", "metric": "broadband-gigabit"}],
                                  "standouts": False}, routes={"data-query:groups": groups})
        text, _ = connection.ran("data-query:groups")[0]
        self.assertIn("rank() OVER (ORDER BY x.g0 DESC)", text)  # sorted by the council's own figure
        north = answer["value"]["items"][0]
        self.assertEqual((north["f"]["broadband-gigabit"][0], north["f"]["broadband-gigabit.median"][0]), (83.88, 94.8))
        self.assertEqual(north["method"], {"broadband-gigabit": "weighted mean of 200 LSOAs by residential premises"})
        defs = answer["defs"]
        self.assertIn("residential premises", defs["broadband-gigabit"]["method"])
        self.assertIn("median", defs["broadband-gigabit.median"]["what"])
        self.assertIn("passing", defs["broadband-gigabit.median"]["what"])

    def test_the_publishers_figure_is_official_with_its_source(self):
        groups = [{"id": "uk:region:E12000007", "fit": 4994, "grp_n": 4994, "g0": 3.9, "gn0": 4994, "go0": True,
                   "gq0": 0, "best": None, "total": 1, "rnk": 1}]
        answer, _ = run({"level": "rgn", "fields": ["hpi-change-5y"], "standouts": False},
                        routes={"data-query:groups": groups})
        item = answer["value"]["items"][0]
        self.assertEqual((item["f"]["hpi-change-5y"], item["method"]),
                         ([3.9], {"hpi-change-5y": "official: HM Land Registry UK House Price Index"}))
        self.assertIn("official", answer["defs"]["hpi-change-5y"]["method"])
        self.assertIn("HM Land Registry UK House Price Index", answer["defs"]["hpi-change-5y"]["method"])

    def test_a_value_stat_filters_and_sorts_groups(self):
        _, connection = run({"level": "lad", "group_filters": [{"stat": "value", "metric": "broadband-gigabit",
                                                                "min": 90}],
                             "sort": {"stat": "value", "metric": "broadband-gigabit"}, "standouts": False},
                            routes={"data-query:groups": []})
        text, params = connection.ran("data-query:groups")[0]
        self.assertIn("HAVING max(f.a0) >= %(h0a)s", text)
        self.assertEqual(params["h0a"], 90)


if __name__ == "__main__":
    unittest.main()
