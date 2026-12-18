"""詳細画面の中身のテスト（Issue #17）：疲れ方のタイプ、疲れやすい時間、明日の予測、今日の休憩。

    python -m unittest tests.test_detail
"""

import sqlite3
import tempfile
import unittest
from unittest import mock
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from core import config
from core.analysis import detail
from core.storage.db import Database

JST = ZoneInfo("Asia/Tokyo")
MIN_MS = 60_000
DAY_MS = 24 * 60 * MIN_MS

# 普段：打ち間違い 8%、キー間隔 240ms など（MAD はどれも小さめ）
BASE = {
    "delete_rate": (0.08, 0.02), "iki_median_ms": (240.0, 20.0), "iki_iqr_ms": (110.0, 15.0),
    "hold_median_ms": (90.0, 6.0), "long_pause_count": (4.0, 1.0), "app_switch_count": (10.0, 2.0),
}
NORMAL = {m: med for m, (med, _) in BASE.items()}


def jst(y, mo, d, h=0, mi=0) -> int:
    return int(datetime(y, mo, d, h, mi, tzinfo=JST).timestamp() * 1000)


NOW = jst(2026, 12, 15, 18, 0)          # 火曜の18時 → 明日は水曜


class DetailTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "t.db"
        Database(user_id="test", path=self.path).close()
        self.conn = sqlite3.connect(self.path)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    # --- データを入れる -------------------------------------------------
    def baseline(self):
        with self.conn:
            self.conn.executemany(
                "INSERT INTO baseline (user_id, metric, median, mad, n_minutes, from_ms, to_ms, created_ms) "
                "VALUES ('test', ?, ?, ?, 500, 0, 0, 0)",
                [(m, med, mad) for m, (med, mad) in BASE.items()],
            )

    def minutes(self, start_ms, n, score=None, **feat):
        """start_ms から n 分ぶん、features_1min（と score があれば scores）を入れる。"""
        values = {**NORMAL, **feat}
        cols = list(values)
        with self.conn:
            for i in range(n):
                t = start_ms + i * MIN_MS
                self.conn.execute(
                    f"INSERT OR REPLACE INTO features_1min (user_id, minute_ms, active_ms, n_keys, pending, {', '.join(cols)}) "
                    f"VALUES ('test', ?, 900000, 300, 0, {', '.join('?' * len(cols))})",
                    (t, *[values[c] for c in cols]),
                )
                if score is not None:
                    self.conn.execute(
                        "INSERT OR REPLACE INTO scores (user_id, minute_ms, score, level, pending) "
                        "VALUES ('test', ?, ?, 'tired', 0)", (t, score))

    def scores(self, start_ms, n, score):
        with self.conn:
            self.conn.executemany(
                "INSERT OR REPLACE INTO scores (user_id, minute_ms, score, level, pending) VALUES ('test', ?, ?, 'tired', 0)",
                [(start_ms + i * MIN_MS, score) for i in range(n)])

    def gap(self, start_ms, end_ms, reason="paused"):
        with self.conn:
            self.conn.execute("INSERT INTO gaps (user_id, start_ms, end_ms, reason) VALUES ('test', ?, ?, ?)",
                              (start_ms, end_ms, reason))

    def report(self, answer_ms, fatigue):
        with self.conn:
            self.conn.execute(
                "INSERT INTO self_reports (user_id, prompt_ms, answer_ms, fatigue, response) "
                "VALUES ('test', ?, ?, ?, 'answered')", (answer_ms, answer_ms, fatigue))

    # --- 疲れ方のタイプ -------------------------------------------------
    def tired_report(self, start_ms, fatigue=80, **feat):
        """start_ms から15分記録して、最後に自己申告を答える。"""
        self.minutes(start_ms, 15, score=30, **feat)
        self.report(start_ms + 14 * MIN_MS + 20_000, fatigue)

    def test_type_learning_without_baseline(self):
        """基準がないうちは「判定中」。"""
        for k in range(6):
            self.tired_report(NOW - (k + 1) * 120 * MIN_MS, delete_rate=0.16)
        t = detail.fatigue_type("test", NOW, db_path=self.path)
        self.assertEqual(t["status"], "learning")
        self.assertIsNone(t["metric"])

    def test_type_learning_until_five_tired_reports(self):
        """「疲れた」の回答が5回たまるまでは「判定中」。"""
        self.baseline()
        for k in range(config.DETAIL_TYPE_MIN_REPORTS - 1):
            self.tired_report(NOW - (k + 1) * 120 * MIN_MS, delete_rate=0.16)
        t = detail.fatigue_type("test", NOW, db_path=self.path)
        self.assertEqual(t["status"], "learning")
        self.assertEqual(t["tired_reports"], config.DETAIL_TYPE_MIN_REPORTS - 1)
        self.tired_report(NOW - 20 * MIN_MS, delete_rate=0.16)
        t = detail.fatigue_type("test", NOW, db_path=self.path)
        self.assertEqual((t["status"], t["metric"]), ("ready", "delete_rate"))

    def test_type_from_self_reports_only(self):
        """「疲れた」と答えた前15分だけで決める。スコアが高いだけの分・疲れていない申告の前は使わない。"""
        self.baseline()
        for k in range(5):
            self.tired_report(NOW - (k + 1) * 120 * MIN_MS, iki_median_ms=300.0)
        self.tired_report(NOW - 900 * MIN_MS, fatigue=20, delete_rate=0.16)     # 疲れていない申告
        self.minutes(NOW - 1000 * MIN_MS, 40, score=90, hold_median_ms=200.0)     # スコアが高いだけ
        t = detail.fatigue_type("test", NOW, db_path=self.path)
        self.assertEqual(t["tired_reports"], 5)
        self.assertEqual(t["tired_minutes"], 75)
        self.assertEqual(t["metric"], "iki_median_ms")

    def test_type_steady_when_nothing_leaves_usual_range(self):
        """いちばんズレた指標でも普段の範囲（ズレ1.0）を超えなければ「安定型」。"""
        self.baseline()
        for k in range(5):
            self.tired_report(NOW - (k + 1) * 120 * MIN_MS)
        t = detail.fatigue_type("test", NOW, db_path=self.path)
        self.assertEqual((t["status"], t["metric"]), ("ready", "steady"))

    # --- 疲れやすい時間 -------------------------------------------------
    def test_peak_hours(self):
        """#64：0〜24時、その日ごとに平均してから日をまたいで平均。濃さはメニューバーの子と同じ5段階。ピークは決めない。"""
        for day in (13, 14):
            self.scores(jst(2026, 12, day, 9), 60, 10)
            self.scores(jst(2026, 12, day, 12), 60, 45)
            self.scores(jst(2026, 12, day, 22), 60, 85)       # 夜の時間も出る
        p = detail.peak_hours("test", NOW, db_path=self.path)
        self.assertEqual(p["status"], "ready")
        self.assertNotIn("peak_hour", p)
        self.assertEqual(p["days"], 2)
        by_hour = {h["hour"]: h for h in p["hours"]}
        self.assertEqual(len(p["hours"]), 24)
        self.assertEqual((by_hour[9]["level"], by_hour[12]["level"], by_hour[22]["level"]), (0, 2, 4))
        self.assertEqual(by_hour[22]["mean"], 85)
        self.assertEqual(by_hour[9]["days"], 2)
        self.assertIsNone(by_hour[10]["mean"])
        self.assertEqual(by_hour[9]["minutes"], 120)

    def test_peak_hours_each_day_counts_the_same(self):
        """長く使った日に引っぱられない：60分の日（80点）と5分の日（20点）は同じ重みで、平均は50。"""
        self.scores(jst(2026, 12, 13, 15), 60, 80)
        self.scores(jst(2026, 12, 14, 15), 5, 20)
        p = detail.peak_hours("test", NOW, db_path=self.path)
        self.assertEqual({h["hour"]: h for h in p["hours"]}[15]["mean"], 50)

    def test_peak_hours_needs_two_days(self):
        """1日だけ使った時間は出さない（たまたまの1日で決まらない）。5分に満たない日も数えない。"""
        self.scores(jst(2026, 12, 13, 15), 60, 80)
        self.scores(jst(2026, 12, 14, 15), 4, 80)
        self.scores(jst(2026, 12, 13, 10), 60, 30)
        self.scores(jst(2026, 12, 14, 10), 60, 30)
        by_hour = {h["hour"]: h for h in detail.peak_hours("test", NOW, db_path=self.path)["hours"]}
        self.assertIsNone(by_hour[15]["mean"])
        self.assertEqual(by_hour[15]["days"], 1)
        self.assertEqual(by_hour[10]["mean"], 30)

    def test_peak_hours_uses_all_records(self):
        """直近2週間だけでなく、全部の記録を使う。"""
        self.scores(jst(2026, 10, 1, 20), 60, 70)
        self.scores(jst(2026, 10, 2, 20), 60, 70)
        by_hour = {h["hour"]: h for h in detail.peak_hours("test", NOW, db_path=self.path)["hours"]}
        self.assertEqual(by_hour[20]["mean"], 70)

    def test_peak_hours_learning(self):
        self.scores(jst(2026, 12, 15, 10), 30, 50)
        p = detail.peak_hours("test", NOW, db_path=self.path)
        self.assertEqual(p["status"], "learning")
        self.assertTrue(all(h["mean"] is None for h in p["hours"]))

    # --- 明日の予測 -----------------------------------------------------
    def test_forecast_weights_same_weekday(self):
        """明日（水曜）の予測は全部の日の平均。ただし水曜の日は重み3倍。"""
        for day in (2, 9):                   # 12/2・12/9 は水曜
            self.scores(jst(2026, 12, day, 10), 60, 30)
            self.scores(jst(2026, 12, day, 17), 60, 70 if day == 9 else 74)
        self.scores(jst(2026, 12, 15, 10), 60, 95)   # 火曜（今日）も重み1で使う
        f = detail.forecast("test", NOW, db_path=self.path)
        self.assertEqual(f["status"], "ready")
        self.assertEqual(f["basis"], "weekday")
        self.assertEqual(f["date"], "2026-12-16")
        self.assertEqual(f["weekday"], 2)
        self.assertEqual(f["days"], 3)
        hours = {h["hour"]: h for h in f["hours"]}
        # (95×60分×1 + 30×120分×3) ÷ (60 + 360) = 39.3
        self.assertEqual(hours[10]["mean"], 39.3)
        self.assertEqual(hours[17]["mean"], 72.0)
        self.assertEqual((hours[17]["low"], hours[17]["high"]), (70.0, 74.0))
        self.assertIsNone(hours[12]["mean"])
        self.assertEqual(f["peak"], {"hour": 17, "score": 72.0})
        self.assertEqual(f["threshold"], 60.0)
        self.assertEqual(f["events"], [])

    def test_forecast_falls_back_to_all_days(self):
        """同じ曜日のデータが少なくても、全部の日で予測する（画面は「これまでの平均」）。"""
        self.scores(jst(2026, 12, 15, 10), 120, 40)          # 火曜だけ
        self.scores(jst(2026, 12, 9, 10), 60, 20)            # 水曜は1日だけ（2日に足りない）
        f = detail.forecast("test", NOW, db_path=self.path)
        self.assertEqual(f["status"], "ready")
        self.assertEqual(f["basis"], "all")
        hours = {h["hour"]: h for h in f["hours"]}
        self.assertEqual(hours[10]["mean"], 25.0)   # 10時台：(40×60分×1 + 20×60分×3) ÷ (60 + 180)
        self.assertEqual(f["days"], 2)

    def test_forecast_learning(self):
        """スコアがほとんどないうちは「データをためています」（learning）。"""
        self.scores(jst(2026, 12, 15, 10), 30, 40)
        f = detail.forecast("test", NOW, db_path=self.path)
        self.assertEqual(f["status"], "learning")
        self.assertIsNone(f["basis"])
        self.assertIsNone(f["peak"])

    def test_forecast_events_even_when_learning(self):
        """予測が出せなくても、明日の予定は返す。"""
        ev = [{"label": "ゼミ", "kind": "event", "start_hour": 14, "end_hour": 16}]
        with mock.patch.object(detail, "_events_for", return_value=ev):
            f = detail.forecast("test", NOW, db_path=self.path)
        self.assertEqual(f["status"], "learning")
        self.assertEqual(f["events"], ev)

    def test_forecast_suggested_rest(self):
        """おすすめの休憩：ピークの前で、予定の入っていない一番近い時間。"""
        for day in (2, 9):
            self.scores(jst(2026, 12, day, 10), 60, 20)
            self.scores(jst(2026, 12, day, 16), 60, 70)          # 16時がピーク
        f = detail.forecast("test", NOW, db_path=self.path)
        self.assertEqual(f["peak"]["hour"], 16)
        self.assertEqual(f["rest_hour"], 15)                      # 予定がなければ1時間前
        busy = [{"label": "ゼミ", "kind": "event", "start_hour": 14, "end_hour": 16}]
        with mock.patch.object(detail, "_events_for", return_value=busy):
            f = detail.forecast("test", NOW, db_path=self.path)
        self.assertEqual(f["rest_hour"], 13)                      # 14・15時は予定があるので13時

    def test_forecast_no_rest_when_not_tired(self):
        """ピークが「疲れ」に届かないときは、休憩をすすめない。"""
        for day in (2, 9):
            self.scores(jst(2026, 12, day, 10), 120, 25)
        f = detail.forecast("test", NOW, db_path=self.path)
        self.assertEqual(f["status"], "ready")
        self.assertIsNone(f["rest_hour"])

    def test_suggest_rest_hour_all_busy(self):
        busy = [{"label": "x", "kind": "event", "start_hour": 9, "end_hour": 18}]
        self.assertIsNone(detail._suggest_rest_hour({"hour": 17, "mean": 70.0}, busy, list(range(9, 22))))

    # --- 今日の休憩 -----------------------------------------------------
    def test_breaks(self):
        """5分以上の止まりだけ。終わっていない止まりは end_ms が空。"""
        self.gap(NOW - 300 * MIN_MS, NOW - 290 * MIN_MS, "paused")
        self.gap(NOW - 200 * MIN_MS, NOW - 198 * MIN_MS, "sleep")   # 2分 → 出さない
        self.gap(NOW - 10 * MIN_MS, None, "paused")
        b = detail.breaks("test", NOW - DAY_MS, NOW, db_path=self.path)
        self.assertEqual(b, [
            {"start_ms": NOW - 300 * MIN_MS, "end_ms": NOW - 290 * MIN_MS, "reason": "paused"},
            {"start_ms": NOW - 10 * MIN_MS, "end_ms": None, "reason": "paused"},
        ])

    # --- DB を壊さない ---------------------------------------------------
    def test_read_only(self):
        """読み取り専用で開く。空の DB でも落ちず、何も書かない。"""
        before = self.path.stat().st_mtime_ns
        d = detail.detail("test", NOW, db_path=self.path)
        self.assertEqual(d["fatigue_type"]["status"], "learning")
        self.assertEqual(d["peak_hours"]["status"], "learning")
        self.assertEqual(d["forecast"]["status"], "learning")
        self.assertEqual(self.path.stat().st_mtime_ns, before)
        conn = detail._connect(self.path)
        with self.assertRaises(sqlite3.OperationalError):
            conn.execute("DELETE FROM scores")
        conn.close()

    def test_constants(self):
        self.assertEqual(config.DETAIL_PEAK_HOURS, list(range(24)))   # #64：0〜24時
        self.assertEqual(len(config.DETAIL_FORECAST_HOURS), 13)


if __name__ == "__main__":
    unittest.main()
