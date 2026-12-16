"""別のプログラムとして動かす部品（記録・メニューバー・自己申告のバー）の起動の仕方（Issue #41）。

ふだん（python で動かすとき）は `python -m <モジュール>` で起動する。
.app のときは中に python がないので、.app 自身を `--role <名前>` をつけて起動し直す（app_main.py が受け取る）。

    from app.launch import role_cmd
    subprocess.Popen(role_cmd("self-report"))
"""

from __future__ import annotations

import sys

from core import config

# 役目の名前 → (モジュール, 呼ぶ関数)
ROLES: dict[str, tuple[str, str]] = {
    "core": ("core.main", "main"),                            # 記録・API・送信
    "menubar": ("menubar.app", "main"),                       # メニューバーだけ
    "self-report": ("panel.self_report_window", "main"),      # 自己申告のバーの小さい窓
    "check-permission": ("app.permission", "main"),           # 入力監視が許可されたか（許可を待つ間に使う）
}


def role_cmd(role: str, *args: str) -> list[str]:
    """その役目を別のプログラムとして起動するコマンド。"""
    module, _ = ROLES[role]
    if config.FROZEN:
        return [sys.executable, "--role", role, *args]
    return [sys.executable, "-m", module, *args]


def run_role(role: str, args: list[str]) -> int:
    """`--role` で起動されたときに、その役目の main を呼ぶ。終了コードを返す。"""
    import importlib

    module, func = ROLES[role]
    sys.argv = [f"{config.APP_NAME} {role}", *args]       # argparse がそのまま使えるように
    result = getattr(importlib.import_module(module), func)()
    return result if isinstance(result, int) else 0
