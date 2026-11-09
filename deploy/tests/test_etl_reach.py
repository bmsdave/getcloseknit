"""The reach matrix (docs/reach-map.md): shards packed to one byte per origin, and every blocking check of the loader,
from the shared fixture contracts/fixtures/reach.json. Each check has one failing case."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

DEPLOY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEPLOY / "tools"))
sys.path.insert(0, str(DEPLOY / "routing" / "r5"))
import etl_reach as er  # noqa: E402
import reach_pack as rp  # noqa: E402

FIXTURE = json.loads((DEPLOY.parent / "contracts" / "fixtures" / "reach.json").read_text())
ORDER = FIXTURE["order"]
N = len(ORDER)
PIN, NEAR, RAIL_ONLY, FAR = ORDER
LONDON = set(ORDER)
MIGRATION = (DEPLOY / "migrations" / "161-reach-matrix.sql").read_text() + (
    DEPLOY / "migrations" / "162-reach-modes.sql").read_text()
DATABASE_URL = os.environ.get("CLOSE_KNIT_TEST_DATABASE_URL")


def encode(band: str = "weekday-am") -> bytearray:
    """The band file: for each destination in order, p10 then p50 then p90, one byte per origin."""
    rows = FIXTURE["rows"][band]
    return bytearray(minute for id_ in ORDER for percentile in ("p10", "p50", "p90")
                     for minute in rows[id_][percentile])


def cell(destination: int, percentile: int, origin: int, n: int = N) -> int:
    return destination * 3 * n + percentile * n + origin


def shard_rows(band: str = "weekday-am", skip=()) -> list:
    """The fixture as one r5py batch, 255 back to null, as the parquet shards hold it."""
    rows = FIXTURE["rows"][band]
    pairs = [(origin, destination) for destination in ORDER for origin in ORDER if (origin, destination) not in skip]
    minutes = [[None if rows[d][p][ORDER.index(o)] == 255 else rows[d][p][ORDER.index(o)] for o, d in pairs]
               for p in ("p10", "p50", "p90")]
    return [[o for o, _ in pairs], [d for _, d in pairs], *minutes]


class PackTests(unittest.TestCase):
    def test_shards_pack_to_the_published_layout(self):
        self.assertEqual(rp.pack(ORDER, [shard_rows()]), bytes(encode()))

    def test_byte_for_destination_percentile_origin(self):
        data = rp.pack(ORDER, [shard_rows()])
        self.assertEqual(data[cell(ORDER.index(NEAR), 1, ORDER.index(FAR))], 118)
        self.assertEqual(data[cell(ORDER.index(FAR), 1, ORDER.index(RAIL_ONLY))], rp.UNREACHABLE)

    def test_minutes_past_the_cap_read_as_over_the_cap(self):
        self.assertEqual([rp.byte(value) for value in (None, 0, 120, 121, 134)], [255, 0, 120, 255, 255])

    def test_a_pair_in_two_shards_fails(self):
        batch = shard_rows()
        with self.assertRaisesRegex(ValueError, "duplicate pair"):
            rp.pack(ORDER, [batch, [column[:1] for column in batch]])

    def test_a_lost_shard_cannot_pass_as_unreachable(self):
        with self.assertRaisesRegex(ValueError, "1 of 16 pairs missing"):
            rp.pack(ORDER, [shard_rows(skip={(FAR, PIN)})])

    def test_pairs_outside_the_order_are_left_out(self):
        batch = shard_rows()
        batch[0].append("uk:lsoa:E01031453")
        batch[1].append(PIN)
        for column in batch[2:]:
            column.append(50)
        self.assertEqual(rp.pack(ORDER, [batch]), bytes(encode()))

    def test_published_order_is_ascending_by_byte_value(self):
        with tempfile.TemporaryDirectory() as folder:
            origins = Path(folder) / "origins.csv"
            origins.write_text(f"id,lat,lon\n{NEAR},51.5,-0.1\n{PIN},51.6,-0.2\n")
            self.assertEqual(rp.read_order(origins), [PIN, NEAR])


class OrderTests(unittest.TestCase):
    def test_hash_is_the_published_one(self):
        self.assertEqual(er.order_hash(ORDER), FIXTURE["orderHash"])

    def test_fixture_order_passes(self):
        er.check_order(ORDER)

    def test_not_ascending_blocks(self):
        with self.assertRaisesRegex(ValueError, "order"):
            er.check_order([NEAR, PIN])

    def test_duplicate_blocks(self):
        with self.assertRaisesRegex(ValueError, "order"):
            er.check_order([PIN, PIN])

    def test_bad_id_blocks(self):
        with self.assertRaisesRegex(ValueError, "not an LSOA id"):
            er.check_order([PIN, "uk:msoa:E02000001"])


class CoverageTests(unittest.TestCase):
    def test_exact_cover_passes(self):
        er.check_coverage(ORDER, LONDON)

    def test_difference_is_named_with_counts(self):
        with self.assertRaisesRegex(ValueError, r"1 ids outside London.*1 London LSOAs missing"):
            er.check_coverage([FIXTURE["outsideLondon"], *ORDER[1:]], LONDON)


class BandTests(unittest.TestCase):
    def test_fixture_band_passes_with_its_summary(self):
        summary = er.check_band(ORDER, "weekday-am", bytes(encode()))
        self.assertEqual(summary["band"], "weekday-am")
        self.assertEqual(summary["destinations"], 4)
        self.assertEqual(summary["reachableShare"], 0.875)
        self.assertEqual(summary["medianMinutes"], 31)
        self.assertRegex(summary["matrixVersion"], "^[0-9a-f]{12}$")

    def test_file_size_blocks(self):
        with self.assertRaisesRegex(ValueError, "47 bytes, expected 48"):
            er.check_band(ORDER, "weekday-am", bytes(encode()[:-1]))

    def test_bytes_121_to_254_block(self):
        data = encode()
        data[cell(1, 2, 3)] = 254  # a p90 that would otherwise be fine: only the value check can catch it
        with self.assertRaisesRegex(ValueError, "invalid minutes"):
            er.check_band(ORDER, "weekday-am", bytes(data))

    def test_broken_percentiles_block(self):
        data = encode()
        data[cell(0, 0, 1)] = 32  # p10 above p50
        with self.assertRaisesRegex(ValueError, "p10 <= p50 <= p90"):
            er.check_band(ORDER, "weekday-am", bytes(data))

    def test_255_reads_as_largest(self):
        data = encode()
        data[cell(1, 1, 3)] = 255  # p50 none while p90 stays 255: legal. p90 a number with p50 none is not.
        er.check_band(ORDER, "late-evening", bytes(data))
        data[cell(1, 2, 3)] = 120
        with self.assertRaisesRegex(ValueError, "p10 <= p50 <= p90"):
            er.check_band(ORDER, "late-evening", bytes(data))

    def test_self_pair_blocks(self):
        data = encode()
        data[cell(2, 0, 2)] = data[cell(2, 1, 2)] = data[cell(2, 2, 2)] = 1
        with self.assertRaisesRegex(ValueError, "self-pair"):
            er.check_band(ORDER, "weekday-am", bytes(data))

    def test_reachable_share_under_the_floor_blocks(self):
        with self.assertRaisesRegex(ValueError, r"reachable share 0\.625 under 0\.75"):
            er.check_band(ORDER, "saturday", bytes(encode("saturday")))

    def test_each_band_has_its_floor(self):
        self.assertEqual(er.REACHABLE_FLOOR, {"weekday-am": 0.85, "weekday-day": 0.85, "weekday-pm": 0.85,
                                              "late-evening": 0.55, "saturday": 0.75})

    def test_sanity_pair_blocks_outside_its_bounds(self):
        order = [er.SANITY_DESTINATION, er.SANITY_ORIGIN, RAIL_ONLY, FAR]  # the fixture's minutes under the pair's ids
        data = encode()
        data[cell(0, 0, 1)] = 5
        data[cell(0, 1, 1)] = 7
        with self.assertRaisesRegex(ValueError, "sanity"):
            er.check_band(order, "weekday-am", bytes(data))
        data[cell(0, 1, 1)] = 15
        er.check_band(order, "weekday-am", bytes(data))
        data[cell(0, 1, 1)] = 7
        er.check_band(order, "weekday-pm", bytes(data))  # the morning's pair only


class ModeTests(unittest.TestCase):
    def test_a_summary_names_its_mode(self):
        with mock.patch.dict(er.FLOORS["transit-all"], {"weekday-am": 0.5}):
            self.assertEqual(er.check_band(ORDER, "weekday-am", bytes(encode()), "transit-all")["mode"], "transit-all")

    def test_every_mode_has_its_floors(self):
        self.assertEqual(er.FLOORS["transit"], er.REACHABLE_FLOOR)
        self.assertEqual(set(er.FLOORS["transit-all"]), set(er.BANDS))
        for mode in ("walk", "cycle", "car"):
            self.assertEqual(set(er.FLOORS[mode]), {er.STREET_BAND})

    def test_all_transport_holds_a_higher_floor(self):
        self.assertGreater(er.FLOORS["transit-all"]["saturday"], er.REACHABLE_FLOOR["saturday"])


class ReadBandsTests(unittest.TestCase):
    def test_rows_slice_one_destination_each(self):
        rows = list(er.band_rows(ORDER, bytes(encode())))
        self.assertEqual(rows[1], (NEAR, bytes([29, 0, 12, 90]), bytes([33, 0, 15, 118]), bytes([38, 0, 19, 255])))


def packed(folder: str, order: list[str], minutes: int = 20, bands=("weekday-am",)) -> Path:
    """A packed folder over `order`: everything `minutes` apart, self-pairs 0."""
    path = Path(folder)
    (path / "order.txt").write_text("\n".join(order) + "\n")
    row = [bytes(0 if origin == destination else minutes for origin in range(len(order)))
           for destination in range(len(order))]
    for band in bands:
        (path / f"{band}.u8").write_bytes(b"".join(row[destination] * 3 for destination in range(len(order))))
    return path


@unittest.skipUnless(DATABASE_URL, "set CLOSE_KNIT_TEST_DATABASE_URL to a PostGIS test database")
class LoadPostgisTests(unittest.TestCase):
    """Runs the loader in one transaction that is rolled back, on the seed's Camden LSOAs: nothing persists."""

    NETWORK = "net-reach-test"

    def setUp(self):
        import psycopg
        from psycopg.rows import dict_row

        self.connection = psycopg.connect(DATABASE_URL, autocommit=False, row_factory=dict_row)
        self.addCleanup(self.connection.close)
        self.addCleanup(self.connection.rollback)
        self.connection.execute(MIGRATION)
        self.order = sorted(row["id"] for row in self.connection.execute(
            "SELECT g.id FROM area_geography g JOIN area_region r ON r.area_id = g.id "
            "WHERE g.kind = 'lsoa' AND r.region_code = 'E12000007'"))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def activate_network(self):
        source = self.connection.execute(
            "SELECT source_release_id AS id FROM product_release_member "
            "WHERE release_id = (SELECT release_id FROM active_product_release) LIMIT 1").fetchone()["id"]
        self.connection.execute(
            "INSERT INTO route_network_release (id, osm_source_release_id, timetable_source_release_id, service_date,"
            " r5_version, otp_version) VALUES (%s, %s, %s, '2026-10-13', 'r5py-1.1.7', '2.9.0')",
            (self.NETWORK, source, source))

    def rows(self):
        return self.connection.execute(
            "SELECT band, count(*) AS n, min(matrix_version) AS version, min(octet_length(p50)) AS length "
            "FROM reach_matrix WHERE network_release_id = %s GROUP BY band ORDER BY band", (self.NETWORK,)).fetchall()

    def test_no_active_release_exits(self):
        with self.assertRaisesRegex(SystemExit, "no active routing release"):
            er.load_bands(self.connection, packed(self.folder, self.order))

    def test_load_then_reload_replaces_the_band(self):
        self.activate_network()
        n = len(self.order)
        er.load_bands(self.connection, packed(self.folder, self.order, 20, ("weekday-am", "weekday-day")))
        first = self.rows()
        self.assertEqual([(row["band"], row["n"], row["length"]) for row in first],
                         [("weekday-am", n, n), ("weekday-day", n, n)])
        p50 = self.connection.execute(
            "SELECT p50 FROM reach_matrix WHERE band = 'weekday-am' AND destination_geography_id = %s",
            (self.order[2],)).fetchone()["p50"]
        self.assertEqual(bytes(p50), bytes(0 if origin == 2 else 20 for origin in range(n)))

        er.load_bands(self.connection, packed(self.folder, self.order, 25), "weekday-am")
        second = self.rows()
        self.assertEqual([row["n"] for row in second], [n, n])
        self.assertNotEqual(second[0]["version"], first[0]["version"])
        self.assertEqual(second[1]["version"], first[1]["version"])
        ids = [row["destination_geography_id"] for row in self.connection.execute(
            "SELECT destination_geography_id FROM reach_matrix WHERE band = 'weekday-am' "
            "ORDER BY destination_geography_id COLLATE \"C\"")]
        self.assertEqual(ids, self.order)

    def test_a_failing_check_writes_nothing(self):
        self.activate_network()
        er.load_bands(self.connection, packed(self.folder, self.order))
        before = self.rows()
        path = packed(self.folder, self.order, 25)
        (path / "weekday-am.u8").write_bytes(b"\0")
        with self.assertRaisesRegex(ValueError, "bytes"):
            er.load_bands(self.connection, path)
        self.assertEqual(self.rows(), before)

    def test_reload_with_another_order_blocks(self):
        self.activate_network()
        er.load_bands(self.connection, packed(self.folder, self.order, 20, ("weekday-am", "weekday-day")))
        self.connection.execute("DELETE FROM reach_matrix WHERE band = 'weekday-day' AND destination_geography_id = %s",
                                (self.order[0],))
        with self.assertRaisesRegex(ValueError, "order differs"):
            er.load_bands(self.connection, packed(self.folder, self.order, 25), "weekday-am")

    def test_row_schema_refuses_an_unknown_band(self):
        import psycopg

        self.activate_network()
        with self.connection.transaction(force_rollback=True), self.assertRaises(psycopg.errors.CheckViolation):
            self.connection.execute(
                "INSERT INTO reach_matrix VALUES (%s, 'sunday', %s, 'x', '\\x00', '\\x00', '\\x00')",
                (self.NETWORK, self.order[0]))


if __name__ == "__main__":
    unittest.main()
