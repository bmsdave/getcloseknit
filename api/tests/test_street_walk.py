"""Walks along streets (street_walk), the area's home-weighted point and the NHS's closed surgeries (migration 147)."""
import os
import unittest

from area_api import personal_places, street_walk

TEST_DATABASE_URL = os.environ.get("CLOSE_KNIT_TEST_DATABASE_URL")
CAMDEN_001A = "uk:lsoa:E01000900"  # the fixture's square: -0.17..-0.16, 51.52..51.528

# A street L: origin snapped on a, the place at the far end of c.
LINKS = [{"id": "a", "length_m": 300.0, "ax": 0, "ay": 0, "ex": 300, "ey": 0},
         {"id": "b", "length_m": 400.0, "ax": 300, "ay": 0, "ex": 300, "ey": 400},
         {"id": "c", "length_m": 100.0, "ax": 300, "ay": 400, "ex": 400, "ey": 400},
         {"id": "island", "length_m": 50.0, "ax": 900, "ay": 900, "ex": 950, "ey": 900}]


class ShortestTests(unittest.TestCase):
    def test_metres_along_the_links_with_both_snaps(self):
        found = street_walk.shortest(LINKS, ("a", 0.5, 5.0), {"gym": ("c", 1.0, 20.0)}, 5000)
        self.assertAlmostEqual(found["gym"], 5 + 150 + 400 + 100 + 20)

    def test_the_same_street_is_walked_along_it(self):
        found = street_walk.shortest(LINKS, ("b", 0.25, 0.0), {"cafe": ("b", 0.75, 3.0)}, 5000)
        self.assertAlmostEqual(found["cafe"], 200 + 3)

    def test_an_unreached_link_or_one_beyond_the_limit_has_no_route(self):
        found = street_walk.shortest(LINKS, ("a", 0.0, 0.0), {"far": ("island", 0.5, 0.0), "gym": ("c", 1.0, 0.0),
                                                              "unread": ("zz", 0.5, 0.0)}, 500)
        self.assertEqual(found, {})

    def test_a_place_beyond_the_routed_line_keeps_its_straight_line_without_reading_links(self):
        class Never:
            def execute(self, *_):
                raise AssertionError("no query for places beyond MAX_LINE_M")

        self.assertEqual(street_walk.walk_metres(Never(), (51.5, -0.1), {"far": (51.52, -0.1, 2500.0)}), {})

    def test_an_origin_off_the_graph_routes_nothing(self):
        self.assertEqual(street_walk.shortest(LINKS, ("zz", 0.5, 0.0), {"gym": ("c", 1.0, 0.0)}, 5000), {})


@unittest.skipUnless(TEST_DATABASE_URL, "set CLOSE_KNIT_TEST_DATABASE_URL to the seeded PostGIS fixture")
class Migration147Tests(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg.rows import dict_row

        self.connection = psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row)
        self.addCleanup(self.connection.close)
        self.addCleanup(self.connection.rollback)
        if self.connection.execute("SELECT to_regclass('place_closed') AS t").fetchone()["t"] is None:
            self.skipTest("migration 147 not applied")
        self.execute = self.connection.execute
        self.execute("INSERT INTO source_release (id, source_url, retrieved_at, release_date, sha256, licence, "
                     "attribution, transformation_version, geography_vintage, validation_status, caveats) "
                     "SELECT 'test-147', source_url, retrieved_at, release_date, sha256, licence, attribution, "
                     "transformation_version, geography_vintage, validation_status, caveats FROM source_release LIMIT 1")

    def sites(self, sites):
        for code, name, role, status, postcode, lon, lat in sites:
            self.execute("INSERT INTO nhs_gp_site (code, name, role, status, postcode, location, source_release_id) "
                         "VALUES (%s, %s, %s, %s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326), 'test-147')",
                         (code, name, role, status, postcode, lon, lat))

    def doctors(self, places):
        for place_id, name, lon, lat in places:
            self.execute("INSERT INTO public.place (id, name, category, tags, confidence, sources, location, "
                         "source_release_id) VALUES (%s, %s, 'doctors', '{}', 0.7, '{osm}', "
                         "ST_SetSRID(ST_MakePoint(%s, %s), 4326), 'test-147')", (place_id, name, lon, lat))

    def test_m11_an_area_is_measured_from_its_homes_not_any_point_inside_it(self):
        # m11: Tottenham Green West's point-on-surface sat 729 m from PureGym Seven Sisters, its homes 623 m.
        for n in range(12):
            self.execute("INSERT INTO property (uprn, address, geography_id, location) VALUES "
                         "(%s, 'test', %s, ST_SetSRID(ST_MakePoint(%s, 51.527), 4326))",
                         (f"9147000{n}", CAMDEN_001A, -0.1615 + n * 0.0001))
        self.assertGreaterEqual(self.execute("SELECT rebuild_area_home_point() AS n").fetchone()["n"], 1)
        row = next(row for row in self.execute(personal_places.AREA_POINTS_SQL)
                   if row["geography_id"] == CAMDEN_001A)
        self.assertAlmostEqual(row["lon"], -0.16095, places=4)
        self.assertAlmostEqual(row["lat"], 51.527, places=4)
        other = self.execute("SELECT count(*) AS n FROM area_home_point WHERE geography_id <> %s",
                             (CAMDEN_001A,)).fetchone()["n"]
        self.assertEqual(other, 0)  # no homes, no home point: ST_PointOnSurface stays

    def test_round5_downsizer_a_surgery_the_nhs_closed_is_closed(self):
        # Hardwick Surgery, Banbury: ODS branch K84028001 "HARDWICK AND ARDEN SURGERY" inactive, no active namesake.
        self.sites([("K84028001", "HARDWICK AND ARDEN SURGERY", "branch", "inactive", "OX16 1XE", -1.3550, 52.0740),
                    ("K84024", "WINDRUSH SURGERY", "practice", "active", "OX16 5AA", -1.3300, 52.0650),
                    ("K84099", "WINDRUSH SURGERY - COVID LOCAL VACCINATION SERVICE", "branch", "inactive", "OX16 5AB",
                     -1.3301, 52.0651),
                    ("K84098", "OLD MILL SURGERY", "practice", "inactive", "OX16 6AA", -1.3400, 52.0600),
                    ("K84097", "MARKET SURGERY", "practice", "active", "OX16 6AB", -1.3402, 52.0601)])
        places = [("osm:w955813334", "Hardwick Surgery", -1.35574, 52.07452),
                  ("osm:n2", "Windrush Surgery", -1.3302, 52.0652),
                  ("ovt:3", "Old Mill Surgery", -1.3401, 52.0600)]  # an active surgery stands at the spot
        self.doctors(places)
        self.execute("INSERT INTO place_amenity (id, name, amenity_group, kind, location, source_release_id) VALUES "
                     "('w955813334', 'Hardwick Surgery', 'gps', 'gp', "
                     "ST_SetSRID(ST_MakePoint(-1.35574, 52.07452), 4326), 'test-147')")
        self.assertEqual(self.execute("SELECT rebuild_place_closed() AS n").fetchone()["n"], 1)
        closed = [dict(row) for row in self.execute("SELECT place_id, ods_code FROM place_closed")]
        self.assertEqual(closed, [{"place_id": "osm:w955813334", "ods_code": "K84028001"}])
        rows = [dict(row) for row in self.execute(personal_places.AMENITY_POINTS_SQL, {
            "kinds": ["gp"], "brands": None, "sport": None, "sport_kinds": []})]
        self.assertEqual([(row["id"], row["closed"]) for row in rows], [("w955813334", True)])

    def test_a_practice_still_at_its_closed_branch_address_stays_open(self):
        # Review: ODS keeps ST PAUL'S MEDICAL PRACTICE (M88040) active at 222 St Pauls Road, B66 1HB, and its branch
        # ST PAULS SURGERY (M88040001) inactive at the same address. OSM's "St Pauls Doctors Surgery" stands 102 m
        # from the postcode's centre: it is the open practice, not the closed branch.
        self.sites([("M88040", "ST PAUL'S MEDICAL PRACTICE", "practice", "active", "B66 1HB", -1.98930, 52.50130),
                    ("M88040001", "ST PAULS SURGERY", "branch", "inactive", "B66 1HB", -1.98930, 52.50130),
                    # Bulbanks: the practice closed, another practice's branch works in its building.
                    ("G83037", "BULBANKS MEDICAL CENTRE", "practice", "inactive", "DA8 1BJ", 0.16550, 51.48900),
                    ("F6K0K", "RIVERSIDE SURGERY - BATTLE ROAD BRANCH", "branch", "active", "DA8 1BJ",
                     0.16550, 51.48900)])
        self.doctors([("osm:w360616719", "St Pauls Doctors Surgery", -1.98996, 52.50049),
                      ("fsq:4cc1b5a4", "Bulbanks Medical Centre", 0.16474, 51.48881)])
        self.assertEqual(self.execute("SELECT rebuild_place_closed() AS n").fetchone()["n"], 0)

    def test_a_possessive_name_is_the_same_surgery(self):
        # "Dr Rahil" is DR RAHIL'S SURGERY; "St Marys" is ST MARY'S: the apostrophe and the plural s match.
        self.assertEqual(self.execute("SELECT gp_name_words(%s) AS a, gp_name_words(%s) AS b",
                                      ("DR RAHIL'S SURGERY", "H M Rahil")).fetchone(), {"a": ["rahil"], "b": ["rahil"]})
        self.assertEqual(self.execute("SELECT gp_name_words(%s) AS a, gp_name_words(%s) AS b",
                                      ("St Mary’s Medical Centre", "ST.MARYS MEDICAL CENTRE")).fetchone(),
                         {"a": ["mary"], "b": ["mary"]})

    def test_round5_tech_dev_walk_metres_along_the_road_links(self):
        # Two streets meeting at a corner in British National Grid metres near Camden.
        for link_id, wkt in (("t1", "LINESTRING(527000 182000, 527300 182000)"),
                             ("t2", "LINESTRING(527300 182000, 527300 182400)")):
            self.execute("INSERT INTO road_link (id, road_function, length_m, geometry, source_release_id) VALUES "
                         "(%s, 'Local Road', ST_Length(ST_GeomFromText(%s, 27700)), ST_GeomFromText(%s, 27700), "
                         "'test-147')", (link_id, wkt, wkt))
        point = ("SELECT ST_Y(p) AS lat, ST_X(p) AS lon FROM ST_Transform(ST_SetSRID(ST_MakePoint(%s, %s), 27700), "
                 "4326) p")
        origin = self.execute(point, (527000, 182010)).fetchone()
        target = self.execute(point, (527310, 182400)).fetchone()
        line = self.execute("SELECT ST_Distance(ST_MakePoint(527000, 182010), ST_MakePoint(527310, 182400)) AS m"
                            ).fetchone()["m"]
        found = street_walk.walk_metres(self.connection, (origin["lat"], origin["lon"]),
                                        {"gym": (target["lat"], target["lon"], line), "off": (51.0, -1.0, 900.0)})
        self.assertEqual(set(found), {"gym"})
        self.assertAlmostEqual(found["gym"], 10 + 300 + 400 + 10, delta=2)


if __name__ == "__main__":
    unittest.main()
