"""Googleクラスルームの課題を取ってくる（Issue #36）。

期限がまだ来ていない課題と、提出済みかどうかを取ってきて、提案（#11）に「今やる課題」（〆切が一番早いもの）を出すのに使う。

- 取り方は .env の CLASSROOM で決める
    api    Classroom API（OAuth）。data/credentials.json が要る。最初に1回 `python -m core.classroom login`
    dummy  ダミーの課題（Google の設定なしで画面や提案を作るとき）
    off    使わない
  空なら、data/credentials.json があれば api、なければ off
- 1時間に1回取りなおす（API の1分ごとの計算の中で refresh_if_stale を呼ぶ）。
  取れなかったとき（ネットがない、ログインが切れた）は前回の分を使う
- 課題名・授業名は**このパソコンの中だけ**で使う。data/classroom_cache.json に置くだけで、
  SQLite（Supabase に送るもの）には書かない
- ログイン情報（data/credentials.json、data/google_token.json）は GitHub に上げない・AI に貼らない
- カレンダーとは別の Google アカウントでつないでよい（#62）。ログインのたびにアカウントを選ぶ画面が出る。
  つないだアカウントのメールアドレスは data/google_accounts.json に置くだけ（core/google_account）

使い方:
    python -m core.classroom login     ブラウザで Google にログインして、許可する（最初に1回）
    python -m core.classroom list      期限が近い課題を取ってきて表示する
    python -m core.classroom logout    ログアウトする（カレンダーのログインはそのまま）
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from core import config, google_account

log = logging.getLogger(__name__)

HOUR_MS = 60 * 60 * 1000
DAY_MS = 24 * HOUR_MS
MIN_MS = 60_000

# 読むだけの権限：自分の授業の一覧と、自分の課題・提出状況
# coursework.me.readonly は、Google からは student-submissions.me.readonly という名前で返ってくる（同じ権限の別名）。
# 名前の違いでログインが止まらないよう、返ってくるほうの名前で頼み、名前のずれも許す
SCOPES = [
    "https://www.googleapis.com/auth/classroom.courses.readonly",
    "https://www.googleapis.com/auth/classroom.student-submissions.me.readonly",
]
SUBMITTED_STATES = {"TURNED_IN", "RETURNED"}   # 提出済み（返却済みも含む）
LINK_PREFIX = "https://classroom.google.com/"   # パネルから開いてよいのはクラスルームのページだけ

_last_try_ms: int | None = None


def source() -> str:
    """api / dummy / off のどれで取るか。"""
    v = os.getenv("CLASSROOM", "").strip().lower()
    if v in ("api", "dummy", "off"):
        return v
    return "api" if config.CLASSROOM_CREDENTIALS_PATH.exists() else "off"


# ----------------------------------------------------------------------
# 取ってきた課題の保存（パソコンの中だけ。Supabase には送らない）
# ----------------------------------------------------------------------
def _read_cache(path: Path | None = None) -> dict | None:
    path = path or config.CLASSROOM_CACHE_PATH
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_cache(assignments: list[dict], fetched_ms: int, path: Path | None = None) -> None:
    path = path or config.CLASSROOM_CACHE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"fetched_ms": fetched_ms, "assignments": assignments}, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    tmp.replace(path)


def load_assignments(now: int, path: Path | None = None) -> list[dict]:
    """手元にある課題の一覧（提出済みも含む）。取り方が off なら空。"""
    src = source()
    if src == "dummy":
        return dummy_assignments(now)
    if src == "off":
        return []
    cache = _read_cache(path)
    return list(cache.get("assignments", [])) if cache else []


def refresh_if_stale(now: int, path: Path | None = None) -> bool | None:
    """前回から1時間たっていれば取りなおす。取りなおしたら True、失敗したら False、何もしなければ None。

    ログインがまだのときに、ここでブラウザを開くことはしない（login は手で1回やる）。
    失敗したら前回の分を残し、ASSIGNMENT_RETRY_MIN 分後にもう一度試す。
    """
    global _last_try_ms
    if source() != "api":
        return None
    cache = _read_cache(path)
    fetched = cache.get("fetched_ms") if cache else None
    if fetched is not None and now - fetched < config.ASSIGNMENT_REFRESH_MIN * MIN_MS:
        return None
    if _last_try_ms is not None and now - _last_try_ms < config.ASSIGNMENT_RETRY_MIN * MIN_MS:
        return None
    _last_try_ms = now
    try:
        creds = _credentials(interactive=False)
        if creds is None:
            log.info("クラスルーム：まだログインしていません（python -m core.classroom login。.app ならメニューの「クラスルーム：つないでいません」から）")
            return False
        assignments = fetch_assignments(_service(creds), now)
    except Exception as e:   # ネットがない、ログインが切れた など。前回の分を使う
        log.warning("クラスルームの課題を取れませんでした（前回の分を使います）: %s", e)
        return False
    _write_cache(assignments, now, path)
    return True


# ----------------------------------------------------------------------
# Classroom API
# ----------------------------------------------------------------------
def _credentials(interactive: bool):
    """保存したトークンを読む。interactive=True ならブラウザでログインして保存する。"""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    token_path = config.GOOGLE_TOKEN_PATH
    creds = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    elif interactive:
        creds = google_account.browser_login(SCOPES)
        google_account.save_login("classroom", creds)
        return creds
    else:
        return None
    _save_token(creds)
    return creds


def _save_token(creds) -> None:
    """更新したトークンを保存する（アカウントは変わらないので、メールアドレスはそのまま）。"""
    token_path = config.GOOGLE_TOKEN_PATH
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(creds.to_json(), encoding="utf-8")
    os.chmod(token_path, 0o600)


def can_login() -> bool:
    """ログイン用ファイル（data/credentials.json か、.app の中に入れたもの）があるか。"""
    return config.CLASSROOM_CREDENTIALS_PATH.exists()


def logged_in() -> bool:
    return google_account.logged_in("classroom")


def account_email() -> str | None:
    """つないでいるアカウントのメールアドレス（メニューバーに出すだけ）。"""
    return google_account.email("classroom")


def login() -> str | None:
    """ブラウザでアカウントを選んで Google にログインし、トークンを保存する（.app のメニューから）。
    前のトークンがあってもログインし直す。失敗したら前のトークンはそのまま残る。つないだメールアドレスを返す。"""
    global _last_try_ms
    address = google_account.save_login("classroom", google_account.browser_login(SCOPES))
    _last_try_ms = None     # 次の計算ですぐ取りに行く
    return address


def logout() -> None:
    """クラスルームだけログアウトする（カレンダーはそのまま）。"""
    google_account.logout("classroom")


def _service(creds):
    from googleapiclient.discovery import build

    return build("classroom", "v1", credentials=creds, cache_discovery=False)


def _pages(method, key: str, **kwargs) -> list[dict]:
    items, token = [], None
    while True:
        res = method(pageToken=token, **kwargs).execute()
        items.extend(res.get(key, []))
        token = res.get("nextPageToken")
        if not token:
            return items


def due_ms(work: dict) -> int | None:
    """courseWork の dueDate・dueTime（UTC）を UTC ミリ秒に。時刻がなければ日本時間のその日の 23:59。"""
    d = work.get("dueDate")
    if not d or not all(k in d for k in ("year", "month", "day")):
        return None
    t = work.get("dueTime")
    if t:
        dt = datetime(d["year"], d["month"], d["day"], t.get("hours", 0), t.get("minutes", 0), tzinfo=timezone.utc)
    else:
        dt = datetime.combine(datetime(d["year"], d["month"], d["day"]).date(), time(23, 59),
                              tzinfo=ZoneInfo(config.LOCAL_TZ))
    return int(dt.timestamp() * 1000)


def fetch_assignments(service, now: int) -> list[dict]:
    """自分の授業から、期限がまだ来ていない課題（ASSIGNMENT_DAYS_AHEAD があればその日数まで）と、提出済みかどうかを取ってくる。"""
    until = now + config.ASSIGNMENT_DAYS_AHEAD * DAY_MS if config.ASSIGNMENT_DAYS_AHEAD else None
    courses = _pages(service.courses().list, "courses", studentId="me", courseStates=["ACTIVE"])
    out: list[dict] = []
    for c in courses:
        works = _pages(service.courses().courseWork().list, "courseWork", courseId=c["id"],
                       courseWorkStates=["PUBLISHED"])
        near = {}
        for w in works:
            due = due_ms(w)
            if due is not None and now <= due and (until is None or due <= until):
                near[w["id"]] = (w, due)
        if not near:
            continue
        subs = _pages(service.courses().courseWork().studentSubmissions().list, "studentSubmissions",
                      courseId=c["id"], courseWorkId="-", userId="me")
        submitted = {s["courseWorkId"] for s in subs if s.get("state") in SUBMITTED_STATES}
        for wid, (w, due) in near.items():
            out.append({
                "id": f"{c['id']}:{wid}",
                "title": w.get("title", ""),
                "course": c.get("name", ""),
                "due_ms": due,
                "link": w.get("alternateLink") or LINK_PREFIX,
                "submitted": wid in submitted,
            })
    out.sort(key=lambda a: a["due_ms"])
    return out


# ----------------------------------------------------------------------
# ダミーの課題（CLASSROOM=dummy）。いつ見ても「今から」の期限になるように、今の時刻から作る
# ----------------------------------------------------------------------
def dummy_assignments(now: int) -> list[dict]:
    rows = [
        ("d1", "レポート第3回（回帰分析）", "統計学Ⅱ", 5 * HOUR_MS, False),
        ("d2", "小テスト 第8回", "英語コミュニケーション", 20 * HOUR_MS, True),
        ("d3", "演習課題5（可視化）", "データサイエンス演習", 2 * DAY_MS + 3 * HOUR_MS, False),
    ]
    return [{"id": i, "title": t, "course": c, "due_ms": now + d, "link": LINK_PREFIX, "submitted": s}
            for i, t, c, d, s in rows]


def find(assignment_id: str, now: int) -> dict | None:
    return next((a for a in load_assignments(now) if a["id"] == assignment_id), None)


def open_in_browser(assignment_id: str, now: int) -> dict:
    """課題のクラスルームのページを、いつものブラウザで開く（パネルの提案カードを押したとき）。"""
    import webbrowser

    a = find(assignment_id, now)
    if a is None:
        raise LookupError(f"課題 {assignment_id} が見つかりません")
    link = a.get("link") or ""
    if not link.startswith(LINK_PREFIX):   # 念のため、クラスルーム以外の URL は開かない
        raise ValueError("クラスルームのページではないので開きません")
    webbrowser.open(link)
    return {"id": assignment_id}


def _main(argv: list[str]) -> int:
    import time as _time

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    cmd = argv[0] if argv else "list"
    if cmd == "login":
        address = login()
        print(f"{address or 'Google'} でログインできました。トークンを {config.GOOGLE_TOKEN_PATH} に保存しました（GitHub に上げない）")
        return 0
    if cmd == "logout":
        logout()
        print("クラスルームからログアウトしました（カレンダーのログインはそのまま）")
        return 0
    if cmd == "list":
        now = int(_time.time() * 1000)
        if source() == "api":
            creds = _credentials(interactive=True)
            items = fetch_assignments(_service(creds), now)
            _write_cache(items, now)
        else:
            items = load_assignments(now)
            print(f"（CLASSROOM={source()}）")
        tz = ZoneInfo(config.LOCAL_TZ)
        for a in items:
            due = datetime.fromtimestamp(a["due_ms"] / 1000, tz).strftime("%m/%d %H:%M")
            mark = "提出済み" if a["submitted"] else "未提出"
            print(f"{due}  {mark}  {a['course']} / {a['title']}")
        if not items:
            print("期限がまだ来ていない課題はありません")
        return 0
    print(__doc__)
    return 1
