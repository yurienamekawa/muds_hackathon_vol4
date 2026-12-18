"""体験版のサイト（site/）が使う、5段階ぶんのパネルの中身を site/data/levels.json に書き出す。

.app の体験モード（menubar/app.py の trial_panel_now）と同じ関数で作るので、
段階ごとのスコア・理由・提案・課題の言葉は .app と同じになる。サイトでは、これに仮の予定（ゼミ）を足す。
時刻は「今 = 0」からのミリ秒で書く（サイトで開いた時刻を足して使う）。

言葉（core/config.py や menubar/app.py）を変えたら、もう一度動かす：
    python -m scripts.make_site_levels
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site" / "data" / "levels.json"

# 仮の予定（ゼミ）。審査員はカレンダーをつながないので、サイトでは仮の予定を見せる
DEMO_EVENT = {"id": "web-1", "title": "ゼミ", "start_ms": 40 * 60_000, "end_ms": 130 * 60_000}


def build() -> list[dict]:
    sys.path.insert(0, str(ROOT))
    # menubar.app は Mac の rumps を読み込むので、Mac 以外（Netlify など）でも動くように、なければ代わりを入れる
    try:
        import rumps  # noqa: F401
    except ImportError:
        sys.modules["rumps"] = mock.MagicMock()
    from core.analysis import suggest
    from menubar import app

    levels = []
    for i, (level, _) in enumerate(app.DEMO_SCORES):
        now = app.trial_panel_now(app.demo_status(i, trial=True), now=0)
        now["suggestion"]["next_event"] = suggest.pick_next_event(level, [DEMO_EVENT], 0)
        levels.append(now)
    return levels


def text() -> str:
    return json.dumps(build(), ensure_ascii=False, indent=1) + "\n"


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text(), encoding="utf-8")
    print(f"{OUT.relative_to(ROOT)} に書き出しました")
