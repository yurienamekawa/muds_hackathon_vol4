"""API が返すデータのテスト（Issue #12）。FastAPI を使わずに core/api/service.py を確かめる。

    python -m unittest discover -s tests
"""

import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from core import config
from core.api.service import LEVELS, METRICS, ApiError, Service, run_pipeline
from core.storage.db import Database

T0 = 1_765_000_000_000


def fake_module(name, **funcs):
    """core.analysis.<name> を、テストの間だけ偽物に差し替える。"""
    mod = types.ModuleType(f"core.analysis.{name}")
    for k, v in funcs.items():
        setattr(mod, k, v)
    return mock.patch.dict(sys.modules, {f"core.analysis.{name}": mod})


class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tmp = Path(self.tmp.name)
        self.flag = mock.patch.object(config, "PAUSE_FLAG_PATH", tmp / "PAUSED")
        self.flag.start()
        self.db = Database(user_id="test", path=tmp / "t.db")
        self.svc = Service(self.db)

    def tearDown(self):
        self.flag.stop()
        self.db.close()
        self.tmp.cleanup()

    def test_report_streak(self):
        from datetime import datetime, timedelta
        noon = datetime.now().replace(hour=12, minute=0)
        def ms(n):
            return int((noon - timedelta(days=n)).timestamp() * 1000)
        self.assertEqual(self.svc.report_streak()["days"], 0)
        for n in (1, 1, 2, 4):
            self.db.add_answered_report(ms(n), 20, ms(n))
        self.db.add_ignored_report(ms(3))
        self.assertEqual(self.svc.report_streak()["days"], 2)
        self.db.add_answered_report(ms(0), 0, ms(0))
        self.assertEqual(self.svc.report_streak()["days"], 3)

    def assertJson(self, obj):
        json.dumps(obj)   # JSON にできること

    # --- 計算がまだないとき -------------------------------------------
    def test_before_score_exists(self):
        with fake_module("score"):
            st = self.svc.status()
        self.assertJson(st)
        self.assertIsNone(st["score"])
        self.assertFalse(st["baseline_ready"])
        self.assertTrue(st["recording"])
        with fake_module("score"):
            self.assertEqual(self.svc.history(), [])
            self.assertEqual(self.svc.suggestion(), {"suggestion": None, "level": None})

    # --- スコアがあるとき ---------------------------------------------
    def test_status_with_score(self):
        latest = {"minute_ms": T0, "score": 52.4, "level": "tired", "reason": "普段より打ち間違いが多め",
                  "top_metric": "delete_rate", "pending": False, "baseline_ready": True}
        with fake_module("score", get_latest_score=lambda uid, **kw: latest):
            st = self.svc.status()
        self.assertJson(st)
        self.assertEqual(st["score"], 52.4)
        self.assertEqual(st["level"], "tired")
        self.assertIn(st["level"], LEVELS)
        self.assertEqual(st["updated_ms"], T0)

    def test_pending_right_after_start(self):
        """起動してからまだスコアが出ていない（判定保留）なら、START_LEVEL（少し疲れ）を出しておく（held=start）。"""
        latest = {"minute_ms": T0, "score": 52.4, "level": "tired", "pending": True, "baseline_ready": True}
        with fake_module("score", get_latest_score=lambda uid, **kw: latest):
            st = self.svc.status()
        self.assertIsNone(st["score"])
        self.assertEqual(st["level"], config.START_LEVEL)
        self.assertEqual(st["level"], "slightly_tired")
        self.assertEqual(st["held"], "start")
        self.assertIsNone(st["reason"])
        self.assertTrue(st["pending"])

    def _insert_score(self, minute_ms, score, level, pending=0, reason="r"):
        with self.db._lock:
            self.db._conn.execute(
                "INSERT INTO scores (user_id, minute_ms, score, level, reason, top_metric, pending) "
                "VALUES ('test', ?, ?, ?, ?, 'delete_rate', ?)", (minute_ms, score, level, reason, pending))
            self.db._conn.commit()

    def test_pending_holds_last_level_since_start(self):
        """起動してからスコアが出ていれば、打っていない間もその段階を出しておく（held=last）。"""
        start = self.svc.started_ms
        self._insert_score(start - 60 * 60_000, 90.0, "exhausted")      # 起動よりずっと前（使わない）
        self._insert_score(start + 60_000, 45.0, "tired", reason="普段より打ち間違いが多め")
        self._insert_score(start + 120_000, None, None, pending=1)     # 今は判定保留
        latest = {"minute_ms": start + 120_000, "pending": True, "baseline_ready": True}
        with fake_module("score", get_latest_score=lambda uid, **kw: latest):
            st = self.svc.status()
        self.assertEqual(st["held"], "last")
        self.assertEqual((st["level"], st["score"], st["reason"]), ("tired", 45.0, "普段より打ち間違いが多め"))
        self.assertEqual(st["updated_ms"], start + 120_000)
        with fake_module("score", get_latest_score=lambda uid, **kw: latest):
            self.assertEqual(self.svc.suggestion()["level"], "tired")     # 提案も前回の段階で出る

    def test_not_held_when_scored_or_learning(self):
        latest = {"minute_ms": T0, "score": 52.4, "level": "tired", "pending": False, "baseline_ready": True}
        with fake_module("score", get_latest_score=lambda uid, **kw: latest):
            self.assertIsNone(self.svc.status()["held"])
        with fake_module("score", get_latest_score=lambda uid, **kw: {"baseline_ready": False}):
            st = self.svc.status()
        self.assertIsNone(st["held"])
        self.assertIsNone(st["level"])                                   # 普段を覚えている間は出さない

    def test_score_error_does_not_break_api(self):
        def boom(uid, **kw):
            raise RuntimeError("計算のバグ")
        with fake_module("score", get_latest_score=boom), self.assertLogs("core.api.service", "ERROR"):
            st = self.svc.status()
        self.assertIsNone(st["score"])

    def test_history(self):
        rows = [{"minute_ms": T0, "score": float("nan"), "level": None, "pending": 1},
                {"minute_ms": T0 + 60_000, "score": 35.0, "level": "slightly_tired", "pending": 0}]
        with fake_module("score", get_scores=lambda uid, a, b, **kw: rows):
            h = self.svc.history(T0 - 1, T0 + 120_000)
        self.assertJson(h)
        self.assertIsNone(h[0]["score"])         # NaN は null
        self.assertEqual(h[1]["score"], 35.0)
        with self.assertRaises(ApiError):
            self.svc.history(T0, T0)

    # --- ものさし ------------------------------------------------------
    def test_detail_and_breaks(self):
        """詳細画面（#17）は core.analysis.detail の結果をそのまま返す。休憩は範囲を確かめる。"""
        with fake_module("detail", detail=lambda uid, now, db_path: {"fatigue_type": {"status": "learning"}, "now": now},
                         breaks=lambda uid, a, b, db_path: [{"start_ms": a, "end_ms": b, "reason": "paused"}]):
            d = self.svc.detail(now=T0)
            b = self.svc.breaks(T0 - 1000, T0)
        self.assertJson(d)
        self.assertEqual(d["now"], T0)
        self.assertEqual(b, [{"start_ms": T0 - 1000, "end_ms": T0, "reason": "paused"}])
        with self.assertRaises(ApiError):
            self.svc.breaks(T0, T0)
        with fake_module("detail"):
            self.assertEqual(self.svc.breaks(T0 - 1000, T0), [])
            with self.assertRaises(ApiError) as e:
                self.svc.detail()
        self.assertEqual(e.exception.status, 501)

    def test_detail_with_real_db(self):
        """本物の計算で、空の DB でも全部「判定中」で返る。"""
        d = self.svc.detail()
        self.assertJson(d)
        self.assertEqual(d["forecast"]["status"], "learning")
        self.assertEqual(self.svc.breaks(), [])

    def test_metrics(self):
        self.db._conn.execute(
            "INSERT INTO features_1min (user_id, minute_ms, active_ms, n_keys, delete_rate, iki_median_ms, iki_iqr_ms,"
            " hold_median_ms, long_pause_count, app_switch_count, pending) VALUES ('test', ?, 900000, 300, 0.12, 250, 80, 95, 3, 2, 0)",
            (T0,),
        )
        base = {"delete_rate": {"median": 0.08, "mad": 0.02}, "iki_median_ms": {"median": 240, "mad": 20}}
        with fake_module("baseline", get_baseline=lambda uid, **kw: base):
            m = self.svc.metrics()
        self.assertJson(m)
        self.assertTrue(m["baseline_ready"])
        self.assertEqual([x["metric"] for x in m["metrics"]], list(METRICS))
        d = m["metrics"][0]
        self.assertEqual(d["value"], 0.12)
        self.assertAlmostEqual(d["z"], 2.0)
        self.assertAlmostEqual(d["low"], 0.06)
        self.assertIsNone(m["metrics"][2]["z"])   # 基準がない指標は z なし

    # --- 提案 --------------------------------------------------------
    def test_suggestion_and_try(self):
        latest = {"minute_ms": T0, "score": 7.0, "level": "tired", "pending": False, "baseline_ready": True}
        with fake_module("score", get_latest_score=lambda uid, db_path=None: latest):
            res = self.svc.suggestion()
        self.assertJson(res)
        self.assertEqual(res["suggestion"]["kind"], "hands_on")   # tired → 手を動かす
        sid = res["suggestion"]["id"]
        self.assertEqual(self.svc.try_suggestion({"id": sid}), {"ok": True, "id": sid})
        with self.assertRaises(ApiError):
            self.svc.try_suggestion({"id": sid + 100})
        with self.assertRaises(ApiError):
            self.svc.try_suggestion({})

    # --- 自己申告 ------------------------------------------------------
    def test_self_report(self):
        r = self.svc.self_report({"prompt_ms": T0, "response": "answered", "fatigue": 70, "answer_ms": T0 + 5000})
        self.assertTrue(r["ok"])
        self.svc.self_report({"prompt_ms": T0 + 1, "response": "ignored"})
        rows = self.db.between("self_reports", 0, T0 * 2)
        self.assertEqual([(x["fatigue"], x["response"]) for x in rows], [(70, "answered"), (None, "ignored")])
        self.svc.self_report({"prompt_ms": T0 + 2, "response": "answered", "fatigue": 0, "answer_ms": T0 + 3})
        self.svc.self_report({"prompt_ms": T0 + 4, "response": "answered", "fatigue": 100, "answer_ms": T0 + 5})
        for bad in ({"prompt_ms": T0, "response": "answered", "fatigue": -1},
                    {"prompt_ms": T0, "response": "answered", "fatigue": 101},
                    {"prompt_ms": T0, "response": "answered", "level": 7},
                    {"prompt_ms": T0, "response": "answered"},
                    {"prompt_ms": T0, "response": "later"},
                    {"response": "ignored"}):
            with self.assertRaises(ApiError, msg=bad):
                self.svc.self_report(bad)

    # --- 一時停止 ------------------------------------------------------
    def test_pause_resume(self):
        self.assertEqual(self.svc.pause(), {"ok": True, "recording": False})
        self.assertFalse(self.svc.status()["recording"])
        self.assertEqual(self.svc.resume(), {"ok": True, "recording": True})
        self.assertTrue(Service.recording())

    # --- 生ログ --------------------------------------------------------
    def test_recent_logs_have_no_characters(self):
        self.db.add_key_presses([(T0, T0 + 80, "char"), (T0 + 100, T0 + 160, "backspace")])
        logs = self.svc.recent_logs(10)
        self.assertEqual(set(logs[0]), {"down_ms", "up_ms", "key_detail"})
        self.assertEqual(logs[0]["key_detail"], "backspace")   # 新しい順

    # --- 1分ごとの計算 -------------------------------------------------
    def test_pipeline_computes_features(self):
        self.db.add_key_presses([(T0 + i * 200, T0 + i * 200 + 80, "char") for i in range(150)])
        done = run_pipeline(self.db, now=T0 + 60_000)
        self.assertGreaterEqual(done.get("features", 0), 1)
        self.assertIsNotNone(self.svc._latest_features())

    def test_pipeline_updates_baseline_hourly(self):
        """基準（#9）は起動直後に1回、そのあとは1時間に1回だけ作り直す。"""
        from unittest import mock

        from core.api import service

        service._last_baseline_ms.clear()
        with mock.patch("core.analysis.baseline.update_baseline", return_value=None) as upd, \
             mock.patch("core.analysis.baseline.get_baseline", return_value={"delete_rate": {}}):
            run_pipeline(self.db, now=T0)                    # 起動直後 → 呼ぶ
            run_pipeline(self.db, now=T0 + 59 * 60_000)      # 59分後 → 呼ばない
            run_pipeline(self.db, now=T0 + 60 * 60_000)      # 60分後 → 呼ぶ
        self.assertEqual(upd.call_count, 2)
        self.assertEqual(upd.call_args.kwargs["now_ms"], T0 + 60 * 60_000)
        service._last_baseline_ms.clear()

    def test_pipeline_tries_baseline_every_minute_until_ready(self):
        """基準がまだないあいだは毎分ためす（条件がそろったら、1時間待たずにスコアに切り替わる）。"""
        from unittest import mock

        from core.api import service

        service._last_baseline_ms.clear()
        with mock.patch("core.analysis.baseline.update_baseline", return_value=None) as upd, \
             mock.patch("core.analysis.baseline.get_baseline", return_value=None):
            run_pipeline(self.db, now=T0)
            run_pipeline(self.db, now=T0 + 60_000)
            run_pipeline(self.db, now=T0 + 2 * 60_000)
        self.assertEqual(upd.call_count, 3)
        service._last_baseline_ms.clear()

    def test_status_learning_progress(self):
        """基準がないあいだは、いつごろスコアが出るか（learning）を返す。"""
        self.db._conn.executemany(
            "INSERT INTO features_1min (user_id, minute_ms, active_ms, n_keys, long_pause_count, app_switch_count, pending) "
            "VALUES (?, ?, 60000, 150, 0, 0, ?)",
            [(self.db.user_id, T0, 1), (self.db.user_id, T0 + 60_000, 0), (self.db.user_id, T0 + 120_000, 0)],
        )
        self.db._conn.commit()
        with fake_module("score"):
            st = self.svc.status()
        self.assertJson(st)
        self.assertEqual(st["learning"], {"eta_ms": T0 + 60_000 + 24 * 60 * 60_000, "minutes": 2,
                                          "minutes_needed": config.BASELINE_MIN_MINUTES})
        latest = {"minute_ms": T0, "score": 7.0, "level": "calm", "pending": False, "baseline_ready": True}
        with fake_module("score", get_latest_score=lambda uid, **kw: latest):
            self.assertIsNone(self.svc.status()["learning"])


if __name__ == "__main__":
    unittest.main()
