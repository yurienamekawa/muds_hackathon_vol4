"""記録の仕組みのうち、Mac がなくても確かめられる部分のテスト。

    python -m unittest discover tests
"""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import config
from core.logger.keyboard import KeyTracker, classify
from core.logger.mouse import MouseTracker
from core.logger.recorder import Recorder
from core.storage.db import Database

T0 = 1_765_000_000_000


class ClassifyTest(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(classify(0), "char")       # A
        self.assertEqual(classify(18), "char")      # 1
        self.assertEqual(classify(51), "backspace")
        self.assertEqual(classify(117), "delete")
        self.assertEqual(classify(36), "enter")
        self.assertEqual(classify(76), "enter")
        self.assertEqual(classify(49), "space")
        self.assertEqual(classify(123), "arrow")
        self.assertEqual(classify(55), "cmd")
        self.assertEqual(classify(60), "shift")
        self.assertEqual(classify(58), "option")
        self.assertEqual(classify(59), "control")
        self.assertEqual(classify(102), "eisu")
        self.assertEqual(classify(104), "kana")
        self.assertEqual(classify(48), "tab")
        self.assertEqual(classify(53), "esc")
        self.assertEqual(classify(122), "other")    # F1


class KeyTrackerTest(unittest.TestCase):
    def test_press_release_and_autorepeat(self):
        rows = []
        k = KeyTracker(rows.append)
        k.press(0, T0)
        k.press(0, T0 + 30)       # 押しっぱなしの繰り返し
        k.release(0, T0 + 100)
        k.release(0, T0 + 200)    # 対になる押下がない
        self.assertEqual(rows, [(T0, T0 + 100, "char")])

    def test_modifier_flags(self):
        rows = []
        k = KeyTracker(rows.append)
        k.flags_changed(55, 0x08 | 0x100000, T0)   # 左 Command を押す
        k.flags_changed(55, 0x0, T0 + 50)          # 離す
        self.assertEqual(rows, [(T0, T0 + 50, "cmd")])

    def test_abort(self):
        rows = []
        k = KeyTracker(rows.append)
        k.press(51, T0)
        k.abort_all()
        k.release(51, T0 + 10)
        self.assertEqual(rows, [(T0, None, "backspace")])


class MouseTrackerTest(unittest.TestCase):
    def test_thinning_and_scroll_bins(self):
        moves, clicks, scrolls = [], [], []
        m = MouseTracker(moves.append, clicks.append, scrolls.append)
        for i in range(0, 200, 10):           # 10ミリ秒おきに 20 回
            m.move(i, i, T0 + i)
        self.assertEqual([r[0] - T0 for r in moves], [0, 50, 100, 150])
        m.scroll(0, -3, T0)
        m.scroll(0, -2, T0 + 20)
        m.scroll(1, 0, T0 + 60)
        m.flush()
        self.assertEqual(scrolls, [(T0, 0, -5), (T0 + 60, 1, 0)])
        m.click("left", T0)
        m.click("button8", T0)
        self.assertEqual(clicks, [(T0, "left")])


class RecorderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tmp = Path(self.tmp.name)
        self.flag = mock.patch.object(config, "PAUSE_FLAG_PATH", tmp / "PAUSED")
        self.flag.start()
        self.db = Database(user_id="test", path=tmp / "t.db")

    def tearDown(self):
        self.flag.stop()
        self.db.close()
        self.tmp.cleanup()

    def test_pause_sleep_and_restart(self):
        r = Recorder(self.db, "builtin")
        r.start(ts=T0, background=False)
        r.on_app("Code", T0 + 1)
        r.on_key_down(0, T0 + 10)
        r.on_key_up(0, T0 + 90)
        r.on_mouse_move(1, 2, T0 + 100)
        r.on_click("left", T0 + 110)
        r.on_scroll(0, -4, T0 + 120)

        r.set_paused(True, T0 + 1000)
        r.on_key_down(0, T0 + 1100)        # 一時停止中のキーは残らない
        r.on_key_up(0, T0 + 1150)
        r.on_app("Slack", T0 + 1200)       # 一時停止中の切り替えも残らない
        r.set_paused(False, T0 + 2000)     # 再開・復帰したら、そのときのアプリを書き直す

        r.on_key_down(51, T0 + 2100)
        r.set_asleep("system", True, T0 + 3000)   # 押したままスリープ → up_ms は空
        r.on_key_up(51, T0 + 9000)
        r.set_asleep("system", False, T0 + 9000)
        r.stop(ts=T0 + 10000)

        keys = self.db.between("key_presses", 0, T0 * 2)
        self.assertEqual([(k["down_ms"], k["up_ms"], k["key_detail"]) for k in keys],
                         [(T0 + 10, T0 + 90, "char"), (T0 + 2100, None, "backspace")])
        apps = self.db.between("app_switches", 0, T0 * 2)
        self.assertEqual([(a["ts_ms"], a["app_name"]) for a in apps],
                         [(T0 + 1, "Code"), (T0 + 2000, "Slack"), (T0 + 9000, "Slack")])
        gaps = self.db.between("gaps", 0, T0 * 2)
        self.assertEqual([(g["start_ms"], g["end_ms"], g["reason"]) for g in gaps],
                         [(T0 + 1000, T0 + 2000, "paused"), (T0 + 3000, T0 + 9000, "sleep")])
        self.assertEqual(self.db.count("mouse_moves"), 1)
        self.assertEqual(self.db.count("mouse_clicks"), 1)
        self.assertEqual(self.db.recent("mouse_scrolls", 1)[0]["dy"], -4)
        self.assertEqual(self.db.recent("sessions", 1)[0]["end_ms"], T0 + 10000)

        # 再起動：前回の終わりから今までが app_off になる
        r2 = Recorder(self.db, "builtin")
        r2.start(ts=T0 + 60000, background=False)
        r2.stop(ts=T0 + 61000)
        last_gap = self.db.recent("gaps", 1)[0]
        self.assertEqual((last_gap["start_ms"], last_gap["end_ms"], last_gap["reason"]),
                         (T0 + 10000, T0 + 60000, "app_off"))

    def test_crashed_session_is_closed(self):
        r = Recorder(self.db, "builtin")
        r.start(ts=T0, background=False)
        r.on_key_down(0, T0 + 10)
        r.on_key_up(0, T0 + 90)
        r.set_asleep("screen", True, T0 + 500)
        r.flush()                     # ここで落ちたことにする（stop を呼ばない）
        r2 = Recorder(self.db, "builtin")
        r2.start(ts=T0 + 5000, background=False)
        sessions = self.db.between("sessions", 0, T0 * 2)
        self.assertEqual(sessions[0]["end_ms"], T0 + 500)
        gaps = self.db.between("gaps", 0, T0 * 2)
        self.assertEqual([(g["start_ms"], g["end_ms"], g["reason"]) for g in gaps],
                         [(T0 + 500, T0 + 500, "sleep"), (T0 + 500, T0 + 5000, "app_off")])

    def test_no_text_columns(self):
        # 保存先に、文字やタイトル、URL を入れる列がないこと
        cols = set()
        for t in ("key_presses", "app_switches", "mouse_moves", "mouse_clicks", "mouse_scrolls"):
            cols |= {r[1] for r in self.db._conn.execute(f"PRAGMA table_info({t})")}
        for bad in ("char", "text", "title", "url", "window"):
            self.assertFalse(any(bad == c or c.startswith(bad + "_") for c in cols), bad)


if __name__ == "__main__":
    unittest.main()
