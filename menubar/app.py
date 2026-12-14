"""メニューバーのアイコン（Issue #13）。rumps で出し、API（core.main が動かす）からスコアをもらって更新する。

rumps と pywebview は同じプログラムだとぶつかるので、本体・パネルとは別のプログラムとして動かす。

起動（先に python -m core.main で記録と API を動かしておく）:
    python -m menubar.app

メニュー
  今の状態（押せない行）／パネルを開く／今の疲れを申告／一時停止・再開／終了（メニューバーだけ終わる。記録は続く）
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

import rumps

from core.storage.db import now_ms
from menubar.view import render

log = logging.getLogger(__name__)

API = "http://127.0.0.1:8765"
REFRESH_S = 60
ROOT = Path(__file__).resolve().parents[1]


def call(method: str, path: str, body: dict | None = None, timeout: float = 3.0):
    """API を呼ぶ。つながらなければ None。"""
    data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
    req = urllib.request.Request(API + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return json.loads(res.read() or b"null")
    except (urllib.error.URLError, OSError, ValueError):
        return None


class MenubarApp(rumps.App):
    def __init__(self) -> None:
        super().__init__("fatigue-log", title="…", quit_button=None)
        self.info = [rumps.MenuItem(""), rumps.MenuItem("")]
        self.open_item = rumps.MenuItem("パネルを開く", callback=self.open_panel)
        self.report_item = rumps.MenuItem("今の疲れを申告", callback=self.self_report)
        self.pause_item = rumps.MenuItem("一時停止", callback=self.toggle_pause)
        self.menu = [*self.info, None, self.open_item, self.report_item, self.pause_item, None,
                     rumps.MenuItem("終了", callback=self.quit)]
        self.recording = True
        self.timer = rumps.Timer(self.refresh, REFRESH_S)
        self.timer.start()
        self.refresh(None)

    # ------------------------------------------------------------------
    def refresh(self, _sender) -> None:
        view = render(call("GET", "/status"))
        self.icon = view["icon"]
        self.template = False
        self.title = view["title"] or None
        for item, text in zip(self.info, view["lines"] + ["", ""]):
            item.title = text
            item.set_callback(None)       # 押せない行（説明）
        self.recording = view["recording"]
        offline = view["state"] == "offline"
        self.pause_item.title = "再開" if view["state"] == "paused" else "一時停止"
        # 本体が動いていないときは押せないようにする
        for item, cb in ((self.open_item, self.open_panel), (self.report_item, self.self_report),
                         (self.pause_item, self.toggle_pause)):
            item.set_callback(None if offline else cb)

    def open_panel(self, _sender) -> None:
        window = ROOT / "panel" / "window.py"
        # パネルのウィンドウ（#15）ができていればそれを開く。まだならブラウザで開く
        if window.exists() and "def main" in window.read_text(encoding="utf-8"):
            subprocess.Popen([sys.executable, "-m", "panel.window"], cwd=ROOT)
        else:
            webbrowser.open(API + "/ui/")

    def self_report(self, _sender) -> None:
        def ask():
            from core.logger.self_report import ask_with_dialog

            prompt_ms = now_ms()
            level = ask_with_dialog()
            if level is None:
                return            # 自分から開いてやめたときは何も残さない
            res = call("POST", "/self-report", {
                "prompt_ms": prompt_ms, "response": "answered", "level": level, "answer_ms": now_ms(),
            })
            if res is None:
                rumps.notification("fatigue-log", "申告を保存できませんでした", "本体（python -m core.main）が動いているか確かめてください")

        threading.Thread(target=ask, daemon=True).start()   # ウィンドウを出している間もメニューバーを止めない

    def toggle_pause(self, _sender) -> None:
        call("POST", "/recording/resume" if not self.recording else "/recording/pause")
        self.refresh(None)

    def quit(self, _sender) -> None:
        rumps.quit_application()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    MenubarApp().run()


if __name__ == "__main__":
    main()
