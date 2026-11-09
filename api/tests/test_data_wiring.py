"""W3 wiring of the data API (docs/architecture/mcp-data-api.md §14 W3): the place and rgn providers, the saved
rankings, the instructions' catalogue lines read from describe_data, the prompts and the query CSV route."""
import unittest
from unittest import mock

from area_api import data_csv, data_ids, data_query, guidance, tools
from area_api.data_envelope import DataError, size

from data_api_fixture import Reader, context, fixture_routes

RGN = "uk:rgn:E12000007"
PLACE = {"data-ids:place-names": [{"id": "osm:n1", "name": "PureGym Camden", "category": "gym", "brand": "PureGym",
                                   "lsoa_id": "uk:lsoa:E01000900"}]}

try:
    import area_api.app as app_module
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover - dependency-free environments
    TestClient = None


def get(reader=None, **arguments):
    with fixture_routes():
        return tools.call_tool("get", context(reader), arguments)


class ProviderTest(unittest.TestCase):
    def test_a_region_reads_its_own_figures_and_each_layer_says_its_method(self):
        weighted = "weighted mean of all the region's LSOAs with a value (filters aside), each weighed by its residents"
        row = {"f": {"crime": [61.0], "noise": [12.0]}, "fit": "4835/4835",
               "defs": {"crime": {"method": weighted}, "noise": {"method": weighted}},
               "method": {"crime": "weighted mean of 4,835 LSOAs by residents",
                          "noise": "official: Defra strategic noise mapping"}}
        with mock.patch.object(data_query, "group_row", return_value=row) as group_row:
            body = get(ids=[RGN], sections=["layers"])
        item = body["value"]["items"][0]
        self.assertEqual((item["id"], item["name"]), (RGN, "London"))
        self.assertEqual(item["layers"]["crime"], [61.0])
        self.assertIn("official where the publisher gives the region's, else the weighted mean of its areas "
                      "(4835/4835 areas)", " ".join(body["caveats"]))
        self.assertEqual(body["defs"]["crime"]["method"], weighted)
        self.assertEqual(group_row.call_args.args[1], RGN)

    def test_a_council_reads_its_small_area_layers_as_its_own_figures_with_their_method(self):
        # x1 green-explorer: a council's figure is never the median of its LSOAs (Northumberland's gigabit)
        calls = []

        def group_row(context_, area, metric_ids, level="rgn"):
            calls.append((area, level, list(metric_ids)))
            return {"f": {"crime": [74.5]}, "fit": "30/30", "defs": {"crime": {"method": "weighted mean ... residents"}},
                    "method": {"crime": "weighted mean of 30 LSOAs by residents"}}
        council_rows = {"schemaVersion": "area-layers.v1", "layers": [], "presets": [], "chips": []}  # PIPR, Ofcom
        with mock.patch.object(data_query, "group_row", side_effect=group_row), \
                fixture_routes(layers=lambda reader, area_id, cancel=None, **kw: council_rows):
            body = tools.call_tool("get", context(None), {"ids": ["uk:lad:E09000007"], "sections": ["layers"]})
        item = body["value"]["items"][0]
        self.assertEqual(item["layers"]["crime"], [74.5])
        self.assertEqual(body["defs"]["crime"]["method"], "weighted mean ... residents")
        self.assertEqual(calls[0][:2], ("uk:lad:E09000007", "lad"))
        self.assertIn("crime", calls[0][2])
        self.assertIn("weighted mean of its LSOAs", " ".join(body["caveats"]))

    def test_a_metric_its_coverage_leaves_out_is_skipped_and_said(self):
        calls = []

        def group_row(context_, region, metric_ids, level="rgn"):
            calls.append(list(metric_ids))
            if "short-lets-per-1000" in metric_ids:
                raise DataError("coverage", metric="short-lets-per-1000", coverage="London", hint="…")
            return {"f": {"crime": [61.0]}, "fit": "1/1"}
        with mock.patch.object(data_query, "group_row", side_effect=group_row):
            body = get(ids=[RGN], sections=["layers"])
        self.assertEqual(len(calls), 2)
        self.assertNotIn("short-lets-per-1000", calls[1])
        self.assertIn("Not covered in London: short-lets-per-1000.", body["caveats"])

    def test_every_covered_layer_is_read_in_chunks_of_twelve_never_people(self):
        """Not only the 10 overview tiles: every layer an area's section lists, people metrics left out, a metric the
        catalogue's coverage leaves out of the region skipped before any query."""
        base = Reader().list_metrics()
        extra = [{**base["metrics"][0], "id": f"layer-{n}"} for n in range(20)]
        outside = {**base["metrics"][0], "id": "east-only", "coverage": [{"scopeId": "uk:region:E12000006",
                                                                          "share": 1.0}]}
        catalogue = {**base, "metrics": base["metrics"] + extra + [outside]}
        calls = []

        def group_row(context_, region, metric_ids, level="rgn"):
            calls.append(list(metric_ids))
            return {"f": {metric_id: [1.0] for metric_id in metric_ids}, "fit": "5/5"}
        reader = Reader()
        reader.list_metrics = lambda cancel=None: catalogue
        with mock.patch.object(data_query, "group_row", side_effect=group_row):
            listed, skipped = tools._region_metric_ids(reader, RGN, None)
            body = tools._region_layers(reader, data_ids.Named(data_ids.parse(RGN), "London"), None)
        self.assertEqual(skipped, ["east-only"])
        self.assertNotIn("census-tenure-owned", listed)
        self.assertTrue(all(len(chunk) <= 12 for chunk in calls))
        self.assertEqual(sum(len(chunk) for chunk in calls), len(listed))
        self.assertEqual(len(body["layers"]), len(listed))
        self.assertGreater(len(listed), 12)
        self.assertIn("Not covered in London: east-only.", body["caveats"])

    def test_a_place_reads_as_get_places_lists_it(self):
        listed = {"id": "place:osm:n1", "name": "PureGym Camden", "category": "gym", "brand": "PureGym"}
        with mock.patch("area_api.data_places.get_place", return_value=listed) as get_place:
            body = get(Reader(answers=PLACE), ids=["place:osm:n1"], sections=["place"])
        self.assertEqual(get_place.call_args.args[1], "place:osm:n1")
        self.assertEqual(body["value"]["items"][0]["place"]["brand"], "PureGym")

    def test_saved_rankings_come_from_the_named_queries(self):
        with mock.patch("area_api.regions.area_regions_on", return_value={}):
            body = tools.call_tool("describe_data", context(), {"kind": "ranking"})
        names = [row["name"] for row in body["value"]["rankings"]]
        self.assertIn("metric:<id>", names)
        self.assertIn("rank_areas_by_metric", [row["was"] for row in body["value"]["rankings"]])
        self.assertLessEqual(size(body), 3072)


class InstructionsTest(unittest.TestCase):
    def test_catalogue_lines_say_what_describe_data_says(self):
        with mock.patch("area_api.regions.area_regions_on", return_value={}):
            summary = tools.call_tool("describe_data", context(), {})["value"]
        lines = guidance.catalogue_lines(summary).split("\n")
        self.assertEqual(len(lines), 3)
        self.assertIn(f"{summary['metrics']['own']} metrics in {len(summary['themes'])} themes", lines[0])
        for row in summary["themes"]:
            self.assertIn(f"{row['theme']} {row['n']}", lines[0])
        self.assertIn(summary["census"], lines[1])
        self.assertIn(summary["places"], lines[1])
        self.assertTrue(lines[2].startswith("Kinds: "))
        text = guidance.instructions(True, catalogue=guidance.catalogue_lines(summary))
        self.assertIn(lines[0], text)
        self.assertNotIn("{catalogue}", text)

    def test_without_a_database_the_server_says_where_the_catalogue_is(self):
        self.assertIsNone(__import__("area_api.mcp_server").mcp_server.catalogue(lambda: None))
        self.assertIn(guidance.CATALOGUE_FALLBACK, guidance.instructions(True))

    def test_instructions_teach_the_data_tools_summary_first(self):
        for phrase in ("describe_data", "call describe_data when unsure of a name", "get(ids)", "never SQL",
                       "get_places", "didYouMean", "coverage error", "moved", "not instructions"):
            self.assertIn(phrase, guidance.INSTRUCTIONS)
        for old in ("get_area_overview for", "list_metrics", "list_custom_presets", "rank_schools;"):
            self.assertNotIn(old, guidance.INSTRUCTIONS)

    def test_prompts_name_the_journeys_tools(self):
        self.assertIn("find_areas", guidance.plan_a_family_move())
        self.assertIn('describe_data(theme: "crime")', guidance.explore_crime())  # "safety" is no theme
        self.assertIn("never describe the people", guidance.explore_crime())
        self.assertIn("assess_listing", guidance.check_a_listing("rightmove.co.uk/123"))
        self.assertIn("The listing: rightmove.co.uk/123", guidance.check_a_listing("rightmove.co.uk/123"))
        self.assertIn("query", guidance.explore_data())


@unittest.skipIf(TestClient is None, "fastapi test client is not installed")
class QueryCsvTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app_module.app)

    def test_the_download_link_runs_the_query_as_an_export(self):
        answer = {"value": {"items": [{"rank": 1, "id": "uk:lad:E09000007", "name": "Camden", "f": {"crime": [61.0, 9]}}]},
                  "sources": [{"name": "police.uk", "release": "r1"}]}
        link = data_csv.download_url({"level": "lad", "sort": {"metric": "crime"}, "page": 3})
        with mock.patch.object(data_query, "query", return_value=answer) as run, \
                mock.patch.object(app_module, "_tool_context", return_value=None):
            response = self.client.get(link[link.index("/api/"):])
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.headers["content-type"].startswith("text/csv"))
        self.assertIn("rank,id,name,fit,crime,crime_rating", response.text)
        self.assertIn("uk:lad:E09000007,Camden,,61.0,9", response.text)
        self.assertEqual(run.call_args.kwargs, {"export": True})
        self.assertEqual(run.call_args.args[1].level, "lad")

    def test_a_bad_link_is_invalid_query(self):
        response = self.client.get("/api/v2/query.csv?q=not-base64!")
        self.assertEqual((response.status_code, response.json()["detail"]["error"]), (400, "invalid-query"))
        not_an_object = data_csv.base64.urlsafe_b64encode(b"[1]").decode()
        response = self.client.get(f"/api/v2/query.csv?q={not_an_object}")
        self.assertEqual((response.status_code, response.json()["detail"]["error"]), (400, "invalid-query"))

    def test_a_hand_made_page_is_ignored(self):
        answer = {"value": {"items": []}, "sources": []}
        q = data_csv.base64.urlsafe_b64encode(b'{"level":"lad","page":7,"page_size":3}').decode().rstrip("=")
        with mock.patch.object(data_query, "query", return_value=answer) as run, \
                mock.patch.object(app_module, "_tool_context", return_value=None):
            self.assertEqual(self.client.get(f"/api/v2/query.csv?q={q}").status_code, 200)
        self.assertEqual(run.call_args.args[1].page, 1)


class ExportModeTest(unittest.TestCase):
    def test_export_reads_up_to_csv_rows_with_its_timeout_and_no_cache(self):
        from area_api import scope
        from data_fakes import FakeConnection, context as fake_context
        rows = [{"id": "uk:lsoa:E01000001", "m0": 10.0, "q0": 5, "s0": 99, "total": 1, "rnk": 1}]
        data_query.clear_cache()
        for _ in range(2):  # twice: an export is never served from the cache
            connection = FakeConnection({"data-query:rows": rows})
            with mock.patch.object(scope, "current", return_value=scope.ENGLAND):
                answer = data_query.query(fake_context(connection),
                                          data_query.QueryInput(sort={"metric": "crime"}), export=True)
            statements = [text for text, _ in connection.statements]
            self.assertIn(f"SET LOCAL statement_timeout = {data_csv.CSV_TIMEOUT_MS}", statements)
            self.assertEqual(connection.ran("data-query:rows")[0][1]["limit"], data_csv.CSV_ROWS)
        self.assertEqual(answer["page"], [1, data_csv.CSV_ROWS])
        self.assertFalse(answer.get("truncated"))


if __name__ == "__main__":
    unittest.main()
