"""記録の本体。キー・マウス・アプリ・スリープ・一時停止をまとめて、SQLite に書く。

- 届いた操作はメモリにため、1秒ごとにまとめて SQLite に書く（操作の受け取りを遅くしないため）
- 一時停止中・スリープ中は何も記録しない。止まっていた時間は gaps に書く
- このクラスは Mac 以外でも動く（Mac の部品は input_tap.py、app_switch.py、session.py の SleepWatcher）
"""

from __future__ import annotations

import logging
import threading

from core import config
from core.logger.keyboard import KeyTracker
from core.logger.mouse import MouseTracker
from core.logger.session import SessionManager
from core.storage.db import Database, now_ms

log = logging.getLogger(__name__)


class Recorder:
    def __init__(self, db: Database, keyboard: str) -> None:
        self.db = db
        self.session = SessionManager(db, keyboard)
        self._lock = threading.RLock()
        self._buf: dict[str, list] = {"keys": [], "moves": [], "clicks": [], "scrolls": [], "apps": []}
        self.keys = KeyTracker(sink=lambda r: self._add("keys", r))
        self.mouse = MouseTracker(
            move_sink=lambda r: self._add("moves", r),
            click_sink=lambda r: self._add("clicks", r),
            scroll_sink=lambda r: self._add("scrolls", r),
        )
        self._paused = False
        self._asleep: set[str] = set()   # 眠っている理由（system / screen / session）
        self._started = False
        self._current_app: str | None = None
        self._last_written_app: str | None = None
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    # ------------------------------------------------------------------
    # 状態
    # ------------------------------------------------------------------
    @property
    def active(self) -> bool:
        return self._started and not self._paused and not self._asleep

    @property
    def paused(self) -> bool:
        return self._paused

    def start(self, ts: int | None = None, background: bool = True) -> None:
        ts = ts if ts is not None else now_ms()
        with self._lock:
            self.session.start(ts)
            self._started = True
            self._paused = config.PAUSE_FLAG_PATH.exists()
            if self._paused:
                self.session.begin_gap("paused", ts)
        if background:
            for target, name in ((self._flush_loop, "flush"), (self._pause_loop, "pause-check")):
                t = threading.Thread(target=target, name=name, daemon=True)
                t.start()
                self._threads.append(t)

    def stop(self, ts: int | None = None) -> None:
        ts = ts if ts is not None else now_ms()
        self._stop.set()
        with self._lock:
            self._go_inactive()
            self._started = False
            self.flush()
            self.session.end(ts)

    def set_paused(self, paused: bool, ts: int | None = None) -> None:
        ts = ts if ts is not None else now_ms()
        with self._lock:
            if paused == self._paused:
                return
            was_active = self.active
            self._paused = paused
            self._after_change(was_active, ts, reason="paused")

    def set_asleep(self, source: str, asleep: bool, ts: int | None = None) -> None:
        ts = ts if ts is not None else now_ms()
        with self._lock:
            was_active = self.active
            if asleep:
                self._asleep.add(source)
            else:
                self._asleep.discard(source)
            self._after_change(was_active, ts, reason="sleep")

    def _after_change(self, was_active: bool, ts: int, reason: str) -> None:
        if not self._started:
            return
        if was_active and not self.active:
            self._go_inactive()
            self.flush()
            self.session.begin_gap(reason, ts)
        elif not was_active and self.active:
            self.session.end_gap(ts)
            self._last_written_app = None          # 再開したら、今のアプリを書き直す
            if self._current_app:
                self.on_app(self._current_app, ts)

    def _go_inactive(self) -> None:
        self.keys.abort_all()    # 押したまま止まったキーは up_ms を空にして残す
        self.mouse.reset()

    # ------------------------------------------------------------------
    # 操作の受け取り（input_tap.py、app_switch.py から呼ばれる）
    # ------------------------------------------------------------------
    def on_key_down(self, keycode: int, ts: int) -> None:
        if self.active:
            self.keys.press(keycode, ts)

    def on_key_up(self, keycode: int, ts: int) -> None:
        self.keys.release(keycode, ts)   # 記録中に押したキーだけが残っている

    def on_flags_changed(self, keycode: int, flags: int, ts: int) -> None:
        if self.active:
            self.keys.flags_changed(keycode, flags, ts)

    def on_mouse_move(self, x: float, y: float, ts: int) -> None:
        if self.active:
            self.mouse.move(x, y, ts)

    def on_click(self, button: str, ts: int) -> None:
        if self.active:
            self.mouse.click(button, ts)

    def on_scroll(self, dx: int, dy: int, ts: int) -> None:
        if self.active:
            self.mouse.scroll(dx, dy, ts)

    def on_app(self, name: str, ts: int) -> None:
        with self._lock:
            self._current_app = name
            if self.active and name != self._last_written_app:
                self._last_written_app = name
                self._add("apps", (ts, name))

    # ------------------------------------------------------------------
    # SQLite への書き込み
    # ------------------------------------------------------------------
    def _add(self, kind: str, row: tuple) -> None:
        with self._lock:
            self._buf[kind].append(row)

    def flush(self) -> dict[str, int]:
        """ためた記録を SQLite に書く。書いた行数を返す。"""
        self.mouse.flush(now_ms())
        with self._lock:
            buf, self._buf = self._buf, {k: [] for k in self._buf}
        written = {k: len(v) for k, v in buf.items()}
        try:
            self.db.add_key_presses(buf["keys"])
            self.db.add_mouse_moves(buf["moves"])
            for ts, button in buf["clicks"]:
                self.db.add_mouse_click(button, ts_ms=ts)
            for ts, dx, dy in buf["scrolls"]:
                self.db.add_mouse_scroll(dx, dy, ts_ms=ts)
            for ts, name in buf["apps"]:
                self.db.add_app_switch(name, ts_ms=ts)
        except Exception:
            # 書けなかった分は次の回にもう一度（途中まで書けていると重複するので、ログで気づけるようにする）
            log.exception("SQLite への書き込みに失敗しました。次の回にもう一度書きます")
            with self._lock:
                for k, rows in buf.items():
                    self._buf[k][:0] = rows
            return {k: 0 for k in buf}
        return written

    def _flush_loop(self) -> None:
        while not self._stop.wait(config.FLUSH_INTERVAL_S):
            self.flush()

    def _pause_loop(self) -> None:
        while not self._stop.wait(config.PAUSE_CHECK_INTERVAL_S):
            self.set_paused(config.PAUSE_FLAG_PATH.exists())
