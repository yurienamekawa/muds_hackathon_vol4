"""SQLite から Supabase へ、まだ送っていない分を送る（Issue #7）。

- テーブルごとに、まだ送っていない行を SYNC_BATCH_SIZE 行ずつ送る
- 送るときは「user_id＋id」で upsert するので、送り直しても行は増えない
  - あとから書き換えない記録（key_presses など）：すでにある行はそのまま（ignore_duplicates）
  - あとから書き換える記録（sessions、gaps、self_reports）：新しい中身で上書き
- 送れたことを確かめてから、送った印をつける（last_synced_id を進める / dirty を 0 に戻す）
- mouse_moves と sync_state は送らない
- ネットにつながっていないときは何もせず、次の回にまとめて送る（記録は止めない）

使い方:
    python -m core.main sync      今すぐ1回送る
    （python -m core.main で記録しているあいだは、起動直後と SYNC_INTERVAL_S ごとに自動で送る）
"""

from __future__ import annotations

import logging
import threading
import uuid
from typing import Any, Protocol, Sequence

from core import config
from core.storage.db import APPEND_ONLY_TABLES, MUTABLE_TABLES, TIME_COLUMNS, Database
from core.sync import auth

log = logging.getLogger(__name__)

SYNC_TABLES = (*MUTABLE_TABLES, *APPEND_ONLY_TABLES)


class Remote(Protocol):
    """送り先。本物は SupabaseRemote、テストでは偽物を使う。"""

    def user_id(self) -> str: ...
    def upsert(self, table: str, rows: Sequence[dict[str, Any]], overwrite: bool) -> None: ...
    def get_row(self, table: str, row_id: int) -> dict[str, Any] | None: ...


class SupabaseRemote:
    def __init__(self) -> None:
        self.client = auth.create_client()
        self._uid: str | None = None

    def login(self) -> None:
        self._uid = auth.sign_in(self.client)

    def user_id(self) -> str:
        if self._uid is None:
            self.login()
        return self._uid

    def upsert(self, table: str, rows: Sequence[dict[str, Any]], overwrite: bool) -> None:
        try:
            from postgrest import ReturnMethod
            returning = ReturnMethod.minimal          # 送った行を返してもらわない（通信を減らす）
        except ImportError:
            returning = "minimal"
        self.client.table(table).upsert(
            list(rows), on_conflict="user_id,id", ignore_duplicates=not overwrite, returning=returning,
        ).execute()

    def get_row(self, table: str, row_id: int) -> dict[str, Any] | None:
        res = self.client.table(table).select("*").eq("user_id", self.user_id()).eq("id", row_id).limit(1).execute()
        return res.data[0] if res.data else None


class SyncError(RuntimeError):
    pass


def _check_not_restarted(db: Database, remote: Remote, table: str) -> None:
    """data/ を消して番号が1から振り直しになっていないか確かめる。

    振り直しになっていると、Supabase にすでにある番号の行は「送り済み」とみなされて新しい記録が届かず、
    書き換える記録（sessions など）は前の記録を上書きしてしまう。
    まだ送っていない最初の行と同じ番号の行が Supabase にあり、時刻が違えば止める
    （書き換える記録でも、時刻の列 start_ms / prompt_ms はあとから変わらない）。
    """
    if table in APPEND_ONLY_TABLES and db.last_synced_id(table) != 0:
        return
    first = db.first_unsynced(table)
    if first is None:
        return
    remote_row = remote.get_row(table, first["id"])
    if remote_row is None:
        return
    col = TIME_COLUMNS[table]
    if remote_row.get(col) != first[col]:
        raise SyncError(
            f"{table}: Supabase にある id={first['id']} の行と、手元の行の中身が違います。"
            "data/ を消して記録をやり直した可能性があります。このまま送ると記録が届かなかったり前の記録を上書きしたりするので、"
            "送るのを止めました。相談してください"
        )


def sync_once(db: Database, remote: Remote, batch_size: int | None = None) -> dict[str, int]:
    """全部のテーブルの、まだ送っていない分を送る。送った行数をテーブルごとに返す。"""
    batch_size = batch_size or config.SYNC_BATCH_SIZE
    uid = remote.user_id()
    if uid != db.user_id:
        raise SyncError(
            f"ログインした ID（{uid}）と、記録している ID（{db.user_id}）が違います。"
            ".env の USER_ID を空にするか、ログインした ID と同じにしてください"
        )
    # 送る前に全部のテーブルを確かめる（1つでもおかしければ、何も送らない）
    for table in SYNC_TABLES:
        _check_not_restarted(db, remote, table)

    sent: dict[str, int] = {}
    for table in SYNC_TABLES:
        sent[table] = 0
        overwrite = table in MUTABLE_TABLES
        seen: set[int] = set()
        while True:
            rows = db.unsynced_rows(table, limit=batch_size)
            # 書き換える記録は、送っている最中に変わると同じ行がまた出てくるので、1回の sync では1度だけ送る
            rows = [r for r in rows if r["id"] not in seen]
            if not rows:
                break
            remote.upsert(table, rows, overwrite=overwrite)   # 失敗したら例外 → 印はつけない
            db.mark_synced(table, rows)
            seen.update(r["id"] for r in rows)
            sent[table] += len(rows)
            if len(rows) < batch_size:
                break
    return sent


def is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
        return True
    except ValueError:
        return False


def unsynced_counts(db: Database) -> dict[str, int]:
    return {t: db.unsynced_count(t) for t in SYNC_TABLES}


class Syncer:
    """記録しているあいだ、別のスレッドで定期的に送る。"""

    def __init__(self, db: Database, interval_s: float | None = None) -> None:
        self.db = db
        self.interval_s = interval_s or config.SYNC_INTERVAL_S
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._remote: SupabaseRemote | None = None

    def run_once(self) -> dict[str, int] | None:
        try:
            if self._remote is None:
                self._remote = SupabaseRemote()
            self._remote.login()          # 鍵が切れていたら新しくする（毎回保存し直す）
            sent = sync_once(self.db, self._remote)
        except (SyncError, auth.AuthError) as e:
            log.error("Supabase に送れませんでした: %s", e)
            return None
        except Exception as e:   # ネットにつながっていないなど。次の回にもう一度
            log.warning("Supabase に送れませんでした（次の回にもう一度送ります）: %s", e)
            return None
        total = sum(sent.values())
        if total:
            log.info("Supabase に送りました: %s", ", ".join(f"{t} {n}" for t, n in sent.items() if n))
        return sent

    def start(self) -> None:
        if not config.SYNC_ENABLED:
            log.info("「送らない」設定なので、Supabase には送りません（記録と計算はこのパソコンの中で続けます）")
            return
        if not config.SUPABASE_URL or not config.SUPABASE_ANON_KEY:
            log.warning("SUPABASE_URL / SUPABASE_ANON_KEY が空なので、Supabase には送りません（記録は続けます）")
            return
        if not is_uuid(self.db.user_id):
            log.info("ID が Supabase の形（uuid）ではないので送りません（ダミーやテスト用の ID: %s）", self.db.user_id)
            return
        self._thread = threading.Thread(target=self._loop, name="supabase-sync", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        self.run_once()
        while not self._stop.wait(self.interval_s):
            self.run_once()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
