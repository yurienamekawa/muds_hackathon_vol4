"""自己申告のかんたん版のテスト（Issue #5）。ウィンドウは出さず、答えを偽物にして確かめる。

    python -m unittest discover -s tests
"""

import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import config
from core.logger.self_report import SelfReportPrompter, ask_and_save, next_wait_ms
from core.storage.db import Database

T0 = 1_765_000_000_000
MIN = 60_000


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


class SelfReportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(user_id="test", path=Path(self.tmp.name) / "t.db")
        self.clock = Clock(T0)
        self.active = True
        self.idle = 5.0
        self.answers = []

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def prompter(self):
        return SelfReportPrompter(
            self.db, is_active=lambda: self.active, ask=lambda: self.answers.pop(0),
            idle_seconds=lambda: self.idle, clock=self.clock, rng=random.Random(1),
        )

    def reports(self):
        return [(r["fatigue"], r["response"]) for r in self.db.between("self_reports", 0, T0 * 2)]

    def test_wait_is_24_to_36_minutes(self):
        """30分おき（12/17〜）なら、ばらつきは間隔の2割まで → 24〜36分。"""
        rng = random.Random(0)
        waits = [next_wait_ms(rng) / MIN for _ in range(200)]
        self.assertTrue(all(24 <= w <= 36 for w in waits))
        with mock.patch.object(config, "SELF_REPORT_INTERVAL_MIN", 60):
            self.assertTrue(all(50 <= next_wait_ms(rng) / MIN <= 70 for _ in range(50)))
        with mock.patch.object(config, "SELF_REPORT_INTERVAL_MIN", 2):
            self.assertTrue(all(1.6 <= next_wait_ms(rng) / MIN <= 2.4 for _ in range(50)))

    def test_asks_when_due_and_saves(self):
        p = self.prompter()
        self.assertIsNone(p.tick())                    # まだ時刻になっていない
        self.clock.t = p.next_ms
        self.answers = [70]
        saved = p.tick()
        self.assertEqual(saved["response"], "answered")
        self.assertGreater(p.next_ms, self.clock.t + 23 * MIN)   # 次は24分以上あと
        self.assertEqual(self.reports(), [(70, "answered")])

    def test_waits_while_paused_or_idle(self):
        p = self.prompter()
        self.clock.t = p.next_ms
        self.active = False                            # 一時停止・スリープ中
        self.assertIsNone(p.tick())
        self.active = True
        self.idle = config.SELF_REPORT_IDLE_S + 1      # 操作がない
        self.assertIsNone(p.tick())
        self.idle = 3                                  # 操作が戻った
        self.answers = [None]                          # 放っておいた・キャンセル
        self.assertEqual(p.tick()["response"], "ignored")
        self.assertEqual(self.reports(), [(None, "ignored")])

    def test_ask_and_save_times(self):
        clock = iter([T0, T0 + 4000])
        ask_and_save(self.db, ask=lambda: 30, clock=lambda: next(clock))
        r = self.db.recent("self_reports", 1)[0]
        self.assertEqual((r["prompt_ms"], r["answer_ms"], r["fatigue"]), (T0, T0 + 4000, 30))


if __name__ == "__main__":
    unittest.main()


class OldSelfReportsTableTest(unittest.TestCase):
    """1〜9 の level の古い表は、起動したときに 0〜100 の fatigue の表に作り直される（番号は前の続きから）。"""

    def test_migrates_old_table(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "old.db"
            conn = sqlite3.connect(path)
            conn.executescript("""
                CREATE TABLE self_reports (
                  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, prompt_ms INTEGER NOT NULL,
                  answer_ms INTEGER, level INTEGER CHECK (level BETWEEN 1 AND 9),
                  response TEXT NOT NULL, dirty INTEGER NOT NULL DEFAULT 1);
                INSERT INTO self_reports (user_id, prompt_ms, answer_ms, level, response) VALUES
                  ('u', 1, 2, 7, 'answered'), ('u', 3, NULL, NULL, 'ignored');
                CREATE TABLE key_presses (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL,
                  down_ms INTEGER NOT NULL, up_ms INTEGER, key_detail TEXT NOT NULL);
                INSERT INTO key_presses (user_id, down_ms, up_ms, key_detail) VALUES ('u', 1, 2, 'char');
            """)
            conn.close()
            db = Database(user_id="u", path=path)
            cols = [r[1] for r in db._conn.execute("PRAGMA table_info(self_reports)")]
            self.assertIn("fatigue", cols)
            self.assertNotIn("level", cols)
            self.assertEqual(db.count("self_reports"), 0)          # 1〜9 の分は消える
            self.assertEqual(db.count("key_presses"), 1)           # 記録には触らない
            rid = db.add_answered_report(prompt_ms=10, fatigue=55, answer_ms=11)
            self.assertEqual(rid, 3)                               # 番号は前の続き（Supabase とぶつからない）
            db.close()
            Database(user_id="u", path=path).close()               # 2回目の起動では何もしない


class AskFallbackTest(unittest.TestCase):
    """バーのウィンドウが出せないときは、選択ウィンドウで聞き直す。"""

    def test_fallback(self):
        from core.logger import self_report as sr

        def no_window(timeout_s=None, **kw):
            raise sr.WindowUnavailable("テスト")

        with mock.patch.object(sr, "ask_with_bar", no_window), \
             mock.patch.object(sr, "ask_with_dialog", lambda timeout_s=None, **kw: 40):
            with self.assertLogs("core.logger.self_report", "WARNING"):
                self.assertEqual(sr.ask(), 40)
        with mock.patch.object(sr, "ask_with_bar", lambda timeout_s=None, **kw: 70), \
             mock.patch.object(sr, "ask_with_dialog", lambda timeout_s=None, **kw: self.fail("呼ばれない")):
            self.assertEqual(sr.ask(), 70)


class AskWithBarTest(unittest.TestCase):
    """バーのウィンドウ（別のプログラム）の答えを、閉じるのを待たずに受け取れる。"""

    def run_child(self, code, timeout_s=5):
        import subprocess
        import sys
        from core.logger import self_report as sr

        real_popen = subprocess.Popen

        def fake_popen(args, **kw):
            return real_popen([sys.executable, "-c", code], **kw)

        with mock.patch("urllib.request.urlopen"), mock.patch.object(sr.subprocess, "Popen", fake_popen):
            return sr.ask_with_bar(timeout_s)

    def test_answer_even_if_window_hangs(self):
        import time
        t = time.monotonic()
        # 答えを出したあと、ウィンドウが閉じずに固まった（30秒止まる）
        self.assertEqual(self.run_child('print(\'{"fatigue": 64}\', flush=True); import time; time.sleep(30)'), 64)
        self.assertLess(time.monotonic() - t, 10)   # 固まったウィンドウを待たない

    def test_closed_without_answer(self):
        self.assertIsNone(self.run_child("pass"))

    def test_timeout(self):
        self.assertIsNone(self.run_child("import time; time.sleep(30)", timeout_s=1))

    def test_window_unavailable(self):
        from core.logger import self_report as sr
        with self.assertRaises(sr.WindowUnavailable):
            self.run_child("import sys; sys.exit(2)")
