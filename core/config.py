"""設定（ファイルの場所、記録の間隔など）。.env から読み込む。

.env の例は .env.example を見る。記録に使うのは次の値。
  USER_ID   自分の Supabase ユーザーの UID
            （USER_ID・メール・パスワードが全部空なら、初回の起動で匿名サインインして自動で決まり、data/supabase_session.json に残る）
  SUPABASE_URL / SUPABASE_ANON_KEY   送り先の Supabase（Project Settings → API）
  SUPABASE_EMAIL / SUPABASE_PASSWORD Supabase に送るときのログイン（USER_ID のユーザー）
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

# Supabase（送り先）。鍵は .env にだけ書く。service_role の鍵は絶対に入れない
SUPABASE_URL: str = os.getenv("SUPABASE_URL", "").strip()
SUPABASE_ANON_KEY: str = os.getenv("SUPABASE_ANON_KEY", "").strip()
SUPABASE_EMAIL: str = os.getenv("SUPABASE_EMAIL", "").strip()
SUPABASE_PASSWORD: str = os.getenv("SUPABASE_PASSWORD", "")
# 匿名サインインのログイン情報（自分のIDと、ログインし直すための鍵）。GitHub に上げない data/ に置く
SUPABASE_SESSION_PATH: Path = DATA_DIR / "supabase_session.json"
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
LONG_PAUSE_MS = 5000          # アプリ用：これ以上あいたキー間隔は「長い停止」。キー間隔の計算からは外す
                              # 検証用の iki_mean_ms は論文と同じく「これより長い」間隔を外す
MIN_KEYS_PER_WINDOW = 100     # 窓の中の打鍵がこれより少なければ「判定保留」

# Supabase への送信
SYNC_INTERVAL_S = 300         # 送る間隔（秒）。記録中は、起動直後とこの間隔ごとに送る
SYNC_BATCH_SIZE = 1000        # 1回に送る行数（テーブルごと）

# 自己申告のかんたん版（Issue #5）。間隔は .env の SELF_REPORT_INTERVAL_MIN で変えられる（試すときは 2 などにする）
SELF_REPORT_INTERVAL_MIN = float(os.getenv("SELF_REPORT_INTERVAL_MIN", "60"))   # 聞く間隔（分）
SELF_REPORT_JITTER_MIN = float(os.getenv("SELF_REPORT_JITTER_MIN", "10"))       # ±この分だけばらつかせる（50〜70分）
SELF_REPORT_IDLE_S = 180      # 直近この秒数に操作がなければ「使っていない」とみなし、出さずに待つ
SELF_REPORT_TIMEOUT_S = 120   # 反応がなければこの秒数で自動で閉じ、ignored として残す

# 提案（Issue #11）。チームで調整してよい
# 疲れの段階は5つ（12/14 チームで決定）。元気な順に並べる（メニューバーの記号もこの順）
# 段階の数を変えるときは、SUGGEST_BY_LEVEL に段階を、SUGGEST_TEXT に種類を足すだけでよい
SUGGEST_BY_LEVEL = {          # 疲れの段階 → 提案の種類
    "fresh": "deep",               # 元気 → 深く考える
    "calm": "think",               # ふつう → 考える・まとめる
    "slightly_tired": "hands_on",  # 少し疲れ → 手を動かす
    "tired": "tidy",               # 疲れ → 片付ける
    "exhausted": "rest",           # 限界 → 休む
}
SUGGEST_TEXT = {              # 画面に出す言葉と例
    "deep": {"title": "深く考える作業", "detail": "頭がいちばん冴えている今は、難しいことや新しいことに向いています",
             "examples": ["レポートの構成を考える", "難しい問題を解く", "新しいことを学ぶ"]},
    "think": {"title": "考える・まとめる作業", "detail": "落ち着いて考えられる状態です。書く・まとめる作業がはかどります",
              "examples": ["考察を書く", "資料の文章をまとめる", "調べたことを整理する"]},
    "hands_on": {"title": "手を動かす作業", "detail": "決まった手順で進められる作業がはかどる状態です",
                 "examples": ["図やグラフを作る", "コードを書き写す・直す", "資料の見た目を整える"]},
    "tidy": {"title": "片付ける作業", "detail": "疲れが出ています。軽い作業で区切りをつけましょう",
             "examples": ["メールやチャットの返信", "ファイルの整理", "明日やることを書き出す"]},
    "rest": {"title": "休む", "detail": "かなり疲れています。少し画面から離れましょう",
             "examples": ["5分目を閉じる", "水を飲む", "少し歩く"]},
}
SUGGEST_HOLD_MIN = 10         # 一度出した提案は、この分数は変えない（「休む」に変わるときだけはすぐ変える）

# 普段の基準（ベースライン）の計算（Issue #9）
BASELINE_MIN_DAYS = 1         # 最初の記録からこの日数たつまでは基準を作らない（最初の1〜2日）
BASELINE_MIN_MINUTES = 120    # 判定保留でない分がこれより少なければ基準を作らない
BASELINE_WINDOW_DAYS = 7      # 基準を作るときに見る日数（直近7日）
BASELINE_UPDATE_MIN = 60      # 記録中に基準を作り直す間隔（分）。API の1分ごとの計算の中で呼ぶ
