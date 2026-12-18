""".app を開いたときに動くところ（Issue #41）。

1. 2つ目の起動なら何もせず終わる
2. 初めて開いたとき：何を取るか・何に使うかを出して同意してもらう。データを送るか送らないかを選んでもらう
   12/19：.app の最初の画面から「体験モードで見る」は外した（体験はブラウザのサイトで見てもらう。#54）。
   体験モード（#53）は python app_main.py --trial でだけ開ける（デモ用）。「記録を始める…」から、同意 → 許可 → 記録に進める
3. 「入力監視」が許可されていなければ、設定画面を開いて案内して終わる（オンにしたら開き直してもらう）
4. 記録・API（core）を別のプログラムとして起動する。落ちたら3回まで起動し直す
5. このプログラムでメニューバーを出す。メニューバーの「終了」で記録も止める

python で試すとき（.app にしなくても同じ流れを試せる）:
    python app_main.py
"""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
import time
from pathlib import Path

from core import config
from core import single_instance
from app.launch import role_cmd

log = logging.getLogger("app.launcher")

TITLE = config.APP_NAME
LOG_DIR = config.DATA_DIR / "logs"
CORE_RESTARTS = 3                         # 記録が落ちたときに起動し直す回数
LAUNCH_AGENT_LABEL = "jp.muds.fatigue-log"
LAUNCH_AGENT_PATH = Path.home() / "Library" / "LaunchAgents" / f"{LAUNCH_AGENT_LABEL}.plist"
# 「入力監視」の設定画面を開くアドレス。macOS 13 からはシステム設定の新しい書き方（macOS 26 で確認）。古い Mac は前の書き方
INPUT_MONITORING_URL = "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Privacy_ListenEvent"
INPUT_MONITORING_URL_OLD = "x-apple.systempreferences:com.apple.preference.security?Privacy_ListenEvent"


def input_monitoring_url() -> str:
    """この Mac で「入力監視」の設定画面を開くアドレス。"""
    import platform

    try:
        major = int((platform.mac_ver()[0] or "0").split(".")[0])
    except ValueError:
        major = 0
    return INPUT_MONITORING_URL if major >= 13 else INPUT_MONITORING_URL_OLD
PERMISSION_WAIT_S = 10 * 60               # 設定画面を開いてから、オンにされるのを待つ時間
PERMISSION_POLL_S = 2

CONSENT_TEXT = (
    "fatigue-log は、キーボードとマウスの使い方から、今の疲れ具合を推定するアプリです。\n\n"
    "記録するもの：キーを押した・離した時刻と種類（文字／削除／Enter など）、"
    "マウスのクリック・スクロール・位置、使っているアプリの名前、スリープの時間、疲れ度合いの答え\n\n"
    "記録しないもの：打った文字、画面、サイト、ファイルの中身\n\n"
    "記録はこの Mac の中に保存します。メニューバーの「一時停止」でいつでも止められます。"
)
START = "同意して始める"
TRIAL = "体験モードで見る"
SYNC_TEXT = (
    "研究への協力として、記録をチーム（Supabase）に送りますか？\n\n"
    "送るのは名前やメールアドレスのない番号つきの記録だけで、研究が終わったら消します。\n"
    "送らなくても、アプリの機能はすべて使えます（あとから変えるときはチームに相談してください）。"
)
PERMISSION_TEXT = (
    "記録には「入力監視」の許可が必要です。\n\n"
    "「設定を開く」を押して、一覧の fatigue-log をオンにしてください。"
    "オンにすると、自動で記録が始まります。\n"
    "（「終了して再度開く」と出たら、それを押しても大丈夫です）"
)
PERMISSION_TIMEOUT_TEXT = (
    "「入力監視」がオンになりませんでした。\n\n"
    "システム設定 → プライバシーとセキュリティ → 入力監視 で fatigue-log をオンにしてから、"
    "もう一度 fatigue-log を開いてください。\n"
    "一覧にあるのにオンにしても始まらないときは、一覧から fatigue-log を「−」で消して、開き直してください。"
)


# ----------------------------------------------------------------------
# Mac のダイアログ（osascript）
# ----------------------------------------------------------------------
def _q(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def dialog(text: str, buttons: list[str], default: str, cancel: str | None = None) -> str | None:
    """ボタンつきのダイアログを出して、押されたボタンの名前を返す。やめた・出せなかったら None。"""
    script = (
        f"display dialog {_q(text)} with title {_q(TITLE)} "
        f"buttons {{{', '.join(_q(b) for b in buttons)}}} default button {_q(default)}"
        + (f" cancel button {_q(cancel)}" if cancel else "")
        + " with icon note"
    )
    try:
        out = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        return None
    # 出力は「button returned:同意して始める」
    return out.stdout.strip().split("button returned:", 1)[-1].strip() or None


# ----------------------------------------------------------------------
# 1. 初めて開いたときの同意
# ----------------------------------------------------------------------
def ensure_consent(allow_trial: bool = False) -> str | None:
    """同意済みなら "start"。初めてなら聞く。
    allow_trial なら「体験モードで見る」も出し、選ばれたら "trial"（何も保存しない。次に開いたときもまた選べる）。
    やめたら None。"""
    settings = config.load_settings()
    if settings.get("consent_ms"):
        return "start"
    buttons = ["やめる", TRIAL, START] if allow_trial else ["やめる", START]
    choice = dialog(CONSENT_TEXT, buttons, START, cancel="やめる")
    if allow_trial and choice == TRIAL:
        return "trial"
    if choice != START:
        return None
    sync = dialog(SYNC_TEXT, ["送らない", "送る"], "送る") == "送る"
    config.save_settings({"consent_ms": int(time.time() * 1000), "sync": sync})
    set_login_item(True)          # 次から Mac を起動したら自動で始まるようにする（メニューで外せる）
    return "start"


# ----------------------------------------------------------------------
# 2. 入力監視の許可
# ----------------------------------------------------------------------
def permission_granted() -> bool:
    """入力監視が許可されたか。毎回新しいプログラムで確かめる（このプログラムの中だと変化が見えないことがある）。"""
    try:
        return subprocess.run(role_cmd("check-permission"), timeout=30,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def wait_for_permission(timeout_s: float = PERMISSION_WAIT_S, poll_s: float = PERMISSION_POLL_S,
                        sleep=time.sleep, clock=time.monotonic) -> bool:
    """オンにされるまで待つ。オンになったら True、時間切れなら False。"""
    end = clock() + timeout_s
    while clock() < end:
        if permission_granted():
            return True
        sleep(poll_s)
    return False


def ensure_permission() -> bool:
    """「入力監視」が許可されていれば True。なければ一覧に追加して設定画面を案内し、オンにされるまで待つ。"""
    from core.logger.input_tap import has_input_monitoring_permission

    if has_input_monitoring_permission(ask=True):       # ask=True で、一覧に fatigue-log が出る
        return True
    if dialog(PERMISSION_TEXT, ["あとで", "設定を開く"], "設定を開く") != "設定を開く":
        return False
    subprocess.run(["open", input_monitoring_url()], check=False)
    log.info("入力監視がオンになるのを待っています（最大 %d 分）", PERMISSION_WAIT_S // 60)
    if wait_for_permission():
        log.info("入力監視がオンになりました。記録を始めます")
        return True
    dialog(PERMISSION_TIMEOUT_TEXT, ["OK"], "OK")
    return False


# ----------------------------------------------------------------------
# 3. Mac を起動したら自動で開く（ログイン時に起動）
# ----------------------------------------------------------------------
def app_bundle_path() -> Path | None:
    """.app のフォルダ（…/fatigue-log.app）。.app でないときは None。"""
    if not config.FROZEN:
        return None
    for p in Path(sys.executable).resolve().parents:
        if p.suffix == ".app":
            return p
    return None


def login_item_enabled() -> bool:
    return LAUNCH_AGENT_PATH.exists()


def set_login_item(on: bool) -> bool:
    """ログイン時に .app を開く設定（~/Library/LaunchAgents）をつける／外す。.app でないときは何もしない。"""
    import plistlib

    bundle = app_bundle_path()
    if bundle is None:
        return False
    if on:
        LAUNCH_AGENT_PATH.parent.mkdir(parents=True, exist_ok=True)
        LAUNCH_AGENT_PATH.write_bytes(plistlib.dumps({
            "Label": LAUNCH_AGENT_LABEL,
            "ProgramArguments": ["/usr/bin/open", "-a", str(bundle)],
            "RunAtLoad": True,
        }))
    else:
        LAUNCH_AGENT_PATH.unlink(missing_ok=True)
    return True


# ----------------------------------------------------------------------
# 4. 記録（core）を別のプログラムとして動かす
# ----------------------------------------------------------------------
class CoreProcess:
    """記録・API を別のプログラムとして起動し、落ちたら起動し直す。ログは logs/core.log。"""

    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None
        self._stopping = False
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="core-process", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        for attempt in range(CORE_RESTARTS + 1):
            with open(LOG_DIR / "core.log", "a", encoding="utf-8") as logf:
                self.proc = subprocess.Popen(role_cmd("core", "run"), stdout=logf, stderr=subprocess.STDOUT)
                code = self.proc.wait()
            if self._stopping or code == 0:
                return
            log.warning("記録が止まりました（終了コード %s）。%s", code,
                        "起動し直します" if attempt < CORE_RESTARTS else "あきらめます")
            time.sleep(3)

    def stop(self) -> None:
        self._stopping = True
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.proc.kill()


# ----------------------------------------------------------------------
def run(trial: bool = False) -> int:
    """trial：同意の画面を出さずに体験モードで開く（python app_main.py --trial）。"""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S",
        handlers=[logging.FileHandler(LOG_DIR / "app.log", encoding="utf-8"), logging.StreamHandler()],
    )
    if sys.platform != "darwin":
        log.error("Mac でだけ動きます")
        return 1
    if not single_instance.acquire("app"):
        log.info("もう開いています")
        return 0
    choice = "trial" if trial else ensure_consent()   # 12/19：最初の画面に体験モードのボタンは出さない
    if choice is None:
        log.info("同意されなかったので終わります")
        return 0

    core = CoreProcess()

    def start_recording() -> bool:
        """体験モードのメニューの「記録を始める…」。同意 → 許可 → 記録。始められたら True。"""
        if ensure_consent() != "start" or not ensure_permission():
            return False
        core.start()
        return True

    if choice == "start" and not ensure_permission():
        log.info("入力監視が許可されていないので終わります（オンにしてから開き直す）")
        return 0
    trial = choice == "trial"
    if trial:
        log.info("体験モードで開きます（許可なし・記録なし）")
    else:
        core.start()
    try:
        from menubar.app import MenubarApp

        MenubarApp(app_mode=True, login_item=(login_item_enabled, set_login_item),
                   trial=trial, start_recording=start_recording if trial else None).run()
    finally:
        core.stop()
    return 0
