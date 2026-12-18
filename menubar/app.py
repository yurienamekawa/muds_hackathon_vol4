"""メニューバーのアイコン（Issue #13）。rumps で出し、API（core.main が動かす）からスコアをもらって更新する。

rumps と pywebview は同じプログラムだとぶつかるので、本体・パネルとは別のプログラムとして動かす。

起動（先に python -m core.main で記録と API を動かしておく）:
    python -m menubar.app

- 左クリック：アイコンの真下にパネル（panel/web の画面）が吹き出し（ポップオーバー）で出る。外を押すと閉じる
- 右クリック：メニュー
- 体験モード（#53）：.app で「体験モードで見る」を選んだとき。記録せず、仮のデータで5段階の子とパネルを見せる。
  メニューの「記録を始める…」で同意 → 許可 → 記録に切り替わる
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
import time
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
STARTING_GRACE_S = 300         # .app を開いてから、記録の本体がまだ答えなくてもバツを出さない時間（秒）
TRIAL_SWITCH_S = 8.0          # 体験モードの子の切り替え（ゆっくりめ。審査員がメニューを見ている間に変わりすぎない）
TRIAL_LINE = "体験モード中（記録していません）"
START_TITLE = "記録を始める…"
PANEL_SIZE = (360, 502)       # パネルの大きさ（幅, 高さ）。12/18：スクロールせず、上と下の余白がそろう高さに（Mac の画面で合わせた）
DEMO_PANEL_SIZE = (360, 522)  # デモ・体験モード：上に「体験モード：仮のデータです」の帯がある分だけ高く
ICON_SIZE = (24, 24)          # メニューバーのアイコンの大きさ（pt）
PANEL_WEB_DIR = config.ROOT_DIR / "panel" / "web"
DEMO_SCORES = (
    ("calm", 10.0),
    ("slightly_tired", 30.0),
    ("tired", 52.4),
    ("very_tired", 72.0),
    ("exhausted", 90.0),
)


def demo_status(idx: int, trial: bool = False) -> dict:
    """デモ・体験モードで出す /status の代わり。idx 番目の段階（5段階を順番に回す）。"""
    level, score = DEMO_SCORES[idx % len(DEMO_SCORES)]
    return {
        "score": score, "level": level, "reason": TRIAL_LINE if trial else "デモ表示中（--demo）",
        "pending": False, "baseline_ready": True, "recording": True,
    }


# 体験モードのパネルに出す「今の疲れの理由」（仮）。メニューバーの子の段階に合わせる
TRIAL_REASONS = {
    "calm": "普段どおりのリズムで打てています",
    "slightly_tired": "普段より手が止まることが少し多め",
    "tired": "普段より打ち間違いが多め",
    "very_tired": "普段より打ち間違いが多く、リズムも乱れています",
    "exhausted": "打ち間違い・リズムの乱れ・手が止まる回数が、どれも普段よりかなり多め",
}


def trial_panel_now(status: dict, now: int | None = None) -> dict:
    """体験モードのパネル用（/demo/now）。メニューバーの子と同じ段階の、スコア・理由・提案を返す。

    提案は本物と同じ関数（core.analysis.suggest）で作るので、段階ごとの言葉も本物と同じになる。
    課題は仮のもの（〆切まで5時間のレポート）。予定（カレンダー）は出さない。"""
    from core.analysis import suggest

    now = now if now is not None else now_ms()
    level = status["level"]
    kind = config.SUGGEST_BY_LEVEL[level]
    assignments = [{"id": "trial-1", "title": "レポート第3回（回帰分析）", "course": "統計学Ⅱ",
                    "due_ms": now + 5 * 3_600_000, "link": "https://classroom.google.com/", "submitted": False}]
    card = {
        "id": 1, "level": level, "shown_ms": now, "tried": False,
        **{k: v for k, v in suggest._card(kind).items()},
        "assignment": suggest.pick_assignment(level, assignments, now),
        # 予定（カレンダー）は出さない。審査員・友達はカレンダーをつなげない（テストユーザーに入っていない）ので、
        # 体験モードで見せると「自分ではできないこと」になってしまう。つなげられる課題（クラスルーム）だけ見せる
        "next_event": None,
    }
    return {"level": level, "score": status["score"], "reason": TRIAL_REASONS.get(level), "suggestion": card}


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


class _DemoHandler(_QuietStaticHandler):
    """panel/web を配る。体験モードでは /demo/now で、メニューバーの子と同じ段階を返す。"""

    now_fn = None      # 今の段階を返す関数（DemoPanelServer が入れる）

    def do_GET(self) -> None:
        if self.path.split("?")[0] == "/demo/now" and self.now_fn is not None:
            body = json.dumps(trial_panel_now(self.now_fn()), ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()


class DemoPanelServer:
    """デモのポップオーバー用に、モックUIをローカル配信する。
    now_fn（今の /status の代わりを返す関数）があれば、パネルもメニューバーの子と同じ段階を出す（体験モード #53）。"""

    def __init__(self, trial: bool = False, now_fn=None) -> None:
        self.trial = trial
        handler_cls = type("DemoHandler", (_DemoHandler,), {"now_fn": staticmethod(now_fn) if now_fn else None})
        handler = partial(handler_cls, directory=str(PANEL_WEB_DIR))
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, name="demo-panel", daemon=True)
        self._thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_port}/?mock=1" + ("&trial=1" if self.trial else "")

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)


class Popover:
    """アイコンの真下に出す吹き出し。中に panel/web を表示する。"""

    def __init__(self, button, demo: bool = False, trial: bool = False, now_fn=None) -> None:
        from AppKit import NSPopover, NSViewController
        from Foundation import NSMakeRect
        from WebKit import WKWebView, WKWebViewConfiguration, WKWebsiteDataStore

        self.button = button
        self.demo_server = DemoPanelServer(trial=trial, now_fn=now_fn) if demo else None
        w, h = DEMO_PANEL_SIZE if demo else PANEL_SIZE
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

    def use_live(self) -> None:
        """体験モードから記録に切り替えたとき：次からは本物のパネル（API の /ui/）を出す。"""
        if self.popover.isShown():
            self.popover.performClose_(None)
        self.close()
        self.demo_server = None
        from Foundation import NSMakeRect

        w, h = PANEL_SIZE                     # 帯がなくなるので、本物の大きさにする
        self.web.setFrame_(NSMakeRect(0, 0, w, h))
        self.popover.setContentSize_((w, h))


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
                 app_mode: bool = False, login_item=None, trial: bool = False, start_recording=None) -> None:
        """app_mode：.app から開いたとき（#41）。「終了」で記録も止まる。
        login_item：(今オンか, オン／オフにする) の関数の組。あれば「ログイン時に起動」をメニューに出す。
        trial：体験モード（#53）。記録せず仮のデータを出す。start_recording（同意 → 許可 → 記録。始めたら True）が
        あれば「記録を始める…」をメニューに出す。"""
        super().__init__("fatigue-log", title="…", quit_button=None)
        self.app_mode = app_mode
        self.trial = trial
        self._login_item = login_item
        self._start_recording = start_recording
        self._starting: threading.Thread | None = None
        self._start_ok = False
        self._start_timer = rumps.Timer(self._check_started, 1.0)
        self.info = [rumps.MenuItem(""), rumps.MenuItem("")]
        self.open_item = rumps.MenuItem("パネルを開く", callback=self.open_panel)
        self.report_item = rumps.MenuItem("今の疲れを申告", callback=self.self_report)
        self.pause_item = rumps.MenuItem("一時停止", callback=self.toggle_pause)
        self.quit_item = rumps.MenuItem("終了（記録も止める）" if app_mode and not trial else "終了", callback=self.quit)
        self._quit_key = self.quit_item.title          # rumps のメニューは最初の名前で探す
        # スマホ（Slack）から自己申告に答える（docs/slack.md）。メンバーIDを入れて、Slack に届いた「つなぐ」を押す
        #   体験モードでは記録もログインもしないので、ほかの記録のメニューと一緒に、記録を始めてから出す
        self.slack_item = rumps.MenuItem("スマホ（Slack）につなぐ…", callback=self.slack_link)
        self.google_items: dict[str, GoogleMenu] = {}   # 記録のメニュー（_extra_items）で作る（#62）
        self.start_item = None
        if trial and start_recording is not None:
            self.start_item = rumps.MenuItem(START_TITLE, callback=self.start_recording)
        # 体験モードでは、記録に関係するメニュー（ログイン時に起動・Google）は記録を始めてから出す
        extra = [] if trial else self._extra_items()
        self.menu = [*self.info, None, self.open_item, self.report_item, self.pause_item,
                     *([self.start_item] if self.start_item else []), *extra, None, self.quit_item]
        self.recording = True
        self._launched = time.monotonic()
        self.popover: Popover | None = None
        self._ns_menu = None
        self._template = False
        self._image_cache: dict[str, object] = {}
        self._frames: list[str] = []
        self._frame_idx = 0
        self._frame_interval = 0.0
        self._mock_level = mock_level
        self._demo = demo or trial
        self._demo_idx = 0
        self._anim_timer = rumps.Timer(self._next_frame, 1.0)
        self.timer = rumps.Timer(self.refresh, TRIAL_SWITCH_S if trial else DEMO_SWITCH_S if demo else REFRESH_S)
        self.timer.start()
        # アイコンの準備は起動したあとにしかできないので、少しあとで1回だけ行う
        self._setup_timer = rumps.Timer(self._setup_click, 0.2)
        self._setup_timer.start()
        self.refresh(None)

    def _extra_items(self) -> list:
        """記録しているときだけ出すメニュー（スマホ（Slack）につなぐ・ログイン時に起動・Google のログイン）。"""
        login_item = self._login_item
        extra = [self.slack_item]
        if login_item is not None:
            self.login_menu_item = rumps.MenuItem("ログイン時に起動", callback=self.toggle_login_item)
            self.login_menu_item.state = int(bool(login_item[0]()))
            extra.append(self.login_menu_item)
        # Google のログイン（クラスルーム #36・カレンダー #37）。.app ではターミナルから login できないので、メニューから行う。
        # どのアカウントでつないでいるかを見られるように、ターミナルから動かすときも出す（credentials.json があれば。#62）
        # クラスルームは大学のアカウント、カレンダーは自分のアカウント、のように別々につなげる（#62）。
        # 「クラスルーム：○○@xxx.ac.jp」の下に「ログイン／アカウントを変える」「ログアウト」を出す
        self.google_items = {}
        if classroom.can_login():
            self.google_items["classroom"] = GoogleMenu("classroom", classroom, "クラスルーム",
                                                         "10分ほどで、クラスルームの課題が提案に出るようになります")
        if schedule.can_login():
            self.google_items["calendar"] = GoogleMenu("calendar", schedule, "Google カレンダー",
                                                        "10分ほどで、予定が提案と明日の予測に出るようになります")
        extra.extend(m.item for m in self.google_items.values())
        return extra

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
            self.popover = Popover(button, demo=self._demo, trial=self.trial,
                                   now_fn=lambda: self._fetch_status(False))   # パネルも今の子と同じ段階にする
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
            return demo_status(self._demo_idx, trial=self.trial)
        if self._mock_level is not None:
            score = dict(DEMO_SCORES).get(self._mock_level, 50.0)
            return {
                "score": score, "level": self._mock_level, "reason": f"プレビュー表示（--level {self._mock_level}）",
                "pending": False, "baseline_ready": True, "recording": True,
            }
        status = call("GET", "/status")
        if status is None and self.app_mode and time.monotonic() - self._launched < STARTING_GRACE_S:
            # .app を開いた直後：記録の本体が立ち上がるまで（数十秒〜数分）、バツではなく立ってる子を出す（12/19）
            return {"score": None, "level": config.START_LEVEL, "reason": "記録を始めています…",
                    "pending": True, "held": "start", "baseline_ready": True, "recording": True}
        return status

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
        if self.trial:
            self.pause_item.set_callback(None)      # 体験モードは記録していないので、一時停止はない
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
            if self.trial:
                notify("体験モードなので保存していません", "「記録を始める…」を選ぶと、答えも保存されるようになります")
                return
            res = call("POST", "/self-report", {
                "prompt_ms": prompt_ms, "response": "answered", "fatigue": fatigue, "answer_ms": now_ms(),
            })
            if res is None:
                notify("申告を保存できませんでした",
                       "記録が動いていません。アプリを開き直してください" if self.app_mode
                       else "本体（python -m core.main）が新しいコードで動いているか確かめてください")

        threading.Thread(target=ask, daemon=True).start()   # ウィンドウを出している間もメニューバーを止めない

    # ------------------------------------------------------------------
    # 体験モード → 記録（#53）
    # ------------------------------------------------------------------
    def start_recording(self, sender) -> None:
        if self._start_recording is None or (self._starting is not None and self._starting.is_alive()):
            return

        def run():
            try:
                self._start_ok = bool(self._start_recording())
            except Exception:
                log.exception("記録を始められませんでした")
                self._start_ok = False

        self._start_ok = False
        sender.title = "記録の準備中…（出てきた画面を見てください）"
        self._starting = threading.Thread(target=run, daemon=True)   # ダイアログ・許可を待つ間もメニューバーを止めない
        self._starting.start()
        self._start_timer.start()

    def _check_started(self, _sender) -> None:
        """記録を始める手続きが終わったか（1秒ごと、メニューバーの中で見る）。終わったら切り替える。"""
        if self._starting is None or self._starting.is_alive():
            return
        self._start_timer.stop()
        self._starting = None
        if not self._start_ok:
            if self.start_item is not None:
                self.start_item.title = START_TITLE
            return
        self.switch_to_recording()

    def switch_to_recording(self) -> None:
        """体験モードをやめて、本物の記録の表示にする。"""
        self.trial = False
        self._demo = False
        self._demo_idx = 0
        if self.popover is not None:
            self.popover.use_live()
        # 「記録を始める…」のあった場所に、ログイン時に起動・Google のメニューを入れる
        # （rumps のメニューは最初の名前で探すので、「準備中…」に変えてあっても START_TITLE で探す）
        anchor = START_TITLE if self.start_item is not None else self._quit_key
        for item in self._extra_items():
            self.menu.insert_before(anchor, item)
        if self.start_item is not None:
            del self.menu[START_TITLE]
            self.start_item = None
        if self.app_mode:
            self.quit_item.title = "終了（記録も止める）"
        self.timer.stop()
        self.timer.interval = REFRESH_S
        self.timer.start()
        self.refresh(None)
        notify("記録を始めました", "1〜2日使うと、あなたの普段と比べたスコアが出ます")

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
