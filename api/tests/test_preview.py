"""The owner's preview on a public site (FLAGS.md CLOSE_KNIT_PREVIEW_KEY): the key turns the named flags on for its
own requests only, and those answers are never kept by a shared cache."""
import os
import unittest
from unittest import mock

from tests.test_reach import EVERY_FLAG, FIRST, ReachRouteBase

try:
    from area_api import feature_flags
except ImportError:  # pragma: no cover - dependency-free environments
    feature_flags = None

KEY = "k" * 40
PUBLIC_PREVIEW = {"CLOSE_KNIT_ACCESS": "public", "CLOSE_KNIT_PREVIEW_KEY": KEY,
                  "CLOSE_KNIT_PREVIEW_FLAGS": "CLOSE_KNIT_REACH_MAP, CLOSE_KNIT_REACH_WEAK_BANDS,MCP_DATA"}


class PreviewFlags(unittest.TestCase):
    def flags(self, sent, **env):
        with mock.patch.dict(os.environ, {**PUBLIC_PREVIEW, **env}):
            return feature_flags.preview_flags(sent)

    def test_the_key_names_only_ordinary_flags(self):
        self.assertEqual(self.flags(KEY), {"CLOSE_KNIT_REACH_MAP", "CLOSE_KNIT_REACH_WEAK_BANDS"})

    def test_a_wrong_short_or_missing_key_opens_nothing(self):
        self.assertEqual(self.flags(KEY + "x"), frozenset())
        self.assertEqual(self.flags(None), frozenset())
        self.assertEqual(self.flags("short", CLOSE_KNIT_PREVIEW_KEY="short"), frozenset())
        self.assertEqual(self.flags("", CLOSE_KNIT_PREVIEW_KEY=""), frozenset())

    def test_the_preview_is_this_request_alone_and_never_the_open_mcp(self):
        flags = self.flags(KEY)
        with mock.patch.dict(os.environ, PUBLIC_PREVIEW):
            self.assertFalse(feature_flags.reach_map())
            with feature_flags.previewing(flags):
                self.assertTrue(feature_flags.reach_map())
                with feature_flags.public_call():
                    self.assertFalse(feature_flags.reach_map())
            self.assertFalse(feature_flags.reach_map())


class PreviewRoutes(ReachRouteBase):
    """Persona: the owner opens the reach map on the public site; a stranger at the same moment sees it withheld."""

    def env(self):
        return {**PUBLIC_PREVIEW, **{name: "" for name in EVERY_FLAG}}

    def get(self, path, key=None):
        headers = {"X-Close-Knit-Preview": key} if key else {}
        with mock.patch.dict(os.environ, self.env()):
            return self.client.get(path, headers=headers)

    def test_the_owner_sees_reach_and_nothing_keeps_it(self):
        for path in ("/api/v1/reach/meta", f"/api/v1/reach/rows/{FIRST}"):
            answer = self.get(path, KEY)
            self.assertEqual(answer.status_code, 200, answer.text)
            self.assertTrue(answer.json()["available"], path)
            self.assertEqual(answer.headers["cache-control"], "private, no-store", path)

    def test_a_stranger_and_a_wrong_key_see_it_withheld(self):
        for key in (None, "x" * 40):
            meta = self.get("/api/v1/reach/meta", key).json()
            row = self.get(f"/api/v1/reach/rows/{FIRST}", key).json()
            self.assertEqual((meta["available"], meta["order"]), (False, None), key)
            self.assertEqual((row["available"], row["withheld"], row["p50"]), (False, ["reachMap"], None), key)


if feature_flags is None:  # pragma: no cover
    PreviewFlags = unittest.skip("dependencies are not installed")(PreviewFlags)

if __name__ == "__main__":
    unittest.main()
