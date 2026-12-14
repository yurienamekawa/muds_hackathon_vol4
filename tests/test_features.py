"""1分ごとの特徴の計算のテスト（Issue #8）。手で計算した値と一致するかを確かめる。

    python -m unittest tests.test_features
"""

import math
import tempfile
import unittest
from pathlib import Path

from core.analysis.features import compute_features
from core.storage.db import Database

M = 1_765_000_020_000 // 60_000 * 60_000   # ある1分の区切り（窓の終わり）
B = M - 60_000                               # 窓の終わりの1分前（ここを0として打鍵を置く）


class FeaturesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "t.db"
        db = Database(user_id="test", path=self.path)
        # (押した時刻, 押していた時間, 種類)
        keys = [
            (0, 80, "char"),
            (200, 100, "char"),        # 間隔 200
            (500, 90, "backspace"),    # 間隔 300
            (900, 120, "char"),        # 間隔 400
            (7000, 70, "char"),        # 間隔 6100 → 長い停止（キー間隔からは外す）
            (7300, 110, "delete"),     # 間隔 300
            (35000, 50, "char"),       # 一時停止の中 → 数えない
            (41000, 100, "char"),      # 一時停止をまたぐ間隔 → 使わない
            (41250, 60, "char"),       # 間隔 250
        ]
        db.add_key_presses([(B + t, B + t + h, k) for t, h, k in keys])
        db.add_gap("paused", start_ms=B + 30000, end_ms=B + 40000)
        db.add_app_switch("Code", ts_ms=B + 1000)
        db.add_app_switch("Slack", ts_ms=B + 35000)   # 一時停止の中 → 数えない
        db.close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_one_window(self):
        df = compute_features("test", M, M, db_path=self.path)
        self.assertEqual(len(df), 1)
        r = df.iloc[0]
        self.assertEqual(r["active_ms"], 15 * 60_000 - 10_000)  # 窓15分 − 一時停止10秒
        self.assertEqual(r["n_keys"], 8)
        self.assertTrue(math.isclose(r["delete_rate"], 2 / 8))  # backspace と delete
        # 使うキー間隔：200, 300, 400, 300, 250 → 並べると 200, 250, 300, 300, 400
        self.assertEqual(r["iki_median_ms"], 300)
        self.assertEqual(r["iki_iqr_ms"], 300 - 250)               # 75% は 300、25% は 250
        # 検証用の平均：1450 ÷ 5 = 290
        self.assertEqual(r["iki_mean_ms"], 290)
        # 押していた時間：60, 70, 80, 90, 100, 100, 110, 120 → 真ん中の2つ (90+100)/2
        self.assertEqual(r["hold_median_ms"], 95)
        self.assertEqual(r["long_pause_count"], 1)
        self.assertEqual(r["app_switch_count"], 1)
        self.assertEqual(r["pending"], 1)          # 8打鍵 < 100 なので判定保留
        # 直前の1分には打鍵があり、一時停止とも重なる → 続いていない
        self.assertEqual(r["continuous_min"], 0)


class BoundaryTest(unittest.TestCase):
    """ちょうど5秒の間隔：アプリ用は「5秒以上」で外す。検証用の平均は論文と同じく「5秒より長い」だけ外す。"""

    def test_exactly_5s(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "t.db"
            db = Database(user_id="test", path=path)
            # 間隔：5000（ちょうど5秒 → キー間隔に入れる）、5001（5秒より長い → 長い停止）
            db.add_key_presses([(B, B + 80, "char"), (B + 5000, B + 5080, "char"), (B + 10001, B + 10081, "char")])
            db.close()
            r = compute_features("test", M, M, db_path=path).iloc[0]
            self.assertEqual(r["long_pause_count"], 2)      # 5000 と 5001 の両方（アプリ用）
            self.assertTrue(math.isnan(r["iki_median_ms"]))  # アプリ用のキー間隔には何も残らない
            self.assertEqual(r["iki_mean_ms"], 5000)        # 検証用はちょうど5秒を残す


class ContinuousTest(unittest.TestCase):
    """continuous_min：1分ごとに打鍵があれば数え、打鍵のない分や gaps で0に戻る。"""

    def test_streak(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "t.db"
            db = Database(user_id="test", path=path)
            start = M - 60 * 60_000
            # 60分のうち、0〜49分目に毎分1回打つ。50分目は打たない。51〜59分目にまた打つ
            minutes = [k for k in range(60) if k != 50]
            db.add_key_presses([(start + k * 60_000 + 10, start + k * 60_000 + 90, "char") for k in minutes])
            db.close()
            df = compute_features("test", start, M, db_path=path).set_index("minute_ms")
            self.assertEqual(df.loc[start + 50 * 60_000, "continuous_min"], 50)  # 0〜49分目の50分
            self.assertEqual(df.loc[start + 51 * 60_000, "continuous_min"], 0)   # 50分目に打っていない
            self.assertEqual(df.loc[M, "continuous_min"], 9)                     # 51〜59分目


if __name__ == "__main__":
    unittest.main()
