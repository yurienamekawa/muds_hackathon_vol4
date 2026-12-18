"""カレンダーの予定（Issue #37）のテスト。Mac の「カレンダー」は使わず、取ってきたあとの形で確かめる。

    python -m unittest tests.test_schedule
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import config, schedule  # noqa: E402
from core.analysis import suggest as sg  # noqa: E402

TZ = ZoneInfo("Asia/Tokyo")
MIN = 60_000


def ms(y, mo, d, h, mi=0) -> int:
    return int(datetime(y, mo, d, h, mi, tzinfo=TZ).timestamp() * 1000)


def ev(title="ゼミ", start=None, end=None, **kw) -> dict:
    start = start if start is not None else ms(2026, 12, 16, 14)
    end = end if end is not None else start + 90 * MIN
    return {"id": kw.pop("id", "x"), "title": title, "calendar": kw.pop("calendar", "大学"),
            "start_ms": start, "end_ms": end, "all_day": False, "free": False, "canceled": False, **kw}


class FilterTest(unittest.TestCase):
    def test_title_words(self):
        self.assertTrue(schedule.excluded_by_title("2限 休講"))
        self.assertTrue(schedule.excluded_by_title("お休み"))
        self.assertTrue(schedule.excluded_by_title("ゼミ中止"))
        self.assertFalse(schedule.excluded_by_title("休日出勤"))        # 休みではなく予定がある
        self.assertFalse(schedule.excluded_by_title("休日バイト"))
        self.assertFalse(schedule.excluded_by_title("ゼミ"))

    def test_keep_event(self):
        self.assertTrue(schedule.keep_event(ev()))
        self.assertFalse(schedule.keep_event(ev(all_day=True)))
        self.assertFalse(schedule.keep_event(ev(free=True)))
        self.assertFalse(schedule.keep_event(ev(canceled=True)))
        self.assertFalse(schedule.keep_event(ev("3限 休講")))
        self.assertFalse(schedule.keep_event(ev(calendar="日本の祝日")))
        self.assertFalse(schedule.keep_event(ev(start=10, end=10)))

    def test_calendar_names_env(self):
        with mock.patch.dict(os.environ, {"CALENDAR_NAMES": "バイト"}):
            self.assertFalse(schedule.keep_event(ev(calendar="大学")))
            self.assertTrue(schedule.keep_event(ev(calendar="バイト")))

    def test_clean_drops_flags_and_sorts(self):
        out = schedule.clean([ev("B", start=ms(2026, 12, 16, 15)), ev("A", start=ms(2026, 12, 16, 9)),
                              ev("休講", start=ms(2026, 12, 16, 10))])
        self.assertEqual([e["title"] for e in out], ["A", "B"])
        self.assertEqual(set(out[0]), {"id", "title", "calendar", "start_ms", "end_ms"})


class NextEventTest(unittest.TestCase):
    def test_next_within_window(self):
        now = ms(2026, 12, 16, 13)
        events = [ev("あと", start=ms(2026, 12, 16, 15)), ev("すぐ", start=ms(2026, 12, 16, 13, 40))]
        self.assertEqual(schedule.next_event(events, now)["title"], "すぐ")
        self.assertIsNone(schedule.next_event([ev(start=ms(2026, 12, 16, 15))], now))   # 60分より先
        self.assertIsNone(schedule.next_event([ev(start=ms(2026, 12, 16, 12))], now))   # もう始まっている

    def test_current(self):
        now = ms(2026, 12, 16, 14, 30)
        self.assertEqual(schedule.current_event([ev()], now)["title"], "ゼミ")


class DayEventsTest(unittest.TestCase):
    def test_hours_and_clip(self):
        day = datetime(2026, 12, 17).date()
        hours = list(range(9, 22))
        events = [
            ev("統計学Ⅱ", start=ms(2026, 12, 17, 10, 40), end=ms(2026, 12, 17, 12, 10)),
            ev("朝の授業", start=ms(2026, 12, 17, 8), end=ms(2026, 12, 17, 10)),       # 9時より前は切る
            ev("とても長い予定の名前", start=ms(2026, 12, 17, 20), end=ms(2026, 12, 18, 1)),  # 日をまたぐ
            ev("今日", start=ms(2026, 12, 16, 14)),                                         # 別の日
        ]
        out = schedule.events_for_day(events, day, hours)
        self.assertEqual([(e["start_hour"], e["end_hour"]) for e in out], [(10, 13), (9, 10), (20, 22)])
        self.assertEqual(out[2]["label"], "とても長い…")
        self.assertTrue(all(e["kind"] == "event" for e in out))


class CacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "calendar_cache.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_refresh_and_load(self):
        now = ms(2026, 12, 16, 13)
        with mock.patch.dict(os.environ, {"CALENDAR": "mac"}), \
                mock.patch.object(schedule, "fetch_events", return_value=[ev()]) as fetch:
            self.assertTrue(schedule.refresh_if_stale(now, self.path))
            self.assertIsNone(schedule.refresh_if_stale(now + 5 * MIN, self.path))     # 10分たつまで取らない
            self.assertTrue(schedule.refresh_if_stale(now + 11 * MIN, self.path))
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(schedule.load_events(now, self.path)[0]["title"], "ゼミ")

    def test_failure_keeps_old(self):
        now = ms(2026, 12, 16, 13)
        schedule._write_cache([ev()], now - 60 * MIN, self.path)
        with mock.patch.dict(os.environ, {"CALENDAR": "mac"}), \
                mock.patch.object(schedule, "fetch_events", side_effect=RuntimeError("許可なし")):
            self.assertFalse(schedule.refresh_if_stale(now, self.path))
            self.assertEqual(len(schedule.load_events(now, self.path)), 1)

    def test_off_and_default(self):
        with mock.patch.dict(os.environ, {"CALENDAR": "off"}):
            self.assertEqual(schedule.load_events(0, self.path), [])
            self.assertIsNone(schedule.refresh_if_stale(0, self.path))
        with mock.patch.dict(os.environ, {"CALENDAR": ""}), mock.patch.object(schedule, "authorized", return_value=False):
            self.assertEqual(schedule.source(), "off")          # 許可していなければ使わない（画面が勝手に出ない）
        with mock.patch.dict(os.environ, {"CALENDAR": ""}), mock.patch.object(schedule, "authorized", return_value=True):
            self.assertEqual(schedule.source(), "mac")

    def test_dummy(self):
        now = ms(2026, 12, 16, 13)
        with mock.patch.dict(os.environ, {"CALENDAR": "dummy"}):
            events = schedule.load_events(now, self.path)
        self.assertEqual(schedule.next_event(events, now)["title"], "ゼミ")
        tomorrow = datetime(2026, 12, 17).date()
        self.assertEqual(len(schedule.events_for_day(events, tomorrow, config.DETAIL_FORECAST_HOURS)), 3)


class SuggestWithEventTest(unittest.TestCase):
    def test_messages(self):
        now = ms(2026, 12, 16, 13)
        soon = [ev(start=now + 10 * MIN)]
        later = [ev(start=now + 40 * MIN)]
        e = sg.pick_next_event("calm", soon, now)
        self.assertTrue(e["urgent"])
        self.assertIn("あと10分", e["message"])
        self.assertIn("準備", e["message"])
        self.assertIn("終わる大きさ", sg.pick_next_event("tired", later, now)["message"])
        self.assertIn("休みましょう", sg.pick_next_event("exhausted", later, now)["message"])
        self.assertIsNone(sg.pick_next_event("calm", [], now))
        self.assertIsNone(sg.pick_next_event("calm", None, now))

    def test_suggest_adds_next_event(self):
        now = ms(2026, 12, 16, 13)
        card = sg.suggest("tired", now=now, events=[ev(start=now + 30 * MIN)])
        self.assertEqual(card["next_event"]["title"], "ゼミ")
        self.assertIsNone(sg.suggest("tired", now=now)["next_event"])

    def test_not_written_to_db(self):
        """予定の名前は suggestions テーブルに書かない（Supabase に送らない）。"""
        import sqlite3

        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "t.db"
            now = ms(2026, 12, 16, 13)
            sg.suggest("tired", user_id="u", db_path=db, now=now, events=[ev("ひみつの予定", start=now + 30 * MIN)])
            conn = sqlite3.connect(db)
            rows = conn.execute("select * from suggestions").fetchall()
            conn.close()
        self.assertTrue(rows)
        self.assertNotIn("ひみつの予定", repr(rows))


class FakeGoogle:
    """Calendar API の代わり。calendarList().list().execute() と events().list(...).execute() だけ。"""

    def __init__(self, calendars, events_by_cal):
        self.calendars, self.events_by_cal, self.calls = calendars, events_by_cal, []

    def calendarList(self):
        outer = self

        class L:
            def list(self):
                return mock.Mock(execute=lambda: {"items": outer.calendars})
        return L()

    def events(self):
        outer = self

        class E:
            def list(self, calendarId, **kw):
                outer.calls.append((calendarId, kw))
                return mock.Mock(execute=lambda: {"items": outer.events_by_cal.get(calendarId, [])})
        return E()


class GoogleTest(unittest.TestCase):
    def test_from_google(self):
        e = schedule.from_google({"id": "a", "summary": "ゼミ", "start": {"dateTime": "2026-12-16T14:00:00+09:00"},
                                  "end": {"dateTime": "2026-12-16T15:30:00+09:00"}}, "大学")
        self.assertEqual((e["start_ms"], e["end_ms"]), (ms(2026, 12, 16, 14), ms(2026, 12, 16, 15, 30)))
        self.assertFalse(e["all_day"] or e["free"] or e["canceled"])
        allday = schedule.from_google({"summary": "休講日", "start": {"date": "2026-12-17"}, "end": {"date": "2026-12-18"}}, "大学")
        self.assertTrue(allday["all_day"])
        self.assertEqual(allday["start_ms"], ms(2026, 12, 17, 0))
        free = schedule.from_google({"summary": "x", "transparency": "transparent", "status": "cancelled",
                                     "start": {"dateTime": "2026-12-16T14:00:00+09:00"},
                                     "end": {"dateTime": "2026-12-16T15:00:00+09:00"}}, "大学")
        self.assertTrue(free["free"] and free["canceled"])

    def test_fetch_filters(self):
        def item(i, title, h, **kw):
            return {"id": i, "summary": title, "start": {"dateTime": f"2026-12-16T{h:02d}:00:00+09:00"},
                    "end": {"dateTime": f"2026-12-16T{h + 1:02d}:00:00+09:00"}, **kw}
        svc = FakeGoogle(
            [{"id": "c1", "summary": "大学"}, {"id": "c2", "summary": "日本の祝日"},
             {"id": "c3", "summary": "隠してる", "selected": False}],
            {"c1": [item("1", "ゼミ", 14), item("2", "2限 休講", 10), item("3", "空き", 16, transparency="transparent"),
                    {"id": "4", "summary": "休講日", "start": {"date": "2026-12-16"}, "end": {"date": "2026-12-17"}}],
             "c2": [item("5", "祝日", 9)], "c3": [item("6", "ひみつ", 9)]},
        )
        out = schedule.fetch_google_events(ms(2026, 12, 16, 13), service=svc)
        self.assertEqual([e["title"] for e in out], ["ゼミ"])
        self.assertEqual([c for c, _ in svc.calls], ["c1"])               # 祝日・表示を外したカレンダーは読まない
        self.assertTrue(svc.calls[0][1]["singleEvents"])                  # くり返しの予定も1回ずつ

    def test_source_prefers_google_login(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"CALENDAR": ""}):
            token = Path(d) / "t.json"
            with mock.patch.object(config, "GOOGLE_CALENDAR_TOKEN_PATH", token), \
                    mock.patch.object(schedule, "authorized", return_value=False):
                self.assertEqual(schedule.source(), "off")
                token.write_text("{}")
                self.assertEqual(schedule.source(), "google")

    def test_refresh_uses_google(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"CALENDAR": "google"}), \
                mock.patch.object(schedule, "fetch_google_events", return_value=[]) as g, \
                mock.patch.object(schedule, "fetch_events", side_effect=AssertionError("Mac は使わない")):
            self.assertTrue(schedule.refresh_if_stale(0, Path(d) / "c.json"))
        g.assert_called_once()


class LoginTest(unittest.TestCase):
    def test_can_login_uses_same_file_as_classroom(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "credentials.json"
            with mock.patch.object(config, "CLASSROOM_CREDENTIALS_PATH", f):
                self.assertFalse(schedule.can_login())
                f.write_text("{}")
                self.assertTrue(schedule.can_login())

    def test_login_saves_calendar_token_only(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            creds = mock.Mock(to_json=lambda: '{"token": "x"}', id_token=None)
            flow = mock.Mock(run_local_server=lambda port, prompt: creds)
            fake = mock.Mock(InstalledAppFlow=mock.Mock(from_client_secrets_file=lambda path, scopes: flow))
            (d / "credentials.json").write_text("{}")
            with mock.patch.dict(sys.modules, {"google_auth_oauthlib.flow": fake}), \
                    mock.patch.object(config, "CLASSROOM_CREDENTIALS_PATH", d / "credentials.json"), \
                    mock.patch.object(config, "GOOGLE_ACCOUNTS_PATH", d / "accounts.json"), \
                    mock.patch.object(config, "CALENDAR_CACHE_PATH", d / "cal_cache.json"), \
                    mock.patch.object(config, "GOOGLE_CALENDAR_TOKEN_PATH", d / "cal.json"), \
                    mock.patch.object(config, "GOOGLE_TOKEN_PATH", d / "classroom.json"):
                schedule.login()
                self.assertTrue((d / "cal.json").exists())
                self.assertFalse((d / "classroom.json").exists())     # クラスルームのログインには触らない


if __name__ == "__main__":
    unittest.main()
