"""SQLite への保存と読み出し（Issue #2）。

- DB ファイルは data/fatigue.db（初回にフォルダもファイルも自動で作る）
- 初回起動で core/storage/schema.sql を実行して、テーブルを自動で作る（何度実行しても安全）
- 時刻はすべて UTC のミリ秒の整数（now_ms() で取れる）
- 記録の仕組み（キー・マウスなど）は別々のスレッドから呼ぶので、書き込みは1つのロックで順番に行う

使い方:
    from core.storage.db import Database, now_ms
    db = Database(user_id="SupabaseのユーザーID")
    sid = db.start_session(keyboard="builtin")
    db.add_key_press(down_ms=now_ms() - 80, up_ms=now_ms(), key_detail="char")
    db.end_session(sid)

動作確認（試しの行を全テーブルに入れて読み出す）:
    python -m core.storage.db
"""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterable, Sequence

from core import config

ROOT_DIR = config.ROOT_DIR
DATA_DIR = config.DATA_DIR       # .app のときは ~/Library/Application Support/fatigue-log（#41）
DEFAULT_DB_PATH = DATA_DIR / "fatigue.db"
SCHEMA_PATH = config.ROOT_DIR / "core" / "storage" / "schema.sql"

# 値の決まり（schema.sql の CHECK と同じ）
KEY_DETAILS = (
    "char", "backspace", "delete", "enter", "space",
    "arrow", "cmd", "shift", "option", "control",
    "eisu", "kana", "tab", "esc", "other",
)
KEYBOARDS = ("builtin", "external")
RESPONSES = ("answered", "ignored")
GAP_REASONS = ("sleep", "paused", "app_off")
BUTTONS = ("left", "right", "middle")

# テーブルごとの「時刻の列」（期間で読み出すときに使う）
TIME_COLUMNS = {
    "sessions": "start_ms",
    "key_presses": "down_ms",
    "self_reports": "prompt_ms",
    "gaps": "start_ms",
    "mouse_moves": "ts_ms",
    "mouse_clicks": "ts_ms",
    "mouse_scrolls": "ts_ms",
    "app_switches": "ts_ms",
    "features_1min": "minute_ms",
    "baseline": "created_ms",
}
# あとから書き換えない記録（番号で送信を管理する）
APPEND_ONLY_TABLES = ("key_presses", "mouse_clicks", "mouse_scrolls", "app_switches")
# あとから書き換える記録（dirty で送信を管理する）
MUTABLE_TABLES = ("sessions", "gaps", "self_reports")
# Supabase に送らない列
LOCAL_ONLY_COLUMNS = {"dirty"}


def now_ms() -> int:
    """今の時刻（UTC のミリ秒）。"""
    return time.time_ns() // 1_000_000


def _check(value: Any, allowed: Sequence[str], name: str) -> None:
    if value not in allowed:
        raise ValueError(f"{name} は {allowed} のどれかにしてください（受け取った値: {value!r}）")


class Database:
    def __init__(self, user_id: str, path: Path | str = DEFAULT_DB_PATH) -> None:
        if not user_id:
            raise ValueError("user_id が空です。.env の USER_ID を設定してください")
        self.user_id = user_id
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA busy_timeout = 5000")
        self.init_schema()

    # ------------------------------------------------------------------
    # 準備
    # ------------------------------------------------------------------
    def init_schema(self) -> None:
        """テーブルがなければ作る。送信の管理の行も用意する。"""
        with self._lock:
            self._drop_old_feature_tables()
            old_seq = self._drop_old_self_reports()
            self._conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
            if old_seq:
                # 番号は前の続きから振る（Supabase に送った番号とぶつからないように）
                self._conn.execute("INSERT INTO sqlite_sequence (name, seq) VALUES ('self_reports', ?)", (old_seq,))
            self._conn.executemany(
                "INSERT OR IGNORE INTO sync_state (user_id, table_name) VALUES (?, ?)",
                [(self.user_id, t) for t in APPEND_ONLY_TABLES],
            )

    def _drop_old_self_reports(self) -> int:
        """self_reports が古い形（1〜9 の level 列）なら消して作り直す。前の番号の最後を返す（なければ 0）。

        自己申告を 0〜100（fatigue）に変えたので、1〜9 の値は比べられない。チームで決めて消す（#5）。
        """
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(self_reports)")]
        if not cols or "fatigue" in cols:
            return 0
        row = self._conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'self_reports'").fetchone()
        self._conn.execute("DROP TABLE self_reports")   # 索引とトリガーも一緒に消える
        return int(row[0]) if row else 0

    def _drop_old_feature_tables(self) -> None:
        """features_1min が古い形（continuous_min の列がない）なら、features_1min と baseline を消して作り直す。

        どちらも記録から計算で作るテーブルなので、消しても python -m core.analysis.features で作り直せる。
        記録そのもの（key_presses など）には触らない。
        """
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(features_1min)")]
        if cols and "continuous_min" not in cols:
            self._conn.execute("DROP TABLE IF EXISTS features_1min")
            self._conn.execute("DROP TABLE IF EXISTS baseline")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def tables(self) -> list[str]:
        rows = self._conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        return [r["name"] for r in rows]

    # ------------------------------------------------------------------
    # 書き込みの共通部分
    # ------------------------------------------------------------------
    def _insert(self, table: str, values: dict[str, Any]) -> int:
        cols = ["user_id", *values.keys()]
        sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"
        with self._lock:
            cur = self._conn.execute(sql, [self.user_id, *values.values()])
            return int(cur.lastrowid)

    @staticmethod
    def _insert_sql(table: str, columns: Sequence[str]) -> str:
        cols = ["user_id", *columns]
        return f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"

    def _write_batches(self, batches: Sequence[tuple[str, Sequence[str], Iterable[Sequence[Any]]]]) -> dict[str, int]:
        """(テーブル, 列, 行) のまとまりを、1回の書き込み（トランザクション）でまとめて書く。

        全部入るか、全部入らないかのどちらか。途中で失敗したら何も書かれていない状態に戻すので、
        あとでもう一度書いても行が二重にならない。
        """
        prepared = [(t, self._insert_sql(t, cols), [(self.user_id, *r) for r in rows]) for t, cols, rows in batches]
        written = {t: len(data) for t, _, data in prepared}
        if not any(written.values()):
            return written
        with self._lock:
            self._conn.execute("BEGIN")
            try:
                for _, sql, data in prepared:
                    if data:
                        self._conn.executemany(sql, data)
                self._conn.execute("COMMIT")
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
        return written

    def _insert_many(self, table: str, columns: Sequence[str], rows: Iterable[Sequence[Any]]) -> int:
        return self._write_batches([(table, columns, rows)])[table]

    def _update(self, table: str, row_id: int, values: dict[str, Any]) -> None:
        sets = ", ".join(f"{k} = ?" for k in values)
        with self._lock:
            self._conn.execute(
                f"UPDATE {table} SET {sets} WHERE id = ? AND user_id = ?",
                [*values.values(), row_id, self.user_id],
            )

    # ------------------------------------------------------------------
    # sessions
    # ------------------------------------------------------------------
    def start_session(self, keyboard: str, start_ms: int | None = None) -> int:
        _check(keyboard, KEYBOARDS, "keyboard")
        return self._insert("sessions", {
            "start_ms": start_ms if start_ms is not None else now_ms(),
            "keyboard": keyboard,
        })

    def end_session(self, session_id: int, end_ms: int | None = None) -> None:
        self._update("sessions", session_id, {"end_ms": end_ms if end_ms is not None else now_ms()})

    def last_session(self) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM sessions WHERE user_id = ? ORDER BY id DESC LIMIT 1", (self.user_id,)
        ).fetchone()

    # ------------------------------------------------------------------
    # key_presses
    # ------------------------------------------------------------------
    def add_key_press(self, down_ms: int, up_ms: int | None, key_detail: str) -> int:
        _check(key_detail, KEY_DETAILS, "key_detail")
        return self._insert("key_presses", {"down_ms": down_ms, "up_ms": up_ms, "key_detail": key_detail})

    def add_key_presses(self, rows: Iterable[tuple[int, int | None, str]]) -> int:
        """(down_ms, up_ms, key_detail) をまとめて書く。"""
        rows = list(rows)
        for _, _, d in rows:
            _check(d, KEY_DETAILS, "key_detail")
        return self._insert_many("key_presses", ("down_ms", "up_ms", "key_detail"), rows)

    # ------------------------------------------------------------------
    # self_reports
    # ------------------------------------------------------------------
    def add_answered_report(self, prompt_ms: int, fatigue: int, answer_ms: int | None = None) -> int:
        """通知で聞いて、答えてもらえたとき。"""
        if not isinstance(fatigue, int) or isinstance(fatigue, bool) or not 0 <= fatigue <= 100:
            raise ValueError("fatigue は 0〜100 の整数にしてください")
        return self._insert("self_reports", {
            "prompt_ms": prompt_ms,
            "answer_ms": answer_ms if answer_ms is not None else now_ms(),
            "fatigue": fatigue,
            "response": "answered",
        })

    def add_ignored_report(self, prompt_ms: int) -> int:
        """通知で聞いたけど、反応がなく自動で閉じたとき。"""
        return self._insert("self_reports", {
            "prompt_ms": prompt_ms, "answer_ms": None, "fatigue": None, "response": "ignored",
        })

    # ------------------------------------------------------------------
    # gaps
    # ------------------------------------------------------------------
    def start_gap(self, reason: str, start_ms: int | None = None) -> int:
        _check(reason, GAP_REASONS, "reason")
        return self._insert("gaps", {"start_ms": start_ms if start_ms is not None else now_ms(), "reason": reason})

    def end_gap(self, gap_id: int, end_ms: int | None = None) -> None:
        self._update("gaps", gap_id, {"end_ms": end_ms if end_ms is not None else now_ms()})

    def add_gap(self, reason: str, start_ms: int, end_ms: int) -> int:
        """始まりと終わりが両方わかっている停止（アプリが落ちていた時間など）を書く。"""
        _check(reason, GAP_REASONS, "reason")
        return self._insert("gaps", {"start_ms": start_ms, "end_ms": end_ms, "reason": reason})

    # ------------------------------------------------------------------
    # マウス・アプリ
    # ------------------------------------------------------------------
    def add_mouse_moves(self, rows: Iterable[tuple[int, int, int]]) -> int:
        """(ts_ms, x, y) をまとめて書く（50ミリ秒おきに間引いたもの）。"""
        return self._insert_many("mouse_moves", ("ts_ms", "x", "y"), rows)

    def add_mouse_click(self, button: str, ts_ms: int | None = None) -> int:
        _check(button, BUTTONS, "button")
        return self._insert("mouse_clicks", {"ts_ms": ts_ms if ts_ms is not None else now_ms(), "button": button})

    def add_mouse_clicks(self, rows: Iterable[tuple[int, str]]) -> int:
        """(ts_ms, button) をまとめて書く。"""
        rows = list(rows)
        for _, b in rows:
            _check(b, BUTTONS, "button")
        return self._insert_many("mouse_clicks", ("ts_ms", "button"), rows)

    def add_mouse_scroll(self, dx: int, dy: int, ts_ms: int | None = None) -> int:
        return self._insert("mouse_scrolls", {"ts_ms": ts_ms if ts_ms is not None else now_ms(), "dx": dx, "dy": dy})

    def add_mouse_scrolls(self, rows: Iterable[tuple[int, int, int]]) -> int:
        """(ts_ms, dx, dy) をまとめて書く。"""
        return self._insert_many("mouse_scrolls", ("ts_ms", "dx", "dy"), rows)

    def add_app_switch(self, app_name: str, ts_ms: int | None = None) -> int:
        return self._insert("app_switches", {"ts_ms": ts_ms if ts_ms is not None else now_ms(), "app_name": app_name})

    def add_app_switches(self, rows: Iterable[tuple[int, str]]) -> int:
        """(ts_ms, app_name) をまとめて書く。"""
        return self._insert_many("app_switches", ("ts_ms", "app_name"), rows)

    # ------------------------------------------------------------------
    # 記録の仕組みからまとめて書く（core/logger/recorder.py から使う）
    # ------------------------------------------------------------------
    def add_records(
        self,
        key_presses: Iterable[tuple[int, int | None, str]] = (),
        mouse_moves: Iterable[tuple[int, int, int]] = (),
        mouse_clicks: Iterable[tuple[int, str]] = (),
        mouse_scrolls: Iterable[tuple[int, int, int]] = (),
        app_switches: Iterable[tuple[int, str]] = (),
    ) -> dict[str, int]:
        """キー・マウス・アプリの記録を1回の書き込みでまとめて保存する。書いた行数をテーブルごとに返す。

        全部入るか、全部入らないかのどちらかなので、失敗したときはそのまま次の回にもう一度書けばよい。
        """
        key_presses, mouse_clicks = list(key_presses), list(mouse_clicks)
        for _, _, d in key_presses:
            _check(d, KEY_DETAILS, "key_detail")
        for _, b in mouse_clicks:
            _check(b, BUTTONS, "button")
        return self._write_batches([
            ("key_presses", ("down_ms", "up_ms", "key_detail"), key_presses),
            ("mouse_moves", ("ts_ms", "x", "y"), mouse_moves),
            ("mouse_clicks", ("ts_ms", "button"), mouse_clicks),
            ("mouse_scrolls", ("ts_ms", "dx", "dy"), mouse_scrolls),
            ("app_switches", ("ts_ms", "app_name"), app_switches),
        ])

    # ------------------------------------------------------------------
    # 読み出し
    # ------------------------------------------------------------------
    def recent(self, table: str, limit: int = 50) -> list[dict[str, Any]]:
        """新しい順に limit 件。"""
        self._check_table(table)
        rows = self._conn.execute(
            f"SELECT * FROM {table} WHERE user_id = ? ORDER BY id DESC LIMIT ?", (self.user_id, limit)
        ).fetchall()
        return [dict(r) for r in rows]

    def between(self, table: str, start_ms: int, end_ms: int) -> list[dict[str, Any]]:
        """時刻の列が start_ms 以上 end_ms 未満の行を、古い順に。"""
        self._check_table(table)
        col = TIME_COLUMNS[table]
        rows = self._conn.execute(
            f"SELECT * FROM {table} WHERE user_id = ? AND {col} >= ? AND {col} < ? ORDER BY {col}",
            (self.user_id, start_ms, end_ms),
        ).fetchall()
        return [dict(r) for r in rows]

    def count(self, table: str) -> int:
        self._check_table(table)
        return self._conn.execute(
            f"SELECT COUNT(*) FROM {table} WHERE user_id = ?", (self.user_id,)
        ).fetchone()[0]

    # ------------------------------------------------------------------
    # Supabase への送信のための読み出しと印つけ（core/sync から使う）
    # ------------------------------------------------------------------
    def unsynced_rows(self, table: str, limit: int = 1000) -> list[dict[str, Any]]:
        """まだ送っていない行。Supabase に送る列だけを返す。"""
        # 記録のスレッドが書いている途中（まだ確定していない行）を読まないように、ロックを取る
        with self._lock:
            if table in APPEND_ONLY_TABLES:
                last = self._conn.execute(
                    "SELECT last_synced_id FROM sync_state WHERE user_id = ? AND table_name = ?",
                    (self.user_id, table),
                ).fetchone()[0]
                rows = self._conn.execute(
                    f"SELECT * FROM {table} WHERE user_id = ? AND id > ? ORDER BY id LIMIT ?",
                    (self.user_id, last, limit),
                ).fetchall()
            elif table in MUTABLE_TABLES:
                rows = self._conn.execute(
                    f"SELECT * FROM {table} WHERE user_id = ? AND dirty = 1 ORDER BY id LIMIT ?",
                    (self.user_id, limit),
                ).fetchall()
            else:
                raise ValueError(f"{table} は Supabase に送らないテーブルです")
        return [{k: r[k] for k in r.keys() if k not in LOCAL_ONLY_COLUMNS} for r in rows]

    def mark_synced(self, table: str, rows: Sequence[dict[str, Any]]) -> None:
        """送れた行に印をつける。"""
        if not rows:
            return
        ids = [r["id"] for r in rows]
        with self._lock:
            if table in APPEND_ONLY_TABLES:
                self._conn.execute(
                    "UPDATE sync_state SET last_synced_id = MAX(last_synced_id, ?), updated_ms = ? "
                    "WHERE user_id = ? AND table_name = ?",
                    (max(ids), now_ms(), self.user_id, table),
                )
            elif table in MUTABLE_TABLES:
                # 送ったあとに中身が変わった行（例：送信中に gaps の end_ms が入った）は dirty のまま残して、次の回に送る
                for r in rows:
                    cols = [c for c in r if c not in ("id", "user_id")]
                    where = " AND ".join(f"{c} IS ?" for c in cols)
                    self._conn.execute(
                        f"UPDATE {table} SET dirty = 0 WHERE id = ? AND user_id = ?" + (f" AND {where}" if where else ""),
                        [r["id"], self.user_id, *(r[c] for c in cols)],
                    )
            else:
                raise ValueError(f"{table} は Supabase に送らないテーブルです")

    def first_unsynced(self, table: str) -> dict[str, Any] | None:
        """まだ送っていない行のうち、いちばん番号の小さい行（送り先とのずれの確認に使う）。"""
        rows = self.unsynced_rows(table, limit=1)
        return rows[0] if rows else None

    def last_synced_id(self, table: str) -> int:
        with self._lock:
            return self._conn.execute(
                "SELECT last_synced_id FROM sync_state WHERE user_id = ? AND table_name = ?",
                (self.user_id, table),
            ).fetchone()[0]

    def unsynced_count(self, table: str) -> int:
        """まだ送っていない行の数。"""
        if table in APPEND_ONLY_TABLES:
            last = self.last_synced_id(table)
            return self._conn.execute(
                f"SELECT COUNT(*) FROM {table} WHERE user_id = ? AND id > ?", (self.user_id, last)
            ).fetchone()[0]
        if table in MUTABLE_TABLES:
            return self._conn.execute(
                f"SELECT COUNT(*) FROM {table} WHERE user_id = ? AND dirty = 1", (self.user_id,)
            ).fetchone()[0]
        raise ValueError(f"{table} は Supabase に送らないテーブルです")

    # ------------------------------------------------------------------
    @staticmethod
    def _check_table(table: str) -> None:
        if table not in TIME_COLUMNS:
            raise ValueError(f"知らないテーブルです: {table}")


# ----------------------------------------------------------------------
# 動作確認：python -m core.storage.db
# ----------------------------------------------------------------------
if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        db = Database(user_id="test-user", path=Path(tmp) / "data" / "fatigue.db")
        t = now_ms()

        sid = db.start_session("builtin", start_ms=t)
        db.add_key_press(t + 10, t + 90, "char")
        db.add_key_presses([(t + 100, t + 170, "backspace"), (t + 200, None, "enter")])
        db.add_answered_report(prompt_ms=t + 300, fatigue=60, answer_ms=t + 400)
        db.add_ignored_report(prompt_ms=t + 450)
        gid = db.start_gap("sleep", start_ms=t + 500)
        db.end_gap(gid, end_ms=t + 900)
        db.add_mouse_moves([(t + 1000, 10, 20), (t + 1050, 15, 22)])
        db.add_mouse_click("left", ts_ms=t + 1100)
        db.add_mouse_scroll(0, -3, ts_ms=t + 1200)
        db.add_app_switch("Code", ts_ms=t + 1300)
        db.end_session(sid, end_ms=t + 2000)

        expected = {
            "app_switches", "gaps", "key_presses", "mouse_clicks", "mouse_moves",
            "mouse_scrolls", "self_reports", "sessions", "sync_state",
        }
        missing = expected - set(db.tables())
        print("テーブル:", ", ".join(db.tables()))
        print("足りないテーブル:", missing or "なし")
        for table in TIME_COLUMNS:
            latest = db.recent(table, 1)
        print(f"  {table}: {db.count(table)}行  最新 → {latest[0] if latest else '（計算で作る表なので空）'}")

        unsent = db.unsynced_rows("key_presses")
        db.mark_synced("key_presses", unsent)
        print("key_presses の未送信:", len(unsent), "→", len(db.unsynced_rows("key_presses")))
        db.close()
        print("OK" if not missing else "NG")
