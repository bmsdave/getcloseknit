"""The crawler trap's bans outlive a redeploy: production mounts the host's /run/close-knit-bans into api and mcp."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]
PROD = (ROOT / "deploy" / "docker-compose.prod.yml").read_text()
BOOTSTRAP = (ROOT / "deploy" / "bootstrap-host.sh").read_text()
PREFLIGHT = (ROOT / "deploy" / "preflight.sh").read_text()


def service(name: str) -> str:
    match = re.search(rf"^  {name}:\n(.*?)(?=^  \S|^\S|\Z)", PROD, re.M | re.S)
    assert match, name
    return match.group(1)


class BanStoreTests(unittest.TestCase):
    def test_api_and_mcp_mount_the_hosts_ban_directory(self):
        for name in ("api", "mcp"):
            self.assertIn('volumes: !override ["/run/close-knit-bans:/run/close-knit-bans"]', service(name), name)

    def test_the_host_makes_the_directory_at_every_boot_and_preflight_checks_it(self):
        self.assertIn("d /run/close-knit-bans 0700 65532 65532 -", BOOTSTRAP)
        self.assertIn("systemd-tmpfiles --create /etc/tmpfiles.d/close-knit-bans.conf", BOOTSTRAP)
        self.assertIn('stat -c %u:%a /run/close-knit-bans', PREFLIGHT)


if __name__ == "__main__":
    unittest.main()
