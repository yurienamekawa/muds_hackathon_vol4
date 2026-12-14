"""普段の基準の計算のテスト（Issue #9）。

    python -m unittest tests.test_baseline
"""

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from core import config
from core.analysis.baseline import get_baseline, update_baseline
from core.analysis.features import COLUMNS, save_features
from core.storage.db import Database

MIN_MS = 60_000
DAY_MS = 24 * 60 * MIN_MS
T0 = 1_765_000_000_000 // MIN_MS * MIN_MS   # 最初の1分の区切り


def _row(minute_ms, delete_rate, pending=0):
    """delete_rate だけ変えて、ほかの指標は決まった値にした features_1min の1行。"""
    return {
        "user_id": "test", "minute_ms": minute_ms, "active_ms": 15 * MIN_MS, "n_keys": 200,
        "delete_rate": delete_rate, "iki_median_ms": 150.0, "iki_iqr_ms": 80.0,
        "hold_median_ms": 90.0, "long_pause_count": 0, "app_switch_count": 2,
        "pending": pending, "iki_mean_ms": 160.0, "continuous_min": 30,
    }


class BaselineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "t.db"
        Database(user_id="test", path=self.path).close()   # テーブルを作る

    def tearDown(self):
        self.tmp.cleanup()

    def _save(self, rows):
        save_features(pd.DataFrame(rows, columns=COLUMNS), db_path=self.path)

    def test_none_before_baseline(self):
        """何もないときは None。"""
        self.assertIsNone(get_baseline("test", db_path=self.path))
        self.assertIsNone(update_baseline("test", db_path=self.path))

    def test_none_within_first_day(self):
        """判定保留でない分が十分あっても、最初の1日がたつまでは作らない。"""
        self._save([_row(T0 + i * MIN_MS, 0.1) for i in range(300)])   # 5時間分
        self.assertIsNone(update_baseline("test", db_path=self.path))
        self.assertIsNone(get_baseline("test", db_path=self.path))

    def test_median_and_mad(self):
        """中央値と MAD が手で計算した値と一致する。判定保留の分は入らない。"""
        # 1日目に 200 分、2日目に 1 分（1日たったことにする）
        rates = [0.0, 0.1, 0.2, 0.3, 0.4] * 40 + [0.2]          # 201 分
        times = [T0 + i * MIN_MS for i in range(200)] + [T0 + DAY_MS]
        rows = [_row(t, r) for t, r in zip(times, rates)]
        # 判定保留の分：とても大きい値を入れても、基準には入らないはず
        rows += [_row(T0 + 500 * MIN_MS + i * MIN_MS, 0.9, pending=1) for i in range(100)]
        self._save(rows)

        b = update_baseline("test", db_path=self.path)
        self.assertIsNotNone(b)
        self.assertEqual(set(b), {
            "delete_rate", "iki_median_ms", "iki_iqr_ms",
            "hold_median_ms", "long_pause_count", "app_switch_count",
        })
        # delete_rate：0, 0.1, 0.2, 0.3, 0.4 が40個ずつ ＋ 0.2 → 中央値 0.2
        #   |値 − 0.2| は 0.2, 0.1, 0, 0.1, 0.2 が40個ずつ ＋ 0 → 中央値 0.1
        self.assertAlmostEqual(b["delete_rate"]["median"], 0.2)
        self.assertAlmostEqual(b["delete_rate"]["mad"], 0.1)
        self.assertEqual(b["delete_rate"]["n_minutes"], 201)
        # ずっと同じ値の指標は、MAD が 0
        self.assertEqual(b["iki_median_ms"]["median"], 150.0)
        self.assertEqual(b["iki_median_ms"]["mad"], 0.0)
        # 保存したものを読んでも同じ
        self.assertEqual(get_baseline("test", db_path=self.path), b)

    def test_only_last_7_days(self):
        """作り直すときは直近7日分だけを使う。古い分の値は入らない。"""
        old = [_row(T0 + i * MIN_MS, 0.9) for i in range(200)]                  # 1日目：0.9
        new_start = T0 + 10 * DAY_MS
        new = [_row(new_start + i * MIN_MS, 0.1) for i in range(200)]          # 11日目：0.1
        self._save(old + new)

        b = update_baseline("test", db_path=self.path)
        self.assertAlmostEqual(b["delete_rate"]["median"], 0.1)
        self.assertEqual(b["delete_rate"]["n_minutes"], 200)

    def test_too_few_minutes(self):
        """1日たっていても、判定保留でない分が少なければ作らない。"""
        n = config.BASELINE_MIN_MINUTES - 1
        self._save([_row(T0 + i * MIN_MS, 0.1) for i in range(n - 1)] + [_row(T0 + DAY_MS, 0.1)])
        self.assertIsNone(update_baseline("test", db_path=self.path))

    def test_other_user_is_none(self):
        """基準ができている人がいても、ほかの人は None。"""
        self._save([_row(T0 + i * MIN_MS, 0.1) for i in range(200)] + [_row(T0 + DAY_MS, 0.1)])
        self.assertIsNotNone(update_baseline("test", db_path=self.path))
        self.assertIsNone(get_baseline("someone-else", db_path=self.path))


if __name__ == "__main__":
    unittest.main()
