import unittest
from urllib.request import urlopen

from menubar.app import DEMO_SCORES, TRIAL_LINE, DemoPanelServer, demo_status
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


class TrialStatusTest(unittest.TestCase):
    def test_cycles_all_levels_and_says_trial(self):
        levels = [demo_status(i, trial=True)["level"] for i in range(len(DEMO_SCORES) + 1)]
        self.assertEqual(levels[:5], ["calm", "slightly_tired", "tired", "very_tired", "exhausted"])
        self.assertEqual(levels[5], "calm")                    # 一周したら元気に戻る
        view = render(demo_status(0, trial=True))
        self.assertEqual(view["state"], "score")
        self.assertIn(TRIAL_LINE, view["lines"])
        self.assertNotIn(TRIAL_LINE, render(demo_status(0))["lines"])


if __name__ == "__main__":
    unittest.main()