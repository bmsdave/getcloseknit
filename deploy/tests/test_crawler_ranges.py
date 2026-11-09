"""The crawlers' published ranges: one source (api/area_api/crawler_ranges.py) the deploy tools can read under python3 -I,
and the daily check (deploy/tools/crawler_ranges_check.py) that says when an operator's list moved and never changes it."""
import ipaddress
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "deploy" / "tools"))
import crawler_ranges_check  # noqa: E402

DEPLOY = ROOT / "deploy"
A, B, C = "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32"


def document(*prefixes: str) -> bytes:
    rows = [{"ipv6Prefix" if ":" in prefix else "ipv4Prefix": prefix} for prefix in prefixes]
    return json.dumps({"creationTime": "2026-11-04T00:00:00", "prefixes": rows}).encode()


class CompareTests(unittest.TestCase):
    def check(self, held: tuple[str, ...], answer) -> tuple[int, list[str]]:
        def read(url: str) -> bytes:
            if isinstance(answer, Exception):
                raise answer
            return answer
        return crawler_ranges_check.check((("Someone", "https://example.com/bots.json", held),), read)

    def test_the_same_list_in_any_order_is_no_difference(self):
        status, report = self.check((A, B, C), document(C, A, B))
        self.assertEqual(status, crawler_ranges_check.SAME)
        self.assertEqual(report, [])

    def test_a_prefix_written_another_way_is_the_same_prefix(self):
        self.assertEqual(self.check(("2001:DB8::/32",), document(C))[0], crawler_ranges_check.SAME)

    def test_a_new_stamp_with_the_same_prefixes_is_no_difference(self):
        # Google rewrites its files daily: only the entries say the list moved.
        self.assertEqual(self.check((A,), document(A).replace(b"2026-11-04", b"2030-01-01"))[0], crawler_ranges_check.SAME)

    def test_a_difference_names_what_was_added_and_what_went(self):
        status, report = self.check((A, B), document(B, C))
        self.assertEqual(status, crawler_ranges_check.CHANGED)
        self.assertIn("CHANGED", report[0])
        self.assertIn("https://example.com/bots.json", report[0])
        self.assertIn(f"  + {C}", report)
        self.assertIn(f"  - {A}", report)

    def test_a_source_that_cannot_be_read_is_not_a_change(self):
        for answer in (OSError("timed out"), b"<html>challenge</html>", json.dumps({"prefixes": []}).encode()):
            with self.subTest(answer=answer):
                status, report = self.check((A,), answer)
                self.assertEqual(status, crawler_ranges_check.UNREADABLE)
                self.assertIn("UNREADABLE", report[0])
                self.assertNotIn("CHANGED", " ".join(report))

    def test_a_change_outranks_a_source_that_cannot_be_read(self):
        answers = {"https://a.example/x.json": document(C)}

        def read(url: str) -> bytes:
            if url not in answers:
                raise OSError("refused")
            return answers[url]
        status, report = crawler_ranges_check.check((("A", "https://a.example/x.json", (A,)),
                                                     ("B", "https://b.example/x.json", (B,))), read)
        self.assertEqual(status, crawler_ranges_check.CHANGED)
        self.assertEqual(sum(row.startswith("UNREADABLE") for row in report), 1)


class SharedRangesTests(unittest.TestCase):
    def test_the_tools_read_the_ranges_under_python_isolated_from_any_folder(self):
        code = ("import sys; sys.path.insert(0, 'deploy/tools'); import crawler_daily, crawler_ranges_check; "
                "print(len(crawler_daily.PUBLISHED), len(crawler_ranges_check.SOURCES))")
        run = subprocess.run([sys.executable, "-I", "-c", code], cwd=ROOT, capture_output=True, text=True, check=True)
        self.assertTrue(all(int(number) > 0 for number in run.stdout.split()), run.stdout)

    def test_every_source_is_read_from_its_operator_and_every_prefix_parses(self):
        for name, url, held in crawler_ranges_check.SOURCES:
            with self.subTest(name=name):
                self.assertTrue(url.startswith("https://"))
                self.assertTrue(held)
                for prefix in held:
                    ipaddress.ip_network(prefix)


class ScheduleTests(unittest.TestCase):
    def test_ship_installs_the_daily_check_logging_to_the_backups_folder(self):
        ship = (DEPLOY / "ship.sh").read_text()
        self.assertIn("tools/crawler-ranges-check.sh >> /srv/backups/crawler-ranges.out 2>&1", ship)
        self.assertIn('grep -qF "tools/crawler-ranges-check.sh"', ship)

    def test_preflight_warns_and_never_fails_on_it(self):
        preflight = (DEPLOY / "preflight.sh").read_text()
        section = preflight[preflight.index('echo "== Crawler ranges'):]
        section = section[:section.index('echo "==', 10)]
        self.assertIn("crawler_ranges_check.py", section)
        self.assertIn("warn ", section)
        self.assertNotIn("fail ", section)

    def test_the_wrapper_alerts_the_owner_only_on_a_real_change(self):
        script = (DEPLOY / "tools" / "crawler-ranges-check.sh").read_text()
        self.assertIn("python3 -I tools/crawler_ranges_check.py", script)
        self.assertIn('[ "$status" = 1 ]', script)
        self.assertIn("area_api.notify alert crawler-ranges", script)


if __name__ == "__main__":
    unittest.main()
