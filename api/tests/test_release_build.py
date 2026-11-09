"""release_build's tier 0 stores My match's nearest places, so a fresh API worker never runs them cold (B2, A4)."""
import unittest
from unittest import mock

from area_api import personal_places, release_build, release_store


class DerivedTasksTests(unittest.TestCase):
    def labels(self):
        reader = mock.Mock()
        reader.list_metrics.return_value = {"metrics": []}
        return {label: (tier, build) for tier, label, build in release_build.derived(reader)}

    def test_every_kind_of_place_and_school_rule_is_built_in_tier_0(self):
        tasks = self.labels()
        expected = ["place area points"] + [f"nearest {category}" for category in personal_places.CATEGORY_KINDS]
        expected += ["nearest park", "nearest step_free_station"]
        expected += [f"nearest top-{top} {phase} school" for phase in ("secondary", "primary") for top in (10, 20, 50, 100)]
        for label in expected:
            with self.subTest(label=label):
                self.assertIn(label, tasks)
                self.assertEqual(tasks[label][0], 0)

    def test_a_built_nearest_place_is_read_by_a_fresh_worker(self):
        self.addCleanup(release_store.use_memory())
        self.addCleanup(personal_places.clear_cache)
        reads = []

        class Connection:
            def execute(self, sql, params=()):
                marker = sql.split("\n", 1)[0]
                reads.append(marker)
                if marker == "-- evidence:place-area-points":
                    return [{"geography_id": "a", "name": "A", "lon": -0.1, "lat": 51.5, "station_walk": None}]
                return [{"id": "g", "lon": -0.1, "lat": 51.5}]

        target = {"kind": "category", "category": "gym"}
        built = personal_places._nearest(Connection(), "rel-1", target)
        personal_places.clear_cache()  # another worker: its memory is empty, the store is not
        self.assertEqual(personal_places._nearest(Connection(), "rel-1", target), built)
        self.assertEqual(reads.count("-- evidence:place-amenity-points"), 1)
        self.assertIn(("rel-1", "place-nearest-v4"), [(release, kind) for release, kind, _ in release_store.store.kinds()])


if __name__ == "__main__":
    unittest.main()
