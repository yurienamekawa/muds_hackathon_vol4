"""設定（ファイルの場所、記録の間隔など）。.env から読み込む。

.env の例は .env.example を見る。記録に使うのは次の値。
  USER_ID   匿名ID（Supabase の UID）。必須
  KEYBOARD  builtin（内蔵）か external（外付け）
  DB_PATH   SQLite のファイル。空なら data/fatigue.db
            ダミーデータで画面を作るときは DB_PATH=data/dummy.db、USER_ID=dummy にする
"""

from __future__ import annotations

import os
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # python-dotenv が入っていなくても動くようにする
    load_dotenv = None

ROOT_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT_DIR / "data"

if load_dotenv is not None:
    load_dotenv(ROOT_DIR / ".env")


def _path(value: str | None, default: Path) -> Path:
    if not value:
        return default
    p = Path(value).expanduser()
    return p if p.is_absolute() else ROOT_DIR / p


USER_ID: str = os.getenv("USER_ID", "").strip()
KEYBOARD: str = os.getenv("KEYBOARD", "builtin").strip() or "builtin"
DB_PATH: Path = _path(os.getenv("DB_PATH"), DATA_DIR / "fatigue.db")

# 一時停止の印のファイル。このファイルがある間は記録しない（python -m core.main pause / resume）
PAUSE_FLAG_PATH: Path = DATA_DIR / "PAUSED"

# 記録の間隔
MOUSE_MOVE_INTERVAL_MS = 50   # マウスの移動は50ミリ秒おきに間引く
SCROLL_BIN_MS = 50            # スクロールは50ミリ秒ごとに合計して1行にする
FLUSH_INTERVAL_S = 1.0        # メモリにためた記録を SQLite に書く間隔
PAUSE_CHECK_INTERVAL_S = 1.0  # 一時停止の印を確かめる間隔
APP_OFF_MIN_MS = 1000         # 前回の最後の記録からこれ以上あいていたら app_off として残す

# 1分ごとの特徴の計算（Issue #8）
FEATURE_WINDOW_MIN = 15       # 窓の長さ（分）。1分ごとに「直近この分数」を見る
LONG_PAUSE_MS = 5000          # これより長くあいたキー間隔は「長い停止」。キー間隔の計算からは外す（de Jong 2020 と同じ）
MIN_KEYS_PER_WINDOW = 100     # 窓の中の打鍵がこれより少なければ「判定保留」

# 普段の基準（ベースライン）の計算（Issue #9）
BASELINE_MIN_DAYS = 1         # 最初の記録からこの日数たつまでは基準を作らない（最初の1〜2日）
BASELINE_MIN_MINUTES = 120    # 判定保留でない分がこれより少なければ基準を作らない
BASELINE_WINDOW_DAYS = 7      # 基準を作るときに見る日数（直近7日）
