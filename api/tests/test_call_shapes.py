"""Call shapes assistants get wrong (persona runs) are read as the documented ones and said in caveats."""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

import anyio

from area_api import call_shapes, data_query, home_search, mcp_server, tools
from area_api.toolspec import ToolContext, ToolSpec

PIN = {"label": "Office", "latitude": 51.5176, "longitude": -0.0864}


def normalised(name, arguments):
    return call_shapes.normalise(name, arguments)


def validates(name, arguments):
    return tools.TOOLS[name].input_model.model_validate(arguments)


class FindAreasShapeTests(unittest.TestCase):
    def test_a_priority_sent_as_id_reads_as_factor(self):
        args, notes = normalised("find_areas", {"max_budget": 1, "priorities": [{"id": "noise", "importance": 3},
                                                                               {"factor": "crime", "importance": 3}]})
        self.assertEqual(args["priorities"], [{"factor": "noise", "importance": 3}, {"factor": "crime", "importance": 3}])
        self.assertEqual(notes, ["priorities[0].id read as factor."])
        validates("find_areas", args)

    def test_a_priority_with_id_and_factor_is_left_to_validation(self):
        args, notes = normalised("find_areas", {"max_budget": 1, "priorities": [{"id": "x", "factor": "crime",
                                                                               "importance": 3}]})
        self.assertEqual(notes, [])
        with self.assertRaises(tools.InvalidToolArguments):
            tools.call_tool("find_areas", ToolContext(reader=None), args)

    def test_more_boroughs_than_the_cap_are_capped_and_named(self):
        boroughs = ["Redbridge", "Waltham Forest", "Havering", "Newham", "Barking and Dagenham"]
        args, notes = normalised("find_areas", {"max_budget": 1, "boroughs": boroughs,
                                                "near_stations": [{"station_id": "osm:n1"}]})
        self.assertEqual(args["near_stations"], [{"station_id": "osm:n1"}])
        self.assertEqual(args["boroughs"], ["Redbridge", "Waltham Forest"])
        self.assertEqual(len(notes), 1)
        self.assertIn("at most 3 stations and local authorities together", notes[0])
        self.assertIn("left out Havering, Newham, Barking and Dagenham", notes[0])
        validates("find_areas", {**args, "priorities": [{"factor": "crime", "importance": 3}]})

    def test_more_stations_than_the_cap_drop_every_borough(self):
        args, notes = normalised("find_areas", {"max_budget": 1, "boroughs": ["Camden"], "near_stations": [
            {"station_id": f"osm:n{n}"} for n in range(4)]})
        self.assertEqual([s["station_id"] for s in args["near_stations"]], ["osm:n0", "osm:n1", "osm:n2"])
        self.assertEqual(args["boroughs"], [])
        self.assertIn("left out osm:n3, Camden", notes[0])

    def test_within_the_cap_nothing_changes(self):
        arguments = {"max_budget": 1, "boroughs": ["Camden", "Islington"], "near_stations": [{"station_id": "osm:n1"}]}
        self.assertEqual(normalised("find_areas", arguments), (arguments, []))

    def test_a_place_sent_with_name_lat_lng_reads_as_label_latitude_longitude(self):
        args, notes = normalised("find_areas", {"max_budget": 1, "places": [
            {"name": "London Aquatics Centre", "lat": 51.54, "lng": -0.011, "mode": "car"}]})
        self.assertEqual(args["places"], [{"label": "London Aquatics Centre", "latitude": 51.54, "longitude": -0.011,
                                           "mode": "car"}])
        self.assertEqual(notes, ["places[0].name read as label; places[0].lat read as latitude; "
                                 "places[0].lng read as longitude."])
        validates("find_areas", args)

    def test_a_place_with_no_label_is_named_from_what_it_is(self):
        args, notes = normalised("find_areas", {"max_budget": 1, "places": [
            {"category": "park", "mode": "walk"}, {"category": "supermarket", "brand": "Waitrose"},
            {"top_school": 20, "school_phase": "primary"}, {"latitude": 51.5, "longitude": -0.1}]})
        self.assertEqual([place["label"] for place in args["places"]],
                         ["Any park", "Waitrose supermarket", "Top 20 primary school", "Place 4"])
        self.assertEqual(notes, ["places[0] had no label: named 'Any park'.",
                                 "places[1] had no label: named 'Waitrose supermarket'.",
                                 "places[2] had no label: named 'Top 20 primary school'.",
                                 "places[3] had no label: named 'Place 4'."])
        validates("find_areas", args)

    def test_max_changes_is_left_out_and_said_why(self):
        args, notes = normalised("find_areas", {"max_budget": 1, "places": [{**PIN, "max_changes": 0,
                                                                            "max_minutes": 45, "must": True}]})
        self.assertNotIn("max_changes", args["places"][0])
        self.assertEqual(len(notes), 1)
        self.assertIn("places[0].max_changes (0) was not applied", notes[0])
        self.assertIn("get_commute", notes[0])
        validates("find_areas", args)

    def test_a_place_id_beside_its_point_is_left_out_and_said(self):
        args, notes = normalised("get_commute", {"area_id": "uk:lsoa:E01004063", "places": [
            {"id": "p1", "name": "Office", "lat": 51.5, "lng": -0.1}]})
        self.assertEqual(args["places"], [{"label": "Office", "latitude": 51.5, "longitude": -0.1}])
        self.assertIn("places[0].id ('p1') was not used: a place is found by its latitude/longitude, category or "
                      "school.", notes)
        validates("get_commute", args)


class QueryShapeTests(unittest.TestCase):
    def test_sort_as_a_one_item_list_reads_as_the_object(self):
        args, notes = normalised("query", {"sort": [{"metric": "crime", "dir": "desc"}]})
        self.assertEqual(args["sort"], {"metric": "crime", "dir": "desc"})
        self.assertEqual(notes, ["sort takes one object: [{metric, dir}] read as {metric, dir}."])
        data_query.QueryInput.model_validate(args)

    def test_sort_as_a_longer_list_sorts_by_the_first_and_names_the_rest(self):
        args, notes = normalised("query", {"sort": [{"metric": "crime"}, {"metric": "noise", "dir": "asc"}]})
        self.assertEqual(args["sort"], {"metric": "crime"})
        self.assertEqual(notes, ["sort takes one object: sorted by its first entry; not applied: "
                                 "{'metric': 'noise', 'dir': 'asc'} (a query sorts by one key; "
                                 "sort {standing: [metrics]} ranks on several)."])

    def test_sort_as_a_metric_id_and_order_as_dir(self):
        self.assertEqual(normalised("query", {"sort": "crime"})[0]["sort"], {"metric": "crime"})
        args, notes = normalised("query", {"sort": {"metric": "crime", "order": "asc"}})
        self.assertEqual(args["sort"], {"metric": "crime", "dir": "asc"})
        self.assertEqual(notes, ["sort.order read as dir."])

    # Seen in prod: agents send level names, a text for fields, one filter object and comparison operators.
    def test_level_names_read_as_the_level_ids(self):
        for sent, read in (("region", "rgn"), ("LSOA", "lsoa"), ("local_authority", "lad"), ("boroughs", "borough")):
            args, notes = normalised("query", {"level": sent})
            self.assertEqual(args["level"], read, sent)
            self.assertEqual(notes, [f"level {sent!r} read as {read!r}."])
            data_query.QueryInput.model_validate(args)
        self.assertEqual(normalised("query", {"level": "ward"}), ({"level": "ward"}, []))

    def test_fields_as_one_text_and_metrics_read_as_the_list(self):
        args, notes = normalised("query", {"fields": "crime, noise"})
        self.assertEqual((args["fields"], notes), (["crime", "noise"], ["fields takes a list: read as ['crime', 'noise']."]))
        args, notes = normalised("query", {"metrics": ["crime"]})
        self.assertEqual((args, notes), ({"fields": ["crime"]}, ["metrics read as fields."]))
        data_query.QueryInput.model_validate(args)

    def test_order_by_reads_as_sort(self):
        args, notes = normalised("query", {"order_by": "crime"})
        self.assertEqual(args, {"sort": {"metric": "crime"}})
        self.assertEqual(notes, ["order_by read as sort.", "sort takes an object: 'crime' read as {metric: 'crime'}."])

    def test_a_long_direction_reads_as_dir(self):
        args, notes = normalised("query", {"sort": {"metric": "crime", "dir": "descending"}})
        self.assertEqual((args["sort"], notes), ({"metric": "crime", "dir": "desc"}, ["sort.dir 'descending' read as 'desc'."]))
        args, _ = normalised("query", {"sort": {"metric": "crime", "order": "Ascending"}})
        self.assertEqual(args["sort"], {"metric": "crime", "dir": "asc"})

    def test_filters_as_one_object_and_comparisons_read_as_min_max(self):
        args, notes = normalised("query", {"filters": {"metric": "crime", "max": 5}})
        self.assertEqual((args["filters"], notes), ([{"metric": "crime", "max": 5}], ["filters takes a list: the object read as [it]."]))
        args, notes = normalised("query", {"filters": [{"metric": "crime", "op": "<=", "value": 5},
                                                       {"metric": "noise", "gt": 2, "lte": 9}]})
        self.assertEqual(args["filters"], [{"metric": "crime", "max": 5}, {"metric": "noise", "min": 2, "max": 9}])
        self.assertEqual(notes, ["filters[0] {op: '<=', value} read as max (min and max include the bound).",
                                 "filters[1] gt read as min, lte read as max (min and max include the bound)."])
        data_query.QueryInput.model_validate(args)

    def test_a_comparison_with_two_readings_is_left_to_validation(self):
        sent = {"filters": [{"metric": "crime", "op": "=", "value": 5}, {"metric": "noise", "lt": 3, "max": 4}]}
        self.assertEqual(normalised("query", sent), (sent, []))

    def test_limit_reads_as_page_size(self):
        args, notes = normalised("query", {"kind": "school", "limit": 5})
        self.assertEqual(args, {"kind": "school", "page_size": 5})
        self.assertEqual(notes, ["limit read as page_size."])
        data_query.QueryInput.model_validate(args)

    def test_the_notes_reach_the_answers_caveats(self):
        spec = tools.TOOLS["query"]
        stub = ToolSpec("query", spec.description, spec.input_model,
                        lambda context, args: {"value": {"pageSize": args.page_size, "sort": args.sort},
                                               "caveats": ["own"]}, spec.schema_version)
        with mock.patch.dict(tools.TOOLS, {"query": stub}):
            answer = tools.call_tool("query", ToolContext(reader=None),
                                     {"sort": [{"metric": "crime"}], "limit": 5})
        self.assertEqual(answer["value"], {"pageSize": 5, "sort": {"metric": "crime"}})
        self.assertEqual(answer["caveats"], ["own", "sort takes one object: [{metric}] read as {metric}.",
                                             "limit read as page_size."])


class OtherShapeTests(unittest.TestCase):
    def test_must_haves_as_a_list_is_joined(self):
        args, notes = normalised("build_watch_spec", {"name": "E4", "area_ids": ["uk:lsoa:E01000001"], "max_price": 1,
                                                      "must_haves": ["garden", "2 bathrooms"]})
        self.assertEqual(args["must_haves"], "garden; 2 bathrooms")
        self.assertEqual(notes, ["must_haves takes one text: the list was joined with '; '."])
        home_search.WatchSpecInput.model_validate(args)

    def test_get_ids_as_one_string(self):
        args, notes = normalised("get", {"ids": "uk:lsoa:E01000001"})
        self.assertEqual(args, {"ids": ["uk:lsoa:E01000001"]})
        self.assertEqual(notes, ["ids takes a list: 'uk:lsoa:E01000001' read as ['uk:lsoa:E01000001']."])

    def test_the_callers_arguments_are_not_changed(self):
        arguments = {"max_budget": 1, "priorities": [{"id": "crime", "importance": 3}]}
        normalised("find_areas", arguments)
        self.assertEqual(arguments["priorities"], [{"id": "crime", "importance": 3}])

    def test_other_tools_pass_through(self):
        arguments = {"q": "x", "limit": 3}
        self.assertEqual(normalised("search_areas", arguments), (arguments, []))


@mock.patch.dict(os.environ, {"CLOSE_KNIT_MCP_DATA": "1"})
class McpShapeTests(unittest.TestCase):
    """The same shapes through the MCP server: read before its own argument check, said in the answer."""

    def call(self, name, arguments):
        calls = []

        def spy(tool, context, args, seen=None):
            calls.append(dict(args))
            return {"caveats": ["own"]}

        server = mcp_server.build_server(lambda: ToolContext(reader=SimpleNamespace()))
        with mock.patch.object(mcp_server, "call_tool", side_effect=spy):
            result = anyio.run(server.call_tool, name, arguments)
        self.assertEqual(len(calls), 1, f"{name} never reached call_tool: {result}")
        caveats = result.structured_content["caveats"]
        self.assertEqual(caveats[0], "own")
        return calls[0], caveats[1:]

    def test_query_sort_list_and_limit(self):
        args, notes = self.call("query", {"sort": [{"metric": "crime"}], "limit": 5})
        self.assertEqual(args["sort"], {"metric": "crime"})
        self.assertEqual(args["page_size"], 5)
        self.assertNotIn("limit", args)
        self.assertEqual(notes, ["sort takes one object: [{metric}] read as {metric}.", "limit read as page_size."])

    def test_get_ids_as_one_string(self):
        args, notes = self.call("get", {"ids": "uk:lad:E09000019"})
        self.assertEqual(args["ids"], ["uk:lad:E09000019"])
        self.assertEqual(len(notes), 1)

    def test_watch_spec_must_haves_list(self):
        args, notes = self.call("build_watch_spec", {"name": "E4", "area_ids": ["uk:lsoa:E01000001"],
                                                     "max_price": 1, "must_haves": ["garden", "2 bathrooms"]})
        self.assertEqual(args["must_haves"], "garden; 2 bathrooms")
        self.assertEqual(len(notes), 1)

    def test_find_areas_priority_ids_and_too_many_boroughs(self):
        args, notes = self.call("find_areas", {
            "max_budget": 500000, "priorities": [{"id": "crime", "importance": 3}],
            "boroughs": ["Camden", "Islington", "Hackney", "Haringey"]})
        self.assertEqual(args["priorities"][0].factor, "crime")
        self.assertEqual(args["boroughs"], ["Camden", "Islington", "Hackney"])
        self.assertEqual(notes[0], "priorities[0].id read as factor.")
        self.assertIn("left out Haringey", notes[1])

    def test_commute_places_with_name_lat_lng_and_max_changes(self):
        args, notes = self.call("get_commute", {"area_id": "uk:lsoa:E01000001", "places": [
            {"name": "Office", "lat": 51.5176, "lng": -0.0864, "max_changes": 1}]})
        place = args["places"][0]
        self.assertEqual((place.label, place.latitude, place.longitude), ("Office", 51.5176, -0.0864))
        self.assertEqual(len(notes), 2)

    def test_an_unknown_key_reaches_call_tool_instead_of_being_dropped(self):
        args, _ = self.call("query", {"kind": "area", "colour": "red"})
        self.assertEqual(args.get("colour"), "red")

    def test_the_notes_reach_the_mcp_answer(self):
        server = mcp_server.build_server(lambda: ToolContext(reader=SimpleNamespace()))
        spec = tools.TOOLS["query"]
        stub = ToolSpec("query", spec.description, spec.input_model,
                        lambda context, args: {"value": {"pageSize": args.page_size}, "caveats": ["own"]},
                        spec.schema_version)
        with mock.patch.dict(tools.TOOLS, {"query": stub}):
            result = anyio.run(server.call_tool, "query", {"limit": 5})
        self.assertIn("limit read as page_size.", result.structured_content["caveats"])
        self.assertEqual(result.structured_content["value"], {"pageSize": 5})


if __name__ == "__main__":
    unittest.main()
