"""自己申告のバーを小さいウィンドウで出す（Issue #5）。

core.logger.self_report が、聞く時刻になったら別のプログラムとして起動する（rumps・記録とぶつからないように）。
画面は panel/web/self-report.html（FatigueBar）。API（core.main が動かす）から配信されたものを開く。

    python -m panel.self_report_window          試しに出す（答えた値を表示するだけで、保存はしない）

答えたら 1 行の JSON {"fatigue": 64} を出して終わる。閉じた・時間切れなら何も出さずに終わる。
出せなかったとき（pywebview がない、など）は終了コード 2 で終わる → 呼んだ側は Mac の選択ウィンドウで聞き直す。
"""

from __future__ import annotations

import json
import sys
import threading

URL = "http://127.0.0.1:8765/ui/self-report.html?native=1"
SIZE = (530, 275)       # 幅, 高さ
MARGIN = (16, 40)       # 画面の右上からの余白（右, 上）。メニューバーの下あたりに出す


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
        webview.start()
    except Exception as e:   # ウィンドウを出せなかった
        print(f"ウィンドウを出せませんでした: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
