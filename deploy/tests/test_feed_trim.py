"""feed_trim keeps what a London journey can use from a national feed (docs/reach-map.md), and never what TfL's own
timetables already carry. Each rule has one failing case."""
import csv
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEPLOY / "routing"))
import feed_trim as ft  # noqa: E402

LONDON_STOP = ["490000001A", "Bank", "51.51", "-0.09"]
LONDON_STOP_2 = ["490000002B", "Oval", "51.48", "-0.11"]
SURREY_STOP = ["4000000001", "Epsom", "51.33", "-0.27"]
LEEDS_STOP = ["4500000001", "Leeds", "53.79", "-1.54"]
YORK_STOP = ["3200000001", "York", "53.95", "-1.08"]

STOPS = [LONDON_STOP, LONDON_STOP_2, SURREY_STOP, LEEDS_STOP, YORK_STOP]
ROUTES = [["bus", "a", "3"], ["coach", "a", "200"], ["tube", "a", "1"], ["swap", "r", "3"], ["boat", "a", "4"],
          ["train", "a", "2"], ["tram", "a", "0"]]
TRIPS = {
    "tfl-only": ("bus", [LONDON_STOP, LONDON_STOP_2]),
    "border-bus": ("bus", [LONDON_STOP, SURREY_STOP]),
    "far-bus": ("bus", [LEEDS_STOP, YORK_STOP]),
    "coach": ("coach", [LONDON_STOP, LEEDS_STOP]),
    "tube": ("tube", [LONDON_STOP, SURREY_STOP]),
    "replacement": ("swap", [LONDON_STOP, SURREY_STOP]),
    "ferry": ("boat", [LONDON_STOP, LONDON_STOP_2]),
    "train": ("train", [LEEDS_STOP, YORK_STOP]),
    "tram": ("tram", [LEEDS_STOP, YORK_STOP]),
    "late": ("bus", [LEEDS_STOP, YORK_STOP]),  # BODS has trips at 121:46:00, which R5 refuses with the whole feed
}
LEEDS_BOX = (53.5, 54.0, -1.8, -1.0)


def rows_csv(header: list[str], rows: list[list[str]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue()


def build(path: Path) -> None:
    """A feed with one trip per rule; the trips are shuffled apart in stop_times by design of the two passes."""
    times = [[trip, *(["121:46:00"] * 2 if trip == "late" else ["08:00:00"] * 2), stop[0], str(sequence)]
             for sequence in (1, 2) for trip, (_, stops) in TRIPS.items() for stop in [stops[sequence - 1]]]
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("agency.txt", rows_csv(["agency_id", "agency_name"], [["a", "Ops"], ["r", "Replacement Service"],
                                                                               ["unused", "Nobody"]]))
        archive.writestr("stops.txt", rows_csv(["stop_id", "stop_name", "stop_lat", "stop_lon"], STOPS))
        archive.writestr("routes.txt", rows_csv(["route_id", "agency_id", "route_type"], ROUTES))
        archive.writestr("trips.txt", rows_csv(["route_id", "service_id", "trip_id", "shape_id"],
                                               [[route, "s", trip, "shape"] for trip, (route, _) in TRIPS.items()]))
        archive.writestr("stop_times.txt", rows_csv(
            ["trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence"], times))
        archive.writestr("calendar.txt", rows_csv(["service_id", "monday", "start_date", "end_date"],
                                                  [["s", "1", "20261101", "20261201"], ["gone", "1", "20261101", "20261201"]]))
        archive.writestr("calendar_dates.txt", rows_csv(["service_id", "date", "exception_type"],
                                                        [["s", "20261110", "1"], ["gone", "20261110", "1"]]))
        archive.writestr("frequencies.txt", rows_csv(["trip_id", "start_time", "end_time", "headway_secs"],
                                                     [["far-bus", "07:00:00", "09:00:00", "600"]]))
        archive.writestr("shapes.txt", rows_csv(["shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence"],
                                                [["shape", "51", "0", "1"]]))


def table(path: Path, name: str) -> list[dict]:
    with zipfile.ZipFile(path) as archive:
        return list(csv.DictReader(io.StringIO(archive.read(name).decode("utf-8"))))


class FeedTrim(unittest.TestCase):
    def trimmed(self, source: str, box=ft.BUFFER) -> tuple[Path, dict]:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        origin, target = Path(folder.name) / "in.zip", Path(folder.name) / "out.zip"
        build(origin)
        return target, ft.trim(origin, target, source, box)

    def kept(self, source: str, box=ft.BUFFER) -> set[str]:
        target, _ = self.trimmed(source, box)
        return {row["trip_id"] for row in table(target, "trips.txt")}

    def test_bods_keeps_what_tfl_does_not_carry(self):
        self.assertEqual(self.kept("bods"), {"border-bus", "coach", "ferry"})

    def test_rail_keeps_every_trip_that_touches_london(self):
        self.assertEqual(self.kept("rail"), {"tfl-only", "border-bus", "coach", "tube", "replacement", "ferry"})

    def test_a_trip_far_from_london_goes(self):
        self.assertNotIn("far-bus", self.kept("rail"))

    def test_only_what_kept_trips_use_is_written(self):
        target, report = self.trimmed("bods")
        self.assertEqual({row["stop_id"] for row in table(target, "stops.txt")},
                         {LONDON_STOP[0], LONDON_STOP_2[0], SURREY_STOP[0], LEEDS_STOP[0]})
        self.assertEqual({row["agency_id"] for row in table(target, "agency.txt")}, {"a"})
        self.assertEqual({row["route_id"] for row in table(target, "routes.txt")}, {"bus", "coach", "boat"})
        self.assertEqual({row["service_id"] for row in table(target, "calendar.txt")}, {"s"})
        self.assertEqual({row["service_id"] for row in table(target, "calendar_dates.txt")}, {"s"})
        self.assertEqual({row["trip_id"] for row in table(target, "stop_times.txt")}, {"border-bus", "coach", "ferry"})
        self.assertEqual(report, {"source": "bods", "tripsIn": 10, "tripsKept": 3, "tripsBadTimes": 1, "stops": 4})

    def test_shapes_do_not_survive(self):
        target, _ = self.trimmed("bods")
        with zipfile.ZipFile(target) as archive:
            self.assertNotIn("shapes.txt", archive.namelist())
        self.assertEqual({row["shape_id"] for row in table(target, "trips.txt")}, {""})

    def test_england_tile_keeps_all_but_heavy_rail_and_bad_times(self):
        self.assertEqual(self.kept("bods-england", LEEDS_BOX), {"far-bus", "coach", "tram"})

    def test_a_table_left_empty_is_not_written(self):
        london, _ = self.trimmed("bods")
        with zipfile.ZipFile(london) as archive:
            self.assertNotIn("frequencies.txt", archive.namelist())
        leeds, _ = self.trimmed("bods-england", LEEDS_BOX)
        self.assertEqual([row["trip_id"] for row in table(leeds, "frequencies.txt")], ["far-bus"])

    def test_a_box_must_be_ordered(self):
        self.assertEqual(ft.parse_box("53.5,54,-1.8,-1"), LEEDS_BOX)
        with self.assertRaises(ValueError):
            ft.parse_box("54,53.5,-1.8,-1")

    def test_an_unknown_source_is_refused(self):
        with self.assertRaises(ValueError):
            self.trimmed("metro")


if __name__ == "__main__":
    unittest.main()
