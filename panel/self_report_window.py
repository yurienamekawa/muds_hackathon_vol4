"""自己申告のバーを小さいウィンドウで出す（Issue #5）。

core.logger.self_report が、聞く時刻になったら別のプログラムとして起動する（rumps・記録とぶつからないように）。
画面は panel/web/self-report.html（FatigueBar）。API（core.main が動かす）から配信されたものを開く。

    python -m panel.self_report_window          試しに出す（答えた値を表示するだけで、保存はしない）

全画面で作業しているときも、画面（デスクトップ）を切り替えずに、今の画面の右上に重ねて出す。
（「Dock に出ない・前面に呼び出されないアプリ」として開き、全画面の上にも出せる窓にする）

答えたら 1 行の JSON {"fatigue": 64} を出して終わる。閉じた・時間切れなら何も出さずに終わる。
出せなかったとき（pywebview がない、など）は終了コード 2 で終わる → 呼んだ側は Mac の選択ウィンドウで聞き直す。
"""

from __future__ import annotations

import json
import sys
import threading

URL = "http://127.0.0.1:8765/ui/self-report.html?native=1"
SIZE = (380, 200)       # 幅, 高さ
MARGIN = (16, 40)       # 画面の右上からの余白（右, 上）。メニューバーの下あたりに出す


# Mac の値（AppKit）
_ACCESSORY = 1                                   # NSApplicationActivationPolicyAccessory：Dock に出ないアプリ
_JOIN_ALL_SPACES = 1 << 0                        # NSWindowCollectionBehaviorCanJoinAllSpaces：今見ている画面に出る
_FULLSCREEN_AUXILIARY = 1 << 8                   # NSWindowCollectionBehaviorFullScreenAuxiliary：全画面の上にも出せる
_STATUS_LEVEL = 25                               # NSStatusWindowLevel：ほかの窓より手前


def _install_quiet_app() -> None:
    """このプログラムを「Dock に出ない・前に出てこないアプリ」にする（pywebview を読み込む前に呼ぶ）。

    pywebview は窓を出すときに、アプリを普通のアプリにして前面に呼び出す（activateIgnoringOtherApps）。
    すると Mac がこのアプリの画面（デスクトップ）へ切り替えてしまい、全画面の作業から追い出される。
    そこで、Mac のアプリ本体（NSApplication）を「前面に呼び出されても何もしない・いつも Dock に出ない」ものに
    先に入れ替えておく。pywebview はあとから同じアプリ本体を使うので、こちらの決まりが効く。
    """
    try:
        import objc
        from AppKit import NSApplication

        class QuietApplication(NSApplication):
            def activateIgnoringOtherApps_(self, flag):   # 前面に呼び出さない
                pass

            def activate(self):                            # 新しい Mac の呼び出し方も止める
                pass

            def setActivationPolicy_(self, policy):        # いつも「Dock に出ないアプリ」
                return objc.super(QuietApplication, self).setActivationPolicy_(_ACCESSORY)

        QuietApplication.sharedApplication().setActivationPolicy_(_ACCESSORY)
    except Exception as e:   # うまくいかなくてもバーは出す
        print(f"前に出てこない設定ができませんでした: {e}", file=sys.stderr)


def _float_over_fullscreen() -> None:
    """出した窓を、全画面の作業の上にも重ねて出せるようにする（画面は切り替えない）。"""
    try:
        from AppKit import NSApplication

        app = NSApplication.sharedApplication()
        for win in app.windows():
            win.setCollectionBehavior_(win.collectionBehavior() | _JOIN_ALL_SPACES | _FULLSCREEN_AUXILIARY)
            win.setLevel_(_STATUS_LEVEL)
            win.orderFrontRegardless()
    except Exception as e:   # うまくいかなくてもバーは出す
        print(f"全画面の上に出す設定ができませんでした: {e}", file=sys.stderr)


def _on_main_thread(fn) -> None:
    """窓の設定は Mac の決まりで「表の流れ（メインスレッド）」からする。"""
    if threading.current_thread() is threading.main_thread():
        fn()
        return
    try:
        from PyObjCTools import AppHelper

        AppHelper.callAfter(fn)
    except Exception:
        fn()


def _on_shown() -> None:
    _on_main_thread(_float_over_fullscreen)


class _Api:
    """画面の JavaScript から呼ばれる（window.pywebview.api.answer(64)）。"""

    def __init__(self) -> None:
        self.window = None

    def answer(self, fatigue) -> bool:
        value = int(fatigue)
        if not 0 <= value <= 100:
            return False
        print(json.dumps({"fatigue": value}), flush=True)
        # ここ（JavaScript から呼ばれている途中）でそのまま閉じると、Mac では答えを返すのとぶつかって止まる。
        # 答えを返し終わってから、別の流れで閉じる
        if self.window is not None:
            threading.Timer(0.2, self.window.destroy).start()
        return True


def main() -> int:
    if sys.platform == "darwin":
        _install_quiet_app()   # pywebview より先に
    try:
        import webview
    except ImportError:
        return 2

    api = _Api()
    try:
        screens = webview.screens
        w, h = SIZE
        x = y = None
        if screens:
            s = screens[0]
            x = s.width - w - MARGIN[0]
            y = MARGIN[1]
        api.window = webview.create_window(
            "疲れ度合い", URL, width=w, height=h, x=x, y=y,
            resizable=False, on_top=True, js_api=api,
        )
        if hasattr(api.window.events, "before_show"):   # 出す前にも設定しておく（出た瞬間に切り替わらないように）
            api.window.events.before_show += _on_shown
        api.window.events.shown += _on_shown
        webview.start()
    except Exception as e:   # ウィンドウを出せなかった
        print(f"ウィンドウを出せませんでした: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
