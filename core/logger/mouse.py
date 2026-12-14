"""マウスの記録。移動（50ミリ秒おき）、クリック、スクロール。

- 移動：前に残した時刻から 50 ミリ秒以上たった最初の移動だけを残す（座標と時刻）
- クリック：押したときに1行（left / right / middle。それ以外のボタンは残さない）
- スクロール：50 ミリ秒ごとに量を合計して1行。トラックパッドの慣性で動いた分は残さない

このファイルは Mac 以外でも読み込める（テストのため）。実際にマウスを受け取るのは input_tap.py。
"""

from __future__ import annotations

import threading

from core import config


class MouseTracker:
    def __init__(self, move_sink, click_sink, scroll_sink,
                 move_interval_ms: int = config.MOUSE_MOVE_INTERVAL_MS,
                 scroll_bin_ms: int = config.SCROLL_BIN_MS) -> None:
        self._move_sink = move_sink      # (ts_ms, x, y)
        self._click_sink = click_sink    # (ts_ms, button)
        self._scroll_sink = scroll_sink  # (ts_ms, dx, dy)
        self._move_interval_ms = move_interval_ms
        self._scroll_bin_ms = scroll_bin_ms
        self._last_move_ms: int | None = None
        self._scroll: list[int] | None = None   # [始まりの時刻, dx の合計, dy の合計]
        self._lock = threading.Lock()

    def move(self, x: float, y: float, ts_ms: int) -> None:
        with self._lock:
            if self._last_move_ms is not None and ts_ms - self._last_move_ms < self._move_interval_ms:
                return
            self._last_move_ms = ts_ms
        self._move_sink((ts_ms, int(round(x)), int(round(y))))

    def click(self, button: str, ts_ms: int) -> None:
        if button in ("left", "right", "middle"):
            self._click_sink((ts_ms, button))

    def scroll(self, dx: int, dy: int, ts_ms: int) -> None:
        if dx == 0 and dy == 0:
            return
        out = None
        with self._lock:
            if self._scroll is not None and ts_ms - self._scroll[0] >= self._scroll_bin_ms:
                out = tuple(self._scroll)
                self._scroll = None
            if self._scroll is None:
                self._scroll = [ts_ms, 0, 0]
            self._scroll[1] += int(dx)
            self._scroll[2] += int(dy)
        if out is not None and (out[1] or out[2]):
            self._scroll_sink(out)

    def flush(self, now_ms: int | None = None) -> None:
        """たまっているスクロールを書き出す。now_ms を渡すと、まだ 50 ミリ秒たっていない分は残す。"""
        out = None
        with self._lock:
            if self._scroll is not None and (now_ms is None or now_ms - self._scroll[0] >= self._scroll_bin_ms):
                out = tuple(self._scroll)
                self._scroll = None
        if out is not None and (out[1] or out[2]):
            self._scroll_sink(out)

    def reset(self) -> None:
        """一時停止やスリープのとき。たまっている分を書き出して、間引きの基準を戻す。"""
        self.flush()
        with self._lock:
            self._last_move_ms = None
