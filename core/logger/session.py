"""sessions（記録の開始と終了）と gaps（スリープ・一時停止・アプリ停止）の管理。

- 起動したとき：前回の記録の最後の時刻から今までを gaps（reason=app_off）に書き、sessions に1行作る
  （前回が落ちて end_ms が空のままなら、最後の記録の時刻で閉じる）
- スリープ・画面のスリープ・ログアウト中：gaps（reason=sleep）
- 一時停止：gaps（reason=paused）
- 終了するとき：sessions.end_ms を入れる

SessionManager は Mac 以外でも動く（テストのため）。SleepWatcher だけが Mac の通知を使う。
"""

from __future__ import annotations

import logging

from core import config
from core.storage.db import Database, now_ms

log = logging.getLogger(__name__)

# 「最後に記録した時刻」を探すときに見る列
_TIME_FIELDS = {
    "sessions": ("start_ms", "end_ms"),
    "gaps": ("start_ms", "end_ms"),
    "key_presses": ("down_ms", "up_ms"),
    "mouse_moves": ("ts_ms",),
    "mouse_clicks": ("ts_ms",),
    "mouse_scrolls": ("ts_ms",),
    "app_switches": ("ts_ms",),
    "self_reports": ("prompt_ms", "answer_ms"),
}


class SessionManager:
    def __init__(self, db: Database, keyboard: str) -> None:
        self.db = db
        self.keyboard = keyboard
        self.session_id: int | None = None
        self.gap_id: int | None = None

    def last_activity_ms(self) -> int | None:
        """この人の、いちばん新しい記録の時刻。"""
        latest = None
        for table, cols in _TIME_FIELDS.items():
            for row in self.db.recent(table, 1):
                for c in cols:
                    v = row.get(c)
                    if v is not None and (latest is None or v > latest):
                        latest = v
        return latest

    def start(self, ts: int | None = None) -> int:
        ts = ts if ts is not None else now_ms()
        self._close_previous(ts)
        self.session_id = self.db.start_session(self.keyboard, start_ms=ts)
        log.info("記録を始めました（session id=%s）", self.session_id)
        return self.session_id

    def _close_previous(self, ts: int) -> None:
        last = self.last_activity_ms()
        if last is None:
            return  # はじめての起動
        last = min(last, ts)
        # 前回が落ちて閉じられていない session と gap を、最後の記録の時刻で閉じる
        for s in self.db.recent("sessions", 20):
            if s["end_ms"] is None:
                self.db.end_session(s["id"], end_ms=max(s["start_ms"], last))
        for g in self.db.recent("gaps", 50):
            if g["end_ms"] is None:
                self.db.end_gap(g["id"], end_ms=max(g["start_ms"], last))
        if ts - last >= config.APP_OFF_MIN_MS:
            self.db.add_gap("app_off", start_ms=last, end_ms=ts)
            log.info("前回の終了から %.1f 分あいていたので app_off として残しました", (ts - last) / 60000)

    def begin_gap(self, reason: str, ts: int) -> None:
        if self.gap_id is None:
            self.gap_id = self.db.start_gap(reason, start_ms=ts)
            log.info("記録を止めました（%s）", reason)

    def end_gap(self, ts: int) -> None:
        if self.gap_id is not None:
            self.db.end_gap(self.gap_id, end_ms=ts)
            self.gap_id = None
            log.info("記録を再開しました")

    def end(self, ts: int | None = None) -> None:
        ts = ts if ts is not None else now_ms()
        self.end_gap(ts)
        if self.session_id is not None:
            self.db.end_session(self.session_id, end_ms=ts)
            log.info("記録を終えました（session id=%s）", self.session_id)
            self.session_id = None


class SleepWatcher:
    """Mac のスリープ・画面のスリープ・ログアウト（ユーザーの切り替え）を Recorder に伝える。"""

    def __init__(self, recorder) -> None:
        self._rec = recorder
        self._observers = []

    def start(self) -> None:
        import AppKit

        from core.logger import macos

        pairs = [
            # (眠るときの通知, 起きるときの通知, 理由の名前)
            ("NSWorkspaceWillSleepNotification", "NSWorkspaceDidWakeNotification", "system"),
            ("NSWorkspaceScreensDidSleepNotification", "NSWorkspaceScreensDidWakeNotification", "screen"),
            ("NSWorkspaceSessionDidResignActiveNotification", "NSWorkspaceSessionDidBecomeActiveNotification", "session"),
        ]
        for sleep_name, wake_name, source in pairs:
            self._observers.append(macos.observe(
                getattr(AppKit, sleep_name), lambda note, s=source: self._rec.set_asleep(s, True, now_ms())))
            self._observers.append(macos.observe(
                getattr(AppKit, wake_name), lambda note, s=source: self._rec.set_asleep(s, False, now_ms())))

    def stop(self) -> None:
        from core.logger import macos

        for obs in self._observers:
            macos.unobserve(obs)
        self._observers.clear()
