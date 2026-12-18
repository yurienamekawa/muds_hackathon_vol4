"""チームの基準（12/19）：自分の基準ができるまでは、チームの基準で比べてすぐスコアを出す。"""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import config
from core.analysis import baseline, score
from core.storage.db import Database

TEAM = {m: {"median": 1.0, "mad": 0.5} for m in config.SCORE_WEIGHTS}


class TeamBaselineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "t.db"
        Database(user_id="test", path=self.path).close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_none_without_team_baseline(self):
        """TEAM_BASELINE がなければ、今までどおり基準なし（準備中）。"""
        with mock.patch.object(config, "TEAM_BASELINE", None):
            self.assertIsNone(baseline.get_baseline("test", db_path=self.path))
            self.assertEqual(score.get_latest_score("test", db_path=self.path), {"baseline_ready": False})

    def test_team_baseline_until_own(self):
        """自分の基準がないうちはチームの基準。team=False なら自分の基準だけ（None）。"""
        with mock.patch.object(config, "TEAM_BASELINE", TEAM):
            b = baseline.get_baseline("test", db_path=self.path)
            self.assertTrue(baseline.is_team(b))
            self.assertEqual(b["delete_rate"]["median"], 1.0)
            self.assertIsNone(baseline.get_baseline("test", db_path=self.path, team=False))
            s = score.get_latest_score("test", db_path=self.path)
            self.assertTrue(s["baseline_ready"])
            self.assertTrue(s["baseline_team"])

    def test_own_baseline_wins(self):
        """自分の基準ができたら、そっちを使う。"""
        import sqlite3
        conn = sqlite3.connect(self.path)
        with conn:
            conn.executemany(
                "INSERT INTO baseline (user_id, metric, median, mad, n_minutes, from_ms, to_ms, created_ms) "
                "VALUES ('test', ?, 2.0, 1.0, 500, 0, 0, 1)", [(m,) for m in config.SCORE_WEIGHTS])
        conn.close()
        with mock.patch.object(config, "TEAM_BASELINE", TEAM):
            b = baseline.get_baseline("test", db_path=self.path)
            self.assertFalse(baseline.is_team(b))
            self.assertEqual(b["delete_rate"]["median"], 2.0)


if __name__ == "__main__":
    unittest.main()
