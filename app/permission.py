"""「入力監視」が許可されているかだけを確かめる小さな役目（Issue #41）。

Mac は、一度起動したプログラムの中では許可の変化をすぐに反映しないことがあるので、
.app は許可を待つ間、これを別のプログラムとして何度も起動して確かめる（毎回新しく聞くので確実）。
終了コード 0 = 許可されている、1 = まだ。
"""

from __future__ import annotations


def main() -> int:
    from core.logger.input_tap import has_input_monitoring_permission

    return 0 if has_input_monitoring_permission(ask=False) else 1
