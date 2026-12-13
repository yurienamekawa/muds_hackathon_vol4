"""Mac のキーとマウスの操作を受け取る（Quartz の CGEventTap、読み取り専用）。

- 「見るだけ」のモード（ListenOnly）なので、操作を止めたり書き換えたりはしない
- キーはキーコードだけを読み、文字への変換はしない（keyboard.py を参照）
- 動かすには「入力監視」の許可が必要（README を参照）
- 自分専用のスレッドで CFRunLoop を回し、届いた操作を Recorder に渡すだけにする
"""

from __future__ import annotations

import logging
import threading

from core.storage.db import now_ms

log = logging.getLogger(__name__)

# CGEventType の値（Quartz の定数と同じ）
KEY_DOWN, KEY_UP, FLAGS_CHANGED = 10, 11, 12
MOUSE_MOVED, LEFT_DRAGGED, RIGHT_DRAGGED, OTHER_DRAGGED = 5, 6, 7, 27
LEFT_DOWN, RIGHT_DOWN, OTHER_DOWN = 1, 3, 25
SCROLL_WHEEL = 22
TAP_DISABLED_BY_TIMEOUT, TAP_DISABLED_BY_USER_INPUT = 0xFFFFFFFE, 0xFFFFFFFF

_EVENT_TYPES = (KEY_DOWN, KEY_UP, FLAGS_CHANGED, MOUSE_MOVED, LEFT_DRAGGED, RIGHT_DRAGGED,
                OTHER_DRAGGED, LEFT_DOWN, RIGHT_DOWN, OTHER_DOWN, SCROLL_WHEEL)

# CGEventField の値
F_KEYCODE = 9                 # kCGKeyboardEventKeycode
F_AUTOREPEAT = 8              # kCGKeyboardEventAutorepeat
F_BUTTON_NUMBER = 3           # kCGMouseEventButtonNumber
F_SCROLL_POINT_Y = 96         # kCGScrollWheelEventPointDeltaAxis1（縦）
F_SCROLL_POINT_X = 97         # kCGScrollWheelEventPointDeltaAxis2（横）
F_SCROLL_MOMENTUM = 123       # kCGScrollWheelEventMomentumPhase（慣性で動いている間は 0 以外）


def has_input_monitoring_permission(ask: bool = True) -> bool:
    """「入力監視」が許可されているか。ask=True なら、許可されていないときに Mac の確認を出す。"""
    import Quartz

    preflight = getattr(Quartz, "CGPreflightListenEventAccess", None)
    if preflight is None:
        return True   # 古い pyobjc では確かめられないので、CGEventTapCreate の結果で判断する
    if preflight():
        return True
    if ask and hasattr(Quartz, "CGRequestListenEventAccess"):
        Quartz.CGRequestListenEventAccess()
    return False


class InputTap:
    def __init__(self, recorder) -> None:
        self._rec = recorder
        self._tap = None
        self._loop = None
        self._ready = threading.Event()
        self._error: str | None = None
        self._thread = threading.Thread(target=self._run, name="input-tap", daemon=True)

    def start(self) -> None:
        self._thread.start()
        self._ready.wait(timeout=10)
        if self._error:
            raise PermissionError(self._error)

    def stop(self) -> None:
        import Quartz

        if self._tap is not None:
            Quartz.CGEventTapEnable(self._tap, False)
        if self._loop is not None:
            Quartz.CFRunLoopStop(self._loop)

    # ------------------------------------------------------------------
    def _run(self) -> None:
        import Quartz

        mask = 0
        for t in _EVENT_TYPES:
            mask |= 1 << t        # CGEventMaskBit と同じ
        self._tap = Quartz.CGEventTapCreate(
            Quartz.kCGSessionEventTap,
            Quartz.kCGHeadInsertEventTap,
            Quartz.kCGEventTapOptionListenOnly,
            mask,
            self._callback,
            None,
        )
        if self._tap is None:
            self._error = (
                "キーとマウスを受け取れませんでした。"
                "システム設定 → プライバシーとセキュリティ → 入力監視 で、"
                "このコマンドを動かしているアプリ（ターミナルなど）をオンにして、そのアプリを再起動してください。"
            )
            self._ready.set()
            return
        source = Quartz.CFMachPortCreateRunLoopSource(None, self._tap, 0)
        self._loop = Quartz.CFRunLoopGetCurrent()
        Quartz.CFRunLoopAddSource(self._loop, source, Quartz.kCFRunLoopCommonModes)
        Quartz.CGEventTapEnable(self._tap, True)
        self._ready.set()
        Quartz.CFRunLoopRun()

    def _callback(self, proxy, etype, event, refcon):
        try:
            self._handle(etype, event)
        except Exception:  # 記録の失敗で操作を止めない
            log.exception("操作の受け取りでエラー")
        return event

    def _handle(self, etype, event) -> None:
        import Quartz

        if etype in (TAP_DISABLED_BY_TIMEOUT, TAP_DISABLED_BY_USER_INPUT):
            # Mac が止めたときは、すぐに入れ直す
            log.warning("イベントの受け取りが止められたので再開します（type=%s）", etype)
            Quartz.CGEventTapEnable(self._tap, True)
            return

        ts = now_ms()
        get = Quartz.CGEventGetIntegerValueField

        if etype == KEY_DOWN:
            if get(event, F_AUTOREPEAT):
                return
            self._rec.on_key_down(get(event, F_KEYCODE), ts)
        elif etype == KEY_UP:
            self._rec.on_key_up(get(event, F_KEYCODE), ts)
        elif etype == FLAGS_CHANGED:
            self._rec.on_flags_changed(get(event, F_KEYCODE), int(Quartz.CGEventGetFlags(event)), ts)
        elif etype in (MOUSE_MOVED, LEFT_DRAGGED, RIGHT_DRAGGED, OTHER_DRAGGED):
            p = Quartz.CGEventGetLocation(event)
            self._rec.on_mouse_move(p.x, p.y, ts)
        elif etype == LEFT_DOWN:
            self._rec.on_click("left", ts)
        elif etype == RIGHT_DOWN:
            self._rec.on_click("right", ts)
        elif etype == OTHER_DOWN:
            if get(event, F_BUTTON_NUMBER) == 2:
                self._rec.on_click("middle", ts)
        elif etype == SCROLL_WHEEL:
            if get(event, F_SCROLL_MOMENTUM):   # 指を離したあとの慣性は、操作ではないので残さない
                return
            self._rec.on_scroll(get(event, F_SCROLL_POINT_X), get(event, F_SCROLL_POINT_Y), ts)
