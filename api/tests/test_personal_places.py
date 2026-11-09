"""The household's own places as match criteria: straight-line minute estimates, `place:<id>`
rows, must-limits that relax like any other, and areas the household ruled out."""
import unittest

from area_api import matching, personal_places


def _profile(**overrides):
    profile = {
        "schemaVersion": "preference-profile.v1", "market": "buy", "targetBudget": 500_000,
        "maximumBudget": 700_000, "commuteDestinations": [], "analyticsConsent": False,
        "factors": [{"factorId": "crime", "weight": 2, "direction": "lower", "minimumUtility": None,
                     "maximumUtility": None}],
        "places": [
            {"id": "work", "label": "Office", "target": {"kind": "point", "latitude": 51.53, "longitude": -0.12},
             "mode": "transit", "targetMinutes": 30, "weight": 5, "must": True},
            {"id": "park", "label": "Any park", "target": {"kind": "category", "category": "park"},
             "mode": "walk", "targetMinutes": 10, "weight": 2, "must": False},
        ],
    }
    profile.update(overrides)
    return profile


def _rows(area, crime_utility, work_minutes, park_minutes):
    base = {"geography_id": area, "name": area, "carrier_geography_id": area, "quality": "observed"}
    return [
        {**base, "factor_id": "crime", "raw_value": 40, "utility": crime_utility, "unit": "per 1,000",
         "source_release_id": "crime"},
        {**base, "factor_id": "place:work", "raw_value": work_minutes, "utility": None, "unit": "minutes",
         "quality": "fallback", "source_release_id": personal_places.ESTIMATE_RELEASE},
        {**base, "factor_id": "place:park", "raw_value": park_minutes, "utility": None, "unit": "minutes",
         "quality": "fallback", "source_release_id": personal_places.ESTIMATE_RELEASE},
    ]


class EstimateTests(unittest.TestCase):
    def test_walk_and_cycle_stretch_the_straight_line(self):
        self.assertAlmostEqual(personal_places.estimate_minutes(1.0, "walk"), 16.25)
        self.assertAlmostEqual(personal_places.estimate_minutes(5.0, "cycle"), 26.0)

    def test_transit_adds_the_station_walk_and_a_wait_but_short_hops_are_walked(self):
        self.assertAlmostEqual(personal_places.estimate_minutes(10.0, "transit", 6.0), 6 + 5 + 25)
        self.assertAlmostEqual(personal_places.estimate_minutes(0.5, "transit", 12.0), 0.5 * 1.3 / 4.8 * 60)
        self.assertAlmostEqual(personal_places.estimate_minutes(10.0, "transit", None), 15 + 5 + 25)


class FakePlaceConnection:
    def __init__(self):
        self.statements = []

    def execute(self, sql, params=()):
        if sql.startswith("SET LOCAL statement_timeout"):  # personal_places._cold_load
            return []
        marker = sql.split("\n", 1)[0]
        self.statements.append(marker)
        if marker == "-- evidence:place-area-points":
            return [{"geography_id": "a", "name": "A", "lon": -0.12, "lat": 51.53, "station_walk": 4.0},
                    {"geography_id": "b", "name": "B", "lon": -0.30, "lat": 51.45, "station_walk": None}]
        if marker == "-- evidence:place-nearest-park":
            return [{"geography_id": "a", "metres": 200.0}, {"geography_id": "b", "metres": None}]
        raise AssertionError(marker)


class PlaceRowsTests(unittest.TestCase):
    def setUp(self):
        personal_places.clear_cache()

    def test_rows_per_area_and_place_with_cached_lookups(self):
        connection = FakePlaceConnection()
        places = _profile()["places"]

        rows = personal_places.place_rows(connection, "rel", places)
        personal_places.place_rows(connection, "rel", places)

        by_key = {(row["geography_id"], row["factor_id"]): row for row in rows}
        self.assertEqual(by_key[("a", "place:work")]["raw_value"], 0.0)
        self.assertGreater(by_key[("b", "place:work")]["raw_value"], 40)
        self.assertEqual(by_key[("a", "place:park")]["raw_value"], round(0.2 * 1.3 / 4.8 * 60, 1))
        self.assertNotIn(("b", "place:park"), by_key)  # no park found: no evidence, not "zero minutes"
        self.assertTrue(all(row["quality"] == "fallback" for row in rows))
        self.assertEqual(connection.statements.count("-- evidence:place-area-points"), 1)
        self.assertEqual(connection.statements.count("-- evidence:place-nearest-park"), 1)


class PlaceMatchingTests(unittest.TestCase):
    def test_places_score_like_commute_legs_and_must_is_a_limit(self):
        profile = _profile()
        pack = matching.build_match_pack(profile, _rows("near", 80, 20, 5) + _rows("far", 90, 45, 5))

        near, far = sorted(pack["values"], key=lambda r: r["geographyId"] != "near")
        self.assertEqual(near["rank"], 1)
        work = next(c for c in near["components"] if c["factorId"] == "place:work")
        # A Must place: inside the time it fits fully, beyond it the area is out (no soft edge, no weight).
        self.assertEqual((work["utility"], work["targetMinutes"], work["unit"], work["weight"]), (100, 30, "minutes", 0))
        self.assertTrue(far["excluded"])
        self.assertEqual(far["unmetLimits"], ["place:work:outside"])
        self.assertEqual(matching.describe_unmet_limits(far, profile), ["Office: about 45 min, over your 30"])

        relaxed = matching.apply_relaxation(pack, ["place:work"])
        self.assertFalse(next(r for r in relaxed["values"] if r["geographyId"] == "far")["excluded"])

    def test_brands_sports_and_school_rules_validate(self):
        base = {"id": "ms", "label": "M&S", "mode": "walk", "targetMinutes": 10, "weight": 3, "must": False}
        matching.validate_places([{**base, "target": {"kind": "category", "category": "supermarket", "brand": "M&S"}}])
        matching.validate_places([{**base, "target": {"kind": "category", "category": "sports_club", "sport": "tennis"}}])
        matching.validate_places([{**base, "target": {"kind": "school", "phase": "secondary", "top": 10}}])
        for target in ({"kind": "category", "category": "supermarket", "brand": "x" * 41},
                       {"kind": "school", "phase": "nursery", "top": 10}, {"kind": "school", "phase": "primary", "top": 0}):
            with self.subTest(target=target), self.assertRaises(matching.InvalidMatchRequest):
                matching.validate_places([{**base, "target": target}])
        self.assertEqual(personal_places.brand_patterns("Marks and Spencer"), ["m&s%", "marks%spencer%"])
        self.assertEqual(personal_places.brand_patterns("Budgens"), ["budgens%"])

    def test_a_place_is_minutes_with_a_soft_edge(self):
        # v4 Task 21: fit 1 up to the time set, falling to 0 at +50% (softMinutes), 0 beyond; mirrors
        # web/tests/matching-places.test.ts.
        from area_api import match_model

        nice = {**_profile()["places"][0], "must": False}
        spec = next(item for item in match_model.specs(_profile(places=[nice], factors=[])) if item["kind"] == "place")
        cases = [(0, 1.0), (30, 1.0), (37.5, 0.5), (45, 0.0), (90, 0.0)]
        self.assertEqual([match_model.range_fit(m, spec["min"], spec["max"], spec["softMin"], spec["softMax"])
                          for m, _ in cases], [fit for _, fit in cases])

    def test_ruled_out_areas_leave_the_ranking(self):
        profile = _profile(marks={"liked": [], "excluded": ["uk:lsoa:E01000001"], "notes": {}})
        pack = matching.build_match_pack(profile, _rows("uk:lsoa:E01000001", 90, 10, 5))

        result = pack["values"][0]
        self.assertEqual(result["unmetLimits"], ["mark:excluded"])
        self.assertEqual(matching.describe_unmet_limits(result, profile), ["You ruled this area out"])

    def test_invalid_places_and_marks_are_rejected(self):
        bad_places = [
            [{**_profile()["places"][0], "id": "Work!"}],
            [_profile()["places"][0]] * 2,
            [{**_profile()["places"][1], "target": {"kind": "category", "category": "casino"}}],
            [{**_profile()["places"][0], "targetMinutes": 0}],
            [{**_profile()["places"][0], "must": "yes"}],
        ]
        for places in bad_places:
            with self.subTest(places=places):
                with self.assertRaises(matching.InvalidMatchRequest):
                    matching.validate_match_request(_profile(places=places))
        for marks in ({"liked": ["nope"], "excluded": [], "notes": {}},
                      {"liked": [], "excluded": [], "notes": {"uk:lsoa:E01000001": "x" * 281}}):
            with self.subTest(marks=marks):
                with self.assertRaises(matching.InvalidMatchRequest):
                    matching.validate_match_request(_profile(marks=marks))
        matching.validate_match_request(_profile(propertyType="house"))




class BallparkAffordabilityTests(unittest.TestCase):
    def test_ballpark_price_rows_feed_the_affordability_limit(self):
        from area_api import repository

        level = {"geography_id": "a", "name": "A", "factor_id": "market-level", "raw_value": 10_000.0, "utility": 70,
                 "unit": "£/m²", "carrier_geography_id": "a", "quality": "observed", "source_release_id": "prices"}
        row = repository.ballpark_price_row(level, 3)
        self.assertEqual((row["factor_id"], row["raw_value"], row["quality"]), ("affordability", 900_000, "fallback"))

        strict = _profile(places=[], factors=[{"factorId": "affordability", "weight": 1, "direction": "higher",
                                               "minimumUtility": 1, "maximumUtility": None}])
        self.assertTrue(repository._wants(strict, "affordability"))
        over = matching.build_match_pack(strict, [repository.ballpark_price_row(level, 3)])["values"][0]
        self.assertEqual(over["unmetLimits"], ["affordability:outside"])
        self.assertEqual(matching.describe_unmet_limits(over, strict), ["Ballpark £900k is over your £700k"])
        under = matching.build_match_pack(strict, [repository.ballpark_price_row(level, 1)])["values"][0]
        self.assertFalse(under["excluded"])


class CachedTests(unittest.TestCase):
    def setUp(self):
        personal_places.clear_cache()
        self.addCleanup(personal_places.clear_cache)

    def test_concurrent_callers_of_a_cold_key_share_one_load(self):
        import threading
        import time
        calls = []

        def load():
            calls.append(1)
            time.sleep(0.05)
            return "value"

        results = []
        threads = [threading.Thread(target=lambda: results.append(personal_places._cached(("k",), load))) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(calls), 1)
        self.assertEqual(results, ["value"] * 6)

    def test_a_failed_load_keeps_nothing(self):
        def broken():
            raise RuntimeError("cancelled")

        with self.assertRaises(RuntimeError):
            personal_places._cached(("k",), broken)
        self.assertEqual(personal_places._cached(("k",), lambda: 2), 2)


class SchoolPointsTests(unittest.TestCase):
    """The ranking's school points come from release_artifact: a fresh worker reads them instead of running the
    ~2.5-7 s points query (the cold /schools/rank wait)."""

    def setUp(self):
        from unittest import mock

        from area_api import release_store

        personal_places.clear_cache()
        self.addCleanup(personal_places.clear_cache)
        self.addCleanup(release_store.use_memory())
        self.loads: list[str] = []

        def load_points(_connection, release_id):
            self.loads.append(release_id)
            return {"schools": [{"urn": "1"}]}

        patcher = mock.patch("area_api.schools.load_points", side_effect=load_points)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_fresh_worker_reads_the_stored_points(self):
        self.assertEqual(personal_places.school_points(None, "rel-1"), [{"urn": "1"}])
        personal_places.clear_cache()  # another worker: its memory is empty, the store is not
        self.assertEqual(personal_places.school_points(None, "rel-1"), [{"urn": "1"}])
        self.assertEqual(self.loads, ["rel-1"])


class NearestPlaceTests(unittest.TestCase):
    """B2 (persona run 2026-10-30): a brand or sport nearest search timed out across England; now the matching points
    are read once and measured on a grid."""

    def setUp(self):
        personal_places.clear_cache()
        self.addCleanup(personal_places.clear_cache)

    class Connection:
        def __init__(self, points=(), fail=None):
            self.points, self.fail, self.calls = list(points), fail, []

        def execute(self, sql, params=()):
            marker = sql.split("\n", 1)[0]
            if marker == "-- evidence:place-area-points":
                return [{"geography_id": "a", "name": "A", "lon": -0.1, "lat": 51.5, "station_walk": 4.0},
                        {"geography_id": "b", "name": "B", "lon": -0.2, "lat": 51.5, "station_walk": 4.0}]
            self.calls.append((marker, params))
            if self.fail:
                raise self.fail
            return self.points

    def test_rail_estimate_for_a_known_distance(self):
        self.assertAlmostEqual(personal_places.rail_estimate_minutes(10.0, 6.0), 6 + 5 + 18.75)
        self.assertAlmostEqual(personal_places.rail_estimate_minutes(10.0, None), 15 + 5 + 18.75)
        # Never slower than the long-distance transit estimate.
        self.assertLessEqual(personal_places.rail_estimate_minutes(80.0, 6.0),
                             personal_places.estimate_minutes(80.0, "transit", 6.0))

    def test_either_brand_is_a_union_of_patterns(self):
        self.assertEqual(personal_places.brand_patterns("Waitrose or M&S"),
                         ["waitrose%", "little waitrose%", "m&s%", "marks%spencer%"])
        self.assertEqual(personal_places.brand_patterns("Waitrose, M&S"), personal_places.brand_patterns("Waitrose or M&S"))
        self.assertEqual(personal_places.brand_patterns("Marks and Spencer"), ["m&s%", "marks%spencer%"])
        connection = self.Connection([{"id": "w", "lon": -0.1, "lat": 51.5 + 500 / 111_257.0}])
        metres = personal_places._nearest(connection, "rel", {"kind": "category", "category": "supermarket",
                                                              "brand": "Waitrose or M&S"})
        self.assertAlmostEqual(metres["a"], 500, delta=1)
        self.assertGreater(metres["b"], 6000)
        [(marker, params)] = [call for call in connection.calls if call[0] == "-- evidence:place-amenity-points"]
        self.assertEqual(params["brands"], ["waitrose%", "little waitrose%", "m&s%", "marks%spencer%"])

    def test_brand_nearest_also_reads_the_unified_place_table(self):
        # Round 2 m11: OSM tags Angel's M&S as a department store, so place_amenity's nearest M&S was 17.5 min away.
        # The unified place table (supermarket, confidence 0.6+, no Travel Money or bank) has it about 3 min away.
        far = {"id": "far", "lon": -0.1, "lat": 51.5 + 1500 / 111_257.0}
        near = {"id": "osm:w119439327", "lon": -0.1, "lat": 51.5 + 200 / 111_257.0}

        class Unified(self.Connection):
            def execute(self, sql, params=()):
                marker = sql.split("\n", 1)[0]
                if marker == "-- evidence:place-unified-table":
                    self.calls.append((marker, params))
                    return [{"t": True}]
                if marker == "-- evidence:place-unified-brand-points":
                    self.calls.append((marker, params))
                    return [near]
                return super().execute(sql, params)
        connection = Unified([far])
        metres = personal_places._nearest(connection, "rel", {"kind": "category", "category": "supermarket",
                                                              "brand": "M&S"})
        self.assertAlmostEqual(metres["a"], 200, delta=1)
        [(_, params)] = [call for call in connection.calls if call[0] == "-- evidence:place-unified-brand-points"]
        self.assertEqual(params, {"brands": ["m&s%", "marks%spencer%"], "category": "supermarket"})
        sql = personal_places.UNIFIED_BRAND_POINTS_SQL
        self.assertIn("p.category = %(category)s", sql)
        self.assertIn("q.category = 'supermarket'", personal_places.unified_supermarket_sql("q"))
        self.assertIn("p.confidence >= 0.6", sql)
        self.assertIn("travel money", sql)
        self.assertIn("'bank'", sql)
        # Without the unified table (or for a gym) only place_amenity is read.
        personal_places.clear_cache()
        plain = self.Connection([far])
        metres = personal_places._nearest(plain, "rel", {"kind": "category", "category": "supermarket", "brand": "M&S"})
        self.assertAlmostEqual(metres["a"], 1500, delta=1)
        self.assertNotIn("-- evidence:place-unified-brand-points", [marker for marker, _ in plain.calls])

    def test_gp_excludes_podiatry(self):
        # Round 3 downsizer: E01031453's GP was "Bognor Podiatry Clinic". A foot, teeth, physio, osteo, optician or
        # aesthetics name under kind gp is not a GP; a "Medical & Dental Centre" still is.
        connection = self.Connection([{"id": "g", "lon": -0.1, "lat": 51.5}])
        personal_places._nearest(connection, "rel", {"kind": "category", "category": "gp"})
        [(marker, _)] = connection.calls
        self.assertEqual(marker, "-- evidence:place-amenity-points")
        self.assertIn(personal_places.wrong_kind_sql("a"), personal_places.AMENITY_POINTS_SQL)
        self.assertIn("a.kind = 'gp'", personal_places.wrong_kind_sql("a"))
        for name in ("Bognor Podiatry Clinic", "Ware Chiropody & Podiatry", "Smile Dental Care", "West London Physiotherapy",
                     "The Notting Hill Osteopathic Practice", "Specsavers Opticians", "Anna Medical Aesthetic Clinic"):
            self.assertTrue(personal_places.wrong_gp_name(name), name)
        for name in ("Judges Close Surgery", "Bilborough Medical & Dental Centre",
                     "Singleton Medical Centre & Dental Surgery", None):
            self.assertFalse(personal_places.wrong_gp_name(name), name)

    def test_brand_tag_match(self):
        # Round 3 tech-dev: PureGym London Seven Sisters (N15 5JT) is not in OSM; the unified place table has it from
        # Overture (fitness_centre, brand tag PureGym), so a gym brand reads the unified table as a supermarket brand does.
        far = {"id": "n4438283824", "lon": -0.1, "lat": 51.5 + 3300 / 111_257.0}
        near = {"id": "ovt:386101da", "lon": -0.1, "lat": 51.5 + 100 / 111_257.0}

        class Unified(self.Connection):
            def execute(self, sql, params=()):
                marker = sql.split("\n", 1)[0]
                if marker == "-- evidence:place-unified-table":
                    return [{"t": True}]
                if marker == "-- evidence:place-unified-brand-points":
                    self.calls.append((marker, params))
                    return [near]
                return super().execute(sql, params)
        connection = Unified([far])
        metres = personal_places._nearest(connection, "rel", {"kind": "category", "category": "gym", "brand": "Pure Gym"})
        self.assertAlmostEqual(metres["a"], 100, delta=1)
        [(_, params)] = [call for call in connection.calls if call[0] == "-- evidence:place-unified-brand-points"]
        self.assertEqual(params, {"brands": ["puregym%", "pure gym%"], "category": "fitness_centre"})
        self.assertIn("p.tags->>'brand'", personal_places.UNIFIED_BRAND_POINTS_SQL)
        # A kind with no unified category (a pool) reads place_amenity only.
        personal_places.clear_cache()
        plain = Unified([far])
        personal_places._nearest(plain, "rel", {"kind": "category", "category": "pool", "brand": "Better"})
        self.assertNotIn("-- evidence:place-unified-brand-points", [marker for marker, _ in plain.calls])

    def test_a_closed_place_is_never_the_nearest(self):
        # Round 2: a venue OSM marks disused, abandoned or opening_hours=closed (place_poi tags) is not matched.
        closed = {"id": "w1", "lon": -0.1, "lat": 51.5 + 200 / 111_257.0, "closed": True}
        open_ = {"id": "w2", "lon": -0.1, "lat": 51.5 + 900 / 111_257.0, "closed": False}
        connection = self.Connection([closed, open_])
        metres = personal_places._nearest(connection, "rel", {"kind": "category", "category": "pool"})
        self.assertAlmostEqual(metres["a"], 900, delta=1)
        self.assertIn("place_poi", personal_places.AMENITY_POINTS_SQL)
        closed_sql = personal_places.closed_sql("t")
        for tag in ("'disused'", "'abandoned'", "'opening_hours'", "'closed'", "'disused:leisure'", "'abandoned:shop'"):
            self.assertIn(tag, closed_sql)
        self.assertIn(closed_sql, personal_places.AMENITY_POINTS_SQL)

    def test_swimming_includes_public_pools(self):
        connection = self.Connection([{"id": "p", "lon": -0.1, "lat": 51.5}])
        personal_places._nearest(connection, "rel", {"kind": "category", "category": "sports_club", "sport": "Swimming"})
        [(_, params)] = connection.calls
        self.assertEqual((params["kinds"], params["sport"], params["sport_kinds"]),
                         (["sports-club", "sports-centre", "pool"], "swimming", ["pool"]))
        self.assertIn("a.kind = ANY(%(sport_kinds)s)", personal_places.AMENITY_POINTS_SQL)
        self.assertTrue(personal_places.sport_matches("pool", None, "swimming"))
        self.assertFalse(personal_places.sport_matches("sports-club", "tennis", "swimming"))

    def test_a_timed_out_place_gives_no_rows_not_an_error(self):
        class QueryCanceled(Exception):
            sqlstate = "57014"

        connection = self.Connection(fail=QueryCanceled("canceling statement due to statement timeout"))
        gym = {"id": "gym", "label": "Gym", "mode": "walk", "target": {"kind": "category", "category": "gym"}}
        with self.assertLogs("area_api.personal_places", "WARNING"):
            self.assertEqual(personal_places.place_rows(connection, "rel", [gym]), [])
        connection = self.Connection(fail=RuntimeError("boom"))
        with self.assertRaises(RuntimeError):
            personal_places.place_rows(connection, "rel", [gym])

    def test_estimate_rows_say_their_basis(self):
        connection = self.Connection([{"id": "g", "lon": -0.1, "lat": 51.5}])
        gym = {"id": "gym", "label": "Gym", "mode": "walk", "target": {"kind": "category", "category": "gym"}}
        rows = personal_places.place_rows(connection, "rel", [gym])
        self.assertEqual({(row["quality"], row["basis"]) for row in rows}, {("fallback", "straight-line")})

    def test_nearest_park_is_a_real_park(self):
        # m6/m7: the nearest park skipped Kelsey Park for a cricket club and Peckham Rye Park for a shrubbery.
        from area_api import places

        rows = [{"name": "Holly Grove Shrubbery", "kind": "garden", "area_hectares": 0.33, "distance_metres": 120},
                {"name": "Beckenham Cricket Club", "kind": "recreation-ground", "area_hectares": 4.0, "distance_metres": 300},
                {"name": "Kelsey Park", "kind": "park", "area_hectares": 13.4, "distance_metres": 650}]
        payload = places.places_payload("uk:lsoa:E01000001", "rel", None, [], [], rows, [])
        self.assertEqual(payload["nearestPark"]["name"], "Kelsey Park")
        self.assertEqual(payload["nearestGreenSpace"]["name"], "Holly Grove Shrubbery")
        self.assertEqual(payload["parks"][0]["name"], "Holly Grove Shrubbery")  # the list itself is unchanged
        self.assertIn("p.area_hectares >= %(hectares)s", personal_places.NEAREST_PARK_SQL)


class ColdLoadTimeoutTests(unittest.TestCase):
    def setUp(self):
        personal_places.clear_cache()
        self.addCleanup(personal_places.clear_cache)

    def test_only_a_cold_load_lifts_the_statement_timeout(self):
        statements = []

        class Connection:
            def execute(self, sql, params=()):
                statements.append(sql.split("\n", 1)[0])
                return [] if sql.startswith("SET LOCAL") else [{"geography_id": "uk:lsoa:A", "metres": 400.0}]

        target = {"kind": "category", "category": "park"}
        for _ in range(2):
            self.assertEqual(personal_places._nearest(Connection(), "rel-1", target), {"uk:lsoa:A": 400.0})
        self.assertEqual(statements, ["SET LOCAL statement_timeout = '120s'", "-- evidence:place-nearest-park"])


class CommuteTruthTests(unittest.TestCase):
    """Round 3 rows 2 and 3: a row is honest about what the router cannot see."""

    def setUp(self):
        from area_api import commute

        commute.clear_cache()
        personal_places.clear_cache()
        self.addCleanup(commute.clear_cache)
        self.addCleanup(personal_places.clear_cache)

    def test_mixed_station_row_flagged(self):
        # Row 2 (#22a): Harringay and Peckham read verified in find_areas while get_commute said National Rail is not
        # modelled. A transit row from an area whose stations also run National Rail says so (metadata only).
        from tests.test_commute import OFFICE, _connection
        from tests.test_production_evidence import OLD_RELEASE

        connection = _connection()
        connection.nr_stations = [{"geography_id": "uk:lsoa:E01000004", "name": "Peckham Rye",
                                   "modes": ["overground", "national-rail"]},
                                  {"geography_id": "uk:lsoa:E01000005", "name": "Highbury & Islington",
                                   "modes": ["tube", "overground"]}]
        rows = {row["geography_id"]: row for row in personal_places.place_rows(connection, OLD_RELEASE, [OFFICE])}
        mixed, other = rows["uk:lsoa:E01000004"], rows["uk:lsoa:E01000005"]
        self.assertIs(mixed["nationalRailMixed"], True)
        self.assertEqual((mixed["quality"], mixed["raw_value"]), (other["quality"], mixed["raw_value"]))  # scored as before
        self.assertNotIn("nationalRailMixed", other)
        self.assertEqual((mixed["routeType"], other["routeType"]), ("overground", "tube"))  # the margin to read
        self.assertNotIn("nationalRailNotModelled", mixed)
        cycled = [row for row in personal_places.place_rows(connection, OLD_RELEASE, [{**OFFICE, "mode": "cycle"}])
                  if row["geography_id"] == "uk:lsoa:E01000004"]
        self.assertNotIn("nationalRailMixed", cycled[0])  # the train is not one of a cycle's minutes

    def test_rail_breakdown_changes_unknown(self):
        # Row 3: Blackheath read "23 min, 0 changes" though no direct train exists: the estimate cannot know the
        # changes, so it says null, never 0.
        rail = personal_places.rail_breakdown(10.0, 6.0)
        self.assertIsNone(rail["changes"])
        self.assertNotIn("change", rail)
        self.assertAlmostEqual(sum(value for key, value in rail.items() if key != "changes"),
                               personal_places.rail_estimate_minutes(10.0, 6.0), delta=0.2)
        transit = personal_places.transit_breakdown(60.0, 6.0)  # over 40 km: a change is allowed for, count unknown
        self.assertIsNone(transit["changes"])
        self.assertEqual(transit["change"], personal_places.LONG_INTERCHANGE_MINUTES)
        self.assertNotIn("change", personal_places.transit_breakdown(10.0, 6.0))  # no 0-minute change to misread
        self.assertIsNone(personal_places.transit_breakdown(10.0, 6.0)["changes"])
        self.assertEqual(personal_places.transit_breakdown(0.5, 6.0)["changes"], 0)  # walked all the way


    def _east_village(self):
        # 2026-11-09 feedback (F1): East Village E20 (prod uk:lsoa:E01034213) to an office on Clifton St EC2A read 49
        # min and fell out of a 45-minute must; TfL's Journey Planner (get_commute, Wed 08:30) said 40, range 32-40.
        # Hub medians are prod's (modelledValue of a pin on each hub): Shoreditch High Street 41 (TfL 32), Liverpool
        # Street 36 (TfL 33), Old Street 46 (TfL 40). The fixture's E01000004 stands at East Village's routing point;
        # E01000005 is an area whose range misses the limit too; E01000006 is in no hub's matrix.
        from tests.test_commute import _connection
        from tests.test_production_evidence import OLD_RELEASE

        connection = _connection()
        connection.area_points = [
            {"geography_id": "uk:lsoa:E01000004", "name": "East Village", "lon": -0.01287, "lat": 51.54906,
             "station_walk": 9.0},
            {"geography_id": "uk:lsoa:E01000005", "name": "Further out", "lon": 0.05, "lat": 51.56,
             "station_walk": 9.0},
            {"geography_id": "uk:lsoa:E01000006", "name": "Unrouted", "lon": 0.0, "lat": 51.55, "station_walk": 9.0}]
        connection.nr_stations = [
            {"geography_id": area, "name": name, "modes": modes}
            for area in ("uk:lsoa:E01000004", "uk:lsoa:E01000005")
            for name, modes in (("Stratford International", ["dlr", "national-rail"]),
                                ("Stratford", ["tube", "elizabeth-line", "dlr", "overground", "national-rail"]))]
        connection.commute_hubs = [
            {"id": "shoreditch-high-street", "name": "Shoreditch High Street", "station_id": "osm:shs",
             "latitude": 51.523253, "longitude": -0.074467},
            {"id": "old-street", "name": "Old Street", "station_id": "osm:os", "latitude": 51.525628,
             "longitude": -0.087609},
            {"id": "liverpool-street", "name": "Liverpool Street", "station_id": "osm:ls", "latitude": 51.517663,
             "longitude": -0.084481}]
        connection.hub_minutes = {}
        for area, (shs, old, lst) in {"uk:lsoa:E01000004": (41, 46, 36), "uk:lsoa:E01000005": (62, 66, 60)}.items():
            for hub, median in (("shoreditch-high-street", shs), ("old-street", old), ("liverpool-street", lst)):
                connection.hub_minutes[(area, hub, "transit")] = (median, median - 4, median + 6)
        office = {"id": "office", "label": "Clifton St", "mode": "transit", "targetMinutes": 45, "must": True,
                  "weight": 5, "target": {"kind": "point", "latitude": 51.524001, "longitude": -0.081165}}
        rows = personal_places.place_rows(connection, OLD_RELEASE, [office])
        return connection, office, rows

    def test_pin_minutes_match_commute_east_village_clifton_st(self):
        from area_api import commute, decision

        connection, office, rows = self._east_village()
        row = next(row for row in rows if row["geography_id"] == "uk:lsoa:E01000004")
        # The quickest hub within reach, not the nearest: Liverpool Street 36 + a 12-minute walk, not 41 + 7.7.
        self.assertEqual((row["via_hub"], row["raw_value"]), ("liverpool-street", 48.0))
        self.assertEqual(row["fact"]["range"], [38, 59])  # tube margin above, National Rail beside it below
        fact = commute.commute_fact(connection, commute.active_network(connection), None, "uk:lsoa:E01000004", office)
        self.assertEqual((fact["value"], fact["range"]), (48, [38, 59]))  # get_commute leads with the same number

        profile = _profile(places=[office])
        pack = matching.build_match_pack(profile, rows)
        decision.annotate(pack, [office], rows)
        result = next(r for r in pack["values"] if r["geographyId"] == "uk:lsoa:E01000004")
        component = next(c for c in result["components"] if c["factorId"] == "place:office")
        # The median misses 45, the range's quick end does not: in, unverified, the median still shown.
        self.assertFalse(result["excluded"])
        self.assertIs(component["withinRangeLow"], True)
        self.assertEqual(component["rawValue"], 48.0)
        self.assertEqual(decision.area_tier(result), ("unverified", ["within-range-low"]))
        self.assertEqual(component["rangeLow"], 38)  # the web re-scores a moved limit with it
        from area_api import home_search

        caveats = home_search._place_caveats([{**component, "geographyId": "uk:lsoa:E01000004"}])
        self.assertTrue(any("may be within" in caveat and "fact.verifyUrl" in caveat for caveat in caveats), caveats)

    def test_pin_range_low_over_the_limit_still_excluded(self):
        connection, office, rows = self._east_village()
        row = next(row for row in rows if row["geography_id"] == "uk:lsoa:E01000005")
        self.assertGreater(row["fact"]["range"][0], 45)
        pack = matching.build_match_pack(_profile(places=[office]), rows)
        result = next(r for r in pack["values"] if r["geographyId"] == "uk:lsoa:E01000005")
        self.assertTrue(result["excluded"])
        self.assertEqual(result["unmetLimits"], ["place:office:outside"])
        self.assertNotIn("withinRangeLow", next(c for c in result["components"] if c["factorId"] == "place:office"))

    def test_pin_beyond_hub_snap_keeps_lower_bound(self):
        from tests.test_production_evidence import OLD_RELEASE

        connection, office, rows = self._east_village()
        # Pinned near the hubs: an area in no hub's matrix keeps the fastest-it-could-be lower bound.
        unrouted = next(row for row in rows if row["geography_id"] == "uk:lsoa:E01000006")
        self.assertEqual((unrouted.get("lowerBound"), unrouted["quality"]), (True, "fallback"))
        # Pinned 3 km from every hub: no hub is tried, every area reads the straight-line estimate.
        far = {**office, "target": {"kind": "point", "latitude": 51.524001 + 0.027, "longitude": -0.081165 - 0.03}}
        far_rows = personal_places.place_rows(connection, OLD_RELEASE, [far])
        self.assertTrue(far_rows)
        self.assertTrue(all(row["quality"] == "fallback" and "via_hub" not in row for row in far_rows))
        # Review Focus 1: the straight-line fallback never becomes the quicker answer. No range low is read off an
        # estimate, and an area whose estimate misses the must is still out.
        pack = matching.build_match_pack(_profile(places=[far]), far_rows)
        components = [c for r in pack["values"] for c in r["components"] if c["factorId"] == "place:office"]
        self.assertTrue(components)
        self.assertFalse(any("rangeLow" in c or "withinRangeLow" in c for c in components))
        for result in pack["values"]:
            office = next(c for c in result["components"] if c["factorId"] == "place:office")
            self.assertEqual(result["excluded"], office["rawValue"] > 45, result["geographyId"])

if __name__ == "__main__":
    unittest.main()
