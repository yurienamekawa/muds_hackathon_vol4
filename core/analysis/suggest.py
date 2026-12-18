"""疲れ具合に合わせた作業の提案（Issue #11）。

疲れの段階（#10 の level）に合わせて、提案を1つ返す（今は 考える／手を動かす／片付ける／休む）。
対応表と言葉は core/config.py の SUGGEST_BY_LEVEL・SUGGEST_TEXT（チームで調整できる）。

- 同じ提案が何度も切り替わらないよう、一度出した提案は SUGGEST_HOLD_MIN 分は変えない
  （「休む」に変わるときだけは、すぐ変える）
- 出した提案と「やってみる」を押したかを suggestions テーブルに残す
- クラスルームの課題（#36）を渡すと、まだ出していない一番〆切の近い課題を `assignment` として足す。
  疲れの段階 × 〆切までの残り時間で言い方を変える（config.py の ASSIGNMENT_TEXT）。
  課題名・授業名は suggestions テーブルには書かない（Supabase に送らないため）

使い方:
    suggest("tired")                                  対応表だけ（保存しない）
    suggest("tired", user_id=uid, db_path=path)       出した提案を保存し、id つきで返す
    record_try(uid, {"id": 12})                       「やってみる」を押した
    suggest("calm", assignments=[...], now=t)         課題つき（assignments は core.classroom の形）
    suggest("calm", events=[...], now=t)              予定つき（events は core.schedule の形）
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from core import config
from core.storage.db import now_ms

# 段階と種類は config.py の対応表から決まる（段階の数を変えるときは config.py だけ直せばよい）
def levels() -> tuple[str, ...]:
    return tuple(config.SUGGEST_BY_LEVEL)


def kinds() -> tuple[str, ...]:
    return tuple(config.SUGGEST_TEXT)


def _card(kind: str, **extra: Any) -> dict:
    text = config.SUGGEST_TEXT[kind]
    return {**extra, "kind": kind, "title": text["title"], "detail": text["detail"], "examples": list(text["examples"])}


def _days_until(due_ms: int, now: int) -> int:
    """〆切が今日から何日目か（日本時間の日付で数える。今日 = 0、明日 = 1）。"""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    tz = ZoneInfo(config.LOCAL_TZ)
    return (datetime.fromtimestamp(due_ms / 1000, tz).date() - datetime.fromtimestamp(now / 1000, tz).date()).days


def pick_assignment(level: str, assignments: list[dict] | None, now: int) -> dict | None:
    """まだ出していない、〆切がまだ来ていない課題から、一番〆切の近いものを1つ選ぶ（ASSIGNMENT_DAYS_AHEAD があればその日数まで）。

    いつ出すか（#63）：今日・明日〆切（ASSIGNMENT_ALWAYS_DAYS まで）はどの段階でも出す。
    明後日より先の課題は、元気・少し疲れ（ASSIGNMENT_LATER_LEVELS）のときだけ出す。
    """
    texts = config.ASSIGNMENT_TEXT.get(level)
    if not assignments or texts is None:
        return None
    until = now + config.ASSIGNMENT_DAYS_AHEAD * 24 * 3_600_000 if config.ASSIGNMENT_DAYS_AHEAD else None
    later_ok = level in config.ASSIGNMENT_LATER_LEVELS
    left = [a for a in assignments
            if not a.get("submitted") and now <= a["due_ms"] and (until is None or a["due_ms"] <= until)
            and (later_ok or _days_until(a["due_ms"], now) <= config.ASSIGNMENT_ALWAYS_DAYS)]
    if not left:
        return None
    a = min(left, key=lambda a: a["due_ms"])
    hours_left = (a["due_ms"] - now) / 3_600_000
    urgent = hours_left < config.ASSIGNMENT_URGENT_HOURS
    return {
        "id": a["id"], "title": a["title"], "course": a["course"], "due_ms": a["due_ms"],
        "hours_left": round(hours_left, 1), "urgent": urgent, "link": a["link"],
        "message": texts["urgent" if urgent else "relaxed"],
    }


def pick_next_event(level: str, events: list[dict] | None, now: int) -> dict | None:
    """これから CALENDAR_SOON_MIN 分以内に始まる予定（#37）。なければ None。

    予定の名前は画面に出すだけで、suggestions テーブルには書かない（Supabase に送らないため）。
    """
    if not events:
        return None
    from core import schedule

    e = schedule.next_event(events, now)
    if e is None:
        return None
    minutes = max(1, round((e["start_ms"] - now) / 60_000))
    urgent = minutes <= config.CALENDAR_URGENT_MIN
    if urgent:
        message = f"次の予定まであと{minutes}分。区切りのいいところで準備しましょう"
    elif config.SUGGEST_BY_LEVEL.get(level) == "rest":
        message = f"次の予定まであと{minutes}分。それまで少し休みましょう"
    else:
        message = f"次の予定まであと{minutes}分。それまでに終わる大きさの作業にしましょう"
    return {"id": e["id"], "title": e["title"], "start_ms": e["start_ms"], "minutes_left": minutes,
            "urgent": urgent, "message": message}


def _connect(db_path: Path | str | None) -> sqlite3.Connection:
    from core.storage.db import SCHEMA_PATH

    conn = sqlite3.connect(db_path or config.DB_PATH)
    conn.execute("PRAGMA busy_timeout = 5000")
    # suggestions テーブルがなければ作る（schema.sql は何度流しても安全）
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.row_factory = sqlite3.Row
    return conn


def suggest(level: str, user_id: str | None = None, db_path: Path | str | None = None,
            now: int | None = None, assignments: list[dict] | None = None,
            events: list[dict] | None = None) -> dict | None:
    """疲れの段階から提案を1つ返す。知らない段階（判定保留など）なら None。

    user_id を渡すと、出した提案を suggestions に残し、返す dict に id と shown_ms がつく。
    assignments（クラスルームの課題）を渡すと、返す dict に assignment（課題1つ、なければ None）がつく。
    events（カレンダーの予定、#37）を渡すと、返す dict に next_event（もうすぐ始まる予定、なければ None）がつく。
    """
    if level not in config.SUGGEST_BY_LEVEL:
        return None
    now = now if now is not None else now_ms()
    card = _suggest_card(level, user_id, db_path, now)
    # 課題は毎回選びなおす（提出したらすぐ消えるように）。提案の保持（10分）とは別
    card["assignment"] = pick_assignment(level, assignments, now)
    card["next_event"] = pick_next_event(level, events, now)
    return card


def _suggest_card(level: str, user_id: str | None, db_path: Path | str | None, now: int) -> dict:
    kind = config.SUGGEST_BY_LEVEL[level]
    if user_id is None:
        return _card(kind, level=level)

    conn = _connect(db_path)
    try:
        last = conn.execute(
            "SELECT * FROM suggestions WHERE user_id = ? ORDER BY shown_ms DESC, id DESC LIMIT 1", (user_id,)
        ).fetchone()
        if last is not None:
            same = last["kind"] == kind
            holding = now - last["shown_ms"] < config.SUGGEST_HOLD_MIN * 60_000
            if same or (holding and kind != "rest"):
                # 同じ提案、または出したばかり → そのまま出し続ける
                return _card(last["kind"], id=last["id"], level=last["level"], shown_ms=last["shown_ms"],
                             tried=last["tried_ms"] is not None)
        with conn:
            cur = conn.execute(
                "INSERT INTO suggestions (user_id, shown_ms, level, kind) VALUES (?, ?, ?, ?)",
                (user_id, now, level, kind),
            )
        return _card(kind, id=cur.lastrowid, level=level, shown_ms=now, tried=False)
    finally:
        conn.close()


def record_try(user_id: str, body: dict, db_path: Path | str | None = None, now: int | None = None) -> dict:
    """「やってみる」を押した時刻を残す。body は {"id": 提案の id}。"""
    sid = body.get("id")
    if not isinstance(sid, int) or isinstance(sid, bool):
        raise ValueError("id（提案の番号）を入れてください")
    now = now if now is not None else now_ms()
    conn = _connect(db_path)
    try:
        with conn:
            cur = conn.execute(
                "UPDATE suggestions SET tried_ms = COALESCE(tried_ms, ?) WHERE id = ? AND user_id = ?",
                (now, sid, user_id),
            )
        if cur.rowcount == 0:
            raise LookupError(f"提案 id={sid} が見つかりません")
        return {"id": sid}
    finally:
        conn.close()
