"""IndexNow after a release goes live (deploy/tools/indexnow.py, release_guard.finish): which URLs, the key, and
that a failed ping never fails the activation."""
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

DEPLOY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEPLOY / "tools"))

import indexnow  # noqa: E402

SITEMAP = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>https://getcloseknit.com/</loc></url>
<url><loc>https://getcloseknit.com/area/lad/E09000001</loc><lastmod>2026-10-28</lastmod></url>
<url><loc>https://getcloseknit.com/schools?borough=a&amp;phase=b</loc></url>
<url><loc>https://getcloseknit.com/area/lad/E09000001</loc></url>
<url><loc>https://elsewhere.example/page</loc></url>
</urlset>"""
INDEX = """<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<sitemap><loc>https://getcloseknit.com/sitemap.xml</loc><lastmod>2026-10-28</lastmod></sitemap>
<sitemap><loc>https://getcloseknit.com/area/sitemap/1.xml</loc><lastmod>2026-10-28</lastmod></sitemap>
<sitemap><loc>https://elsewhere.example/sitemap.xml</loc></sitemap>
</sitemapindex>"""
SHARD = """<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>https://getcloseknit.com/sector/n5-1</loc><lastmod>2026-10-28</lastmod></url>
<url><loc>https://getcloseknit.com/area/lsoa/E01000001</loc><lastmod>2026-10-28</lastmod></url>
</urlset>"""
SITES = {"https://getcloseknit.com/sitemap-index.xml": INDEX, "https://getcloseknit.com/sitemap.xml": SITEMAP,
         "https://getcloseknit.com/area/sitemap/1.xml": SHARD}
# The main sitemap's 3 pages, the shard's 2, and the index and its 2 sitemaps on our host.
ALL = 3 + 2 + 3
ENV = {"CLOSE_KNIT_INDEXNOW_KEY": "0123456789abcdef", "CLOSE_KNIT_PUBLIC_URL": "https://getcloseknit.com/"}


class IndexNowTests(unittest.TestCase):
    def setUp(self):
        # Never the real deploy/.indexnow-sent.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.stamp = Path(tmp.name) / "sent"
        self.seen = Path(tmp.name) / "urls"
        self.paused = []
        for name, value in (("DEFAULT_STAMP", self.stamp), ("DEFAULT_SEEN", self.seen),
                            ("_sleep", self.paused.append)):
            patcher = mock.patch.object(indexnow, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def ping(self, environ, get=SITES.__getitem__, **kwargs):
        sent = []
        out = io.StringIO()
        with redirect_stdout(out):
            count = indexnow.ping(environ, get=get, post=lambda body: sent.append(body) or 200, **kwargs)
        return count, sent, out.getvalue()

    def test_the_sitemaps_pages_on_our_host_once_each(self):
        self.assertEqual(indexnow.sitemap_urls(SITEMAP, "getcloseknit.com"), [
            "https://getcloseknit.com/", "https://getcloseknit.com/area/lad/E09000001",
            "https://getcloseknit.com/schools?borough=a&phase=b"])

    def test_every_sitemap_of_the_index_and_the_sitemaps_themselves_with_the_key(self):
        asked = []
        count, sent, _ = self.ping(ENV, get=lambda url: asked.append(url) or SITES[url])
        self.assertEqual(asked, ["https://getcloseknit.com/sitemap-index.xml", "https://getcloseknit.com/sitemap.xml",
                                 "https://getcloseknit.com/area/sitemap/1.xml"], "never another host's")
        self.assertEqual(count, ALL)
        self.assertEqual(sent, [{"host": "getcloseknit.com", "key": "0123456789abcdef",
                                 "keyLocation": "https://getcloseknit.com/indexnow-key.txt", "urlList": [
                                     "https://getcloseknit.com/sitemap-index.xml", "https://getcloseknit.com/sitemap.xml",
                                     "https://getcloseknit.com/area/sitemap/1.xml", "https://getcloseknit.com/",
                                     "https://getcloseknit.com/area/lad/E09000001",
                                     "https://getcloseknit.com/schools?borough=a&phase=b",
                                     "https://getcloseknit.com/sector/n5-1", "https://getcloseknit.com/area/lsoa/E01000001"]}])

    def test_later_sends_carry_only_new_and_changed_pages(self):
        first = datetime(2026, 10, 30, 9, tzinfo=timezone.utc)
        self.assertEqual(self.ping(ENV, now=first)[0], ALL)
        moved = dict(SITES)
        moved["https://getcloseknit.com/area/sitemap/1.xml"] = SHARD.replace("2026-10-28", "2026-10-31") + \
            "<url><loc>https://getcloseknit.com/area/lsoa/E01000002</loc></url>"
        count, sent, _ = self.ping(ENV, get=moved.__getitem__, now=first + timedelta(days=1))
        self.assertEqual(sent[0]["urlList"][3:], ["https://getcloseknit.com/sector/n5-1",
                                                  "https://getcloseknit.com/area/lsoa/E01000001",
                                                  "https://getcloseknit.com/area/lsoa/E01000002"],
                         "the shard's changed pages and its new one; the main sitemap's pages are unchanged")
        self.assertEqual(count, 6)

    def test_many_urls_go_in_requests_of_at_most_max_urls_and_the_rest_next_time(self):
        many = "".join(f"<url><loc>https://getcloseknit.com/school/{n}</loc></url>" for n in range(25))
        sites = {"https://getcloseknit.com/sitemap-index.xml":
                 "<sitemap><loc>https://getcloseknit.com/sitemap.xml</loc></sitemap>",
                 "https://getcloseknit.com/sitemap.xml": many}
        with mock.patch.object(indexnow, "MAX_URLS", 10), mock.patch.object(indexnow, "MAX_TOTAL", 20):
            count, sent, _ = self.ping(ENV, get=sites.__getitem__)
            self.assertEqual([len(body["urlList"]) for body in sent], [10, 10])
            self.assertEqual(count, 20)
            later = self.ping(ENV, get=sites.__getitem__, now=datetime.now(timezone.utc) + timedelta(days=1))
            self.assertEqual(later[0], 2 + 7, "the 2 sitemaps and the 7 pages left over")

    def test_new_pages_go_before_changed_ones_so_a_site_past_the_cap_gets_every_page_sent(self):
        def site(day):
            shards = [f"https://getcloseknit.com/s{n}.xml" for n in range(3)]
            pages = {shard: "".join(f"<url><loc>https://getcloseknit.com/p{n}-{i}</loc><lastmod>{day}</lastmod></url>"
                                    for i in range(10)) for n, shard in enumerate(shards)}
            return {"https://getcloseknit.com/sitemap-index.xml":
                    "".join(f"<sitemap><loc>{shard}</loc></sitemap>" for shard in shards), **pages}

        first = datetime(2026, 10, 30, 9, tzinfo=timezone.utc)
        sent_pages = []
        with mock.patch.object(indexnow, "MAX_TOTAL", 14), mock.patch.object(indexnow, "MAX_CHANGED", 2):
            for day in range(4):  # a release a day, every page's lastmod its day
                now = first + timedelta(days=day)
                _, sent, _ = self.ping(ENV, get=site(now.date().isoformat()).__getitem__, now=now)
                sent_pages.append([url for url in sent[0]["urlList"] if "/p" in url])
        page = "https://getcloseknit.com/p{}-{}".format
        self.assertEqual(sent_pages[0], [page(0, i) for i in range(10)])
        self.assertEqual(sent_pages[1], [page(0, 0), page(0, 1), *[page(1, i) for i in range(8)]],
                         "at most MAX_CHANGED changed pages, then the new ones")
        self.assertEqual({url for day in sent_pages for url in day}, {page(n, i) for n in range(3) for i in range(10)},
                         "every page reached IndexNow")

    def test_the_walk_is_paced_and_a_failing_sitemap_is_skipped(self):
        def get(url):
            if url.endswith("/sitemap.xml"):
                raise OSError("HTTP Error 500")
            return SITES[url]

        count, sent, out = self.ping(ENV, get=get)
        self.assertEqual(sent[0]["urlList"], ["https://getcloseknit.com/sitemap-index.xml",
                                              "https://getcloseknit.com/sitemap.xml",
                                              "https://getcloseknit.com/area/sitemap/1.xml",
                                              "https://getcloseknit.com/sector/n5-1",
                                              "https://getcloseknit.com/area/lsoa/E01000001"])
        self.assertIn("1 sitemap could not be read", out)
        self.assertEqual(self.paused, [indexnow.READ_GAP_SECONDS] * 2, "a pause before each sitemap read")
        self.assertLess(60 / indexnow.READ_GAP_SECONDS, 120, "below the API's 120 reads a minute for one address")

    def test_nothing_is_sent_without_a_valid_key_or_origin(self):
        for environ in ({}, {"CLOSE_KNIT_PUBLIC_URL": "https://getcloseknit.com"},
                        dict(ENV, CLOSE_KNIT_INDEXNOW_KEY="short"), dict(ENV, CLOSE_KNIT_INDEXNOW_KEY="has space x")):
            count, sent, out = self.ping(environ)
            self.assertEqual((count, sent), (0, []), environ)
            self.assertIn("skipped", out)

    def test_a_failed_read_or_post_is_printed_never_raised(self):
        def fail(*_):
            raise OSError("401 Unauthorized")

        for kwargs in ({"get": fail}, {}):
            out = io.StringIO()
            with redirect_stdout(out):
                count = indexnow.ping(ENV, get=kwargs.get("get", SITES.__getitem__), post=fail)
            self.assertEqual(count, 0)
            self.assertIn("not sent", out.getvalue())

    def test_a_dry_run_sends_nothing(self):
        count, sent, out = self.ping(ENV, dry_run=True)
        self.assertEqual((count, sent), (ALL, []))
        self.assertIn(f"would send {ALL}", out)

    def test_at_most_once_per_24_hours(self):
        first = datetime(2026, 10, 30, 9, tzinfo=timezone.utc)
        self.assertEqual(self.ping(ENV, now=first)[0], ALL)
        self.assertEqual(indexnow.last_sent(self.stamp), first)
        # A second release the same day sends nothing, and keeps the first send's time.
        count, sent, out = self.ping(ENV, now=first + timedelta(hours=23))
        self.assertEqual((count, sent), (0, []))
        self.assertIn("at most once per 24 h", out)
        self.assertEqual(indexnow.last_sent(self.stamp), first)
        self.assertEqual(self.ping(ENV, now=first + timedelta(hours=24))[0], 3, "the sitemaps alone: nothing changed")
        self.assertEqual(indexnow.last_sent(self.stamp), first + timedelta(hours=24))

    def test_a_failed_or_dry_run_send_keeps_no_time(self):
        def fail(*_):
            raise OSError("503")

        with redirect_stdout(io.StringIO()):
            indexnow.ping(ENV, get=SITES.__getitem__, post=fail)
        self.ping(ENV, dry_run=True)
        self.assertFalse(self.stamp.exists())
        self.assertFalse(self.seen.exists())
        # An unreadable stamp is "never sent".
        self.stamp.write_text("yesterday\n")
        self.assertEqual(self.ping(ENV)[0], ALL)

    def test_the_stamp_can_live_elsewhere(self):
        elsewhere = self.stamp.with_name("elsewhere")
        self.ping(dict(ENV, CLOSE_KNIT_INDEXNOW_STAMP=str(elsewhere)))
        self.assertTrue(elsewhere.exists())
        self.assertFalse(self.stamp.exists())

    def test_release_guard_pings_after_it_activates(self):
        source = (DEPLOY / "tools" / "release_guard.py").read_text()
        finish = source[source.index("def finish("):source.index("def main(")]
        self.assertLess(finish.index("activate(cur, release_id"), finish.index("indexnow.ping(environ)"))

    def test_the_web_container_gets_the_key(self):
        compose = (DEPLOY / "docker-compose.yml").read_text()
        web = compose[compose.index("\n  web:"):compose.index("\n  api:")]
        self.assertIn("CLOSE_KNIT_INDEXNOW_KEY: ${CLOSE_KNIT_INDEXNOW_KEY:-}", web)


class DailySendTests(unittest.TestCase):
    def test_ship_installs_the_daily_send_and_it_reads_only_two_values(self):
        deploy = Path(__file__).resolve().parents[1]
        ship = (deploy / "ship.sh").read_text()
        script = deploy / "tools" / "indexnow.sh"
        self.assertIn('line="20 5 * * * cd /srv/close-knit/deploy && tools/indexnow.sh', ship)
        self.assertIn('grep -qF "tools/indexnow.sh"', ship)
        self.assertTrue(os.access(script, os.X_OK))
        self.assertNotRegex(script.read_text(), r"(?m)^\s*(\.|source) ", "the rest of .env stays out of the process")


if __name__ == "__main__":
    unittest.main()
