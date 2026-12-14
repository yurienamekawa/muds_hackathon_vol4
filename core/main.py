"""本体を起動する入り口。今は記録だけ（送信・API・メニューバーはあとで足す）。

使い方（リポジトリのいちばん上のフォルダで、仮想環境に入ってから）:
    python -m core.main            記録を始める（Ctrl+C で終わる）
    python -m core.main pause      一時停止する（記録中の本体が1秒以内に止まる）
    python -m core.main resume     再開する
    python -m core.main status     テーブルごとの行数と、最後に記録した時刻を見る
"""

from __future__ import annotations

import argparse
import logging
import signal
import sys
from datetime import datetime

from core import config
from core.storage.db import TIME_COLUMNS, Database, now_ms

log = logging.getLogger("core.main")


def _open_db() -> Database:
    if not config.USER_ID:
        sys.exit("USER_ID が空です。.env.example をコピーして .env を作り、USER_ID を入れてください")
    if config.KEYBOARD not in ("builtin", "external"):
        sys.exit(f"KEYBOARD は builtin か external にしてください（今: {config.KEYBOARD!r}）")
    return Database(user_id=config.USER_ID, path=config.DB_PATH)


def run() -> None:
    if sys.platform != "darwin":
        sys.exit("記録は Mac でだけ動きます")

    from PyObjCTools import AppHelper

    from core.logger.app_switch import AppSwitchWatcher
    from core.logger.input_tap import InputTap, has_input_monitoring_permission
    from core.logger.recorder import Recorder
    from core.logger.session import SleepWatcher

    if not has_input_monitoring_permission(ask=True):
        sys.exit(
            "「入力監視」が許可されていません。\n"
            "システム設定 → プライバシーとセキュリティ → 入力監視 で、"
            "このコマンドを動かしているアプリ（ターミナル、iTerm、VS Code など）をオンにして、\n"
            "そのアプリを一度終了してから、もう一度このコマンドを実行してください。"
        )

    db = _open_db()
    recorder = Recorder(db, keyboard=config.KEYBOARD)
    tap = InputTap(recorder)
    apps = AppSwitchWatcher(recorder)
    sleep = SleepWatcher(recorder)

    try:
        tap.start()
    except PermissionError as e:
        sys.exit(str(e))
    recorder.start()
    apps.start()
    sleep.start()
    log.info("記録中です。DB: %s  一時停止: python -m core.main pause  終了: Ctrl+C", config.DB_PATH)

    signal.signal(signal.SIGTERM, lambda *_: AppHelper.stopEventLoop())
    try:
        AppHelper.runConsoleEventLoop(installInterrupt=True)
    finally:
        sleep.stop()
        apps.stop()
        tap.stop()
        recorder.stop()
        db.close()
        log.info("終了しました")


def pause() -> None:
    config.PAUSE_FLAG_PATH.parent.mkdir(parents=True, exist_ok=True)
    config.PAUSE_FLAG_PATH.touch()
    print("一時停止しました（再開: python -m core.main resume）")


def resume() -> None:
    config.PAUSE_FLAG_PATH.unlink(missing_ok=True)
    print("再開しました")


def status() -> None:
    db = _open_db()

    def fmt(ms):
        return datetime.fromtimestamp(ms / 1000).strftime("%m/%d %H:%M:%S") if ms else "-"

    print(f"DB: {config.DB_PATH}")
    print(f"一時停止: {'中' if config.PAUSE_FLAG_PATH.exists() else 'していない'}")
    for table, col in TIME_COLUMNS.items():
        latest = db.recent(table, 1)
        print(f"  {table:14s} {db.count(table):>9,d} 行   最後: {fmt(latest[0][col] if latest else None)}")
    print(f"今: {fmt(now_ms())}")
    db.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    parser = argparse.ArgumentParser(description="疲労推定の記録")
    parser.add_argument("command", nargs="?", default="run", choices=["run", "pause", "resume", "status"])
    args = parser.parse_args()
    {"run": run, "pause": pause, "resume": resume, "status": status}[args.command]()


if __name__ == "__main__":
    main()
