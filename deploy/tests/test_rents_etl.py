"""ONS private rents (etl_rents.py): borough_rent and typical-rent go live in one staged release."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import etl_rents  # noqa: E402


class PublishTests(unittest.TestCase):
    """2026-10-30: the load wrote src-ons-pipr-2026-10-england rows no release held (typical-rent at 0 everywhere)."""

    def test_the_new_source_is_staged_in_place_of_the_earlier_ones(self):
        executed = []

        class Cursor:
            def execute(self, sql, params=None):
                executed.append((sql, params))
                if sql is etl_rents.EARLIER_SQL:
                    return iter([{"id": "src-ons-pipr-2026-09-england"}, {"id": "src-ons-pipr-2026-10-england"}])
                return iter(())

        calls = {}
        fake = type(sys)("stage_release")
        fake.stage = lambda cur, label, new, replace=(): calls.update(label=label, new=new, replace=replace) or "rel-x"
        with mock.patch.dict(sys.modules, {"stage_release": fake}), \
                mock.patch.object(etl_rents.rents, "write", lambda cur: "src-ons-pipr-2026-10-england"):
            self.assertEqual(etl_rents.publish(Cursor()), "rel-x")
        self.assertEqual(calls, {"label": "rents", "new": ["src-ons-pipr-2026-10-england"],
                                 "replace": ("src-ons-pipr-2026-09-england",)})
        self.assertIn(("SELECT rebuild_typical_rent(%s)", ("src-ons-pipr-2026-10-england",)), executed)
        self.assertEqual(executed[0][1], (list(etl_rents.TYPICAL_RENT),))
        # This cursor's database has no rebuild_gross_yield (to_regproc answers nothing): the load skips it.
        self.assertNotIn(etl_rents.GROSS_YIELD_SQL, [sql for sql, _ in executed])


if __name__ == "__main__":
    unittest.main()
