"""最前面のアプリの切り替えを app_switches に書く。

アプリの名前（例：Code、Google Chrome）だけを取る。ウィンドウのタイトルやURLは取らない。
NSWorkspace の切り替えの通知に加えて、通知の取りこぼしに備えて2秒ごとにも確かめる
（同じアプリが続くときは書かない。Recorder.on_app で重複を除く）。
"""

from __future__ import annotations

from core.storage.db import now_ms

POLL_INTERVAL_S = 2.0


class AppSwitchWatcher:
    def __init__(self, recorder) -> None:
        self._rec = recorder
        self._obs = None
        self._running = False

    def start(self) -> None:
        from AppKit import NSWorkspaceApplicationKey, NSWorkspaceDidActivateApplicationNotification

        from core.logger import macos

        def on_activate(note):
            app = note.userInfo()[NSWorkspaceApplicationKey]
            name = app.localizedName() if app is not None else None
            if name:
                self._rec.on_app(str(name), now_ms())

        self._obs = macos.observe(NSWorkspaceDidActivateApplicationNotification, on_activate)
        self._running = True
        self._poll()

    def _poll(self) -> None:
        from PyObjCTools import AppHelper

        from core.logger import macos

        if not self._running:
            return
        name = macos.frontmost_app_name()
        if name:
            self._rec.on_app(name, now_ms())
        AppHelper.callLater(POLL_INTERVAL_S, self._poll)

    def stop(self) -> None:
        from core.logger import macos

        self._running = False
        if self._obs is not None:
            macos.unobserve(self._obs)
            self._obs = None
