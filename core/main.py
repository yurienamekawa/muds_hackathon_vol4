"""本体を起動する入り口。記録、Supabase への送信、API（http://127.0.0.1:8765）を一緒に動かす（メニューバーは別のプログラム）。

使い方（リポジトリのいちばん上のフォルダで、仮想環境に入ってから）:
    python -m core.main            記録を始める（Ctrl+C で終わる）
    python -m core.main pause      一時停止する（記録中の本体が1秒以内に止まる）
    python -m core.main resume     再開する
    python -m core.main status     テーブルごとの行数と、最後に記録した時刻、まだ Supabase に送っていない行数を見る
    python -m core.main sync       まだ送っていない分を、今すぐ Supabase に送る
    python -m core.main ask        自己申告を今すぐ1回聞く（試すとき。Slack の設定があればスマホにも届く）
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
    from core.sync.auth import AuthError, resolve_user_id

    try:
        user_id = resolve_user_id()
    except AuthError as e:
        sys.exit(str(e))
    if config.KEYBOARD not in ("builtin", "external"):
        sys.exit(f"KEYBOARD は builtin か external にしてください（今: {config.KEYBOARD!r}）")
    return Database(user_id=user_id, path=config.DB_PATH)


def run() -> None:
    if sys.platform != "darwin":
        sys.exit("記録は Mac でだけ動きます")

    from PyObjCTools import AppHelper

    from core.logger.app_switch import AppSwitchWatcher
    from core.logger.input_tap import InputTap, has_input_monitoring_permission
    from core.logger.recorder import Recorder
    from core.logger.self_report import SelfReportPrompter
    from core.logger.session import SleepWatcher
    from core.api.server import ApiServer
    from core.sync.supabase_sync import Syncer
    from core import single_instance

    # 2つ同時に動くと、同じキーが2回記録され、2つ目の API は起動できない（8765 番が使われている）
    if not single_instance.acquire("core"):
        pid = single_instance.holder_pid("core")
        sys.exit(
            f"記録はもう動いています（番号 {pid or '?'}）。2つ同時には動かせません。\n"
            f"止めてから起動し直すとき: pkill -f core.main（止まるまで数秒待ってから起動）"
        )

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
    syncer = Syncer(db)
    api = ApiServer(db)
    from core.logger.self_report import ask_anywhere
    from core.notify import slack as slack_notify

    slack = slack_notify.from_config()        # .env に Slack の設定があれば、スマホにも聞く（docs/slack.md）
    prompter = SelfReportPrompter(db, is_active=lambda: recorder.active, ask=lambda: ask_anywhere(slack))

    try:
        tap.start()
    except PermissionError as e:
        sys.exit(str(e))
    recorder.start()
    apps.start()
    sleep.start()
    syncer.start()
    api.start()
    prompter.start()
    log.info("記録中です。DB: %s  一時停止: python -m core.main pause  終了: Ctrl+C", config.DB_PATH)

    signal.signal(signal.SIGTERM, lambda *_: AppHelper.stopEventLoop())
    try:
        AppHelper.runConsoleEventLoop(installInterrupt=True)
    finally:
        api.stop()
        prompter.stop()
        if slack is not None:
            slack.stop()
        syncer.stop()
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
    from core.sync.supabase_sync import unsynced_counts
    print("まだ Supabase に送っていない行:")
    for table, n in unsynced_counts(db).items():
        print(f"  {table:14s} {n:>9,d} 行")
    db.close()


def sync() -> None:
    from core.sync.supabase_sync import Syncer

    db = _open_db()
    print(f"ID: {db.user_id}")
    sent = Syncer(db).run_once()
    db.close()
    if sent is None:
        sys.exit("送れませんでした（上のメッセージを見てください）")
    print("送った行: " + ", ".join(f"{t} {n}" for t, n in sent.items()))


def ask() -> None:
    if sys.platform != "darwin":
        sys.exit("自己申告のウィンドウは Mac でだけ出せます")
    from core.logger.self_report import ask_and_save, ask_anywhere
    from core.notify import slack as slack_notify

    db = _open_db()
    slack = slack_notify.from_config()
    saved = ask_and_save(db, ask=lambda: ask_anywhere(slack))
    db.close()
    if slack is not None:
        slack.stop()
    print(f"保存しました: {saved}")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    # Supabase との通信1回ごとのログは多すぎるので出さない（失敗は core.sync が出す）
    for name in ("httpx", "httpcore", "hpack"):
        logging.getLogger(name).setLevel(logging.WARNING)
    parser = argparse.ArgumentParser(description="疲労推定の記録")
    parser.add_argument("command", nargs="?", default="run", choices=["run", "pause", "resume", "status", "sync", "ask"])
    args = parser.parse_args()
    {"run": run, "pause": pause, "resume": resume, "status": status, "sync": sync, "ask": ask}[args.command]()


if __name__ == "__main__":
    main()
