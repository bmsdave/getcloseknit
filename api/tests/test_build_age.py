"""Building age (area-build-age.v1): homes in six eras from VOA, the era most were built in, the card line, in the
evidence envelope."""
import unittest
from contextlib import contextmanager

from area_api import build_age, evidence

PERIODS = {"geography_id": "uk:lsoa:E01002704", "pre_1900": 620, "from_1900": 60, "from_1919": 10, "from_1945": 140,
           "from_1973": 30, "from_2000": 90, "unknown": 20, "total": 970, "period": "2025-03-01",
           "source_release_id": "src-voa-ctsop4-2025-abc123-england"}
SOURCES = [{"id": "src-voa-ctsop4-2025-abc123-england", "source_url": "https://gov.uk/ctsop", "licence": "OGL-3.0",
            "attribution": "VOA"}]


class Loaded:
    def __init__(self, periods=PERIODS):
        self.periods = periods

    def execute(self, sql, params=()):
        if sql.startswith("-- evidence:build-age-sources"):
            return [row for row in SOURCES if row["id"] in params[0]]
        if sql.startswith("-- evidence:build-age-periods"):
            return [self.periods] if self.periods else []
        return [{"exists": 1}]


class ValueTests(unittest.TestCase):
    def test_eras_dominant_and_line(self):
        value = build_age.build_age_value(Loaded(), "uk:lsoa:E01002704")
        self.assertEqual([era["id"] for era in value["eras"]],
                         ["victorian", "edwardian", "interwar", "postwar", "late-20th", "modern"])
        self.assertEqual(value["datedHomes"], 950)
        self.assertEqual(value["homes"], 970)
        self.assertEqual(value["eras"][0], {"id": "victorian", "label": "Georgian & Victorian", "years": "before 1900",
                                            "homes": 620, "share": 0.6526})
        self.assertEqual(value["dominant"]["era"], 1)
        self.assertTrue(value["dominant"]["mostly"])
        self.assertEqual(value["line"], "Mostly Georgian & Victorian (before 1900) · 65%")
        self.assertEqual(value["period"], "2025-03")

    def test_no_era_reaching_half_reads_mixed(self):
        mixed = {**PERIODS, "pre_1900": 100, "from_1919": 380, "from_1945": 300, "from_2000": 120}
        value = build_age.build_age_value(Loaded(mixed), "uk:lsoa:E01002704")
        self.assertEqual(value["dominant"]["id"], "interwar")
        self.assertFalse(value["dominant"]["mostly"])
        self.assertEqual(value["line"], "Mixed, most Interwar (1919–1939) · 38%")

    def test_a_tie_names_the_older_era(self):
        tie = {**PERIODS, "pre_1900": 200, "from_1945": 200, "from_1900": 0, "from_1919": 0, "from_1973": 0,
               "from_2000": 0}
        self.assertEqual(build_age.build_age_value(Loaded(tie), "uk:lsoa:E01002704")["dominant"]["id"], "victorian")

    def test_under_50_dated_homes_has_no_era(self):
        few = {**PERIODS, "pre_1900": 20, "from_1900": 10, "from_1919": 0, "from_1945": 0, "from_1973": 0,
               "from_2000": 10, "unknown": 30, "total": 70}
        value = build_age.build_age_value(Loaded(few), "uk:lsoa:E01002704")
        self.assertIsNone(value["dominant"])
        self.assertIsNone(value["line"])
        self.assertEqual(value["datedHomes"], 40)

    def test_nothing_loaded_is_none(self):
        self.assertIsNone(build_age.build_age_value(Loaded(None), "uk:lsoa:E01002704"))

        class Missing:
            def execute(self, sql, params=()):
                raise RuntimeError("relation area_build_period does not exist")

        self.assertIsNone(build_age.build_age_value(Missing(), "uk:lsoa:E01002704"))


class Reader:
    def __init__(self, connection):
        self.connection = connection

    @contextmanager
    def _connect(self):
        yield self.connection


class EnvelopeTests(unittest.TestCase):
    def setUp(self):
        self._active = evidence._active_release
        evidence._active_release = lambda connection, cancel=None: "rel-test"

    def tearDown(self):
        evidence._active_release = self._active

    def test_envelope_shape(self):
        body = build_age.area_build_age(Reader(Loaded()), "uk:lsoa:E01002704")
        self.assertEqual(set(body), {"schemaVersion", "productReleaseId", "dataMode", "value", "confidence", "evidence",
                                     "sources", "caveats"})
        self.assertEqual(body["schemaVersion"], "area-build-age.v1")
        self.assertEqual(body["confidence"], "high")
        self.assertEqual(body["evidence"][0]["metricId"], "build-age")
        self.assertEqual(body["evidence"][0]["value"], 1)
        self.assertEqual(body["evidence"][0]["sampleCount"], 950)
        self.assertEqual([source["release"] for source in body["sources"]], ["src-voa-ctsop4-2025-abc123-england"])
        self.assertTrue(any("before 1900" in caveat for caveat in body["caveats"]))

    def test_unloaded_area_is_an_empty_envelope(self):
        body = build_age.area_build_age(Reader(Loaded(None)), "uk:lsoa:E01002704")
        self.assertIsNone(body["value"])
        self.assertEqual(body["confidence"], "none")
        self.assertEqual(body["evidence"], [])

    def test_bad_ids_are_refused(self):
        with self.assertRaises(evidence.MalformedQuery):
            build_age.area_build_age(Reader(Loaded()), "E01002704")


if __name__ == "__main__":
    unittest.main()
