"""1分ごとの特徴の計算（Issue #8）。

1分ごとに「直近15分の窓」を見て、次の6つの指標を計算する。列の意味は docs/score.md。
  delete_rate       デリート率（backspace＋delete ÷ 全打鍵）
  iki_median_ms     キー間隔の中央値
  iki_iqr_ms        キー間隔のばらつき（四分位範囲）
  hold_median_ms    キーを押している時間の中央値
  long_pause_count  長い停止（5秒以上のキー間隔）の回数
  app_switch_count  アプリ切り替えの回数

検証・発表の分析用に、論文（de Jong 2020）と同じ条件の列も一緒に作る（アプリのスコアには使わない）。
  iki_mean_ms       キー間隔の平均（5秒より長い間隔は除く）
  continuous_min    この分まで何分続けて打っているか（continuous_min >= 45 の行が論文と同じ条件）

ルール
  ・5秒以上のキー間隔は、キー間隔の計算から外す（長い停止として数える）
  ・gaps の時間（スリープ、一時停止、アプリ停止）は窓から外す
      → gaps の中のキーとアプリ切り替えは数えない
      → gaps をまたぐキー間隔は、キー間隔にも長い停止にも入れない
  ・窓の中の打鍵が100未満なら pending = 1（判定保留）
  ・15分、5秒、100打鍵は core/config.py で変えられる

使い方:
    from core.analysis.features import compute_features, save_features
    df = compute_features(user_id, start_ms, end_ms)
    save_features(df)

まとめて計算して features_1min に保存する（.env の USER_ID と DB_PATH を使う）:
    python -m core.analysis.features
ダミーデータで試す:
    DB_PATH=data/dummy.db USER_ID=dummy python -m core.analysis.features
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

from core import config
from core.storage.db import Database

MIN_MS = 60_000

# features_1min の列（この順で DataFrame を作り、この順で保存する）
COLUMNS = [
    "user_id", "minute_ms", "active_ms", "n_keys",
    "delete_rate", "iki_median_ms", "iki_iqr_ms", "hold_median_ms",
    "long_pause_count", "app_switch_count", "pending",
    "iki_mean_ms", "continuous_min",
]

# continuous_min を数えるときに、さかのぼって見る長さ（分）。45分の判定には十分な長さ
CONTINUOUS_LOOKBACK_MIN = 120


# ----------------------------------------------------------------------
# 1. データを読む
# ----------------------------------------------------------------------
def _load(conn: sqlite3.Connection, user_id: str, start_ms: int, end_ms: int):
    """計算に使う3つのテーブルを、DataFrame で読む。"""
    keys = pd.read_sql_query(
        "SELECT down_ms, up_ms, key_detail FROM key_presses "
        "WHERE user_id = ? AND down_ms >= ? AND down_ms < ? ORDER BY down_ms",
        conn, params=(user_id, start_ms, end_ms),
    )
    apps = pd.read_sql_query(
        "SELECT ts_ms FROM app_switches "
        "WHERE user_id = ? AND ts_ms >= ? AND ts_ms < ? ORDER BY ts_ms",
        conn, params=(user_id, start_ms, end_ms),
    )
    # 期間と少しでも重なる gaps。end_ms が空（まだ止まっている）なら、期間の終わりまでとみなす
    gaps = pd.read_sql_query(
        "SELECT start_ms, COALESCE(end_ms, ?) AS end_ms FROM gaps "
        "WHERE user_id = ? AND start_ms < ? AND COALESCE(end_ms, ?) > ? ORDER BY start_ms",
        conn, params=(end_ms, user_id, end_ms, end_ms, start_ms),
    )
    return keys, apps, gaps


# ----------------------------------------------------------------------
# 2. gaps の扱い
# ----------------------------------------------------------------------
def _in_gaps(times: np.ndarray, gaps: pd.DataFrame) -> np.ndarray:
    """各時刻が gaps の中にあるか（True/False の配列）。"""
    inside = np.zeros(len(times), dtype=bool)
    for g_start, g_end in zip(gaps["start_ms"], gaps["end_ms"]):
        inside |= (times >= g_start) & (times < g_end)
    return inside


def _crosses_gaps(prev: np.ndarray, nxt: np.ndarray, gaps: pd.DataFrame) -> np.ndarray:
    """prev から nxt までの間に gaps が挟まっているか（True/False の配列）。"""
    crosses = np.zeros(len(prev), dtype=bool)
    for g_start, g_end in zip(gaps["start_ms"], gaps["end_ms"]):
        crosses |= (prev < g_end) & (nxt > g_start)
    return crosses


def _gap_overlap_ms(w_start: int, w_end: int, gaps: pd.DataFrame) -> int:
    """窓 [w_start, w_end) のうち、gaps と重なっている長さ（ミリ秒）。"""
    total = 0
    for g_start, g_end in zip(gaps["start_ms"], gaps["end_ms"]):
        total += max(0, min(w_end, g_end) - max(w_start, g_start))
    return total


# ----------------------------------------------------------------------
# 3. 1つの窓の指標
# ----------------------------------------------------------------------
def _one_window(win_keys: pd.DataFrame, n_apps: int, pair_ok: np.ndarray) -> dict:
    """1つの窓のキー（gaps の中は除いたもの）から6つの指標を計算する。

    pair_ok：となり合うキーの間隔を使ってよいか（gaps をまたいでいなければ True）。長さは打鍵数−1
    """
    n = len(win_keys)
    row = {
        "n_keys": n,
        "delete_rate": np.nan,
        "iki_median_ms": np.nan,
        "iki_iqr_ms": np.nan,
        "hold_median_ms": np.nan,
        "long_pause_count": 0,
        "app_switch_count": n_apps,
        "iki_mean_ms": np.nan,
    }
    if n == 0:
        return row

    # デリート率
    n_delete = win_keys["key_detail"].isin(["backspace", "delete"]).sum()
    row["delete_rate"] = n_delete / n

    # 押している時間（up_ms が空の行は除く）
    hold = (win_keys["up_ms"] - win_keys["down_ms"]).dropna()
    if len(hold) > 0:
        row["hold_median_ms"] = float(hold.median())

    # キー間隔：となり合うキーの down_ms の差
    iki_all = np.diff(win_keys["down_ms"].to_numpy())[pair_ok]
    iki = iki_all
    row["long_pause_count"] = int((iki >= config.LONG_PAUSE_MS).sum())
    iki = iki[iki < config.LONG_PAUSE_MS]          # 5秒以上は外す
    if len(iki) > 0:
        q25, q50, q75 = np.percentile(iki, [25, 50, 75])
        row["iki_median_ms"] = float(q50)
        row["iki_iqr_ms"] = float(q75 - q25)

    # 検証用：論文と同じく「5秒より長い」間隔を除いた平均（ちょうど5秒は残る）
    iki_paper = iki_all[iki_all <= config.LONG_PAUSE_MS]
    if len(iki_paper) > 0:
        row["iki_mean_ms"] = float(iki_paper.mean())
    return row


def _continuous_minutes(minute_ends: np.ndarray, down: np.ndarray, gaps: pd.DataFrame) -> dict[int, int]:
    """各分の区切りについて「その分まで何分続けて打っているか」を数える（検証用）。

    1分 [区切り − 1分, 区切り) の中に打鍵が1回以上あり、gaps と重なっていなければ「続いている」とし、
    続いていれば1増やし、途切れたら0に戻す。
    """
    out, streak = {}, 0
    for m in minute_ends:
        m = int(m)
        i, j = np.searchsorted(down, [m - MIN_MS, m], side="left")
        typed = j > i
        stopped = _gap_overlap_ms(m - MIN_MS, m, gaps) > 0
        streak = streak + 1 if typed and not stopped else 0
        out[m] = streak
    return out


# ----------------------------------------------------------------------
# 4. 1分ごとに窓をずらして計算する
# ----------------------------------------------------------------------
def compute_features(
    user_id: str, start_ms: int, end_ms: int, db_path: Path | str | None = None
) -> pd.DataFrame:
    """start_ms から end_ms までの1分の区切りごとに、直近の窓で指標を計算する。

    1行 = 1分。minute_ms は窓の終わり（その分の区切りの時刻）。窓は [minute_ms − 15分, minute_ms)。
    窓がまるごと gaps の中（夜のアプリ停止など）の分は、行を作らない。
    """
    window_ms = config.FEATURE_WINDOW_MIN * MIN_MS
    first = -(-start_ms // MIN_MS) * MIN_MS          # start_ms 以上で最初の1分の区切り（切り上げ）
    minutes = np.arange(first, end_ms + 1, MIN_MS)   # 窓の終わりの一覧

    conn = sqlite3.connect(db_path or config.DB_PATH)
    try:
        lookback_ms = max(window_ms, CONTINUOUS_LOOKBACK_MIN * MIN_MS)
        keys, apps, gaps = _load(conn, user_id, first - lookback_ms, end_ms)
    finally:
        conn.close()

    # gaps の中のキーとアプリ切り替えは、最初にまとめて捨てる
    keys = keys[~_in_gaps(keys["down_ms"].to_numpy(), gaps)].reset_index(drop=True)
    app_times = apps["ts_ms"].to_numpy()
    app_times = app_times[~_in_gaps(app_times, gaps)]

    # となり合うキーの間隔が gaps をまたいでいるか（全体で1回だけ調べる）
    down = keys["down_ms"].to_numpy()
    pair_ok_all = ~_crosses_gaps(down[:-1], down[1:], gaps)

    # 何分続けて打っているか（start_ms より前の分もさかのぼって数える）
    continuous = _continuous_minutes(np.arange(first - lookback_ms + MIN_MS, end_ms + 1, MIN_MS), down, gaps)

    rows = []
    for m in minutes:
        w_start, w_end = int(m) - window_ms, int(m)
        active_ms = window_ms - _gap_overlap_ms(w_start, w_end, gaps)
        if active_ms <= 0:
            continue                                  # 窓がまるごと止まっていた

        # 窓の中のキーの範囲 [i, j)。down は時刻順なので searchsorted で探せる
        i, j = np.searchsorted(down, [w_start, w_end], side="left")
        win_keys = keys.iloc[i:j]
        pair_ok = pair_ok_all[i:j - 1] if j - i >= 2 else np.zeros(0, dtype=bool)

        a, b = np.searchsorted(app_times, [w_start, w_end], side="left")

        row = {"user_id": user_id, "minute_ms": int(m), "active_ms": int(active_ms)}
        row.update(_one_window(win_keys, int(b - a), pair_ok))
        row["pending"] = int(row["n_keys"] < config.MIN_KEYS_PER_WINDOW)
        row["continuous_min"] = continuous[int(m)]
        rows.append(row)

    return pd.DataFrame(rows, columns=COLUMNS)


# ----------------------------------------------------------------------
# 5. features_1min に保存する
# ----------------------------------------------------------------------
def save_features(df: pd.DataFrame, db_path: Path | str | None = None) -> int:
    """features_1min に書く。同じ user_id・minute_ms の行があれば上書きする。書いた行数を返す。"""
    if df.empty:
        return 0
    # NaN（値なし）は SQLite では NULL にする
    values = df[COLUMNS].astype(object).where(df[COLUMNS].notna(), None).values.tolist()
    sql = (
        f"INSERT OR REPLACE INTO features_1min ({', '.join(COLUMNS)}) "
        f"VALUES ({', '.join('?' * len(COLUMNS))})"
    )
    conn = sqlite3.connect(db_path or config.DB_PATH)
    try:
        with conn:                                    # 全部入るか、全部入らないか
            conn.executemany(sql, values)
    finally:
        conn.close()
    return len(values)


# ----------------------------------------------------------------------
# まとめて計算して保存する：python -m core.analysis.features
# ----------------------------------------------------------------------
if __name__ == "__main__":
    user_id = config.USER_ID
    db = Database(user_id=user_id, path=config.DB_PATH)   # features_1min がなければここで作られる
    first_key = db.recent("key_presses", 1)
    db.close()
    if not first_key:
        raise SystemExit("key_presses が空です。先に記録するか、ダミーデータを作ってください")

    conn = sqlite3.connect(config.DB_PATH)
    lo, hi = conn.execute(
        "SELECT MIN(down_ms), MAX(down_ms) FROM key_presses WHERE user_id = ?", (user_id,)
    ).fetchone()
    conn.close()

    df = compute_features(user_id, lo, hi + MIN_MS)
    n = save_features(df)
    print(f"{config.DB_PATH} の features_1min に {n} 行を書きました（判定保留 {int(df['pending'].sum())} 行）")
    print(df.drop(columns=["user_id"]).describe().round(3).to_string())
