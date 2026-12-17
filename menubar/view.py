"""メニューバーに何を出すかを決める部分（Issue #13）。rumps に依存しないので、ここだけでテストできる。

API の /status の結果 → アイコンの画像・アイコンの横の文字・メニューの説明の行。

アイコンの画像（#14）は menubar/icons/ に置く。ファイル名：
    <level>.png / <level>_2.png（calm, slightly_tired, tired, very_tired, exhausted）   段階ごと（2コマでアニメーション）
    pending.png    判定保留（打鍵が少ない）
    learning.png   普段を覚えている（基準がまだない）
    paused.png     一時停止中
    offline.png    本体が動いていない
画像がまだないときは、文字（記号）で出す。段階の数が変わっても（4→5）、画像を足すだけでよい。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from core import config

ICON_DIR = config.ROOT_DIR / "menubar" / "icons"     # .app のときは .app の中（#41）

# 段階の日本語（画面の言葉。段階を変えたらここも足す）
LEVEL_LABELS = {
    "calm": "元気",
    "slightly_tired": "少し疲れ",
    "tired": "疲れ",
    "very_tired": "かなり疲れ",
    "exhausted": "限界",
}
# 2コマの切り替え間隔（秒）。疲れるほどゆっくりにする
FRAME_INTERVALS = {
    "calm": 0.36,
    "slightly_tired": 0.5,
    "tired": 0.9,
    "very_tired": 0.7,
    "exhausted": 1.6,
}
# 画像がないときの記号。段階の順番で、だんだん減る電池のように見せる
FALLBACK_MARKS = ["●●●●", "●●●○", "●●○○", "●○○○", "○○○○"]
STATE_MARKS = {"pending": "…", "learning": "◌", "paused": "⏸", "offline": "×"}


def _icon(name: str) -> str | None:
    p = ICON_DIR / f"{name}.png"
    return str(p) if p.exists() else None


def _frames(name: str) -> list[str]:
    """アイコンのコマ一覧を返す（<name>.png と、あれば <name>_2.png）。"""
    first = _icon(name)
    if first is None:
        return []
    second = _icon(f"{name}_2")
    return [first, second] if second is not None else [first]


def _mark_for_level(level: str) -> str:
    # 段階の順番は #11 の対応表（config.SUGGEST_BY_LEVEL）。まだなければ LEVEL_LABELS の順
    levels = list(getattr(config, "SUGGEST_BY_LEVEL", LEVEL_LABELS))
    if level not in levels:
        return "?"
    i = levels.index(level)
    # 段階の数に合わせて、記号の列から均等に選ぶ
    j = round(i * (len(FALLBACK_MARKS) - 1) / max(1, len(levels) - 1))
    return FALLBACK_MARKS[j]


def _fmt_score(score) -> str:
    if score is None:
        return ""
    return f"{score:.1f}" if isinstance(score, float) and not score.is_integer() else str(int(score))


def _learning_line(learning: dict | None) -> str:
    """基準ができるまでの目安（/status の learning）を1行に。わからなければ前と同じ言葉。"""
    if not learning or learning.get("eta_ms") is None:
        return "1〜2日使うとスコアが出ます"
    eta = datetime.fromtimestamp(learning["eta_ms"] / 1000)
    when = eta.strftime("%H:%M") if eta.date() == datetime.now().date() else eta.strftime("%m/%d %H:%M")
    left = max(0, int(learning.get("minutes_needed", 0)) - int(learning.get("minutes", 0)))
    return f"{when}ごろからスコアが出ます" + (f"（あと{left}分ぶん打つと）" if left else "")


def render(status: dict | None) -> dict:
    """/status の結果から、メニューバーの表示を決める。status が None なら本体が動いていない。

    返すもの：
      state     offline／paused／learning／pending／score
      icon      画像のパス（なければ None）
      frames    アニメーション用コマのパス一覧（なければ []）
      interval  コマの切り替え間隔（秒。動かないときは 0.0）
      title     アイコンの横に出す文字（画像がないときは記号＋数字）
      lines     メニューの一番上に出す説明（押せない行）
      recording 記録中か（一時停止のメニューの文字に使う）
    """
    if status is None:
        state, lines, recording = "offline", ["本体が動いていません", "python -m core.main で起動してください"], False
    elif not status.get("recording", True):
        state, lines, recording = "paused", ["記録を一時停止しています"], False
    elif not status.get("baseline_ready"):
        state, lines, recording = "learning", ["普段のあなたを覚えています", _learning_line(status.get("learning"))], True
    elif status.get("level") is None or (status.get("pending") and not status.get("held")):
        state, lines, recording = "pending", ["打鍵が少ないので判定を保留しています"], True
    else:
        # 判定保留でも、前回の段階（held=last）や起動した直後の元気（held=start）があればそれを出す
        state, recording = "score", True
        level = status["level"]
        label = LEVEL_LABELS.get(level, level)
        score = status.get("score")
        lines = [f"今の疲れ：{label}" + (f"（{_fmt_score(score)}）" if score is not None else "")]
        if status.get("reason"):
            lines.append(status["reason"])

    if state == "score":
        level = status["level"]
        frames = _frames(level)
        icon = frames[0] if frames else None
        interval = FRAME_INTERVALS.get(level, 0.0) if len(frames) > 1 else 0.0
        mark = _mark_for_level(level)
        number = _fmt_score(status.get("score"))
        title = "" if icon else f"{mark} {number}".strip()
    else:
        frames = _frames(state)
        icon = frames[0] if frames else None
        interval = 0.0
        title = "" if icon else STATE_MARKS[state]
    return {
        "state": state,
        "icon": icon,
        "frames": frames,
        "interval": interval,
        "title": title,
        "lines": lines,
        "recording": recording,
    }
