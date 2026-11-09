"""verifyUrls on get's items (r5 V-verify-urls): the publisher's page for the place, so every figure can be checked."""
import unittest

from area_api import data_get, verify_links
from area_api.data_get import GetInput
from area_api.data_ids import Named, parse

from data_api_fixture import LAD, LSOA, Reader, context, fixture_routes, standouts_for

POINT = {"lat": 51.53, "lng": -0.14, "easting": 529000, "northing": 183000}


class LinksTest(unittest.TestCase):
    def test_an_area_links_ons_police_uk_and_the_ea_map(self):
        reader = Reader(answers={"verify-links:area-point": [POINT]})
        urls = verify_links.links(reader, Named(parse(LSOA), "Camden 001A", LSOA))
        self.assertEqual(urls, {
            "area": "https://www.ons.gov.uk/explore-local-statistics/areas/E01000900",
            "crime": "https://data.police.uk/api/crimes-street/all-crime?lat=51.53000&lng=-0.14000",
            "flood": "https://check-long-term-flood-risk.service.gov.uk/map?easting=529000&northing=183000"})

    def test_a_borough_links_only_its_ons_page(self):
        urls = verify_links.links(Reader(), Named(parse(LAD), "Camden", LAD))
        self.assertEqual(urls, {"area": "https://www.ons.gov.uk/explore-local-statistics/areas/E09000007"})

    def test_a_postcode_adds_land_registry_sales_on_it(self):
        reader = Reader(answers={"verify-links:postcode-point": [POINT]})
        urls = verify_links.links(reader, Named(parse("pc:SE15 4QY"), "SE15 4QY", "uk:lsoa:E01004063"))
        self.assertEqual(urls["area"], "https://www.ons.gov.uk/explore-local-statistics/areas/E01004063")
        self.assertTrue(urls["prices"].startswith("https://landregistry.data.gov.uk/data/ppi/transaction-record.json?"))
        self.assertIn("SE15%204QY", urls["prices"])
        self.assertIn("flood", urls)

    def test_a_school_links_ofsted_and_dfe(self):
        urls = verify_links.links(Reader(), Named(parse("school:137418"), "The Ursuline Academy Ilford"))
        self.assertEqual(urls, {"ofsted": "https://reports.ofsted.gov.uk/provider/ELS/137418",
                                "results": "https://www.compare-school-performance.service.gov.uk/school/137418"})

    def test_no_point_drops_only_the_links_that_need_one(self):
        urls = verify_links.links(Reader(), Named(parse(LSOA), "Camden 001A", LSOA))
        self.assertEqual(list(urls), ["area"])

    def test_planning_entity(self):
        self.assertEqual(verify_links.planning_entity_url("pd:7010006756"),
                         "https://www.planning.data.gov.uk/entity/7010006756")
        self.assertIsNone(verify_links.planning_entity_url(None))


class GetCarriesLinksTest(unittest.TestCase):
    def test_every_get_item_carries_its_verify_urls(self):
        reader = Reader(answers={"verify-links:area-point": [POINT]})
        with fixture_routes(standouts=lambda r, area_id, cancel=None: standouts_for(area_id)):
            body = data_get.get(context(reader), GetInput(ids=[LSOA, LAD]))
        lsoa, lad = body["value"]["items"]
        self.assertEqual(set(lsoa["verifyUrls"]), {"area", "crime", "flood"})
        self.assertEqual(list(lad["verifyUrls"]), ["area"])
        # police.uk's page counts a mile around the point for one month: say once that it is not our figure.
        self.assertEqual(sum("verifyUrls.crime" in caveat for caveat in body["caveats"]), 1)


if __name__ == "__main__":
    unittest.main()
