"""The ChatGPT plugin ZIP the owner uploads (docs/assistants-2026-10) must match its sources: the manifests in
agents/chatgpt/plugin, the Claude plugin's find-a-home skill and its icon."""
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLAUDE = ROOT / "agents" / "claude" / "plugin"
ZIP = ROOT / "docs" / "assistants-2026-10" / "close-knit-chatgpt-plugin.zip"


class ChatGPTPluginZipTests(unittest.TestCase):
    def test_zip_matches_its_sources(self):
        source = {name: (ROOT / "agents" / "chatgpt" / "plugin" / name).read_bytes()
                  for name in ("plugin.json", "mcp.json")}
        source["assets/logo.png"] = (CLAUDE / ".claude-plugin" / "icon.png").read_bytes()
        source.update({str(path.relative_to(CLAUDE)): path.read_bytes()
                       for path in (CLAUDE / "skills").rglob("*") if path.is_file() and path.name != ".DS_Store"})
        with zipfile.ZipFile(ZIP) as archive:
            packed = {name: archive.read(name) for name in archive.namelist() if not name.endswith("/")}
        self.assertEqual(packed, source, "rebuild: agents/chatgpt/build-plugin-zip.sh")


if __name__ == "__main__":
    unittest.main()
