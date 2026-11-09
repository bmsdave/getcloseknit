"""get_places (§8): the places themselves, nearest first, with the walk estimate, LSOA, sources and licence."""
import unittest
from unittest import mock

from area_api import data_places, data_query, scope, street_walk
from area_api.data_envelope import DataError, size
from area_api.toolspec import InvalidToolArguments

from tests.data_fakes import FakeConnection, context

PLACES = [{"id": "osm:n1", "name": "PureGym Walthamstow", "category": "gym", "brand": "PureGym",
           "sources": ["osm", "overture"], "hygiene_rating": None, "lsoa_id": "uk:lsoa:E01000001", "m": 412.4,
           "lat": 51.581, "lon": -0.021, "total": 2},
          {"id": "fhrs:9", "name": None, "category": "cafe", "brand": None, "sources": ["fhrs"],
           "hygiene_rating": "5", "lsoa_id": "uk:lsoa:E01000003", "m": 980.0,
           "lat": 51.585, "lon": -0.03, "total": 2}]
ROUTES = {"data-places:origin": [{"lon": -0.02, "lat": 51.58}], "data-places:list": PLACES,
          "data-catalogue:place-categories": [{"category": "gym", "n": 9}, {"category": "cafe", "n": 8}, {"category": "pub", "n": 7}]}


def run(args, routes=ROUTES, served=scope.ENGLAND):
    connection = FakeConnection(routes)
    with mock.patch.object(scope, "current", return_value=served):
        answer = data_places.get_places(context(connection), data_places.GetPlacesInput.model_validate(args))
    return answer, connection


class GetPlacesTests(unittest.TestCase):
    def setUp(self):
        data_query.clear_cache()

    def test_items_are_nearest_first_with_walk_minutes_lsoa_and_sources(self):
        answer, connection = run({"near": "uk:lsoa:E01000001", "category": "gym", "brand": "puregym"})
        first, second = answer["value"]["items"]

        self.assertEqual(answer["schemaVersion"], "tool-get-places.v1")
        self.assertEqual(first, {"id": "place:osm:n1", "name": "PureGym Walthamstow", "category": "gym",
                                 "brand": "PureGym", "line_m": 410, "walk_min": 7, "walk_range": [6, 8],
                                 "walk": "straight-line",
                                 "lsoa": {"id": "uk:lsoa:E01000001", "name": "Somers Town · NW1"},
                                 "source": ["OSM", "Overture"]})
        self.assertEqual((second["name"], second["hygiene"], second["source"]), ("Cafe", "5", ["FSA"]))
        self.assertEqual(answer["defs"]["walk_range"]["quality"], "estimate")
        self.assertIn("not a walk", answer["defs"]["line_m"]["what"])
        self.assertIn(data_places.STRAIGHT_LINE_CAVEAT, answer["caveats"])
        self.assertIn("ODbL 1.0", answer["licence"])
        self.assertIn("Overture", answer["licence"])
        self.assertTrue(answer["download"].endswith("/api/v2/downloads/places.csv"))
        self.assertEqual(answer["total"], 2)
        text, params = connection.ran("data-places:list")[0]
        self.assertEqual((params["category"], params["brand"], params["radius"]), ("gym", "puregym", 1000))
        self.assertIn("p.confidence >= 0.6", text)
        self.assertNotIn("puregym", text)
        self.assertLess(size(answer), data_places.BUDGET)

    def test_round5_tech_dev_a_walk_runs_along_streets_where_the_road_graph_has_one(self):
        # tech-dev r5: "PureGym 540 m, 9 min" from Euston read as a walk; the streets make it longer than the line.
        snaps = [{"key": "", "id": "a", "f": 0.0, "d": 10.0}, {"key": "osm:n1", "id": "c", "f": 1.0, "d": 20.0}]
        links = [{"id": "a", "length_m": 300.0, "ax": 0, "ay": 0, "ex": 300, "ey": 0},
                 {"id": "b", "length_m": 400.0, "ax": 300, "ay": 0, "ex": 300, "ey": 400},
                 {"id": "c", "length_m": 100.0, "ax": 300, "ay": 400, "ex": 400, "ey": 400}]
        answer, connection = run({"near": "uk:lsoa:E01000001", "category": "gym"},
                                 {**ROUTES, "street-walk:snap": snaps, "street-walk:links": links})
        first, second = answer["value"]["items"]
        self.assertEqual((first["line_m"], first["walk_m"], first["walk_min"], first["walk"]),
                         (410, 830, 10, "streets"))
        self.assertNotIn("walk_range", first)
        self.assertEqual(second["walk"], "straight-line")  # not snapped: off the road graph
        self.assertNotIn("m", first)
        self.assertIn("OS Open Roads", answer["licence"])
        _, params = connection.ran("street-walk:links")[0]
        self.assertEqual(params["half"], 980.0 * street_walk.BOX_FACTOR + street_walk.BOX_PAD_M)

    def test_round5_downsizer_closed_places_are_never_listed(self):
        # downsizer r5: Hardwick Surgery, Banbury (NHS ODS branch K84028001 inactive) was offered as the GP.
        for marker, args in (("data-places:list", {"near": "uk:lsoa:E01028444", "category": "doctors"}),):
            routes = {**ROUTES, "data-catalogue:place-categories": [{"category": "doctors", "n": 3}]}
            _, connection = run(args, routes)
            text, _ = connection.ran(marker)[0]
            self.assertIn("place_closed c WHERE c.place_id = p.id", text)
            self.assertIn("'end_date'", text)
            self.assertIn("'was:amenity'", text)
        self.assertIn("place_closed", data_places.ONE_SQL)

    def test_inside_an_area(self):
        _, connection = run({"area": "uk:lad:E09000007", "category": "pub"})
        text, params = connection.ran("data-places:list")[0]
        self.assertEqual(params["area"], "uk:lad:E09000007")
        self.assertNotIn("ST_DWithin", text)

    def test_near_a_point(self):
        _, connection = run({"near": {"lat": 51.58, "lon": -0.02}, "category": "cafe", "radius_m": 300})
        _, params = connection.ran("data-places:list")[0]
        self.assertEqual((params["lat"], params["lon"], params["radius"]), (51.58, -0.02, 300))
        self.assertEqual(connection.ran("data-places:origin"), [])

    def test_a_point_outside_the_served_scope_is_not_found(self):
        with self.assertRaises(DataError) as caught:
            run({"near": {"lat": 53.48, "lon": -2.24}}, served=scope.LONDON)
        self.assertEqual(caught.exception.body["error"], "not-found")

    def test_an_unknown_category_names_the_close_ones(self):
        with self.assertRaises(DataError) as caught:
            run({"near": "uk:lsoa:E01000001", "category": "gyms"})
        self.assertEqual(caught.exception.body["didYouMean"], ["gym"])

    def test_an_everyday_word_reads_its_osm_category(self):
        # Prod has no `gym` key: gyms are OSM's fitness_centre (persona check DA-places, 2026-10-31).
        routes = dict(ROUTES, **{"data-catalogue:place-categories": [{"category": "fitness_centre", "n": 9}]})
        _, connection = run({"near": "uk:lsoa:E01000001", "category": "gym"}, routes=routes)
        self.assertEqual(connection.ran("data-places:list")[0][1]["category"], "fitness_centre")

    def test_religion_is_never_listed(self):
        with self.assertRaises(DataError) as caught:
            run({"near": "uk:lsoa:E01000001", "category": "place_of_worship"})
        self.assertEqual(caught.exception.body["error"], "people")
        _, connection = run({"near": "uk:lsoa:E01000001"})
        self.assertIn("place_of_worship", connection.ran("data-places:list")[0][0])  # excluded in SQL

    def test_a_brand_alone_reads_its_categories_index_and_an_unknown_brand_names_the_close_ones(self):
        brands = [{"brand": "PureGym", "category": "gym", "n": 300}, {"brand": "PureGym", "category": "sports", "n": 2},
                  {"brand": "Pret A Manger", "category": "cafe", "n": 90}]
        routes = {**ROUTES, "data-catalogue:place-brands": brands}
        _, connection = run({"near": "uk:lsoa:E01000001", "brand": "puregym"}, routes=routes)
        text, params = connection.ran("data-places:list")[0]
        self.assertIn("p.category = ANY(%(brand_categories)s::text[])", text)
        self.assertEqual((params["brand_categories"], params["brand"]), (["gym", "sports"], "puregym"))
        with self.assertRaises(DataError) as caught:
            run({"near": "uk:lsoa:E01000001", "brand": "PureGim"}, routes=routes)
        self.assertEqual((caught.exception.code, caught.exception.body["didYouMean"]), ("unknown-field", ["PureGym"]))

    def test_a_whole_region_needs_a_category_or_a_brand(self):
        with self.assertRaises(DataError) as caught:
            run({"area": "uk:rgn:E12000007"})
        self.assertEqual(caught.exception.code, "too-broad")
        _, connection = run({"area": "uk:rgn:E12000007", "category": "pub"})
        self.assertEqual(connection.ran("data-places:list")[0][1]["area"], "uk:region:E12000007")

    def test_an_area_outside_the_served_scope_is_not_found(self):
        with self.assertRaises(DataError) as caught:
            run({"area": "uk:lad:E07000072", "category": "pub"}, served=scope.LONDON)  # Epping Forest
        self.assertEqual((caught.exception.code, caught.exception.body["id"]), ("not-found", "uk:lad:E07000072"))

    def test_one_of_near_or_area(self):
        for args in ({}, {"near": "uk:lsoa:E01000001", "area": "uk:lad:E09000007"}):
            with self.assertRaises(InvalidToolArguments):
                run(args)
        with self.assertRaises(Exception):
            data_places.GetPlacesInput.model_validate({"near": "uk:lsoa:E01000001", "radius_m": 5000})

    def test_an_unknown_origin_is_not_found(self):
        routes = {**ROUTES, "data-places:origin": []}
        with self.assertRaises(DataError) as caught:
            run({"near": "school:999999"}, routes=routes)
        self.assertEqual(caught.exception.body, {"error": "not-found", "id": "school:999999",
                                                      "hint": "search_places(q) finds a place, school or area by name"})

    def test_pages_and_next(self):
        rows = [{**PLACES[0], "total": 25}]
        answer, connection = run({"near": "uk:lsoa:E01000001", "page": 2, "page_size": 5},
                                 routes={**ROUTES, "data-places:list": rows})
        _, params = connection.ran("data-places:list")[0]
        self.assertEqual((params["limit"], params["offset"]), (5, 5))
        self.assertEqual(answer["next"], {"page": 3})

    def test_get_place_serves_one_place(self):
        row = {key: value for key, value in PLACES[0].items() if key not in ("m", "total")}
        connection = FakeConnection({"data-places:one": [{**row, "lat": 51.58, "lon": -0.02}]})
        item = data_places.get_place(context(connection).reader, "place:osm:n1")
        self.assertEqual((item["id"], item["lsoa"]["name"]), ("place:osm:n1", "Somers Town · NW1"))
        self.assertNotIn("m", item)
        self.assertNotIn("lat", item)
        with self.assertRaises(DataError):
            data_places.get_place(context(FakeConnection()).reader, "place:osm:n404")

    def test_a_place_outside_the_served_coverage_is_not_found(self):
        row = {key: value for key, value in PLACES[0].items() if key not in ("m", "total")}
        connection = FakeConnection({"data-places:one": [{**row, "lat": 50.82, "lon": -0.14}]})  # Brighton
        with mock.patch.object(scope, "current", return_value=scope.LONDON), self.assertRaises(DataError) as caught:
            data_places.get_place(context(connection).reader, "place:osm:n1")
        self.assertEqual(caught.exception.code, "not-found")

    def test_the_list_runs_read_only_under_the_statement_timeout(self):
        _, connection = run({"near": "uk:lsoa:E01000001", "category": "gym"})
        # The category check reads describe_data's cached list on its own connection first.
        texts = [text for text, _ in connection.statements if not text.startswith("-- data-catalogue:")]
        self.assertEqual(texts[:2], ["SET TRANSACTION READ ONLY", "SET LOCAL statement_timeout = 8000"])


if __name__ == "__main__":
    unittest.main()
