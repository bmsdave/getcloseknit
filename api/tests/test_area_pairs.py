"""area_pairs.py: the "<area> vs <area>" pairs, cut to the served scope, with names as people say them."""
import contextlib
import unittest

from area_api import area_pairs
from area_api.scope import ENGLAND, LONDON

ROWS = [
    {"a": "uk:lad:E06000023", "a_name": "Bristol, City of", "b": "uk:lad:E06000025", "b_name": "South Gloucestershire",
     "region_id": "uk:region:E12000009", "across_water": False},
    {"a": "uk:lad:E09000012", "a_name": "Hackney", "b": "uk:lad:E09000019", "b_name": "Islington",
     "region_id": "uk:region:E12000007", "across_water": False},
    {"a": "uk:lad:E09000022", "a_name": "Lambeth", "b": "uk:lad:E09000033", "b_name": "Westminster",
     "region_id": "uk:region:E12000007", "across_water": True},
]


class FakeConnection:
    def __init__(self, rows, fail=False):
        self.rows, self.fail, self.queries = rows, fail, 0

    def execute(self, sql, *args):
        self.queries += 1
        if self.fail:
            raise RuntimeError('relation "area_neighbour" does not exist')
        assert sql.startswith("-- area-pairs:neighbours")
        return iter(self.rows)


def connector(connection):
    @contextlib.contextmanager
    def connect():
        yield connection
    return connect


class AreaPairsTest(unittest.TestCase):
    def setUp(self):
        area_pairs.clear_cache()

    def tearDown(self):
        area_pairs.clear_cache()

    def test_england_lists_every_pair_with_plain_names(self):
        body = area_pairs.area_pairs(connector(FakeConnection(ROWS)), ENGLAND)
        self.assertEqual(body["schemaVersion"], "area-pairs.v1")
        self.assertEqual(len(body["pairs"]), 3)
        bristol = body["pairs"][0]
        self.assertEqual(bristol["a"], {"id": "uk:lad:E06000023", "name": "Bristol"})
        self.assertEqual(bristol["region"], {"code": "E12000009", "name": "South West"})
        self.assertTrue(body["pairs"][2]["acrossWater"])

    def test_london_scope_keeps_londons_pairs_only(self):
        body = area_pairs.area_pairs(connector(FakeConnection(ROWS)), LONDON)
        self.assertEqual([(pair["a"]["name"], pair["b"]["name"]) for pair in body["pairs"]],
                         [("Hackney", "Islington"), ("Lambeth", "Westminster")])

    def test_rows_are_read_once_then_kept(self):
        connection = FakeConnection(ROWS)
        area_pairs.area_pairs(connector(connection), ENGLAND)
        area_pairs.area_pairs(connector(connection), LONDON)
        self.assertEqual(connection.queries, 1)

    def test_no_table_is_no_pairs_and_is_asked_again(self):
        connection = FakeConnection([], fail=True)
        self.assertEqual(area_pairs.area_pairs(connector(connection), ENGLAND)["pairs"], [])
        area_pairs.area_pairs(connector(connection), ENGLAND)
        self.assertEqual(connection.queries, 2)


if __name__ == "__main__":
    unittest.main()
