"""その人の普段の値（ベースライン）の計算（Issue #9）。

features_1min（#8）の6つの指標ごとに、本人の「中央値」と「MAD（中央絶対偏差）」を計算して
baseline テーブルに保存する。#10 のスコアは「(今の値 − 中央値) ÷ MAD」で普段からのズレを見る。

ルール
  ・判定保留（pending = 1）の分は使わない。値が空（NULL）の分も、その指標では使わない
  ・最初の記録から1日たち、判定保留でない分が120分以上たまったら、はじめて基準を作る
    （それまでは作らない → get_baseline は None を返す）
  ・作るときは、いちばん新しい分から直近7日分だけを使う
    （記録が7日に満たないうちは、それまでの全部を使う）
  ・作り直すたびに、本人×指標の行を上書きする
  ・1日、120分、7日は core/config.py で変えられる

使い方:
    from core.analysis.baseline import update_baseline, get_baseline
    update_baseline(user_id)     # 計算して保存する（データが足りなければ何もせず None）
    get_baseline(user_id)        # 保存した基準を読む（まだなければ None）
      → {"delete_rate": {"median": 0.08, "mad": 0.02, "n_minutes": 900, "created_ms": ...}, ...}

まとめて計算して baseline に保存する（.env の USER_ID と DB_PATH を使う）:
    python -m core.analysis.baseline
ダミーデータで試す:
    DB_PATH=data/dummy.db USER_ID=dummy python -m core.analysis.baseline
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

import numpy as np
import pandas as pd

from core import config
from core.storage.db import Database

DAY_MS = 24 * 60 * 60 * 1000

# 基準を作る指標（features_1min の列の名前）
METRICS = [
    "delete_rate", "iki_median_ms", "iki_iqr_ms",
    "hold_median_ms", "long_pause_count", "app_switch_count",
]

# baseline の列（この順で DataFrame を作り、この順で保存する）
COLUMNS = ["user_id", "metric", "median", "mad", "n_minutes", "from_ms", "to_ms", "created_ms"]


# ----------------------------------------------------------------------
# 1. 基準を計算する
# ----------------------------------------------------------------------
def compute_baseline(
    user_id: str, now_ms: int | None = None, db_path: Path | str | None = None
) -> pd.DataFrame | None:
    """features_1min から指標ごとの中央値と MAD を計算する。1行 = 1指標。

    now_ms：この時刻までのデータで計算する。省略すると、features_1min のいちばん新しい分。
    データが足りないとき（最初の1日がたっていない、判定保留でない分が少ない）は None。
    """
    conn = sqlite3.connect(db_path or config.DB_PATH)
    try:
        # 判定保留でない分の、いちばん古い時刻と新しい時刻
        first_ms, last_ms = conn.execute(
            "SELECT MIN(minute_ms), MAX(minute_ms) FROM features_1min "
            "WHERE user_id = ? AND pending = 0 AND minute_ms <= COALESCE(?, minute_ms)",
            (user_id, now_ms),
        ).fetchone()
        if first_ms is None:
            return None                                    # 使える分が1つもない
        if now_ms is None:
            now_ms = last_ms

        # 最初の1日がたつまでは作らない
        if now_ms - first_ms < config.BASELINE_MIN_DAYS * DAY_MS:
            return None

        # 直近7日分（判定保留は除く）
        since_ms = now_ms - config.BASELINE_WINDOW_DAYS * DAY_MS
        df = pd.read_sql_query(
            f"SELECT minute_ms, {', '.join(METRICS)} FROM features_1min "
            "WHERE user_id = ? AND pending = 0 AND minute_ms > ? AND minute_ms <= ? "
            "ORDER BY minute_ms",
            conn, params=(user_id, since_ms, now_ms),
        )
    finally:
        conn.close()

    if len(df) < config.BASELINE_MIN_MINUTES:
        return None                                        # 使える分が少なすぎる

    created_ms = time.time_ns() // 1_000_000
    rows = []
    for metric in METRICS:
        values = df[metric].dropna().to_numpy(dtype=float)   # 空（NULL）の分は外す
        if len(values) == 0:
            continue
        median = float(np.median(values))
        mad = float(np.median(np.abs(values - median)))       # |値 − 中央値| の中央値
        rows.append({
            "user_id": user_id,
            "metric": metric,
            "median": median,
            "mad": mad,
            "n_minutes": int(len(values)),
            "from_ms": int(df["minute_ms"].iloc[0]),
            "to_ms": int(df["minute_ms"].iloc[-1]),
            "created_ms": created_ms,
        })
    return pd.DataFrame(rows, columns=COLUMNS)


# ----------------------------------------------------------------------
# 2. baseline に保存する
# ----------------------------------------------------------------------
def save_baseline(df: pd.DataFrame, db_path: Path | str | None = None) -> int:
    """baseline に書く。同じ user_id・metric の行があれば上書きする。書いた行数を返す。"""
    if df is None or df.empty:
        return 0
    values = df[COLUMNS].astype(object).values.tolist()
    sql = (
        f"INSERT OR REPLACE INTO baseline ({', '.join(COLUMNS)}) "
        f"VALUES ({', '.join('?' * len(COLUMNS))})"
    )
    conn = sqlite3.connect(db_path or config.DB_PATH)
    try:
        with conn:                                         # 全部入るか、全部入らないか
            conn.executemany(sql, values)
    finally:
        conn.close()
    return len(values)


def update_baseline(
    user_id: str, now_ms: int | None = None, db_path: Path | str | None = None
) -> dict | None:
    """計算して保存し、get_baseline と同じ形で返す。データが足りなければ何も書かずに None。"""
    df = compute_baseline(user_id, now_ms=now_ms, db_path=db_path)
    if df is None or df.empty:
        return None
    save_baseline(df, db_path=db_path)
    return get_baseline(user_id, db_path=db_path)


# ----------------------------------------------------------------------
# 3. 保存した基準を読む（#10 から使う）
# ----------------------------------------------------------------------
def get_baseline(user_id: str, db_path: Path | str | None = None, team: bool = True) -> dict | None:
    """本人の基準を返す。まだ作られていなければ、チームの基準（config.TEAM_BASELINE があれば）か None。
    team=False なら本人の基準だけ（基準を作り直すかどうかを決めるときなど）。

    {"delete_rate": {"median": ..., "mad": ..., "n_minutes": ..., "created_ms": ...}, ...}
    MAD は 0 のこともある（長い停止やアプリ切り替えがほとんど 0 回の人など）。割り算するときは気をつける。
    """
    conn = sqlite3.connect(db_path or config.DB_PATH)
    try:
        rows = conn.execute(
            "SELECT metric, median, mad, n_minutes, created_ms FROM baseline WHERE user_id = ?",
            (user_id,),
        ).fetchall()
    except sqlite3.OperationalError:                       # baseline テーブルがまだない
        return None
    finally:
        conn.close()
    if not rows:
        return team_baseline() if team else None
    return {
        metric: {"median": median, "mad": mad, "n_minutes": n, "created_ms": created}
        for metric, median, mad, n, created in rows
    }


def team_baseline() -> dict | None:
    """チームの基準（config.TEAM_BASELINE）。自分の基準ができるまで使う。"team": True がつく。"""
    if not config.TEAM_BASELINE:
        return None
    return {m: {"median": v["median"], "mad": v["mad"], "n_minutes": 0, "created_ms": 0, "team": True}
            for m, v in config.TEAM_BASELINE.items()}


def is_team(baseline: dict | None) -> bool:
    """その基準がチームの基準か（自分の基準がまだないか）。"""
    return bool(baseline) and any(v.get("team") for v in baseline.values())


# ----------------------------------------------------------------------
# まとめて計算して保存する：python -m core.analysis.baseline
# ----------------------------------------------------------------------
if __name__ == "__main__":
    user_id = config.USER_ID
    Database(user_id=user_id, path=config.DB_PATH).close()  # baseline テーブルがなければここで作られる

    result = update_baseline(user_id)
    if result is None:
        raise SystemExit(
            "まだ基準を作れません（最初の記録から1日たっていないか、判定保留でない分が少ない）。"
            "先に python -m core.analysis.features を実行したか確かめてください"
        )
    print(f"{config.DB_PATH} の baseline に {len(result)} 指標を書きました")
    print(pd.DataFrame(result).T[["median", "mad", "n_minutes"]].to_string())
