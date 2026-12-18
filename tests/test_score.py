"""疲労スコアの計算のテスト（Issue #10）。

    python -m unittest tests.test_score
"""

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from core import config
from core.analysis import score
from core.analysis.features import COLUMNS as FEATURE_COLUMNS
from core.analysis.features import save_features
from core.analysis.baseline import COLUMNS as BASELINE_COLUMNS
from core.analysis.baseline import save_baseline
from core.storage.db import Database

MIN_MS = 60_000
T0 = 1_765_000_000_000 // MIN_MS * MIN_MS

# 普段の値（中央値）と MAD
BASE = {
    "delete_rate": (0.08, 0.02),
    "iki_median_ms": (150.0, 20.0),
    "iki_iqr_ms": (80.0, 20.0),
    "hold_median_ms": (90.0, 10.0),
    "long_pause_count": (1.0, 1.0),
    "app_switch_count": (2.0, 0.0),        # MAD = 0 の指標（最低の幅 1 で割る）
}
NORMAL = {m: med for m, (med, _) in BASE.items()}


def _feat(minute_ms, pending=0, **over):
    row = {"user_id": "test", "minute_ms": minute_ms, "active_ms": 15 * MIN_MS, "n_keys": 200,
           **NORMAL, "pending": pending, "iki_mean_ms": 160.0, "continuous_min": 30}
    row.update(over)
    return row


class PartsTest(unittest.TestCase):
    """1分ぶんの計算の部品。DB を使わない。"""

    baseline = {m: {"median": med, "mad": mad} for m, (med, mad) in BASE.items()}

    def test_normal_is_calm(self):
        """普段どおりなら、ズレ0・スコア約18・calm・「普段どおり」。"""
        z = score.z_scores(NORMAL, self.baseline)
        self.assertEqual(set(z), set(config.SCORE_WEIGHTS))
        self.assertAlmostEqual(score.deviation(z), 0.0)
        s = score.to_score(0.0)
        self.assertAlmostEqual(s, 18.2, places=1)
        self.assertEqual(score.to_level(s), "calm")
        self.assertEqual(score.reason(z), (config.SCORE_REASON_NORMAL, None))

    def test_score_range_and_order(self):
        """スコアは 0〜100 で、ズレが大きいほど大きい。"""
        values = [score.to_score(d) for d in (-3, -1, 0, 1, 2, 3)]
        self.assertTrue(all(0 <= v <= 100 for v in values))
        self.assertEqual(values, sorted(values))
        self.assertAlmostEqual(score.to_score(config.SCORE_SIGMOID_CENTER), 50.0)

    def test_levels(self):
        """20 ずつ5つの段階。境目の値は上の段階に入る。"""
        cases = {0: "calm", 19.9: "calm", 20: "slightly_tired", 40: "tired",
                 59.9: "tired", 60: "very_tired", 80: "exhausted", 100: "exhausted"}
        for s, level in cases.items():
            self.assertEqual(score.to_level(s), level, s)

    def test_mad_zero_and_clip(self):
        """MAD = 0 でも割り算で落ちない。ズレは ±3 に切る。"""
        z = score.z_scores({**NORMAL, "app_switch_count": 50}, self.baseline)
        self.assertEqual(z["app_switch_count"], config.SCORE_Z_CLIP)

    def test_reason_picks_biggest(self):
        """理由は「重み×ズレ」が一番大きい指標。打ち間違いが多いとき。"""
        feats = {**NORMAL, "delete_rate": 0.14, "app_switch_count": 3}   # z = 3 と z = 1
        z = score.z_scores(feats, self.baseline)
        text, top = score.reason(z)
        self.assertEqual(top, "delete_rate")
        self.assertEqual(text, "普段より打ち間違いが多め")

    def test_missing_metric(self):
        """値が空の指標は飛ばし、残りの重みで割り直す。"""
        z = score.z_scores({**NORMAL, "hold_median_ms": None, "delete_rate": 0.14}, self.baseline)
        self.assertNotIn("hold_median_ms", z)
        w = config.SCORE_WEIGHTS
        self.assertAlmostEqual(score.deviation(z), w["delete_rate"] * 3 / (1 - w["hold_median_ms"]))


class ScoresTableTest(unittest.TestCase):
    """features_1min と baseline から scores を作る。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "t.db"
        Database(user_id="test", path=self.path).close()

    def tearDown(self):
        self.tmp.cleanup()

    def _save_baseline(self):
        rows = [{"user_id": "test", "metric": m, "median": med, "mad": mad, "n_minutes": 500,
                 "from_ms": T0 - 10 * MIN_MS, "to_ms": T0, "created_ms": T0} for m, (med, mad) in BASE.items()]
        save_baseline(pd.DataFrame(rows, columns=BASELINE_COLUMNS), db_path=self.path)

    def _save_features(self, rows):
        save_features(pd.DataFrame(rows, columns=FEATURE_COLUMNS), db_path=self.path)

    def test_no_score_before_baseline(self):
        """基準ができる前は、scores に何も書かず、baseline_ready = False。"""
        self._save_features([_feat(T0 + i * MIN_MS) for i in range(5)])
        self.assertEqual(score.update_scores("test", T0 + 5 * MIN_MS, db_path=self.path), 0)
        self.assertEqual(score.get_latest_score("test", db_path=self.path), {"baseline_ready": False})
        self.assertEqual(score.get_scores("test", T0, T0 + DAY, db_path=self.path), [])

    def test_pending_has_no_score(self):
        """判定保留の分は、行はあるが score・level・reason は空。"""
        self._save_baseline()
        self._save_features([_feat(T0, pending=1)])
        score.update_scores("test", T0, db_path=self.path)
        latest = score.get_latest_score("test", db_path=self.path)
        self.assertTrue(latest["pending"])
        self.assertTrue(latest["baseline_ready"])
        self.assertIsNone(latest["score"])
        self.assertIsNone(latest["level"])
        self.assertIsNone(latest["reason"])

    def test_scores_every_minute_and_smoothing(self):
        """1分ごとにスコアが入る。急に打ち間違いが増えても、5分の平均でゆっくり上がる。"""
        self._save_baseline()
        rows = [_feat(T0 + i * MIN_MS) for i in range(10)]
        rows += [_feat(T0 + i * MIN_MS, delete_rate=0.20, iki_iqr_ms=140.0) for i in range(10, 20)]
        self._save_features(rows)
        end = T0 + 19 * MIN_MS
        n = score.save_scores(score.compute_scores("test", T0, end, db_path=self.path), db_path=self.path)
        self.assertEqual(n, 20)

        hist = score.get_scores("test", T0, end + MIN_MS, db_path=self.path)
        self.assertEqual(len(hist), 20)
        s = [h["score"] for h in hist]
        self.assertTrue(all(0 <= v <= 100 for v in s))
        self.assertEqual(hist[0]["level"], "calm")
        self.assertLess(s[10], s[12])            # 変わった直後はまだ上がりきらない
        self.assertAlmostEqual(s[14], s[19])     # 5分たつと落ち着く
        w = config.SCORE_WEIGHTS                 # z = 3（打ち間違い）と 3（リズム）。チームの重みで
        self.assertAlmostEqual(s[19], score.to_score(3 * (w["delete_rate"] + w["iki_iqr_ms"])), places=3)
        self.assertGreater(s[19], s[0] + 20)

        latest = score.get_latest_score("test", db_path=self.path)
        self.assertEqual(latest["minute_ms"], end)
        self.assertFalse(latest["pending"])
        self.assertEqual(latest["top_metric"], "delete_rate")
        self.assertEqual(latest["reason"], "普段より打ち間違いが多め")
        self.assertIn(latest["level"], [n for n, _ in config.SCORE_LEVELS])

    def test_pending_not_in_average(self):
        """判定保留の分は平均に入れない（前後のスコアに引っ張られない）。"""
        self._save_baseline()
        self._save_features([_feat(T0), _feat(T0 + MIN_MS, pending=1), _feat(T0 + 2 * MIN_MS)])
        score.update_scores("test", T0 + 2 * MIN_MS, db_path=self.path)
        hist = score.get_scores("test", T0, T0 + 3 * MIN_MS, db_path=self.path)
        self.assertEqual([h["pending"] for h in hist], [False, True, False])
        self.assertAlmostEqual(hist[0]["score"], hist[2]["score"])

    def test_rerun_overwrites(self):
        """同じ分を計算し直すと上書きされる（行は増えない）。"""
        self._save_baseline()
        self._save_features([_feat(T0)])
        score.update_scores("test", T0, db_path=self.path)
        score.update_scores("test", T0, db_path=self.path)
        self.assertEqual(len(score.get_scores("test", T0 - DAY, T0 + DAY, db_path=self.path)), 1)


DAY = 24 * 60 * MIN_MS

if __name__ == "__main__":
    unittest.main()
