"""キーの記録。押して離した1回を1行にして key_presses に書く。文字そのものは保存しない。

- Mac の「仮想キーコード」（キーボード上の位置の番号）だけから種類を決める。
  キーコードを文字に変換する処理は一度も通らないので、何の文字を打ったかはどこにも残らない
- キーコードは「押したキーと離したキーを組み合わせる」ためにだけ使い、
  組み合わせて1行にしたら捨てる（保存しない）
- 押しっぱなしの繰り返し（オートリピート）は、最初の1回だけを記録する
- パスワードの入力欄などでは、Mac の仕組み（セキュア入力）でキーそのものが届かない

このファイルは Mac 以外でも読み込める（テストのため）。実際にキーを受け取るのは input_tap.py。
"""

from __future__ import annotations

import threading

# --- Mac の仮想キーコード（Carbon の kVK_*）-------------------------------
KC_RETURN = 36
KC_TAB = 48
KC_SPACE = 49
KC_BACKSPACE = 51         # Mac の「delete」キー（左を消す）
KC_ESCAPE = 53
KC_FORWARD_DELETE = 117   # fn+delete（右を消す）
KC_KEYPAD_ENTER = 76
KC_ARROWS = {123, 124, 125, 126}
KC_EISU = 102             # JIS キーボードの「英数」
KC_KANA = 104             # JIS キーボードの「かな」

# 修飾キー：キーコード → (種類, そのキーが押されているときに立つフラグ)
# フラグは左右を区別できる「デバイスごとのフラグ」（IOKit の NX_DEVICE*KEYMASK）
MODIFIERS = {
    55: ("cmd", 0x00000008),      # 左 Command
    54: ("cmd", 0x00000010),      # 右 Command
    56: ("shift", 0x00000002),    # 左 Shift
    60: ("shift", 0x00000004),    # 右 Shift
    58: ("option", 0x00000020),   # 左 Option
    61: ("option", 0x00000040),   # 右 Option
    59: ("control", 0x00000001),  # 左 Control
    62: ("control", 0x00002000),  # 右 Control
    63: ("other", 0x00800000),    # fn（kCGEventFlagMaskSecondaryFn）
}
KC_CAPS_LOCK = 57

# 文字を入れるキー：英数字・記号（0〜50 のうち Enter, Tab, Space 以外）、JIS の ¥ _ 、 テンキー
_CHAR_KEYCODES = (
    set(range(0, 51)) - {KC_RETURN, KC_TAB, KC_SPACE}
) | {93, 94, 95} | {65, 67, 69, 71, 75, 78, 81, 82, 83, 84, 85, 86, 87, 88, 89, 91, 92}


def classify(keycode: int) -> str:
    """キーコードを key_detail（schema.sql の CHECK の値）に分ける。"""
    if keycode in _CHAR_KEYCODES:
        return "char"
    if keycode == KC_BACKSPACE:
        return "backspace"
    if keycode == KC_FORWARD_DELETE:
        return "delete"
    if keycode in (KC_RETURN, KC_KEYPAD_ENTER):
        return "enter"
    if keycode == KC_SPACE:
        return "space"
    if keycode in KC_ARROWS:
        return "arrow"
    if keycode == KC_TAB:
        return "tab"
    if keycode == KC_ESCAPE:
        return "esc"
    if keycode == KC_EISU:
        return "eisu"
    if keycode == KC_KANA:
        return "kana"
    if keycode in MODIFIERS:
        return MODIFIERS[keycode][0]
    return "other"   # F1〜F12、Home/End、PageUp/Down、CapsLock など


class KeyTracker:
    """押した時刻を覚えておき、離したときに (down_ms, up_ms, key_detail) を1行にする。

    sink は行を受け取る関数（Recorder がためて、まとめて SQLite に書く）。
    """

    def __init__(self, sink) -> None:
        self._sink = sink
        self._down: dict[int, tuple[int, str]] = {}   # キーコード → (押した時刻, 種類)。離したら消す
        self._lock = threading.Lock()

    def press(self, keycode: int, ts_ms: int) -> None:
        with self._lock:
            if keycode in self._down:   # 押しっぱなしの繰り返しは無視
                return
            self._down[keycode] = (ts_ms, classify(keycode))

    def release(self, keycode: int, ts_ms: int) -> None:
        with self._lock:
            item = self._down.pop(keycode, None)
        if item is None:                # 記録を始める前や一時停止中に押したキー
            return
        down_ms, detail = item
        self._sink((down_ms, max(ts_ms, down_ms), detail))

    def flags_changed(self, keycode: int, flags: int, ts_ms: int) -> None:
        """修飾キー（Command など）は「押した／離した」ではなく、フラグの変化で届く。"""
        if keycode == KC_CAPS_LOCK:     # CapsLock は切り替えのたびに1回だけ届くので、押して離した扱い
            self._sink((ts_ms, ts_ms, "other"))
            return
        mod = MODIFIERS.get(keycode)
        if mod is None:
            return
        if flags & mod[1]:
            self.press(keycode, ts_ms)
        else:
            self.release(keycode, ts_ms)

    def abort_all(self) -> None:
        """スリープや一時停止の前に呼ぶ。押したまま離していないキーは up_ms を空にして残す。"""
        with self._lock:
            pending = list(self._down.values())
            self._down.clear()
        for down_ms, detail in pending:
            self._sink((down_ms, None, detail))
