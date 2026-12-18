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

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import threading
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

import rumps

from core import classroom, config, google_account, schedule
from core.storage.db import now_ms
from menubar.view import LEVEL_LABELS, render

log = logging.getLogger(__name__)

API = "http://127.0.0.1:8765"
REFRESH_S = 60
DEMO_SWITCH_S = 4.0
PANEL_SIZE = (360, 480)       # パネルの大きさ（幅, 高さ）
ICON_SIZE = (24, 24)          # メニューバーのアイコンの大きさ（pt）
PANEL_WEB_DIR = config.ROOT_DIR / "panel" / "web"
DEMO_SCORES = (
    ("calm", 10.0),
    ("slightly_tired", 30.0),
    ("tired", 52.4),
    ("very_tired", 72.0),
    ("exhausted", 90.0),
)


def call(method: str, path: str, body: dict | None = None, timeout: float = 3.0):
    """API を呼ぶ。つながらなければ None。"""
    data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
    req = urllib.request.Request(API + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return json.loads(res.read() or b"null")
    except (urllib.error.URLError, OSError, ValueError):
        return None


def call_slack(method: str, path: str, body: dict | None = None) -> tuple[bool, object]:
    """Slack の API を呼ぶ。(成功したか, 返ってきた中身 か エラーの文)。"""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as res:
            return True, json.loads(res.read() or b"null") or {}
    except urllib.error.HTTPError as e:
        try:
            return False, json.loads(e.read())["error"]["message"]
        except (ValueError, KeyError, TypeError):
            return False, f"エラーになりました（{e.code}）"
    except (urllib.error.URLError, OSError, ValueError):
        return False, "記録の本体が動いていません。起動してからもう一度試してください"


def ask_dialog(title: str, message: str, buttons: list[str], default_answer: str | None = None) -> tuple[str, str] | None:
    """Mac の標準のダイアログを出す（文字を打てて、⌘V で貼り付けられる）。(押したボタン, 入れた文字)。閉じたら None。"""
    import subprocess

    def q(t: str) -> str:
        return '"' + t.replace("\\", "\\\\").replace('"', '\\"') + '"'

    answer = f" default answer {q(default_answer)}" if default_answer is not None else ""
    script = (
        "tell me to activate\n"
        f"set r to display dialog {q(message)}{answer} with title {q(title)} "
        f"buttons {{{', '.join(q(b) for b in buttons)}}} default button {q(buttons[-1])}\n"
        "set t to \"\"\n"
        "try\n set t to text returned of r\nend try\n"
        "return (button returned of r) & linefeed & t"
    )
    try:
        out = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=600)
    except Exception:
        log.exception("ダイアログを出せませんでした")
        return None
    if out.returncode != 0:
        return None                       # 閉じた（Esc など）
    button, _, text = out.stdout.rstrip("\n").partition("\n")
    return button, text


OFFLINE_HTML = """<html><body style="font-family:-apple-system;padding:24px;color:#444">
<h3>本体が動いていません</h3><p>ターミナルで <code>python -m core.main</code> を起動してください。</p></body></html>"""
OFFLINE_HTML_APP = """<html><body style="font-family:-apple-system;padding:24px;color:#444">
<h3>記録を準備しています</h3><p>少し待ってから開き直してください。ずっとこのままなら、アプリを終了して開き直してください。</p></body></html>"""


class _QuietStaticHandler(SimpleHTTPRequestHandler):
    def log_message(self, _format: str, *_args) -> None:
        pass


class DemoPanelServer:
    """デモのポップオーバー用に、モックUIをローカル配信する。"""

    def __init__(self) -> None:
        handler = partial(_QuietStaticHandler, directory=str(PANEL_WEB_DIR))
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, name="demo-panel", daemon=True)
        self._thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_port}/?mock=1"

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)


class Popover:
    """アイコンの真下に出す吹き出し。中に panel/web を表示する。"""

    def __init__(self, button, demo: bool = False) -> None:
        from AppKit import NSPopover, NSViewController
        from Foundation import NSMakeRect
        from WebKit import WKWebView, WKWebViewConfiguration, WKWebsiteDataStore

        self.button = button
        self.demo_server = DemoPanelServer() if demo else None
        w, h = PANEL_SIZE
        conf = WKWebViewConfiguration.alloc().init()
        # 画面のファイルをディスクに覚えない（pull やブランチの切り替えのあと、パネルだけ古い画面になるのを防ぐ）
        conf.setWebsiteDataStore_(WKWebsiteDataStore.nonPersistentDataStore())
        self.web = WKWebView.alloc().initWithFrame_configuration_(NSMakeRect(0, 0, w, h), conf)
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

        if self.demo_server is not None:
            self.web.loadRequest_(NSURLRequest.requestWithURL_(NSURL.URLWithString_(self.demo_server.url)))
        elif call("GET", "/status", timeout=1.0) is None:
            self.web.loadHTMLString_baseURL_(OFFLINE_HTML_APP if config.FROZEN else OFFLINE_HTML, None)
        else:
            # 1 = NSURLRequestReloadIgnoringLocalCacheData：開くたびに新しく読む
            self.web.loadRequest_(NSURLRequest.requestWithURL_cachePolicy_timeoutInterval_(
                NSURL.URLWithString_(API + "/ui/"), 1, 10.0))
        NSApp.activateIgnoringOtherApps_(True)
        self.popover.showRelativeToRect_ofView_preferredEdge_(self.button.bounds(), self.button, 1)  # 1 = 下に出す

    def close(self) -> None:
        if self.demo_server is not None:
            self.demo_server.close()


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


class GoogleMenu:
    """メニューの「クラスルーム：○○@xxx.ac.jp」と、その下の「ログイン／アカウントを変える」「ログアウト」（#62）。

    module は core.classroom か core.schedule（login・logout を持つもの）。片方を外しても、もう片方には触らない。
    メールアドレスはメニューに出すだけで、ログや通知の本文には入れない。"""

    def __init__(self, service: str, module, name: str, done_message: str) -> None:
        self.service = service
        self.module = module
        self.name = name
        self.done_message = done_message
        self.busy = False
        self.item = rumps.MenuItem(google_account.status_label(service))
        self.login_item = rumps.MenuItem("", callback=self.login)
        self.logout_item = rumps.MenuItem(f"{name}からログアウト", callback=self.logout)
        self.item.update([self.login_item, self.logout_item])
        self.update()

    def update(self) -> None:
        if self.busy:
            return
        on = google_account.logged_in(self.service)
        self.item.title = google_account.status_label(self.service)
        self.login_item.title = "別のアカウントでつなぎ直す…" if on else f"{self.name}にログイン…"
        self.logout_item.set_callback(self.logout if on else None)   # つないでいないときは押せない

    def login(self, _sender) -> None:
        if self.busy:
            return

        def run():
            try:
                self.module.login()
            except Exception as e:
                log.exception("%sにログインできませんでした", self.name)
                notify(f"{self.name}にログインできませんでした", str(e)[:120])
            else:
                notify(f"{self.name}にログインしました", self.done_message)
            finally:
                self.busy = False   # メニューの文字は refresh（1分ごと）で戻す（ここは別のスレッドなので触らない）

        self.busy = True
        self.item.title = f"{self.name}にログイン中…（ブラウザでアカウントを選んでください）"
        threading.Thread(target=run, daemon=True).start()   # ブラウザで許可するまで待つので、メニューバーを止めない

    def logout(self, _sender) -> None:
        if self.busy:
            return
        try:
            self.module.logout()
        except Exception as e:
            log.exception("%sからログアウトできませんでした", self.name)
            notify(f"{self.name}からログアウトできませんでした", str(e)[:120])
        else:
            notify(f"{self.name}からログアウトしました", "もう片方のつなぎ先はそのまま使えます")
        self.update()


class MenubarApp(rumps.App):
    def __init__(self, mock_level: str | None = None, demo: bool = False,
                 app_mode: bool = False, login_item=None) -> None:
        """app_mode：.app から開いたとき（#41）。「終了」で記録も止まる。
        login_item：(今オンか, オン／オフにする) の関数の組。あれば「ログイン時に起動」をメニューに出す。"""
        super().__init__("fatigue-log", title="…", quit_button=None)
        self.app_mode = app_mode
        self._login_item = login_item
        self.info = [rumps.MenuItem(""), rumps.MenuItem("")]
        self.open_item = rumps.MenuItem("パネルを開く", callback=self.open_panel)
        self.report_item = rumps.MenuItem("今の疲れを申告", callback=self.self_report)
        self.pause_item = rumps.MenuItem("一時停止", callback=self.toggle_pause)
        # スマホ（Slack）から自己申告に答える（docs/slack.md）。メンバーIDを入れて、Slack に届いた「つなぐ」を押す
        self.slack_item = rumps.MenuItem("スマホ（Slack）につなぐ…", callback=self.slack_link)
        extra = []
        if login_item is not None:
            self.login_menu_item = rumps.MenuItem("ログイン時に起動", callback=self.toggle_login_item)
            self.login_menu_item.state = int(bool(login_item[0]()))
            extra = [self.login_menu_item]
        # Google のログイン（クラスルーム #36・カレンダー #37）。.app ではターミナルから login できないので、メニューから行う。
        # どのアカウントでつないでいるかを見られるように、ターミナルから動かすときも出す（credentials.json があれば。#62）
        # クラスルームは大学のアカウント、カレンダーは自分のアカウント、のように別々につなげる（#62）。
        # 「クラスルーム：○○@xxx.ac.jp」の下に「ログイン／アカウントを変える」「ログアウト」を出す
        self.google_items: dict[str, GoogleMenu] = {}
        if classroom.can_login():
            self.google_items["classroom"] = GoogleMenu("classroom", classroom, "クラスルーム",
                                                         "10分ほどで、クラスルームの課題が提案に出るようになります")
        if schedule.can_login():
            self.google_items["calendar"] = GoogleMenu("calendar", schedule, "Google カレンダー",
                                                        "10分ほどで、予定が提案と明日の予測に出るようになります")
        extra.extend(m.item for m in self.google_items.values())
        self.menu = [*self.info, None, self.open_item, self.report_item, self.pause_item, self.slack_item, *extra, None,
                     rumps.MenuItem("終了（記録も止める）" if app_mode else "終了", callback=self.quit)]
        self.recording = True
        self.popover: Popover | None = None
        self._ns_menu = None
        self._template = False
        self._image_cache: dict[str, object] = {}
        self._frames: list[str] = []
        self._frame_idx = 0
        self._frame_interval = 0.0
        self._mock_level = mock_level
        self._demo = demo
        self._demo_idx = 0
        self._anim_timer = rumps.Timer(self._next_frame, 1.0)
        self.timer = rumps.Timer(self.refresh, DEMO_SWITCH_S if demo else REFRESH_S)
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
            self.popover = Popover(button, demo=self._demo)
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
    def _load_nsimage(self, path: str):
        if path not in self._image_cache:
            from AppKit import NSImage

            img = NSImage.alloc().initByReferencingFile_(path)
            img.setScalesWhenResized_(True)
            img.setSize_(ICON_SIZE)
            img.setTemplate_(False)
            self._image_cache[path] = img
        return self._image_cache[path]

    def _apply_frame(self, path: str | None) -> None:
        if path is None:
            self._icon = None
            self._icon_nsimage = None
        else:
            self._icon = path
            self._icon_nsimage = self._load_nsimage(path)
        try:
            self._nsapp.setStatusBarIcon()
        except AttributeError:
            pass

    def _set_animation(self, frames: list[str], interval: float) -> None:
        if frames == self._frames and interval == self._frame_interval:
            return
        self._frames = list(frames)
        self._frame_interval = interval
        self._frame_idx = 0
        self._anim_timer.stop()
        self._apply_frame(self._frames[0] if self._frames else None)
        if len(self._frames) > 1 and interval > 0:
            self._anim_timer.interval = interval
            self._anim_timer.start()

    def _next_frame(self, _sender) -> None:
        if len(self._frames) <= 1:
            return
        self._frame_idx = (self._frame_idx + 1) % len(self._frames)
        self._apply_frame(self._frames[self._frame_idx])

    def _fetch_status(self, advance_demo: bool) -> dict | None:
        if self._demo:
            if advance_demo:
                self._demo_idx = (self._demo_idx + 1) % len(DEMO_SCORES)
            level, score = DEMO_SCORES[self._demo_idx]
            return {
                "score": score, "level": level, "reason": "デモ表示中（--demo）",
                "pending": False, "baseline_ready": True, "recording": True,
            }
        if self._mock_level is not None:
            score = dict(DEMO_SCORES).get(self._mock_level, 50.0)
            return {
                "score": score, "level": self._mock_level, "reason": f"プレビュー表示（--level {self._mock_level}）",
                "pending": False, "baseline_ready": True, "recording": True,
            }
        return call("GET", "/status")

    def refresh(self, _sender) -> None:
        view = render(self._fetch_status(_sender is not None))
        frames = view.get("frames") or ([view["icon"]] if view["icon"] else [])
        self._set_animation(frames, float(view.get("interval", 0.0)))
        self.title = view["title"] or None
        for item, text in zip(self.info, view["lines"] + ["", ""]):
            item.title = text
            item.set_callback(None)       # 押せない行（説明）
        self.recording = view["recording"]
        offline = view["state"] == "offline"
        self.pause_item.title = "再開" if view["state"] == "paused" else "一時停止"
        # 本体が動いていないときは押せないようにする
        for item, cb in ((self.open_item, self.open_panel), (self.report_item, self.self_report),
                         (self.pause_item, self.toggle_pause), (self.slack_item, self.slack_link)):
            item.set_callback(None if offline else cb)
        for m in self.google_items.values():
            m.update()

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
                notify("申告を保存できませんでした",
                       "記録が動いていません。アプリを開き直してください" if self.app_mode
                       else "本体（python -m core.main）が新しいコードで動いているか確かめてください")

        threading.Thread(target=ask, daemon=True).start()   # ウィンドウを出している間もメニューバーを止めない

    def slack_link(self, _sender) -> None:
        """スマホ（Slack）につなぐ。メンバーIDを聞いて登録し、本人の Slack に「つなぐ」を送る。
        メニューバーのアプリの入力欄は、文字を打てない・貼り付けられないことがあるので、Mac の標準のダイアログ（osascript）で聞く。"""
        threading.Thread(target=self._slack_link_flow, daemon=True).start()   # 待っている間もメニューバーを止めない

    def _slack_link_flow(self) -> None:
        title = "スマホ（Slack）につなぐ"
        ok, status = call_slack("GET", "/slack/status")
        if not ok:
            ask_dialog(title, str(status), buttons=["閉じる"])
            return
        if status.get("linked"):
            pressed = ask_dialog(title, f"つないであります（{status.get('slack_user_id')}）。\n自己申告は Slack の DM にも届きます。",
                                 buttons=["つなぐのをやめる", "閉じる"])
            if pressed and pressed[0] == "つなぐのをやめる":
                ok, res = call_slack("POST", "/slack/unlink", {})
                ask_dialog(title, "つなぐのをやめました。これからは PC だけで聞きます" if ok else str(res), buttons=["閉じる"])
            return
        pressed = ask_dialog(
            title,
            "自分の Slack のメンバーIDを貼ってください（U から始まる英数字）。\n"
            "Slack で自分のアイコン → プロフィール → ︙ → メンバーIDをコピー で出ます。",
            buttons=["やめる", "つなぐ"], default_answer=status.get("slack_user_id") or "",
        )
        if not pressed or pressed[0] != "つなぐ":
            return
        ok, out = call_slack("POST", "/slack/link", {"slack_user_id": pressed[1].strip()})
        if ok:
            ask_dialog(title, "Slack に「疲れログを、この Slack につなぎますか？」が届きます。\n"
                              "スマホで「つなぐ」を押すと、つながります。", buttons=["閉じる"])
        else:
            ask_dialog("スマホ（Slack）につなげませんでした", str(out), buttons=["閉じる"])

    def toggle_pause(self, _sender) -> None:
        call("POST", "/recording/resume" if not self.recording else "/recording/pause")
        self.refresh(None)

    def toggle_login_item(self, sender) -> None:
        if self._login_item is None:
            return
        on = not bool(sender.state)
        if self._login_item[1](on):
            sender.state = int(on)

    def quit(self, _sender) -> None:
        if self.popover is not None:
            self.popover.close()
        rumps.quit_application()


def main() -> None:
    parser = argparse.ArgumentParser(description="メニューバーの疲労度アイコン")
    parser.add_argument("--level", choices=list(LEVEL_LABELS), help="指定した段階のアイコンをプレビュー表示する")
    parser.add_argument("--demo", action="store_true", help="5段階のアイコンを4秒ごとに順番に切り替えて表示する")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    MenubarApp(mock_level=args.level, demo=args.demo).run()


if __name__ == "__main__":
    main()
