"""疲労スコアの重みを回帰で決めるテスト。

    python -m unittest tests.test_weights
"""

import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from core import config
from core.analysis import score, weights
from core.analysis.baseline import COLUMNS as BASELINE_COLUMNS
from core.analysis.baseline import save_baseline
from core.analysis.features import COLUMNS as FEATURE_COLUMNS
from core.analysis.features import save_features
from core.storage.db import Database
from tests.test_score import BASE, MIN_MS, T0, _feat


class FitTest(unittest.TestCase):
    """当てはめの部品。DB を使わない。"""

    def test_finds_the_metric_that_matters(self):
        """疲れが打ち間違いのズレだけで決まるなら、重みはほぼ打ち間違いに集まる。足して1。"""
        rng = np.random.default_rng(0)
        X = rng.uniform(-3, 3, size=(200, 6))
        y = 40 + 15 * X[:, 0] + rng.normal(0, 3, 200)
        fit = weights.fit_weights(X, y)
        self.assertAlmostEqual(sum(fit["weights"].values()), 1.0)
        self.assertGreater(fit["weights"][weights.METRICS[0]], 0.9)
        self.assertGreater(fit["r"], 0.9)

    def test_no_negative_weights(self):
        """逆向きに効く指標があっても、重みはマイナスにしない（0 にする）。"""
        rng = np.random.default_rng(1)
        X = rng.uniform(-3, 3, size=(100, 6))
        y = 40 + 10 * X[:, 0] - 10 * X[:, 1]
        fit = weights.fit_weights(X, y)
        self.assertTrue(all(w >= 0 for w in fit["weights"].values()))
        self.assertEqual(fit["weights"][weights.METRICS[1]], 0.0)

    def test_all_zero_gives_none(self):
        """どの指標も疲れと逆向き（または無関係）なら、決められない → None。"""
        X = np.array([[1.0] + [0.0] * 5, [2.0] + [0.0] * 5, [3.0] + [0.0] * 5])
        self.assertIsNone(weights.fit_weights(X, np.array([60.0, 40.0, 20.0])))


class GetWeightsTest(unittest.TestCase):
    """自己申告と features_1min から重みを決める。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "t.db"
        self.db = Database(user_id="test", path=self.path)
        rows = [{"user_id": "test", "metric": m, "median": med, "mad": mad, "n_minutes": 500,
                 "from_ms": T0 - 10 * MIN_MS, "to_ms": T0, "created_ms": T0} for m, (med, mad) in BASE.items()]
        save_baseline(pd.DataFrame(rows, columns=BASELINE_COLUMNS), db_path=self.path)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def _add(self, n, pending=0):
        """n 件の自己申告。疲れは打ち間違い（delete_rate）にだけ比例させる。"""
        rng = random.Random(0)
        feats = []
        for i in range(n):
            minute = T0 + i * 30 * MIN_MS
            z = rng.uniform(-2, 3)
            delete_rate = BASE["delete_rate"][0] + z * BASE["delete_rate"][1]
            iqr = BASE["iki_iqr_ms"][0] + rng.uniform(-2, 2) * BASE["iki_iqr_ms"][1]   # 疲れと関係ない
            feats.append(_feat(minute, pending=pending, delete_rate=delete_rate, iki_iqr_ms=iqr))
            fatigue = int(max(0, min(100, round(30 + 15 * z))))
            self.db.add_answered_report(minute + 2 * MIN_MS, fatigue, answer_ms=minute + 3 * MIN_MS)
        self.first_feat = feats[0]
        save_features(pd.DataFrame(feats, columns=FEATURE_COLUMNS), db_path=self.path)

    def test_few_reports_use_team(self):
        """自己申告が少ないうちは、チームの重み（config.SCORE_WEIGHTS）。"""
        self._add(config.WEIGHTS_MIN_SAMPLES - 1)
        info = weights.get_weights("test", db_path=self.path)
        self.assertEqual(info["source"], "team")
        self.assertEqual(info["weights"], config.SCORE_WEIGHTS)
        self.assertEqual(info["personal_share"], 0.0)

    def test_share_grows_with_reports(self):
        """自分の重みの割合は、たまるほど大きくなる（WEIGHTS_BLEND_N 件で半分、その3倍で4分の3）。"""
        n = config.WEIGHTS_BLEND_N
        self.assertEqual(weights.personal_share(config.WEIGHTS_MIN_SAMPLES - 1), 0.0)
        self.assertGreater(weights.personal_share(config.WEIGHTS_MIN_SAMPLES), 0.0)
        self.assertAlmostEqual(weights.personal_share(n), 0.5)
        self.assertLess(weights.personal_share(n), weights.personal_share(3 * n))
        self.assertAlmostEqual(weights.personal_share(3 * n), 0.75)

    def test_enough_reports_mix_in_personal(self):
        """たまったら、チームの重みと自分の回帰の重みを混ぜる。打ち間違いが効く人は、打ち間違いの重みが上がる。"""
        n = 80
        self._add(n)
        info = weights.get_weights("test", db_path=self.path)
        share = n / (n + config.WEIGHTS_BLEND_N)
        self.assertEqual(info["source"], "personal")
        self.assertAlmostEqual(info["personal_share"], share)
        self.assertAlmostEqual(sum(info["weights"].values()), 1.0)
        for m, w in info["weights"].items():
            self.assertAlmostEqual(w, share * info["personal"][m] + (1 - share) * config.SCORE_WEIGHTS[m])
        self.assertGreater(info["weights"]["delete_rate"], config.SCORE_WEIGHTS["delete_rate"])

        # スコアの計算にもその重みが使われる
        df = score.compute_scores("test", T0, T0, db_path=self.path)
        z = score.z_scores(self.first_feat, {m: {"median": med, "mad": mad} for m, (med, mad) in BASE.items()})
        self.assertAlmostEqual(df["deviation"].iloc[0], score.deviation(z, info["weights"]))
        self.assertNotAlmostEqual(df["deviation"].iloc[0], score.deviation(z))

    def test_team_weights_sum_to_one(self):
        self.assertAlmostEqual(sum(config.SCORE_WEIGHTS.values()), 1.0)

    def test_pending_minutes_are_not_samples(self):
        """判定保留の分の自己申告は数えない。"""
        self._add(5, pending=1)
        self.assertEqual(weights.get_weights("test", db_path=self.path)["n_samples"], 0)

    def test_switch_off(self):
        """WEIGHTS_FROM_REGRESSION = False なら、たまっていてもチームの重み。"""
        self._add(config.WEIGHTS_MIN_SAMPLES)
        with mock.patch.object(config, "WEIGHTS_FROM_REGRESSION", False):
            self.assertEqual(weights.get_weights("test", db_path=self.path)["source"], "team")


if __name__ == "__main__":
    unittest.main()
