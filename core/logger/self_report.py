"""自己申告のかんたん版（Issue #5）。

ゆめかのバーの画面（#5 の本番）ができるまでの間、Mac にもともとある選択のウィンドウで
「今、どれくらい頭が疲れていますか」を 0〜100（10きざみ）で聞く。
本番は 0〜100 のバー（VAS。数字なし・つまみの初期位置なし・きざまない）。
保存の形は本番と同じ（self_reports の fatigue 0〜100）なので、画面を替えてもデータはそのまま続けて使える。

- 作業中に、だいたい1時間おき（50〜70分の間でランダム）に聞く
- 一時停止中・スリープ中・直近3分に操作がないときは出さずに待ち、操作が戻ってから出す
- 0（まったく疲れていない）〜100（これ以上ないほど疲れている）から選ぶ → answered
- 「キャンセル」か、2分放っておいて自動で閉じた → ignored

試すとき:
    python -m core.main ask                       今すぐ1回聞く
    .env に SELF_REPORT_INTERVAL_MIN=2            記録中に2分おきに聞く（試したら消す）
"""

from __future__ import annotations

import logging
import random
import subprocess
import threading
from typing import Callable

from core import config
from core.storage.db import Database, now_ms

log = logging.getLogger(__name__)

# 選択肢（0〜100 を10きざみ。両端だけ言葉をつける）
QUESTION = "今、どれくらい頭が疲れていますか"
CHOICES = ["0 まったく疲れていない"] + [str(v) for v in range(10, 100, 10)] + ["100 これ以上ないほど疲れている"]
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


def ask_with_dialog(timeout_s: int | None = None) -> int | None:
    """Mac の選択ウィンドウで聞く。選んだ 0〜100 を返す。キャンセル・時間切れは None。"""
    timeout_s = timeout_s or config.SELF_REPORT_TIMEOUT_S
    try:
        out = subprocess.run(
            ["osascript", "-e", _script()],
            capture_output=True, text=True, timeout=timeout_s,
        )
    except subprocess.TimeoutExpired:
        return None          # 時間切れ（subprocess.run が osascript を止める）
    answer = out.stdout.strip()
    if out.returncode != 0 or not answer or answer == "cancel":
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


def ask_and_save(db: Database, ask: Callable[[], int | None] = ask_with_dialog,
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
        ask: Callable[[], int | None] = ask_with_dialog,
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
