"""Typed ids of the data API (docs/architecture/mcp-data-api.md §3): every form, bare codes, old aliases, errors, names."""
import os
import unittest
from unittest import mock

from area_api import data_ids
from area_api.data_envelope import DataError

from data_api_fixture import LAD, LSOA, Reader


class ParseTest(unittest.TestCase):
    def test_every_public_form(self):
        cases = {
            "uk:rgn:E12000007": ("rgn", "uk:region:E12000007", "uk:rgn:E12000007"),
            "uk:lad:E09000031": ("lad", "uk:lad:E09000031", "uk:lad:E09000031"),
            "uk:msoa:E02000910": ("msoa", "uk:msoa:E02000910", "uk:msoa:E02000910"),
            "uk:lsoa:E01004394": ("lsoa", "uk:lsoa:E01004394", "uk:lsoa:E01004394"),
            "sector:e17-4": ("sector", "e17-4", "sector:e17-4"),
            "pc:E17 4PP": ("pc", "E17 4PP", "pc:E17 4PP"),
            "uprn:100021234567": ("uprn", "100021234567", "uprn:100021234567"),
            "school:102345": ("school", "102345", "school:102345"),
            "place:osm:n123": ("place", "osm:n123", "place:osm:n123"),
        }
        for text, (kind, key, public) in cases.items():
            ref = data_ids.parse(text)
            self.assertEqual((ref.kind, ref.key, ref.public_id, ref.read_as), (kind, key, public, None), text)

    def test_stored_and_old_forms_read_as_the_public_ones(self):
        self.assertEqual(data_ids.parse("uk:region:E12000007").public_id, "uk:rgn:E12000007")
        self.assertEqual(data_ids.parse("uk:borough:E09000031").public_id, "uk:lad:E09000031")
        self.assertEqual(data_ids.parse("uk:school:102345").public_id, "school:102345")
        self.assertEqual(data_ids.parse("place:osm-n123").public_id, "place:osm:n123")
        self.assertEqual(data_ids.parse("pc:e174pp").public_id, "pc:E17 4PP")
        self.assertEqual(data_ids.parse("sector:E17 4").public_id, "sector:e17-4")

    def test_bare_codes_say_what_they_were_read_as(self):
        for text, public in {"E01004394": "uk:lsoa:E01004394", "E02000910": "uk:msoa:E02000910",
                             "E09000031": "uk:lad:E09000031", "E06000001": "uk:lad:E06000001",
                             "E12000007": "uk:rgn:E12000007", "102345": "school:102345", "e17 4pp": "pc:E17 4PP"}.items():
            ref = data_ids.parse(text)
            self.assertEqual(ref.public_id, public, text)
            self.assertIn(public, ref.read_as)

    def test_anything_else_is_bad_id_with_the_grammar(self):
        for text in ("", "uk:lsoa:E02000910", "uk:lad:E01000001", "uk:rgn:E09000001", "sector:hello", "uprn:12a",
                     "school:12", "place:", "Walthamstow", "x" * 81, None, 42):
            with self.assertRaises(DataError, msg=repr(text)) as raised:
                data_ids.parse(text)
            self.assertEqual(raised.exception.body["error"], "bad-id")
            self.assertIn("uk:lsoa:", raised.exception.body["hint"])

    def test_not_found_names_how_to_find_it(self):
        error = data_ids.not_found(data_ids.parse("school:999999"))
        self.assertEqual(error.body, {"error": "not-found", "id": "school:999999",
                                      "hint": "search_places(q) finds a school by name"})
        self.assertEqual(error.status, 404)


class NamesTest(unittest.TestCase):
    def test_one_query_per_kind_and_unknown_left_out(self):
        reader = Reader(answers={
            "data-ids:school-names": [{"urn": "900001", "name": "Fixture Primary School"}],
            "data-ids:postcode": [{"postcode": "NW1 0AA", "lsoa_code": "E01000900"}],
            "data-ids:place-names": [{"id": "osm:n1", "name": None, "category": "cafe", "brand": None,
                                      "lsoa_id": LSOA}],
        })
        refs = [data_ids.parse(text) for text in (LSOA, LAD, "uk:lsoa:E01009999", "school:900001", "school:900002",
                                                  "pc:NW1 0AA", "place:osm:n1", "uk:rgn:E12000007", "uprn:100000000002",
                                                  "uprn:1")]
        found = data_ids.names(refs, reader)
        self.assertEqual({key: value.name for key, value in found.items()}, {
            LSOA: "Camden 001A", LAD: "Camden", "school:900001": "Fixture Primary School",
            "pc:NW1 0AA": "NW1 0AA · Camden 001A", "place:osm:n1": "cafe", "uk:rgn:E12000007": "London",
            "uprn:100000000002": "1 Fixture Street, NW1 0AA"})
        self.assertEqual(found["pc:NW1 0AA"].area_id, LSOA)
        self.assertEqual(found["place:osm:n1"].area_id, LSOA)
        self.assertEqual(found["uprn:100000000002"].extra["addressId"], "uk:addr:00000000000a")
        self.assertEqual(sorted(reader.connection.seen), ["data-ids:place-names", "data-ids:postcode",
                                                          "data-ids:school-names"])

    def test_sectors_come_from_the_table_with_their_label(self):
        reader = Reader(answers={"data-ids:sector-names": lambda params: [
            {"code": code, "name": "Walthamstow"} for code in params[0] if code == "E17 4"]})
        found = data_ids.names([data_ids.parse("sector:e17-4"), data_ids.parse("sector:zz9-9")], reader)
        self.assertEqual({key: value.name for key, value in found.items()}, {"sector:e17-4": "E17 4 · Walthamstow"})

    def test_schools_and_sectors_outside_the_served_scope_are_left_out(self):
        """FLAGS.md CLOSE_KNIT_ENGLAND off: London's schools and sectors only, as /schools/{urn} and /sectors/{slug}."""
        refs = [data_ids.parse("school:900001"), data_ids.parse("sector:e17-4")]
        for flag, london in (("0", True), ("1", False)):
            reader = Reader()
            seen = {}
            reader.connection.execute = lambda sql, params=(): seen.update({sql.split("\n", 1)[0]: sql}) or []
            with mock.patch.dict(os.environ, {"CLOSE_KNIT_ENGLAND": flag}):
                self.assertEqual(data_ids.names(refs, reader), {})
            self.assertEqual("s.region_code IN ('E12000007')" in seen["-- data-ids:school-names"], london, flag)
            self.assertEqual("region_id IN ('uk:region:E12000007')" in seen["-- data-ids:sector-names"], london, flag)
            self.assertNotIn("/*scope", seen["-- data-ids:sector-names"])


if __name__ == "__main__":
    unittest.main()
