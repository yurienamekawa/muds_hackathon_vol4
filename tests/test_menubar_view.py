"""メニューバーの表示を決める部分のテスト（Issue #13）。rumps は使わない。

    python -m unittest discover -s tests
"""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from menubar import view

OK = {"score": 6.2, "level": "tired", "reason": "普段より打ち間違いが多め", "pending": False,
      "baseline_ready": True, "recording": True}


class MenubarViewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.icons = mock.patch.object(view, "ICON_DIR", Path(self.tmp.name))
        self.icons.start()

    def tearDown(self):
        self.icons.stop()
        self.tmp.cleanup()

    def test_states(self):
        self.assertEqual(view.render(None)["state"], "offline")
        self.assertEqual(view.render({**OK, "recording": False})["state"], "paused")
        self.assertEqual(view.render({**OK, "baseline_ready": False})["state"], "learning")
        lines = view.render({**OK, "baseline_ready": False,
                             "learning": {"eta_ms": 1_765_000_000_000, "minutes": 100, "minutes_needed": 120}})["lines"]
        self.assertIn("ごろからスコアが出ます（あと20分ぶん打つと）", lines[1])
        self.assertEqual(view.render({**OK, "pending": True, "level": None})["state"], "pending")
        v = view.render(OK)
        self.assertEqual(v["state"], "score")
        self.assertIn("疲れ", v["lines"][0])
        self.assertEqual(v["lines"][1], "普段より打ち間違いが多め")

    def test_held_level_is_shown(self):
        """判定保留でも、前回の段階（held=last）・起動した直後の段階（held=start）ならその段階で出す。"""
        last = view.render({**OK, "pending": True, "held": "last"})
        self.assertEqual(last["state"], "score")
        start = view.render({**OK, "pending": True, "held": "start", "level": "slightly_tired", "score": None, "reason": None})
        self.assertEqual(start["state"], "score")
        self.assertEqual(start["lines"], ["今の疲れ：少し疲れ"])
        self.assertEqual(view.render({**OK, "pending": True, "held": None})["state"], "pending")

    def test_text_when_no_images(self):
        v = view.render(OK)
        self.assertIsNone(v["icon"])
        self.assertTrue(v["title"].endswith("6.2"))
        self.assertNotEqual(view.render({**OK, "level": "calm"})["title"], v["title"])   # 段階で記号が変わる
        marks = [view.render({**OK, "level": lv})["title"].split()[0] for lv in ("calm", "slightly_tired", "tired", "very_tired", "exhausted")]
        self.assertEqual(len(set(marks)), 5)                                              # 5段階で全部ちがう記号
        self.assertEqual(view.render(None)["title"], "×")

    def test_images_are_used_when_present(self):
        (Path(self.tmp.name) / "tired.png").write_bytes(b"")
        (Path(self.tmp.name) / "offline.png").write_bytes(b"")
        v = view.render(OK)
        self.assertTrue(v["icon"].endswith("tired.png"))
        self.assertEqual(len(v["frames"]), 1)
        self.assertEqual(v["interval"], 0.0)
        self.assertEqual(v["title"], "")                     # 画像があるときはアイコンのみ（数字は出さない）
        self.assertEqual(view.render(None)["title"], "")

    def test_animation_frames_when_second_frame_present(self):
        (Path(self.tmp.name) / "tired.png").write_bytes(b"")
        (Path(self.tmp.name) / "tired_2.png").write_bytes(b"")
        v = view.render(OK)
        self.assertEqual(len(v["frames"]), 2)
        self.assertTrue(v["frames"][0].endswith("tired.png"))
        self.assertTrue(v["frames"][1].endswith("tired_2.png"))
        self.assertGreater(v["interval"], 0.0)


class MenubarIconsAssetTest(unittest.TestCase):
    def test_five_level_animated_icons_exist(self):
        for lv in ("calm", "slightly_tired", "tired", "very_tired", "exhausted"):
            v = view.render({**OK, "level": lv})
            self.assertIsNotNone(v["icon"], f"{lv}.png が見つかりません")
            self.assertEqual(len(v["frames"]), 2, f"{lv} は2コマ画像が必要です")
            self.assertGreater(v["interval"], 0.0)


if __name__ == "__main__":
    unittest.main()
