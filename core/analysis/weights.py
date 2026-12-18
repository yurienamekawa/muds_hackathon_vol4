"""疲労スコアの重みを、自己申告から回帰で決める（重みの学習）。

自己申告（self_reports、0〜100 の疲れ）と、そのときの6つの指標のズレ（z、#10 と同じもの）を並べて、
「疲れ ≈ 切片 + Σ 重み × ズレ」を当てはめ、出てきた係数を重みに使う。
データが貯まるほど、その人の疲れ方に合った重みになる。

ルール
  ・使う組（サンプル）：答えた自己申告ごとに、聞いた時刻（prompt_ms）の直前の features_1min の分
    （聞いた時刻から config.WEIGHTS_MATCH_MIN 分前まで）。判定保留の分しかなければ使わない
  ・ズレは今の基準（baseline）で計算する（#10 と同じ z_scores。−3〜+3 に切る。値が空の指標は 0 = 普段どおり）
  ・係数は 0 以上にする（6つとも「大きいほど疲れ」に向きをそろえてあるので、マイナスの重みは使わない）
  ・係数が大きく振れすぎないように、少しだけ小さく引き戻す（リッジ。強さは config.WEIGHTS_RIDGE）
  ・係数を足して1になるように割って、重みにする（チームの重みと同じ目盛り）
  ・最初はチームの重み（config.SCORE_WEIGHTS。12/19 にチーム3人の自己申告から回帰で決めたもの）。
    自分の自己申告が config.WEIGHTS_MIN_SAMPLES 件たまったら、自分の回帰の重みを混ぜ始め、
    たまるほど自分の重みに近づける：自分の割合 = n ÷（n ＋ config.WEIGHTS_BLEND_N）

使い方:
    from core.analysis.weights import get_weights
    get_weights(user_id)   # {"weights": {...}, "source": "team" か "personal", "personal_share": 0.4, ...}

今いくつ自己申告がたまっていて、どの重みを使っているかを見る（.env の USER_ID と DB_PATH を使う）:
    python -m core.analysis.weights
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np

from core import config
from core.analysis.baseline import get_baseline

MIN_MS = 60_000
METRICS = list(config.SCORE_WEIGHTS)


# ----------------------------------------------------------------------
# 1. サンプルを集める
# ----------------------------------------------------------------------
def training_samples(
    user_id: str, db_path: Path | str | None = None, baseline: dict | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """(X, y) を返す。X は サンプル数 × 6 のズレ（列の順は METRICS）、y は自己申告の疲れ（0〜100）。

    基準がまだないとき、自己申告がないときは 0 行。
    """
    from core.analysis.score import z_scores   # score からもこのファイルを読むので、ここで読む

    empty = (np.zeros((0, len(METRICS))), np.zeros(0))
    baseline = baseline if baseline is not None else get_baseline(user_id, db_path=db_path)
    if not baseline:
        return empty

    match_ms = config.WEIGHTS_MATCH_MIN * MIN_MS
    conn = sqlite3.connect(db_path or config.DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            f"""
            SELECT r.fatigue, f.*
            FROM self_reports r
            JOIN features_1min f
              ON f.user_id = r.user_id
             AND f.minute_ms = (
                   SELECT MAX(minute_ms) FROM features_1min
                   WHERE user_id = r.user_id AND pending = 0
                     AND minute_ms <= r.prompt_ms AND minute_ms > r.prompt_ms - {match_ms}
                 )
            WHERE r.user_id = ? AND r.response = 'answered'
            ORDER BY r.prompt_ms
            """,
            (user_id,),
        ).fetchall()
    except sqlite3.OperationalError:                       # テーブルがまだない
        return empty
    finally:
        conn.close()

    X, y = [], []
    for row in rows:
        z = z_scores(dict(row), baseline)
        X.append([z.get(m, 0.0) for m in METRICS])
        y.append(float(row["fatigue"]))
    if not X:
        return empty
    return np.array(X, dtype=float), np.array(y, dtype=float)


# ----------------------------------------------------------------------
# 2. 当てはめる
# ----------------------------------------------------------------------
def fit_nonneg_ridge(X: np.ndarray, y: np.ndarray, ridge: float, n_iter: int = 500) -> np.ndarray:
    """y ≈ 切片 + X @ w を、w ≥ 0 とリッジ（ridge × |w|²）つきで当てはめた係数 w。

    1/(2n)·|y − 切片 − Xw|² + ridge/2·|w|² を、w を1つずつ動かして小さくする（座標降下法）。
    """
    n, k = X.shape
    Xc = X - X.mean(axis=0)                    # 切片の分を引いておく
    yc = y - y.mean()
    col_sq = (Xc ** 2).sum(axis=0) / n
    w = np.zeros(k)
    resid = yc.copy()
    for _ in range(n_iter):
        biggest = 0.0
        for j in range(k):
            if col_sq[j] == 0:                 # その指標がいつも同じ値なら、決めようがないので 0
                continue
            old = w[j]
            rho = Xc[:, j] @ (resid + Xc[:, j] * old) / n
            w[j] = max(0.0, rho / (col_sq[j] + ridge))
            if w[j] != old:
                resid -= Xc[:, j] * (w[j] - old)
                biggest = max(biggest, abs(w[j] - old))
        if biggest < 1e-9:
            break
    return w


def fit_weights(X: np.ndarray, y: np.ndarray) -> dict | None:
    """回帰で重みを決める。足して1の重みと、当てはまりの目安を返す。決められないときは None。"""
    if len(y) < 2:
        return None
    coef = fit_nonneg_ridge(X, y, config.WEIGHTS_RIDGE)
    total = coef.sum()
    if total <= 0:
        return None
    pred = X @ coef
    r = float(np.corrcoef(pred, y)[0, 1]) if pred.std() > 0 and y.std() > 0 else None
    return {
        "weights": {m: float(c / total) for m, c in zip(METRICS, coef)},
        "coef": {m: float(c) for m, c in zip(METRICS, coef)},   # 「ズレ1あたり、自己申告が何点上がるか」
        "r": r,                                                 # 当てはめた予測と自己申告の相関（同じデータで見たもの）
    }


# ----------------------------------------------------------------------
# 3. 使う重みを決める（#10 のスコアから呼ぶ）
# ----------------------------------------------------------------------
def personal_share(n: int) -> float:
    """自分の回帰の重みをどれだけ混ぜるか（0〜1）。WEIGHTS_MIN_SAMPLES 件までは 0、そこから n ÷（n ＋ WEIGHTS_BLEND_N）。"""
    if n < config.WEIGHTS_MIN_SAMPLES:
        return 0.0
    return n / (n + config.WEIGHTS_BLEND_N)


def get_weights(
    user_id: str, db_path: Path | str | None = None, baseline: dict | None = None,
) -> dict:
    """スコアに使う重み。チームの重み（config.SCORE_WEIGHTS）に、自分の回帰の重みを、たまった分だけ混ぜる。

    {"weights": {指標: 重み}, "source": "team" か "personal",
     "personal_share": 自分の重みの割合 0〜1, "n_samples": 使えた自己申告の数,
     "min_samples": 混ぜ始める数, "personal": 自分の回帰の重み（混ぜる前）, "r": 当てはまり}
    """
    team = dict(config.SCORE_WEIGHTS)
    out = {"weights": team, "source": "team", "personal_share": 0.0, "n_samples": 0,
           "min_samples": config.WEIGHTS_MIN_SAMPLES, "personal": None, "r": None}
    if not config.WEIGHTS_FROM_REGRESSION:
        return out
    X, y = training_samples(user_id, db_path=db_path, baseline=baseline)
    out["n_samples"] = int(len(y))
    share = personal_share(len(y))
    if share <= 0:
        return out
    fit = fit_weights(X, y)
    if fit is None:
        return out
    mixed = {m: share * fit["weights"][m] + (1 - share) * team[m] for m in METRICS}
    out.update(weights=mixed, source="personal", personal_share=share, personal=fit["weights"], r=fit["r"])
    return out


# ----------------------------------------------------------------------
# 今の状態を見る：python -m core.analysis.weights
# ----------------------------------------------------------------------
if __name__ == "__main__":
    user_id = config.USER_ID
    X, y = training_samples(user_id)
    info = get_weights(user_id)
    print(f"{config.DB_PATH}：重みの学習に使える自己申告 {len(y)} 件")
    print(f"今の重み：チームの重み {1 - info['personal_share']:.0%} ＋ 自分の回帰の重み {info['personal_share']:.0%}"
          f"（{config.WEIGHTS_MIN_SAMPLES} 件から混ぜ始め、{config.WEIGHTS_BLEND_N} 件で半分ずつ）")
    fit = fit_weights(X, y) if len(y) >= 2 else None
    print(f"\n{'指標':<18}{'チーム':>8}{'自分の回帰':>12}{'今使う重み':>12}")
    for m in METRICS:
        reg = f"{fit['weights'][m]:.2f}" if fit else "−"
        print(f"{m:<18}{config.SCORE_WEIGHTS[m]:>8.2f}{reg:>12}{info['weights'][m]:>12.2f}")
    if fit and fit["r"] is not None:
        print(f"\n自分の回帰の当てはまり（予測と自己申告の相関、同じデータで見たもの）：{fit['r']:.2f}")
