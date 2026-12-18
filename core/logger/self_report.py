"""自己申告（Issue #5）。

作業中にだいたい30分おき（24〜36分の間でランダム。12/17 に60分から短くした）に「疲れ度合い」（0〜100）を聞いて self_reports に残す。
- 聞き方：画面の右上に小さいウィンドウで「疲れ度合い」のバーを出す（panel/self_report_window.py、画面は panel/web/self-report.html）
  バーは目盛りなし、両端に 0 と 100、つまみは 0 から、一度動かすまで「答える」を押せない
  ウィンドウが出せないとき（API が動いていない、pywebview がない、など）は、Mac の選択ウィンドウ（10きざみ）で聞き直す
- 一時停止中・スリープ中・直近3分に操作がないときは出さずに待ち、操作が戻ってから出す
- 答えた → answered。閉じた・2分放っておいた → ignored
- .env に Slack の設定があれば、同じときに Slack の DM にもボタンを送る（スマホから答えられる。core/notify/slack.py）
  先に答えたほうを残し、もう片方は閉じる。Slack は PC のウィンドウが閉じたあとも SLACK_TIMEOUT_MIN 分まで受け付ける

試すとき:
    python -m core.main ask                       今すぐ1回聞く（記録や API が動いている状態で）
    .env に SELF_REPORT_INTERVAL_MIN=2            記録中に2分おきに聞く（試したら消す）
"""

from __future__ import annotations

import logging
import random
import subprocess
import threading
import time
from typing import Callable

from core import config
from core.storage.db import Database, now_ms

log = logging.getLogger(__name__)

# 選択肢（0〜100 を10きざみ）
QUESTION = "疲れ度合い（0〜100）"
CHOICES = [str(v) for v in range(0, 101, 10)]
CHECK_INTERVAL_S = 15     # 聞く時刻になったか・操作が戻ったかを確かめる間隔


def _script() -> str:
    items = ", ".join(f'"{c}"' for c in CHOICES)
    return (
        'tell me to activate\n'
        f'set r to choose from list {{{items}}} with title "今の疲れ" '
        f'with prompt "{QUESTION}" '
        'OK button name "答える" cancel button name "キャンセル"\n'
        'if r is false then return "cancel"\n'
        'return item 1 of r'
    )


class WindowUnavailable(Exception):
    """バーのウィンドウを出せなかった（呼んだ側は選択ウィンドウで聞き直す）。"""


def ask_with_bar(timeout_s: int | None = None, cancel: threading.Event | None = None) -> int | None:
    """小さいウィンドウでバーを出して聞く。答えた 0〜100 を返す。閉じた・時間切れ・cancel が立った は None。"""
    import json
    import sys
    import urllib.request

    timeout_s = timeout_s or config.SELF_REPORT_TIMEOUT_S
    # 画面を配信している API が動いていなければ、ウィンドウは出せない
    try:
        urllib.request.urlopen("http://127.0.0.1:8765/ui/self-report.html", timeout=2).close()
    except OSError as e:
        raise WindowUnavailable(f"API につながりません: {e}") from e
    from app.launch import role_cmd

    proc = subprocess.Popen(
        role_cmd("self-report"),          # ふだんは python -m panel.self_report_window、.app のときは .app 自身（#41）
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    # ウィンドウが閉じるのを待たず、答えが届いた時点で受け取る（閉じるのに手間取っても答えが消えない）
    import queue

    lines: queue.Queue = queue.Queue()

    def read_stdout():
        for line in proc.stdout:
            lines.put(line)
        lines.put(None)                      # ウィンドウが終わった

    threading.Thread(target=read_stdout, daemon=True).start()
    deadline = time.monotonic() + timeout_s
    try:
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                return None                  # 時間切れ
            if cancel is not None and cancel.is_set():
                return None                  # スマホで先に答えた
            try:
                line = lines.get(timeout=min(left, 0.5))
            except queue.Empty:
                continue
            if line is None:                 # 答えずにウィンドウが終わった
                if proc.wait() == 2:
                    raise WindowUnavailable((proc.stderr.read() or "").strip() or "ウィンドウを出せませんでした")
                return None
            try:
                value = json.loads(line).get("fatigue")
            except (ValueError, AttributeError):
                continue
            if isinstance(value, int) and 0 <= value <= 100:
                return value
    finally:
        # ウィンドウがまだ残っていれば片付ける
        if proc.poll() is None:
            try:
                proc.wait(timeout=0 if cancel is not None and cancel.is_set() else 2)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
        if proc.stderr:
            proc.stderr.close()


def ask(timeout_s: int | None = None, cancel: threading.Event | None = None) -> int | None:
    """バーのウィンドウで聞く。出せなければ Mac の選択ウィンドウで聞き直す。cancel が立ったら閉じて None。"""
    try:
        return ask_with_bar(timeout_s, cancel=cancel)
    except WindowUnavailable as e:
        log.warning("バーのウィンドウを出せなかったので、選択ウィンドウで聞きます（%s）", e)
        return ask_with_dialog(timeout_s, cancel=cancel)


def ask_anywhere(slack=None, timeout_s: int | None = None,
                 pc_ask: Callable[..., int | None] | None = None) -> int | None:
    """PC のウィンドウと Slack（スマホ）の両方で聞き、先に答えたほうを返す。

    slack：core.notify.slack.SlackAsker。None なら PC だけで聞く（今までどおり）
    Slack の「今は答えない」を押したとき・どちらも答えなかったときは None
    """
    pc_ask = pc_ask or ask
    if slack is None:
        return pc_ask(timeout_s)
    try:
        prompt = slack.post_prompt()
    except Exception as e:
        if getattr(e, "quiet", False):          # Slack につないでいない、など
            log.debug("Slack には送りません: %s", e)
        else:
            log.warning("Slack に送れなかったので、PC だけで聞きます（%s）", e)
        return pc_ask(timeout_s)

    cancel = threading.Event()

    def on_pc():
        try:
            value = pc_ask(timeout_s, cancel=cancel)
        except Exception:
            log.exception("PC のウィンドウでエラー（Slack の答えは待ち続けます）")
            return
        if value is not None:
            prompt.answer(value, "pc")

    pc_thread = threading.Thread(target=on_pc, name="self-report-pc", daemon=True)
    pc_thread.start()
    # PC のウィンドウは2分で閉じるが、スマホは SLACK_TIMEOUT_MIN 分まで待つ
    wait_s = max(timeout_s or config.SELF_REPORT_TIMEOUT_S, config.SLACK_TIMEOUT_MIN * 60)
    prompt.wait(wait_s)
    cancel.set()                      # スマホで答えたら、PC のウィンドウを閉じる
    pc_thread.join(timeout=5)
    slack.finish(prompt)
    if prompt.source in ("slack", "pc"):
        log.info("自己申告：%s で答えました", "スマホ（Slack）" if prompt.source == "slack" else "PC")
        return prompt.fatigue
    return None


def ask_with_dialog(timeout_s: int | None = None, cancel: threading.Event | None = None) -> int | None:
    """Mac の選択ウィンドウで聞く（バーを出せないときの予備）。選んだ 0〜100 を返す。キャンセル・時間切れは None。"""
    timeout_s = timeout_s or config.SELF_REPORT_TIMEOUT_S
    proc = subprocess.Popen(
        ["osascript", "-e", _script()],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            stdout, _ = proc.communicate(timeout=0.5)
            break
        except subprocess.TimeoutExpired:
            if time.monotonic() >= deadline or (cancel is not None and cancel.is_set()):
                proc.kill()          # 時間切れ・スマホで先に答えた
                proc.communicate()
                return None
    answer = (stdout or "").strip()
    if proc.returncode != 0 or not answer or answer == "cancel":
        return None
    try:
        fatigue = int(answer.split()[0])
    except ValueError:
        log.warning("自己申告の答えが読めませんでした: %r", answer)
        return None
    return fatigue if 0 <= fatigue <= 100 else None


def system_idle_seconds() -> float:
    """Mac 全体で、最後にキーやマウスを触ってからの秒数。"""
    import Quartz

    return Quartz.CGEventSourceSecondsSinceLastEventType(
        Quartz.kCGEventSourceStateCombinedSessionState, Quartz.kCGAnyInputEventType
    )


def next_wait_ms(rng: random.Random | None = None) -> int:
    """次に聞くまでの時間。間隔 ± ばらつき（間隔が短いときは、ばらつきも小さくする）。"""
    rng = rng or random
    interval = config.SELF_REPORT_INTERVAL_MIN
    jitter = min(config.SELF_REPORT_JITTER_MIN, interval * 0.2)
    return int(max(0.5, interval + rng.uniform(-jitter, jitter)) * 60_000)


def ask_and_save(db: Database, ask: Callable[[], int | None] = ask,
                 clock: Callable[[], int] = now_ms) -> dict:
    """聞いて、self_reports に保存する。保存した内容を返す。"""
    prompt_ms = clock()
    fatigue = ask()
    if fatigue is None:
        rid = db.add_ignored_report(prompt_ms=prompt_ms)
        log.info("自己申告：反応なし（ignored）")
        return {"id": rid, "response": "ignored", "fatigue": None}
    rid = db.add_answered_report(prompt_ms=prompt_ms, fatigue=fatigue, answer_ms=clock())
    log.info("自己申告：%d", fatigue)
    return {"id": rid, "response": "answered", "fatigue": fatigue}


class SelfReportPrompter:
    """記録しているあいだ、別のスレッドで定期的に聞く。

    is_active：記録中か（一時停止・スリープでない）。recorder.active を渡す
    """

    def __init__(
        self,
        db: Database,
        is_active: Callable[[], bool],
        ask: Callable[[], int | None] = ask,
        idle_seconds: Callable[[], float] = system_idle_seconds,
        clock: Callable[[], int] = now_ms,
        rng: random.Random | None = None,
    ) -> None:
        self.db = db
        self.is_active = is_active
        self.ask = ask
        self.idle_seconds = idle_seconds
        self.clock = clock
        self.rng = rng or random.Random()
        self.next_ms = clock() + next_wait_ms(self.rng)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def ready(self) -> bool:
        """今聞いてよいか：時刻になっていて、記録中で、直近に操作がある。"""
        if self.clock() < self.next_ms:
            return False
        if not self.is_active():
            return False
        try:
            return self.idle_seconds() < config.SELF_REPORT_IDLE_S
        except Exception:
            log.exception("操作のない時間が取れませんでした")
            return False

    def tick(self) -> dict | None:
        """聞く時刻なら聞いて保存し、次の時刻を決める。聞かなければ None。"""
        if not self.ready():
            return None
        saved = ask_and_save(self.db, self.ask, self.clock)
        self.next_ms = self.clock() + next_wait_ms(self.rng)
        return saved

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="self-report", daemon=True)
        self._thread.start()
        log.info("自己申告：だいたい %.0f 分おきに聞きます", config.SELF_REPORT_INTERVAL_MIN)

    def _loop(self) -> None:
        while not self._stop.wait(CHECK_INTERVAL_S):
            try:
                self.tick()
            except Exception:
                log.exception("自己申告でエラー（次の回にもう一度）")

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
