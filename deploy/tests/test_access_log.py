import re
import unittest
from pathlib import Path

CADDYFILE = (Path(__file__).resolve().parents[1] / "Caddyfile").read_text()


class AccessLogRetentionTest(unittest.TestCase):
    def test_rolled_files_cover_the_30_days_privacy_states(self):
        # Caddy keeps only 10 rolled files unless roll_keep says more; at 50 MiB a file that is under two days.
        keep = int(re.search(r"roll_keep (\d+)", CADDYFILE).group(1))
        self.assertIn("roll_keep_for 720h", CADDYFILE)
        self.assertGreaterEqual(keep, 30 * 10, "room for ~10 rolled files a day for 30 days")


if __name__ == "__main__":
    unittest.main()
