"""Walking, cycling and driving minutes for the reach matrix, from OSRM (docs/reach-map.md section 11): each mode's
correction, and the packed layout the loader reads."""
import sys
import unittest
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEPLOY / "routing"))
import reach_street as rs  # noqa: E402

ORDER = ["uk:lsoa:E01000001", "uk:lsoa:E01000002"]
POINTS = {"uk:lsoa:E01000001": (51.5, -0.1), "uk:lsoa:E01000002": (51.6, -0.2)}
BOROUGHS = {"uk:lsoa:E01000001": "E09000001", "uk:lsoa:E01000002": "E09000002"}


class Corrections(unittest.TestCase):
    def test_walking_is_read_at_our_walking_speed(self):
        self.assertAlmostEqual(rs.walk_minutes(4800), 80 * 5 / 4.8)

    def test_cycling_divides_by_the_observed_ratio(self):
        self.assertAlmostEqual(rs.cycle_minutes(1370 * 60 / 100), 10.0)

    def test_driving_slows_both_ends_to_the_borough(self):
        minutes = rs.car_minutes(1200, 20000, 20.0, 20.0, 1.0)
        self.assertGreater(minutes, 20.0)

    def test_driving_adds_the_delay_free_flow_leaves_out(self):
        # 15 random car routes against Google 2026-11-09 (docs/reach-map.md 15.5): x1.2 chosen on every leave-one-out fold.
        self.assertAlmostEqual(rs.car_minutes(600, 10000, None, None, 1.0), 10 * rs.CAR_DELAY_FACTOR)
        self.assertEqual(rs.CAR_DELAY_FACTOR, 1.2)

    def test_a_district_drives_at_its_countys_speed_then_its_regions(self):
        # DfT's CGN0503d lists two-tier counties (E10), not their districts (E07): 169 of 296 LADs had no speed and
        # drove both ends at free flow. Renamed codes read their old one; the Isles of Scilly read the region.
        mph = {"E10000001": 30.0, "E08000019": 20.6, "E12000001": 25.0, "E06000001": 28.0}
        counties = {"E07000001": "E10000001", "E06000001": "E06000001"}
        self.assertEqual(rs.speed_area("E06000001", "E12000001", counties, mph), "E06000001")
        self.assertEqual(rs.speed_area("E07000001", "E12000001", counties, mph), "E10000001")
        self.assertEqual(rs.speed_area("E08000039", "E12000003", counties, mph), "E08000019")
        self.assertEqual(rs.speed_area("E06000053", "E12000001", counties, mph), "E12000001")
        self.assertIsNone(rs.speed_area("E06000053", "E12000009", counties, mph))

    def test_a_missing_route_is_none(self):
        self.assertIsNone(rs.convert("walk", None, None, None, None, rs.Speeds({}, 1.0)))


class Pack(unittest.TestCase):
    def fetch(self, profile, sources, destinations):
        # 600 s from each source to each other destination, 0 to itself.
        return ([[0 if s == d else 600 for d in destinations] for s in sources],
                [[0 if s == d else 3000 for d in destinations] for s in sources])

    def test_every_percentile_holds_the_one_time_in_published_layout(self):
        data = rs.mode_bytes("walk", ORDER, POINTS, BOROUGHS, rs.Speeds({}, 1.0), self.fetch, batch=1)
        n = len(ORDER)
        self.assertEqual(len(data), n * 3 * n)
        self.assertEqual(data[0:n], data[n:2 * n])
        self.assertEqual(data[n:2 * n], data[2 * n:3 * n])
        self.assertEqual(data[0], 0)
        self.assertEqual(data[1], 10)  # 10.4: 600 s on foot at 5 km/h, read at 4.8

    def test_over_two_hours_reads_as_over_the_cap(self):
        def slow(profile, sources, destinations):
            return ([[0 if s == d else 7300 for d in destinations] for s in sources],
                    [[0 if s == d else 3000 for d in destinations] for s in sources])
        self.assertEqual(rs.mode_bytes("walk", ORDER, POINTS, BOROUGHS, rs.Speeds({}, 1.0), slow, batch=2)[1], 255)

    def test_no_route_reads_as_over_the_cap(self):
        def none(profile, sources, destinations):
            return ([[0 if s == d else None for d in destinations] for s in sources],
                    [[0 if s == d else None for d in destinations] for s in sources])
        self.assertEqual(rs.mode_bytes("car", ORDER, POINTS, BOROUGHS, rs.Speeds({}, 1.0), none, batch=2)[1], 255)


if __name__ == "__main__":
    unittest.main()
