"""Street trees as a criterion: the site's Street trees chip and agents read the same trees per hectare."""
import unittest
from unittest import mock

from area_api import home_search, repository, scope
from area_api.home_search import FindAreasInput


class Connection:
    def __init__(self):
        self.sql = []

    def execute(self, sql, params=()):
        self.sql.append(sql)
        if "evidence:range-metric" in sql:
            return []
        if "evidence:range-street-trees" in sql:
            return [{"geography_id": "uk:lsoa:E01000001", "name": "City 001A", "raw_value": 9.9,
                     "carrier_geography_id": "uk:lsoa:E01000001", "quality": "observed",
                     "source_release_id": "src-gla-trees", "percentile": 72}]
        return []


class StreetTreeRangeTest(unittest.TestCase):
    def test_the_chips_layer_reads_trees_per_hectare(self):
        rows = repository.range_rows(Connection(), [{"layer": "green-streets"}], scope.ENGLAND)
        self.assertEqual([(row["factor_id"], row["raw_value"], row["percentile"], row["unit"]) for row in rows],
                         [("range:green-streets", 9.9, 72, "trees per hectare")])

    def test_an_area_with_no_tree_data_is_left_out_not_counted_as_zero(self):
        self.assertIn("trees_per_hectare IS NOT NULL", repository.STREET_TREES_SQL)

    def test_find_areas_accepts_the_layer(self):
        context = mock.MagicMock()
        context.reader.list_metrics.return_value = {"metrics": []}
        args = FindAreasInput(max_budget=600_000, ranges=[{"layer": "green-streets", "min": 50}])
        home_search._validate_find_references(context, args)
