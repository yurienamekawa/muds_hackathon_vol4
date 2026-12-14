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
        return [(r["level"], r["response"]) for r in self.db.between("self_reports", 0, T0 * 2)]

    def test_wait_is_50_to_70_minutes(self):
        rng = random.Random(0)
        waits = [next_wait_ms(rng) / MIN for _ in range(200)]
        self.assertTrue(all(50 <= w <= 70 for w in waits))
        with mock.patch.object(config, "SELF_REPORT_INTERVAL_MIN", 2):
            self.assertTrue(all(1.6 <= next_wait_ms(rng) / MIN <= 2.4 for _ in range(50)))

    def test_asks_when_due_and_saves(self):
        p = self.prompter()
        self.assertIsNone(p.tick())                    # まだ時刻になっていない
        self.clock.t = p.next_ms
        self.answers = [7]
        saved = p.tick()
        self.assertEqual(saved["response"], "answered")
        self.assertGreater(p.next_ms, self.clock.t + 49 * MIN)   # 次は50分以上あと
        self.assertEqual(self.reports(), [(7, "answered")])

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
        ask_and_save(self.db, ask=lambda: 3, clock=lambda: next(clock))
        r = self.db.recent("self_reports", 1)[0]
        self.assertEqual((r["prompt_ms"], r["answer_ms"], r["level"]), (T0, T0 + 4000, 3))


if __name__ == "__main__":
    unittest.main()
