"""疲れ具合に合わせた作業の提案（Issue #11）。

疲れの段階（#10 の level）に合わせて、提案を1つ返す（今は 考える／手を動かす／片付ける／休む）。
対応表と言葉は core/config.py の SUGGEST_BY_LEVEL・SUGGEST_TEXT（チームで調整できる）。

- 同じ提案が何度も切り替わらないよう、一度出した提案は SUGGEST_HOLD_MIN 分は変えない
  （「休む」に変わるときだけは、すぐ変える）
- 出した提案と「やってみる」を押したかを suggestions テーブルに残す

使い方:
    suggest("tired")                                  対応表だけ（保存しない）
    suggest("tired", user_id=uid, db_path=path)       出した提案を保存し、id つきで返す
    record_try(uid, {"id": 12})                       「やってみる」を押した
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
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


def _connect(db_path: Path | str | None) -> sqlite3.Connection:
    from core.storage.db import SCHEMA_PATH

    conn = sqlite3.connect(db_path or config.DB_PATH)
    conn.execute("PRAGMA busy_timeout = 5000")
    # suggestions テーブルがなければ作る（schema.sql は何度流しても安全）
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.row_factory = sqlite3.Row
    return conn


def suggest(level: str, user_id: str | None = None, db_path: Path | str | None = None,
            now: int | None = None, *, score: float | None = None) -> dict | None:
    """疲れの段階から提案を1つ返す。知らない段階（判定保留など）なら None。

    user_id を渡すと、出した提案を suggestions に残し、返す dict に id と shown_ms がつく。
    """
    if level not in config.SUGGEST_BY_LEVEL:
        return None
    now = now if now is not None else now_ms()
    card = _base_card(level, user_id, db_path, now)
    return _with_classroom(card, level, now, score)


# 明後日以降に追加する件数と、詳細欄で提案する最初の一歩。
_STEPS = {
    "calm": (3, "難しいところから進めて、最後に提出内容を見直しましょう。"),
    "slightly_tired": (2, "必要な内容を整理して、ひとつずつ進めましょう。"),
    "tired": (1, "まずは手順が決まっている部分を5分だけ進めましょう。"),
    "very_tired": (0, "提出に必要な項目を確認して、残っている作業を絞りましょう。"),
    "exhausted": (0, "まず締め切りと提出状況を確認しましょう。時間に余裕があれば少し休みましょう。"),
}


def _with_classroom(card: dict, level: str, now: int, score: float | None) -> dict:
    """課題名は表示時だけ加え、記録・同期するデータには含めない。"""
    try:
        cache = json.loads((config.DATA_DIR / "classroom_cache.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return card
    if not isinstance(cache, dict) or not isinstance(cache.get("assignments"), list) or level not in _STEPS:
        return card

    jst = timezone(timedelta(hours=9))
    today = datetime.fromtimestamp(now / 1000, jst).date()
    limit, step = _STEPS[level]
    # 今日・明日はスコアに関係なく表示。明後日以降は25以下のみ。
    if score is None or score > 25:
        limit = 0
    tasks = []
    for item in cache["assignments"]:
        if not isinstance(item, dict) or item.get("submitted"):
            continue
        due, title = item.get("due_ms"), item.get("title")
        if not isinstance(due, int) or due < now or not isinstance(title, str) or not title.strip():
            continue
        try:
            deadline = datetime.fromtimestamp(due / 1000, jst)
        except (OverflowError, OSError, ValueError):
            continue
        days = (deadline.date() - today).days
        label = ("今日", "明日")[days] if days < 2 else deadline.strftime("%m/%d")
        tasks.append((due, days, f"{label} {deadline:%H:%M}〆切　{title}"))

    if not tasks:
        return card
    tasks.sort()
    urgent = sum(days < 2 for _, days, _ in tasks)
    shown = [text for _, _, text in tasks[:urgent + limit]]
    if not shown:
        return card
    # 既存UIは通常の種類では固定見出し、それ以外では title を使う。
    title = shown[0] + (f"（ほか{urgent - 1}件）" if urgent > 1 else "")
    return {**card, "kind": "assignment", "title": title, "detail": step, "examples": shown}


def _base_card(level, user_id, db_path, now):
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
