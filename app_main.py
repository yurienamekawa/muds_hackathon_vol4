"""fatigue-log.app の入り口（Issue #41）。PyInstaller はこのファイルから .app を作る。

    python app_main.py                     .app を開いたときと同じ流れ（同意 → 許可 → 記録 → メニューバー）
    python app_main.py --trial             同意の画面を出さずに体験モード（#53）で開く（試すとき・見せるとき）
    python app_main.py --role core run     記録・API だけ（.app の中で、別のプログラムとして起動される）
    python app_main.py --role self-report  自己申告のバーの窓だけ

役目の一覧は app/launch.py の ROLES。
"""

from __future__ import annotations

import multiprocessing
import sys


def main() -> int:
    # Finder から開いたとき、古い Mac は -psn_… という引数をつけることがあるので外す
    args = [a for a in sys.argv[1:] if not a.startswith("-psn_")]
    if args[:1] == ["--role"] and len(args) >= 2:
        from app.launch import run_role

        return run_role(args[1], args[2:])
    from app.launcher import run

    return run(trial="--trial" in args)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
