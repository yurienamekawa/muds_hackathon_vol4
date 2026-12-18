"""体験版のサイト（site/data/levels.json）が、.app の体験モードと同じ言葉になっているか。"""
import json
import unittest

from scripts import make_site_levels


class SiteLevelsTest(unittest.TestCase):
    def test_levels_json_is_up_to_date(self):
        # 言葉を変えたのに書き出し直していないと落ちる → python -m scripts.make_site_levels
        self.assertEqual(make_site_levels.OUT.read_text(encoding="utf-8"), make_site_levels.text())

    def test_five_levels_with_assignment_and_no_event(self):
        levels = json.loads(make_site_levels.OUT.read_text(encoding="utf-8"))
        self.assertEqual([l["level"] for l in levels],
                         ["calm", "slightly_tired", "tired", "very_tired", "exhausted"])
        for l in levels:
            self.assertIsNotNone(l["suggestion"]["assignment"])
            self.assertIsNone(l["suggestion"]["next_event"])   # 予定は .app と同じく出さない


if __name__ == "__main__":
    unittest.main()
