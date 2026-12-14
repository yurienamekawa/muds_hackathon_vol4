"""Mac の通知（アプリの切り替え、スリープと復帰）を受け取るための小さな部品。

NSWorkspace の通知は、メインスレッドで回っている実行ループ（core/main.py の
AppHelper.runConsoleEventLoop、のちに rumps）に届く。
"""

from __future__ import annotations

import logging

import objc
from AppKit import NSWorkspace
from Foundation import NSObject

log = logging.getLogger(__name__)


class _Observer(NSObject):
    def initWithCallback_(self, callback):
        self = objc.super(_Observer, self).init()
        if self is None:
            return None
        self.callback = callback
        return self

    def handle_(self, note):
        try:
            self.callback(note)
        except Exception:
            log.exception("Mac の通知の処理でエラー")


def observe(name, callback):
    """NSWorkspace の通知 name を受け取ったら callback(note) を呼ぶ。戻り値は消すまで持っておく。"""
    obs = _Observer.alloc().initWithCallback_(callback)
    NSWorkspace.sharedWorkspace().notificationCenter().addObserver_selector_name_object_(
        obs, "handle:", name, None
    )
    return obs


def unobserve(obs) -> None:
    NSWorkspace.sharedWorkspace().notificationCenter().removeObserver_(obs)


def frontmost_app_name() -> str | None:
    """最前面のアプリの名前だけ（ウィンドウのタイトルやURLは取らない）。"""
    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    return str(app.localizedName()) if app is not None and app.localizedName() else None
