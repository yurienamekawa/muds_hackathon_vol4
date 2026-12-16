"""カレンダーの予定を取ってくる（Issue #37）。

Mac の「カレンダー」アプリ（EventKit）から、今日と明日の予定を読む。
Google カレンダーも、Mac の「カレンダー」に Google アカウントを追加してあれば一緒に読める（Google の設定はいらない）。

- 取り方は .env の CALENDAR で決める
    mac    Mac の「カレンダー」から読む。最初に1回 `python -m core.schedule allow` で許可する
    dummy  ダミーの予定（許可なしで画面や提案を作るとき）
    off    使わない
  空なら、もう許可してあれば mac、なければ off（許可の画面が勝手に出ないように）
- 使わない予定
    終日の予定（休講日・祝日・誕生日など）、「予定なし（空き時間）」にしてある予定、キャンセルされた予定、
    名前に「休」「中止」などが入っている予定（ただし「休日出勤」のように予定があるものは使う。config.CALENDAR_*_WORDS）、
    祝日・誕生日のカレンダー（.env の CALENDAR_NAMES で使うカレンダーを指定することもできる）
- 10分に1回取りなおす（API の1分ごとの計算の中で refresh_if_stale を呼ぶ）
- 予定の名前は**このパソコンの中だけ**で使う。data/calendar_cache.json に置くだけで、SQLite（Supabase に送るもの）には書かない。
  予定がどれくらい疲れるかを名前から決めつけることもしない

使い方:
    python -m core.schedule allow     カレンダーを読む許可を出す（最初に1回。許可の画面が出る）
    python -m core.schedule list      今日と明日の予定を取ってきて表示する
"""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from core import config

log = logging.getLogger(__name__)

MIN_MS = 60_000
HOUR_MS = 60 * MIN_MS

# EventKit の値
EK_ENTITY_EVENT = 0
EK_AUTHORIZED = {3}               # 3 = 許可済み（macOS 14 以降は「フルアクセス」も 3）
EK_AVAILABILITY_FREE = 1          # 「予定なし（空き時間）」
EK_STATUS_CANCELED = 3


def _tz() -> ZoneInfo:
    return ZoneInfo(config.LOCAL_TZ)


# ----------------------------------------------------------------------
# どの予定を使うか（EventKit がなくても試せるように、ふつうの dict で判断する）
# ----------------------------------------------------------------------
def excluded_by_title(title: str) -> bool:
    """名前から「予定ではない」と分かるもの（休講・お休み・中止 など）。休日出勤のようなものは外さない。"""
    if any(w in title for w in config.CALENDAR_KEEP_WORDS):
        return False
    return any(w in title for w in config.CALENDAR_EXCLUDE_WORDS)


def calendar_wanted(calendar_name: str) -> bool:
    """このカレンダーの予定を使うか。"""
    names = [n.strip() for n in os.getenv("CALENDAR_NAMES", "").split(",") if n.strip()]
    if names:
        return calendar_name in names
    return not any(w in calendar_name for w in config.CALENDAR_SKIP_CALENDARS)


def keep_event(e: dict) -> bool:
    """取ってきた予定（_from_ek の形）を使うか。"""
    if e.get("all_day") or e.get("free") or e.get("canceled"):
        return False
    if e["end_ms"] <= e["start_ms"]:
        return False
    if not calendar_wanted(e.get("calendar", "")):
        return False
    return not excluded_by_title(e.get("title", ""))


# ----------------------------------------------------------------------
# Mac の「カレンダー」（EventKit）
# ----------------------------------------------------------------------
def _ek():
    import EventKit  # pyobjc-framework-EventKit（Mac だけ）

    return EventKit


def authorized() -> bool:
    """カレンダーを読む許可があるか。Mac でない・部品がないときは False。"""
    if sys.platform != "darwin":
        return False
    try:
        ek = _ek()
        return int(ek.EKEventStore.authorizationStatusForEntityType_(EK_ENTITY_EVENT)) in EK_AUTHORIZED
    except Exception:
        return False


def request_access(timeout_s: float = 120) -> bool:
    """許可の画面を出して、答えを待つ。許可されたら True。"""
    import threading

    from Foundation import NSDate, NSRunLoop

    ek = _ek()
    store = ek.EKEventStore.alloc().init()
    done = threading.Event()
    result = {"granted": False}

    def handler(granted, _error):
        result["granted"] = bool(granted)
        done.set()

    if hasattr(store, "requestFullAccessToEventsWithCompletion_"):      # macOS 14 以降
        store.requestFullAccessToEventsWithCompletion_(handler)
    else:
        store.requestAccessToEntityType_completion_(EK_ENTITY_EVENT, handler)
    end = datetime.now().timestamp() + timeout_s
    while not done.is_set() and datetime.now().timestamp() < end:
        NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(0.2))
    return result["granted"]


def _from_ek(ev) -> dict:
    return {
        "id": str(ev.eventIdentifier() or ""),
        "title": str(ev.title() or ""),
        "calendar": str(ev.calendar().title() or "") if ev.calendar() else "",
        "start_ms": int(ev.startDate().timeIntervalSince1970() * 1000),
        "end_ms": int(ev.endDate().timeIntervalSince1970() * 1000),
        "all_day": bool(ev.isAllDay()),
        "free": int(ev.availability()) == EK_AVAILABILITY_FREE,
        "canceled": int(ev.status()) == EK_STATUS_CANCELED,
    }


def window(now: int) -> tuple[int, int]:
    """取ってくる範囲：今日の 0 時から、あさっての 0 時まで（日本時間）。"""
    tz = _tz()
    today = datetime.fromtimestamp(now / 1000, tz).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(today.timestamp() * 1000), int((today + timedelta(days=2)).timestamp() * 1000)


def fetch_events(now: int) -> list[dict]:
    """Mac の「カレンダー」から今日と明日の予定を読み、使う予定だけを返す（名前はこのパソコンの中だけで使う）。"""
    from Foundation import NSDate

    ek = _ek()
    store = ek.EKEventStore.alloc().init()
    start, end = window(now)
    pred = store.predicateForEventsWithStartDate_endDate_calendars_(
        NSDate.dateWithTimeIntervalSince1970_(start / 1000), NSDate.dateWithTimeIntervalSince1970_(end / 1000), None)
    events = [_from_ek(ev) for ev in (store.eventsMatchingPredicate_(pred) or [])]
    return clean(events)


def clean(events: list[dict]) -> list[dict]:
    """使う予定だけにして、パネルに要る形にそろえる。"""
    out = [{k: e[k] for k in ("id", "title", "calendar", "start_ms", "end_ms")} for e in events if keep_event(e)]
    out.sort(key=lambda e: e["start_ms"])
    return out


# ----------------------------------------------------------------------
# 取ってきた予定の保存（パソコンの中だけ。Supabase には送らない）
# ----------------------------------------------------------------------
def source() -> str:
    """mac / dummy / off のどれで取るか。"""
    v = os.getenv("CALENDAR", "").strip().lower()
    if v in ("mac", "dummy", "off"):
        return v
    return "mac" if authorized() else "off"


def _read_cache(path: Path | None = None) -> dict | None:
    path = path or config.CALENDAR_CACHE_PATH
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_cache(events: list[dict], fetched_ms: int, path: Path | None = None) -> None:
    path = path or config.CALENDAR_CACHE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"fetched_ms": fetched_ms, "events": events}, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    tmp.replace(path)


def load_events(now: int, path: Path | None = None) -> list[dict]:
    """手元にある予定（今日と明日）。取り方が off なら空。"""
    src = source()
    if src == "dummy":
        return dummy_events(now)
    if src == "off":
        return []
    cache = _read_cache(path)
    return list(cache.get("events", [])) if cache else []


def refresh_if_stale(now: int, path: Path | None = None) -> bool | None:
    """前回から CALENDAR_REFRESH_MIN 分たっていれば取りなおす。取りなおしたら True、失敗したら False、何もしなければ None。"""
    if source() != "mac":
        return None
    cache = _read_cache(path)
    fetched = cache.get("fetched_ms") if cache else None
    if fetched is not None and now - fetched < config.CALENDAR_REFRESH_MIN * MIN_MS:
        return None
    try:
        events = fetch_events(now)
    except Exception as e:   # 許可が外された など。前回の分を使う
        log.warning("カレンダーの予定を取れませんでした（前回の分を使います）: %s", e)
        return False
    _write_cache(events, now, path)
    return True


# ----------------------------------------------------------------------
# 提案・画面で使う形
# ----------------------------------------------------------------------
def next_event(events: list[dict], now: int, within_min: int | None = None) -> dict | None:
    """これから始まる予定のうち、一番近いもの（within_min 分以内）。"""
    within = (within_min if within_min is not None else config.CALENDAR_SOON_MIN) * MIN_MS
    upcoming = [e for e in events if now < e["start_ms"] <= now + within]
    return min(upcoming, key=lambda e: e["start_ms"]) if upcoming else None


def current_event(events: list[dict], now: int) -> dict | None:
    """今まさにやっている予定。"""
    return next((e for e in events if e["start_ms"] <= now < e["end_ms"]), None)


def short_label(title: str, n: int = 6) -> str:
    """グラフの下に出す短い名前。"""
    title = title.strip() or "予定"
    return title if len(title) <= n else title[: n - 1] + "…"


def events_for_day(events: list[dict], day, hours: list[int]) -> list[dict]:
    """その日の予定を、明日の予測のグラフ（hours の時間）に並べる形にする。

    返す形：{"label": 短い名前, "kind": "event", "start_hour": 10, "end_hour": 13}（end_hour は含まない）
    """
    tz = _tz()
    first, last = hours[0], hours[-1] + 1
    out = []
    for e in events:
        s = datetime.fromtimestamp(e["start_ms"] / 1000, tz)
        t = datetime.fromtimestamp(e["end_ms"] / 1000, tz)
        if s.date() != day:
            continue
        sh = s.hour
        eh = t.hour + (1 if (t.minute or t.second) else 0) if t.date() == day else last
        sh, eh = max(sh, first), min(eh, last)
        if eh <= sh:
            continue
        out.append({"label": short_label(e["title"]), "kind": "event", "start_hour": sh, "end_hour": eh})
    return out


def dummy_events(now: int) -> list[dict]:
    """ダミーの予定（CALENDAR=dummy）。今日はこれから30分後にゼミ、明日は授業・ゼミ・バイト。"""
    tz = _tz()
    today = datetime.fromtimestamp(now / 1000, tz).replace(hour=0, minute=0, second=0, microsecond=0)
    tomorrow = today + timedelta(days=1)

    def at(day, h, m=0):
        return int((day + timedelta(hours=h, minutes=m)).timestamp() * 1000)

    soon = now + 30 * MIN_MS
    return [
        {"id": "d1", "title": "ゼミ", "calendar": "大学", "start_ms": soon, "end_ms": soon + 90 * MIN_MS},
        {"id": "d2", "title": "統計学Ⅱ", "calendar": "大学", "start_ms": at(tomorrow, 10, 40), "end_ms": at(tomorrow, 12, 10)},
        {"id": "d3", "title": "ゼミ", "calendar": "大学", "start_ms": at(tomorrow, 14, 0), "end_ms": at(tomorrow, 15, 30)},
        {"id": "d4", "title": "バイト", "calendar": "バイト", "start_ms": at(tomorrow, 17, 0), "end_ms": at(tomorrow, 21, 0)},
    ]


def _main(argv: list[str]) -> int:
    import time as _time

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    cmd = argv[0] if argv else "list"
    if cmd == "allow":
        if authorized():
            print("もう許可されています")
            return 0
        if request_access():
            print("許可されました。記録（python -m core.main）を起動し直すと、予定を使い始めます")
            return 0
        print("許可されませんでした。システム設定 → プライバシーとセキュリティ → カレンダー で、"
              "このコマンドを動かしたアプリ（ターミナルや VS Code）をオンにしてください")
        return 1
    if cmd == "list":
        now = int(_time.time() * 1000)
        if source() == "mac":
            events = fetch_events(now)
            _write_cache(events, now)
        else:
            events = load_events(now)
            print(f"（CALENDAR={source()}）")
        tz = _tz()
        for e in events:
            s = datetime.fromtimestamp(e["start_ms"] / 1000, tz).strftime("%m/%d %H:%M")
            t = datetime.fromtimestamp(e["end_ms"] / 1000, tz).strftime("%H:%M")
            print(f"{s}〜{t}  [{e['calendar']}] {e['title']}")
        if not events:
            print("今日と明日の予定はありません（終日・空き時間・キャンセル・休み の予定は外しています）")
        return 0
    print(__doc__)
    return 1
