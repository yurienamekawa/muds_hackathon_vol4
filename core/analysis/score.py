"""疲労スコアの計算（Issue #10）。

features_1min（#8）の今の値が、本人の普段（baseline、#9）からどれだけズレているかをまとめて、
0〜100 の疲労スコアと5つの段階、理由の1行を1分ごとに出し、scores テーブルに保存する。
くわしい仕様は docs/score.md の「疲労スコア」。

計算の流れ（1分ごと）
  1. 指標ごとのズレ z = (今の値 − 普段の中央値) ÷ MAD    … MAD が小さすぎるときは config.SCORE_MIN_SCALE で割る
  2. 向きをそろえる（大きいほど疲れ）、−3〜+3 に切る
  3. 重みをかけて足す（ズレの合計 deviation）。重みは自己申告が貯まるまで config の手の値、貯まったら回帰（weights.py）
  4. シグモイド関数で 0〜100 にする（score_raw）
  5. 直近5分の score_raw を平均して、なめらかにする（score）
  6. score を5つの段階（level）に分ける
  7. 一番ズレた指標（重み×ズレが一番大きいもの）を、理由の1行にする
  ・判定保留の分（pending = 1）と、基準ができる前は、スコアを出さない
  ・重み、区切り、理由の言葉などは core/config.py の SCORE_* で変えられる

使い方:
    from core.analysis.score import update_scores, get_latest_score, get_scores
    update_scores(user_id, now_ms)       # 直近の分を計算して scores に保存する（API が1分ごとに呼ぶ）
    get_latest_score(user_id)            # いちばん新しいスコア（GET /status 用）
    get_scores(user_id, from_ms, to_ms)  # 期間のスコアの一覧（GET /history 用）

まとめて計算して scores に保存する（.env の USER_ID と DB_PATH を使う）:
    python -m core.analysis.score
ダミーデータで試す:
    DB_PATH=data/dummy.db USER_ID=dummy python -m core.analysis.score
"""

from __future__ import annotations

import math
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

from core import config
from core.analysis.baseline import get_baseline
from core.storage.db import Database

MIN_MS = 60_000

# scores の列（この順で DataFrame を作り、この順で保存する）
COLUMNS = [
    "user_id", "minute_ms", "deviation", "score_raw", "score",
    "level", "reason", "top_metric", "pending",
]

# update_scores が毎回計算し直す長さ（分）。抜けた分も埋まるように少し長めにとる
RECOMPUTE_MIN = 10


# ----------------------------------------------------------------------
# 1. 1分ぶんの計算（小さな部品）
# ----------------------------------------------------------------------
def z_scores(features: dict, baseline: dict) -> dict[str, float]:
    """指標ごとの「普段からのズレ」。向きをそろえ（大きいほど疲れ）、−3〜+3 に切った値。

    値が空（NULL）の指標や、基準がない指標は入れない。
    """
    out = {}
    for metric in config.SCORE_WEIGHTS:
        value = features.get(metric)
        base = baseline.get(metric)
        if value is None or base is None or (isinstance(value, float) and math.isnan(value)):
            continue
        scale = max(float(base["mad"] or 0.0), config.SCORE_MIN_SCALE[metric])
        z = (float(value) - float(base["median"])) / scale * config.SCORE_DIRECTION[metric]
        out[metric] = float(np.clip(z, -config.SCORE_Z_CLIP, config.SCORE_Z_CLIP))
    return out


def deviation(z: dict[str, float], weights: dict[str, float] | None = None) -> float | None:
    """ズレの合計（重みつき）。使えた指標の重みで割り直すので、指標が欠けても目盛りは同じ。

    weights を省略すると config.SCORE_WEIGHTS（チームの重み）。自分の重みを混ぜたものは weights.get_weights から渡す。
    """
    weights = weights or config.SCORE_WEIGHTS
    used = {m: weights[m] for m in z}
    total_w = sum(used.values())
    if total_w <= 0:
        return None
    return sum(used[m] * z[m] for m in z) / total_w


def to_score(dev: float) -> float:
    """ズレの合計を、シグモイド関数で 0〜100 にする。ズレ0（普段どおり）で約18、ズレ1で50。"""
    x = config.SCORE_SIGMOID_SLOPE * (dev - config.SCORE_SIGMOID_CENTER)
    return 100.0 / (1.0 + math.exp(-x))


def to_level(score: float) -> str:
    """スコアを段階の英語名にする（config.SCORE_LEVELS）。"""
    for name, upper in config.SCORE_LEVELS:
        if score < upper:
            return name
    return config.SCORE_LEVELS[-1][0]


def reason(z: dict[str, float], weights: dict[str, float] | None = None) -> tuple[str, str | None]:
    """理由の1行と、一番ズレた指標。どの指標も普段の範囲内なら「普段どおり」で、指標は None。"""
    weights = weights or config.SCORE_WEIGHTS
    over = {m: v for m, v in z.items() if v >= config.SCORE_REASON_Z}
    if not over:
        return config.SCORE_REASON_NORMAL, None
    top = max(over, key=lambda m: weights[m] * over[m])
    return config.SCORE_REASONS[top], top


# ----------------------------------------------------------------------
# 2. 期間ぶんを計算する
# ----------------------------------------------------------------------
def compute_scores(
    user_id: str, start_ms: int, end_ms: int,
    db_path: Path | str | None = None, baseline: dict | None = None,
    weights: dict[str, float] | None = None,
) -> pd.DataFrame | None:
    """start_ms〜end_ms の features_1min の分ごとにスコアを計算する。1行 = 1分。

    基準がまだないときは None（何も出さない）。判定保留の分は、score などを空にした行を作る。
    weights を省略すると、weights.get_weights で決める（自己申告が少ないうちはチームの重み）。
    """
    baseline = baseline if baseline is not None else get_baseline(user_id, db_path=db_path)
    if not baseline:
        return None
    if weights is None:
        from core.analysis.weights import get_weights   # weights も score を読むので、ここで読む

        weights = get_weights(user_id, db_path=db_path, baseline=baseline)["weights"]

    # なめらかにするため、少し前の分から読む
    read_from = start_ms - config.SCORE_SMOOTH_MIN * MIN_MS
    conn = sqlite3.connect(db_path or config.DB_PATH)
    try:
        feats = pd.read_sql_query(
            f"SELECT minute_ms, pending, {', '.join(config.SCORE_WEIGHTS)} FROM features_1min "
            "WHERE user_id = ? AND minute_ms > ? AND minute_ms <= ? ORDER BY minute_ms",
            conn, params=(user_id, read_from, end_ms),
        )
    finally:
        conn.close()

    rows = []
    for rec in feats.to_dict("records"):
        row = {"user_id": user_id, "minute_ms": int(rec["minute_ms"]), "pending": int(rec["pending"]),
               "deviation": None, "score_raw": None, "score": None,
               "level": None, "reason": None, "top_metric": None}
        if not row["pending"]:
            z = z_scores(rec, baseline)
            dev = deviation(z, weights)
            if dev is not None:
                row["deviation"] = dev
                row["score_raw"] = to_score(dev)
                row["reason"], row["top_metric"] = reason(z, weights)
        rows.append(row)
    df = pd.DataFrame(rows, columns=COLUMNS)
    if df.empty:
        return df

    # なめらかにする：その分を含む直近5分（minute_ms − 5分 < t ≤ minute_ms）の score_raw の平均
    # 判定保留の分は平均に入れない。その分自身が判定保留なら、スコアは出さない
    raw = df.set_index(pd.to_datetime(df["minute_ms"], unit="ms"))["score_raw"].astype(float)
    smooth = raw.rolling(f"{config.SCORE_SMOOTH_MIN}min", min_periods=1).mean().to_numpy()
    has_raw = df["score_raw"].notna().to_numpy()
    df["score"] = np.where(has_raw, smooth, np.nan)
    df["level"] = [to_level(s) if ok else None for s, ok in zip(df["score"], has_raw)]
    df["score"] = df["score"].astype(object).where(has_raw, None)

    return df[df["minute_ms"] >= start_ms].reset_index(drop=True)


# ----------------------------------------------------------------------
# 3. scores に保存する
# ----------------------------------------------------------------------
def save_scores(df: pd.DataFrame | None, db_path: Path | str | None = None) -> int:
    """scores に書く。同じ user_id・minute_ms の行があれば上書きする。書いた行数を返す。"""
    if df is None or df.empty:
        return 0
    values = df[COLUMNS].astype(object).where(df[COLUMNS].notna(), None).values.tolist()
    sql = (
        f"INSERT OR REPLACE INTO scores ({', '.join(COLUMNS)}) "
        f"VALUES ({', '.join('?' * len(COLUMNS))})"
    )
    conn = sqlite3.connect(db_path or config.DB_PATH)
    try:
        with conn:                                         # 全部入るか、全部入らないか
            conn.executemany(sql, values)
    finally:
        conn.close()
    return len(values)


def update_scores(user_id: str, now_ms: int, db_path: Path | str | None = None) -> int:
    """直近10分を計算し直して scores に保存する（API が1分ごとに呼ぶ）。書いた行数を返す。"""
    df = compute_scores(user_id, now_ms - RECOMPUTE_MIN * MIN_MS, now_ms, db_path=db_path)
    return save_scores(df, db_path=db_path)


# ----------------------------------------------------------------------
# 4. 読む（API から使う）
# ----------------------------------------------------------------------
def _read(user_id: str, where: str, params: tuple, db_path, limit: str = "") -> list[dict]:
    conn = sqlite3.connect(db_path or config.DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            f"SELECT {', '.join(COLUMNS)} FROM scores WHERE user_id = ? {where} {limit}",
            (user_id, *params),
        ).fetchall()
    except sqlite3.OperationalError:                       # scores テーブルがまだない
        return []
    finally:
        conn.close()
    return [dict(r) for r in rows]


def get_latest_score(user_id: str, db_path: Path | str | None = None) -> dict:
    """いちばん新しいスコア。GET /status 用。

    {"minute_ms", "score", "level", "reason", "top_metric", "pending", "baseline_ready"}
    基準がまだないときは {"baseline_ready": False}（score などはなし）。
    """
    base = get_baseline(user_id, db_path=db_path)
    if base is None:
        return {"baseline_ready": False}
    team = any(v.get("team") for v in base.values())       # 自分の基準ができるまでの、チームの基準
    rows = _read(user_id, "", (), db_path, "ORDER BY minute_ms DESC LIMIT 1")
    if not rows:
        return {"baseline_ready": True, "pending": True, "score": None, "baseline_team": team}
    r = rows[0]
    return {
        "minute_ms": r["minute_ms"],
        "score": r["score"],
        "level": r["level"],
        "reason": r["reason"],
        "top_metric": r["top_metric"],
        "pending": bool(r["pending"]),
        "baseline_ready": True,
        "baseline_team": team,
    }


def get_scores(user_id: str, from_ms: int, to_ms: int, db_path: Path | str | None = None) -> list[dict]:
    """from_ms ≤ minute_ms < to_ms のスコアの一覧（古い順）。GET /history 用。"""
    rows = _read(user_id, "AND minute_ms >= ? AND minute_ms < ?", (from_ms, to_ms), db_path,
                 "ORDER BY minute_ms")
    return [{"minute_ms": r["minute_ms"], "score": r["score"], "level": r["level"],
             "pending": bool(r["pending"])} for r in rows]


# ----------------------------------------------------------------------
# まとめて計算して保存する：python -m core.analysis.score
# ----------------------------------------------------------------------
if __name__ == "__main__":
    user_id = config.USER_ID
    Database(user_id=user_id, path=config.DB_PATH).close()  # scores テーブルがなければここで作られる

    conn = sqlite3.connect(config.DB_PATH)
    lo, hi = conn.execute(
        "SELECT MIN(minute_ms), MAX(minute_ms) FROM features_1min WHERE user_id = ?", (user_id,)
    ).fetchone()
    conn.close()
    if lo is None:
        raise SystemExit("features_1min が空です。先に python -m core.analysis.features を実行してください")

    df = compute_scores(user_id, lo, hi)
    if df is None:
        raise SystemExit("まだ基準がありません。先に python -m core.analysis.baseline を実行してください")
    n = save_scores(df)
    ok = df[df["score"].notna()]
    print(f"{config.DB_PATH} の scores に {n} 行を書きました（スコアが出た分 {len(ok)}、判定保留 {int(df['pending'].sum())}）")
    if len(ok):
        print("\n段階ごとの分数:")
        print(ok["level"].value_counts().reindex([n for n, _ in config.SCORE_LEVELS]).fillna(0).astype(int).to_string())
        print("\nスコアの分布:")
        print(ok["score"].astype(float).describe().round(1).to_string())
        print("\n理由の内訳:")
        print(ok["reason"].value_counts().to_string())
