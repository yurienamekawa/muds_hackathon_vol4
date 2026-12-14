"""メニューバーのアイコン（Issue #13）。rumps で出し、API（core.main が動かす）からスコアをもらって更新する。

rumps と pywebview は同じプログラムだとぶつかるので、本体・パネルとは別のプログラムとして動かす。

起動（先に python -m core.main で記録と API を動かしておく）:
    python -m menubar.app

- 左クリック：アイコンの真下にパネル（panel/web の画面）が吹き出し（ポップオーバー）で出る。外を押すと閉じる
- 右クリック：メニュー
  今の状態（押せない行）／パネルを開く／今の疲れを申告／一時停止・再開／終了（メニューバーだけ終わる。記録は続く）

パネルは Mac の WebKit で panel/web を表示するだけ（pywebview は使わない）。画面の中身はゆめか（#15〜#17）。
"""

from __future__ import annotations

import json
import logging
import threading
import urllib.error
import urllib.request
import webbrowser

import rumps

from core.storage.db import now_ms
from menubar.view import render

log = logging.getLogger(__name__)

API = "http://127.0.0.1:8765"
REFRESH_S = 60
PANEL_SIZE = (360, 480)       # パネルの大きさ（幅, 高さ）


def call(method: str, path: str, body: dict | None = None, timeout: float = 3.0):
    """API を呼ぶ。つながらなければ None。"""
    data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
    req = urllib.request.Request(API + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return json.loads(res.read() or b"null")
    except (urllib.error.URLError, OSError, ValueError):
        return None


OFFLINE_HTML = """<html><body style="font-family:-apple-system;padding:24px;color:#444">
<h3>本体が動いていません</h3><p>ターミナルで <code>python -m core.main</code> を起動してください。</p></body></html>"""


class Popover:
    """アイコンの真下に出す吹き出し。中に panel/web を表示する。"""

    def __init__(self, button) -> None:
        from AppKit import NSPopover, NSViewController
        from Foundation import NSMakeRect
        from WebKit import WKWebView, WKWebViewConfiguration

        self.button = button
        w, h = PANEL_SIZE
        self.web = WKWebView.alloc().initWithFrame_configuration_(
            NSMakeRect(0, 0, w, h), WKWebViewConfiguration.alloc().init()
        )
        vc = NSViewController.alloc().init()
        vc.setView_(self.web)
        self.popover = NSPopover.alloc().init()
        self.popover.setContentViewController_(vc)
        self.popover.setContentSize_((w, h))
        self.popover.setBehavior_(1)          # NSPopoverBehaviorTransient：外を押すと閉じる

    def toggle(self) -> None:
        if self.popover.isShown():
            self.popover.performClose_(None)
            return
        from AppKit import NSApp
        from Foundation import NSURL, NSURLRequest

        if call("GET", "/status", timeout=1.0) is None:
            self.web.loadHTMLString_baseURL_(OFFLINE_HTML, None)
        else:
            self.web.loadRequest_(NSURLRequest.requestWithURL_(NSURL.URLWithString_(API + "/ui/")))
        NSApp.activateIgnoringOtherApps_(True)
        self.popover.showRelativeToRect_ofView_preferredEdge_(self.button.bounds(), self.button, 1)  # 1 = 下に出す


def _click_handler(app: "MenubarApp"):
    """アイコンのクリックを受け取る部品。左クリック → パネル、右クリック → メニュー。"""
    from AppKit import NSApp
    from Foundation import NSObject

    class ClickHandler(NSObject):
        def clicked_(self, _sender):
            event = NSApp.currentEvent()
            right = event is not None and (event.type() in (3, 4) or event.modifierFlags() & (1 << 18))  # 右クリック or control
            if right:
                app.show_menu()
            else:
                app.toggle_panel()

    h = ClickHandler.alloc().init()
    return h


def notify(title: str, message: str) -> None:
    """Mac の通知を出す。rumps.notification は設定ファイル（Info.plist）がないと出せないので、osascript で出す。"""
    import subprocess

    def q(t: str) -> str:
        return '"' + t.replace("\\", "\\\\").replace('"', '\\"') + '"'

    log.warning("%s：%s", title, message)
    try:
        subprocess.run(["osascript", "-e", f"display notification {q(message)} with title {q('fatigue-log')} subtitle {q(title)}"],
                       capture_output=True, timeout=5)
    except Exception:
        pass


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
        self.popover: Popover | None = None
        self._ns_menu = None
        self.timer = rumps.Timer(self.refresh, REFRESH_S)
        self.timer.start()
        # アイコンの準備は起動したあとにしかできないので、少しあとで1回だけ行う
        self._setup_timer = rumps.Timer(self._setup_click, 0.2)
        self._setup_timer.start()
        self.refresh(None)

    # ------------------------------------------------------------------
    # 左クリックでパネル、右クリックでメニュー
    # ------------------------------------------------------------------
    def _setup_click(self, _sender) -> None:
        self._setup_timer.stop()
        try:
            item = self._nsapp.nsstatusitem
            button = item.button()
            self._ns_menu = item.menu()
            item.setMenu_(None)                       # メニューを外し、クリックを自分で受け取る
            self._handler = _click_handler(self)
            button.setTarget_(self._handler)
            button.setAction_("clicked:")
            button.sendActionOn_((1 << 2) | (1 << 4))  # 左ボタンを離した・右ボタンを離した
            self.popover = Popover(button)
        except Exception:
            log.exception("パネルの準備ができませんでした。クリックでメニューを出します")
            if self._ns_menu is not None:
                self._nsapp.nsstatusitem.setMenu_(self._ns_menu)
            self.popover = None

    def show_menu(self) -> None:
        if self._ns_menu is not None:
            self._nsapp.nsstatusitem.popUpStatusItemMenu_(self._ns_menu)

    def toggle_panel(self) -> None:
        if self.popover is not None:
            self.popover.toggle()
        else:
            webbrowser.open(API + "/ui/")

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
        self.toggle_panel()

    def self_report(self, _sender) -> None:
        def ask():
            from core.logger.self_report import ask as ask_fatigue

            prompt_ms = now_ms()
            fatigue = ask_fatigue()
            if fatigue is None:
                return            # 自分から開いてやめたときは何も残さない
            res = call("POST", "/self-report", {
                "prompt_ms": prompt_ms, "response": "answered", "fatigue": fatigue, "answer_ms": now_ms(),
            })
            if res is None:
                notify("申告を保存できませんでした", "本体（python -m core.main）が新しいコードで動いているか確かめてください")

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
