"""クラスルームの課題（Issue #36）のテスト。Google にはつながず、偽物の API で確かめる。

    python -m unittest discover -s tests
"""

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import classroom, config
from core.analysis import suggest as suggest_mod
from core.analysis.suggest import pick_assignment, suggest

T0 = 1_765_000_000_000   # 2025-12-06 05:46 UTC
HOUR = 3_600_000


def a(id, hours, submitted=False):
    return {"id": id, "title": f"課題{id}", "course": "統計学", "due_ms": T0 + int(hours * HOUR),
            "link": "https://classroom.google.com/c/x/a/y", "submitted": submitted}


class PickTest(unittest.TestCase):
    def test_nearest_unsubmitted(self):
        got = pick_assignment("calm", [a("late", 30), a("done", 2, submitted=True), a("near", 10)], T0)
        self.assertEqual(got["id"], "near")
        self.assertEqual(got["hours_left"], 10.0)
        self.assertTrue(got["urgent"])

    def test_skip_past_but_keep_far(self):
        """期限が過ぎた課題は出さない。期限が先の課題も出す（12/17：元気なときは先の課題も進められる）。"""
        self.assertIsNone(pick_assignment("calm", [a("past", -1)], T0))
        got = pick_assignment("calm", [a("past", -1), a("far", 24 * 8)], T0)
        self.assertEqual(got["id"], "far")
        self.assertFalse(got["urgent"])

    def test_earliest_first_even_if_far(self):
        got = pick_assignment("calm", [a("month", 24 * 30), a("week", 24 * 8)], T0)
        self.assertEqual(got["id"], "week")

    def test_days_ahead_limit_still_works(self):
        with mock.patch.object(config, "ASSIGNMENT_DAYS_AHEAD", 7):
            self.assertIsNone(pick_assignment("calm", [a("far", 24 * 8)], T0))

    def test_none(self):
        self.assertIsNone(pick_assignment("calm", None, T0))
        self.assertIsNone(pick_assignment("calm", [a("done", 3, submitted=True)], T0))

    def test_message_by_level_and_time(self):
        calm = pick_assignment("calm", [a("x", 50)], T0)
        self.assertEqual(calm["message"], "この課題が残っています。今やりませんか？")
        self.assertFalse(calm["urgent"])
        tired_relaxed = pick_assignment("exhausted", [a("x", 30)], T0)   # 明日〆切（24時間より先）
        tired_urgent = pick_assignment("exhausted", [a("x", 3)], T0)
        self.assertIn("15分休んで", tired_relaxed["message"])
        self.assertIn("最低限で出しましょう", tired_urgent["message"])

    # --- いつ出すか（#63）：T0 は 2025-12-06（土）14:46 日本時間 ---------------------
    def test_today_and_tomorrow_shown_at_every_level(self):
        """今日・明日〆切は、どの段階でも出す（明日の 23:59 まで）。"""
        tomorrow_night = a("tmr", 33)            # 12/7 23:46
        for level in config.SUGGEST_BY_LEVEL:
            self.assertEqual(pick_assignment(level, [tomorrow_night], T0)["id"], "tmr", level)

    def test_later_only_when_calm_or_slightly_tired(self):
        """明後日より先は、元気・少し疲れのときだけ。"""
        day_after = a("later", 34)               # 12/8 00:46（明後日）
        self.assertEqual(pick_assignment("calm", [day_after], T0)["id"], "later")
        self.assertEqual(pick_assignment("slightly_tired", [day_after], T0)["id"], "later")
        for level in ("tired", "very_tired", "exhausted"):
            self.assertIsNone(pick_assignment(level, [day_after], T0), level)

    def test_tired_skips_later_but_keeps_tomorrow(self):
        """疲れているときは、先の課題を飛ばして明日〆切を出す。"""
        got = pick_assignment("very_tired", [a("later", 24 * 5), a("tmr", 20)], T0)
        self.assertEqual(got["id"], "tmr")

    def test_days_counted_by_local_date(self):
        """日付は日本時間で数える（UTC だと日付がずれる時間でも）。"""
        self.assertEqual(suggest_mod._days_until(T0 + 9 * HOUR, T0), 0)    # 12/6 23:46
        self.assertEqual(suggest_mod._days_until(T0 + 10 * HOUR, T0), 1)   # 12/7 00:46

    def test_suggest_has_assignment(self):
        s = suggest("calm", assignments=[a("x", 5)], now=T0)
        self.assertEqual(s["kind"], "deep")
        self.assertEqual(s["assignment"]["id"], "x")
        self.assertIsNone(suggest("calm", now=T0)["assignment"])

    def test_names_not_in_sqlite(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "t.db"
            suggest("tired", user_id="u", db_path=path, now=T0, assignments=[a("x", 5)])
            conn = sqlite3.connect(path)
            dump = "\n".join(conn.iterdump())
            conn.close()
        self.assertNotIn("課題x", dump)
        self.assertNotIn("統計学", dump)


class FakeReq:
    def __init__(self, data):
        self.data = data

    def execute(self):
        return self.data


class FakeService:
    """googleapiclient の service の形をまねる。"""

    def __init__(self):
        works = [
            {"id": "w1", "title": "レポート", "dueDate": {"year": 2025, "month": 12, "day": 6},
             "dueTime": {"hours": 14, "minutes": 0}, "alternateLink": "https://classroom.google.com/c/1/a/w1"},
            {"id": "w2", "title": "小テスト", "dueDate": {"year": 2025, "month": 12, "day": 7},
             "dueTime": {"hours": 1}, "alternateLink": "https://classroom.google.com/c/1/a/w2"},
            {"id": "w3", "title": "期限なし"},
            {"id": "w4", "title": "先月", "dueDate": {"year": 2025, "month": 11, "day": 1}},
            {"id": "w5", "title": "来月", "dueDate": {"year": 2026, "month": 1, "day": 20},
             "alternateLink": "https://classroom.google.com/c/1/a/w5"},
        ]
        subs = [{"courseWorkId": "w2", "state": "TURNED_IN"}, {"courseWorkId": "w1", "state": "CREATED"}]
        self._courses = lambda **k: FakeReq({"courses": [{"id": "1", "name": "統計学"}]})
        self._works = lambda **k: FakeReq({"courseWork": works})
        self._subs = lambda **k: FakeReq({"studentSubmissions": subs})

    def courses(self):
        return self

    def courseWork(self):
        return self

    def studentSubmissions(self):
        return self

    def list(self, **k):
        if "courseWorkId" in k:
            return self._subs(**k)
        if "courseId" in k:
            return self._works(**k)
        return self._courses(**k)


class FetchTest(unittest.TestCase):
    def test_fetch(self):
        got = classroom.fetch_assignments(FakeService(), T0)
        self.assertEqual([x["id"] for x in got], ["1:w1", "1:w2", "1:w5"])   # 期限が先の課題（来月）も取る
        self.assertFalse(got[0]["submitted"])
        self.assertTrue(got[1]["submitted"])
        self.assertEqual(got[0]["course"], "統計学")
        self.assertEqual(got[0]["link"], "https://classroom.google.com/c/1/a/w1")

    def test_due_without_time_is_end_of_day_jst(self):
        ms = classroom.due_ms({"dueDate": {"year": 2025, "month": 12, "day": 6}})
        self.assertEqual(ms, 1765033140000)   # 2025-12-06 23:59 JST


class CacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = Path(self.tmp.name) / "cache.json"
        self.patches = [mock.patch.object(config, "CLASSROOM_CACHE_PATH", self.cache),
                        mock.patch.dict(os.environ, {"CLASSROOM": "api"}),
                        mock.patch.object(classroom, "_last_try_ms", None)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_refresh_hourly_and_keep_old_on_error(self):
        with mock.patch.object(classroom, "_credentials", return_value=object()), \
             mock.patch.object(classroom, "_service", return_value=FakeService()):
            self.assertTrue(classroom.refresh_if_stale(T0))
            self.assertIsNone(classroom.refresh_if_stale(T0 + 30 * 60_000))   # 1時間たっていない
        self.assertEqual(len(classroom.load_assignments(T0)), 3)   # 期限が先の課題も入る
        with mock.patch.object(classroom, "_credentials", side_effect=OSError("offline")):
            self.assertFalse(classroom.refresh_if_stale(T0 + 2 * HOUR))
        self.assertEqual(len(classroom.load_assignments(T0)), 3)          # 前回の分を使う
        self.assertEqual(json.loads(self.cache.read_text())["fetched_ms"], T0)

    def test_not_logged_in(self):
        with mock.patch.object(classroom, "_credentials", return_value=None):
            self.assertFalse(classroom.refresh_if_stale(T0))
        self.assertEqual(classroom.load_assignments(T0), [])

    def test_open_only_classroom_links(self):
        classroom._write_cache([a("ok", 3), {**a("bad", 3), "link": "https://example.com/"}], T0)
        with mock.patch("webbrowser.open") as op:
            self.assertEqual(classroom.open_in_browser("ok", T0), {"id": "ok"})
            op.assert_called_once_with("https://classroom.google.com/c/x/a/y")
            with self.assertRaises(ValueError):
                classroom.open_in_browser("bad", T0)
            with self.assertRaises(LookupError):
                classroom.open_in_browser("nothing", T0)
            self.assertEqual(op.call_count, 1)

    def test_dummy_and_off(self):
        with mock.patch.dict(os.environ, {"CLASSROOM": "dummy"}):
            got = pick_assignment("calm", classroom.load_assignments(T0), T0)
            self.assertEqual(got["id"], "d1")
        with mock.patch.dict(os.environ, {"CLASSROOM": "off"}):
            self.assertEqual(classroom.load_assignments(T0), [])


if __name__ == "__main__":
    unittest.main()
