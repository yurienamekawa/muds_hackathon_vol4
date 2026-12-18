import unittest
from urllib.request import urlopen

import json

from menubar.app import DEMO_SCORES, TRIAL_LINE, DemoPanelServer, demo_status, trial_panel_now
from menubar.view import render


class DemoPanelServerTest(unittest.TestCase):
    def test_serves_mock_panel_and_local_chart_asset(self):
        server = DemoPanelServer()
        try:
            with urlopen(server.url) as response:
                page = response.read().decode("utf-8")
            self.assertIn('src="vendor/chart.umd.js"', page)

            with urlopen(server.url.replace("/?mock=1", "/vendor/chart.umd.js")) as response:
                self.assertEqual(response.status, 200)
                asset = response.read()
            self.assertIn(b"Chart", asset[:512])
        finally:
            server.close()

    def test_trial_url_marks_trial(self):
        server = DemoPanelServer(trial=True)
        try:
            self.assertTrue(server.url.endswith("/?mock=1&trial=1"))
        finally:
            server.close()

    def test_demo_now_follows_menubar_level(self):
        idx = {"i": 3}
        server = DemoPanelServer(trial=True, now_fn=lambda: demo_status(idx["i"], trial=True))
        try:
            base = server.url.split("/?")[0]
            with urlopen(base + "/demo/now") as response:
                now = json.loads(response.read())
            self.assertEqual(now["level"], "very_tired")
            idx["i"] = 4
            with urlopen(base + "/demo/now") as response:
                self.assertEqual(json.loads(response.read())["level"], "exhausted")
        finally:
            server.close()


class TrialStatusTest(unittest.TestCase):
    def test_cycles_all_levels_and_says_trial(self):
        levels = [demo_status(i, trial=True)["level"] for i in range(len(DEMO_SCORES) + 1)]
        self.assertEqual(levels[:5], ["calm", "slightly_tired", "tired", "very_tired", "exhausted"])
        self.assertEqual(levels[5], "calm")                    # 一周したら元気に戻る
        view = render(demo_status(0, trial=True))
        self.assertEqual(view["state"], "score")
        self.assertIn(TRIAL_LINE, view["lines"])
        self.assertNotIn(TRIAL_LINE, render(demo_status(0))["lines"])

    def test_panel_now_uses_real_suggestion_words(self):
        from core import config

        now = 1_700_000_000_000
        for i, (level, score) in enumerate(DEMO_SCORES):
            panel = trial_panel_now(demo_status(i, trial=True), now)
            self.assertEqual((panel["level"], panel["score"]), (level, score))
            kind = config.SUGGEST_BY_LEVEL[level]
            self.assertEqual(panel["suggestion"]["title"], config.SUGGEST_TEXT[kind]["title"])
            self.assertEqual(panel["suggestion"]["assignment"]["message"], config.ASSIGNMENT_TEXT[level]["urgent"])
            self.assertIsNone(panel["suggestion"]["next_event"])     # カレンダーの予定は体験モードでは出さない
            self.assertTrue(panel["reason"])


if __name__ == "__main__":
    unittest.main()