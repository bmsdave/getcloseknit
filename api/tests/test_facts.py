"""The typed fact's links (persona-runs/2026-10-30-r4/PLAN.md WS3): a verifyUrl an assistant can open and read, with a
note on how it differs from our own figure."""
import unittest
from urllib.parse import parse_qs, urlsplit

from area_api import facts


class RecordingConnection:
    """execute(sql, params) answers one SQL marker with fixed rows and keeps what it was asked."""

    def __init__(self, rows):
        self.rows, self.calls = rows, []

    def execute(self, sql, params=None):
        self.calls.append((sql, params))
        return iter(self.rows)


class FactLinkTests(unittest.TestCase):
    def test_price_fact_ppd_url(self):
        # 3b: the median's sales on HM Land Registry, as JSON a fetch tool reads: the area's full postcode with the most
        # sales of the type in the window, newest first, and how many sales the median covers.
        estimate = {"estimatedPrice": 450000, "priceBasis": "typical-12m", "homeType": "flat"}
        typical = {"value": 450000, "n": 23, "windowMonths": 12, "geographyId": "uk:lsoa:E01004379"}
        fact = facts.price_fact(estimate, "buy", typical, postcode={"postcode": "E4 9HR", "sales": 6})
        url = urlsplit(fact["verifyUrl"])
        self.assertEqual(f"{url.scheme}://{url.netloc}{url.path}",
                         "https://landregistry.data.gov.uk/data/ppi/transaction-record.json")
        self.assertEqual(parse_qs(url.query), {"propertyAddress.postcode": ["E4 9HR"], "_pageSize": ["50"],
                                               "_sort": ["-transactionDate"]})
        self.assertEqual(fact["verifyNote"], "sales on this postcode; the median covers 23 sales")
        # A ballpark links the same sales and says it is no median; no postcode, no link.
        ballpark = facts.price_fact({"estimatedPrice": 400000, "priceBasis": "ballpark-ppm"}, "buy", None,
                                    postcode={"postcode": "E4 9HR", "sales": 6})
        self.assertIn("E4%209HR", ballpark["verifyUrl"])
        self.assertIn("estimate", ballpark["verifyNote"])
        self.assertIsNone(facts.price_fact(estimate, "buy", typical)["verifyUrl"])
        self.assertNotIn("verifyNote", facts.price_fact(estimate, "buy", typical))

        connection = RecordingConnection([{"geography_id": "uk:lsoa:E01004379", "postcode": "E4 9HR", "sales": 6}])
        found = facts.price_postcodes(connection, ["uk:lsoa:E01004379"], "house")
        self.assertEqual(found, {"uk:lsoa:E01004379": {"postcode": "E4 9HR", "sales": 6}})
        sql, params = connection.calls[0]
        self.assertIn("-- facts:price-postcode", sql)
        self.assertEqual((params["ids"], params["codes"]), (["uk:lsoa:E01004379"], ["D", "S", "T"]))
        self.assertEqual(facts.price_postcodes(connection, [], "flat"), {})

    def test_crime_verify_url_public_point(self):
        # 3c: police.uk's street-level crimes around the LSOA's public point (the same point the routing uses), one
        # month; the note says how that differs from our 12-month rate.
        url = facts.crime_verify_url(51.6098886, -0.0020415, "2026-08")
        self.assertEqual(url, "https://data.police.uk/api/crimes-street/all-crime?lat=51.60989&lng=-0.00204&date=2026-08")
        self.assertTrue(facts.crime_verify_url(51.6, -0.002, "2026-08-31").endswith("&date=2026-08"))
        self.assertNotIn("date=", facts.crime_verify_url(51.6, -0.002, None))  # police.uk's latest month
        self.assertIsNone(facts.crime_verify_url(None, -0.002, "2026-08"))
        self.assertEqual(facts.CRIME_VERIFY_NOTE,
                         "1-mile radius, one month; our figure is 12 months per 1,000 residents in the LSOA")


if __name__ == "__main__":
    unittest.main()
