"""提案の仕組みのテスト（Issue #11）。

    python -m unittest discover -s tests
"""

import tempfile
import unittest
from pathlib import Path

from core.analysis.suggest import record_try, suggest

T0 = 1_765_000_000_000
MIN = 60_000


class SuggestTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "t.db"

    def tearDown(self):
        self.tmp.cleanup()

    def s(self, level, t):
        return suggest(level, user_id="u", db_path=self.path, now=t)

    def test_mapping(self):
        self.assertEqual(suggest("calm")["kind"], "think")
        self.assertEqual(suggest("slightly_tired")["kind"], "hands_on")
        self.assertEqual(suggest("tired")["kind"], "tidy")
        self.assertEqual(suggest("exhausted")["kind"], "rest")
        self.assertIsNone(suggest(None))
        card = suggest("tired")
        self.assertTrue(card["title"] and card["detail"] and card["examples"])

    def test_hold_and_switch(self):
        a = self.s("calm", T0)
        self.assertEqual(self.s("calm", T0 + 30 * MIN)["id"], a["id"])        # 同じ提案なら行を増やさない
        b = self.s("tired", T0 + 31 * MIN)                                     # 10分以上たって変わった
        self.assertEqual(b["kind"], "tidy")
        self.assertNotEqual(b["id"], a["id"])
        held = self.s("calm", T0 + 33 * MIN)                                   # 出したばかりなので変えない
        self.assertEqual(held["id"], b["id"])
        rest = self.s("exhausted", T0 + 34 * MIN)                              # 休むはすぐ変える
        self.assertEqual(rest["kind"], "rest")

    def test_record_try(self):
        a = self.s("tired", T0)
        self.assertEqual(record_try("u", {"id": a["id"]}, db_path=self.path, now=T0 + 5000), {"id": a["id"]})
        self.assertTrue(self.s("tired", T0 + MIN)["tried"])
        with self.assertRaises(LookupError):
            record_try("other", {"id": a["id"]}, db_path=self.path)
        with self.assertRaises(ValueError):
            record_try("u", {}, db_path=self.path)


if __name__ == "__main__":
    unittest.main()
