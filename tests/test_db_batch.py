"""まとめて書き込むときに、途中で失敗しても行が二重にならないことのテスト（Issue #22）。

    python -m unittest discover -s tests
"""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import config
from core.logger.recorder import Recorder
from core.storage.db import Database

T0 = 1_765_000_000_000
TABLES = ("key_presses", "mouse_moves", "mouse_clicks", "mouse_scrolls", "app_switches")


class BatchWriteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(user_id="test", path=Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def counts(self):
        return {t: self.db.count(t) for t in TABLES}

    def test_batch_functions(self):
        self.assertEqual(self.db.add_mouse_clicks([(T0, "left"), (T0 + 1, "right")]), 2)
        self.assertEqual(self.db.add_mouse_scrolls([(T0, 0, -3)]), 1)
        self.assertEqual(self.db.add_app_switches([(T0, "Code"), (T0 + 5, "Notion")]), 2)
        self.assertEqual([r["app_name"] for r in self.db.between("app_switches", 0, T0 * 2)], ["Code", "Notion"])
        with self.assertRaises(ValueError):
            self.db.add_mouse_clicks([(T0, "button8")])

    def test_add_records_all_or_nothing(self):
        good = dict(
            key_presses=[(T0, T0 + 80, "char")],
            mouse_moves=[(T0, 1, 2)],
            mouse_clicks=[(T0, "left")],
            mouse_scrolls=[(T0, 0, -1)],
        )
        # 最後の app_switches で失敗させる（app_name が空）→ 先に書いた分も残らない
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.add_records(**good, app_switches=[(T0, None)])
        self.assertEqual(self.counts(), dict.fromkeys(TABLES, 0))

        # もう一度書くと、ちょうど1回分だけ入る
        written = self.db.add_records(**good, app_switches=[(T0, "Code")])
        self.assertEqual(written, dict.fromkeys(TABLES, 1))
        self.assertEqual(self.counts(), dict.fromkeys(TABLES, 1))

    def test_recorder_retry_does_not_duplicate(self):
        with mock.patch.object(config, "PAUSE_FLAG_PATH", Path(self.tmp.name) / "PAUSED"):
            r = Recorder(self.db, "builtin")
            r.start(ts=T0, background=False)
            r.on_key_down(0, T0 + 10)
            r.on_key_up(0, T0 + 90)
            r.on_mouse_move(1, 2, T0 + 100)
            r.on_click("left", T0 + 110)
            r.on_scroll(0, -4, T0 + 120)
            r.on_app("Notion", T0 + 130)

            before = self.counts()
            # 1回目の書き込みは app_switches のところで失敗する
            real = self.db._conn
            calls = {"n": 0}

            class FailingConn:
                def __getattr__(self, name):
                    return getattr(real, name)

                def executemany(self, sql, data):
                    if "app_switches" in sql and calls["n"] == 0:
                        calls["n"] += 1
                        raise sqlite3.OperationalError("disk I/O error（テスト用）")
                    return real.executemany(sql, data)

            self.db._conn = FailingConn()
            try:
                with self.assertLogs("core.logger.recorder", level="ERROR"):
                    self.assertEqual(sum(r.flush().values()), 0)
                self.assertEqual(self.counts(), before)   # 途中まで書けた分も残っていない
                r.flush()                                 # 2回目で全部入る
            finally:
                self.db._conn = real
            after = self.counts()
            r.stop(ts=T0 + 1000)

        self.assertEqual(after["key_presses"] - before["key_presses"], 1)
        self.assertEqual(after["mouse_clicks"] - before["mouse_clicks"], 1)
        self.assertEqual(after["mouse_scrolls"] - before["mouse_scrolls"], 1)
        self.assertEqual(after["app_switches"] - before["app_switches"], 1)
        self.assertEqual(after["mouse_moves"] - before["mouse_moves"], 1)


if __name__ == "__main__":
    unittest.main()
