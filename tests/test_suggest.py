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
        self.assertEqual(suggest("calm")["kind"], "deep")
        self.assertEqual(suggest("slightly_tired")["kind"], "think")
        self.assertEqual(suggest("tired")["kind"], "hands_on")
        self.assertEqual(suggest("very_tired")["kind"], "tidy")
        self.assertEqual(suggest("exhausted")["kind"], "rest")
        self.assertIsNone(suggest(None))
        card = suggest("tired")
        self.assertTrue(card["title"] and card["detail"] and card["examples"])

    def test_levels_come_from_config(self):
        from unittest import mock
        from core import config
        five = {"lv1": "deep", "lv2": "think", "lv3": "hands_on", "lv4": "tidy", "lv5": "rest"}
        text = dict(config.SUGGEST_TEXT, deep={"title": "深く考える作業", "detail": "", "examples": []})
        with mock.patch.object(config, "SUGGEST_BY_LEVEL", five), mock.patch.object(config, "SUGGEST_TEXT", text):
            self.assertEqual(suggest("lv1")["kind"], "deep")
            self.assertEqual(self.s("lv1", T0)["kind"], "deep")          # テーブルにも入る
            self.assertIsNone(suggest("tired"))

    def test_hold_and_switch(self):
        a = self.s("calm", T0)
        self.assertEqual(self.s("calm", T0 + 30 * MIN)["id"], a["id"])        # 同じ提案なら行を増やさない
        b = self.s("very_tired", T0 + 31 * MIN)                                # 10分以上たって変わった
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


class ClassroomSuggestionTest(unittest.TestCase):
    def test_deadlines_and_fatigue(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from core import config
        from core.analysis.suggest import suggest

        now = 1767193200000  # 日本時間 2026/1/1 0時
        with tempfile.TemporaryDirectory() as tmp, patch.object(config, "DATA_DIR", Path(tmp)):
            path = Path(tmp) / "classroom_cache.json"
            tasks = [dict(title=str(h), due_ms=now + h * 3600000) for h in (96, 72, 48, 47, 3, -1)]
            tasks.append(dict(title="提出済み", due_ms=now + 1000, submitted=True))
            path.write_text(json.dumps({"assignments": tasks}))
            for level, score, count in [
                ("calm", 10, 5), ("slightly_tired", 25, 4), ("slightly_tired", 25.1, 2),
                ("slightly_tired", 26, 2), ("tired", 55, 2), ("very_tired", 70, 2), ("exhausted", 100, 2),
            ]:
                card = suggest(level, now=now, score=score)
                self.assertIn("今日 03:00", card["title"])
                self.assertIn("明日 23:00", card["examples"][1])
                self.assertEqual(len(card["examples"]), count)
            path.write_text(json.dumps({"assignments": tasks[:3]}))
            self.assertEqual(suggest("slightly_tired", now=now, score=25)["kind"], "assignment")
            self.assertEqual(suggest("slightly_tired", now=now, score=26)["kind"], "think")
            self.assertEqual(suggest("exhausted", now=now, score=100)["kind"], "rest")
