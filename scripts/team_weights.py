"""Supabase の SQL（scripts/analyze_team.sql）の結果から、チームの重みを回帰で出す（12/19）。

SQL Editor の結果を CSV で保存して:
    python scripts/team_weights.py 結果.csv

regression_stats 列（自己申告ごとのズレと疲れの合計だけ）から、アプリと同じ回帰
（係数 0 以上・リッジ config.WEIGHTS_RIDGE・人ごとに平均を引く）を解く。1回1回の値は使わない（合計から計算できる）。
出たチームの重みは core/config.py の SCORE_WEIGHTS に入れる。
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import config  # noqa: E402

NAMES = ["打ち間違い", "リズムの乱れ", "打つ間隔", "押す長さ", "手が止まる", "アプリ切替"]   # SQL の z1〜z6 の順
METRICS = list(config.SCORE_WEIGHTS)                # 同じ順
MIN_REPORTS = 10                                    # チームの重みに使う人：自己申告がこれ以上


def _stats(d: dict) -> dict:
    return {k: np.array(v, dtype=float) if isinstance(v, list) else float(v) for k, v in d.items()}


def pool_within(stats: list[dict]) -> dict:
    """人ごとに平均を引いてから足し合わせる（自己申告の点数のつけ方のクセを除く。12/19 決定）。
    fit / corr が使う形（n・sz・sy・szz・szy・syy）にして返す（平均を引いたので sz・sy は 0）。"""
    n = sum(s["n"] for s in stats)
    szz = sum(s["szz"] - np.outer(s["sz"], s["sz"]) / s["n"] for s in stats)
    szy = sum(s["szy"] - s["sz"] * s["sy"] / s["n"] for s in stats)
    syy = sum(s["syy"] - s["sy"] ** 2 / s["n"] for s in stats)
    return {"n": n, "sy": 0.0, "syy": syy, "sz": np.zeros(len(szy)), "szy": szy, "szz": szz}


def pool(stats: list[dict]) -> dict:
    out = {k: 0 for k in ("n", "sy", "syy", "sz", "szy", "szz")}
    for s in stats:
        for k in out:
            out[k] = out[k] + s[k]
    return out


def _cov(s: dict):
    n = s["n"]
    C = (s["szz"] - np.outer(s["sz"], s["sz"]) / n) / n     # 切片の分を引いた、ズレどうしの共分散
    c = (s["szy"] - s["sz"] * s["sy"] / n) / n               # ズレと疲れの共分散
    vy = s["syy"] / n - (s["sy"] / n) ** 2
    return C, c, vy


def fit(s: dict, ridge: float = config.WEIGHTS_RIDGE, n_iter: int = 2000) -> np.ndarray:
    """core/analysis/weights.py の fit_nonneg_ridge と同じ式（座標降下法）を、合計の数字から解く。"""
    C, c, _ = _cov(s)
    w = np.zeros(len(c))
    for _ in range(n_iter):
        for j in range(len(c)):
            if C[j, j] <= 0:
                continue
            rho = c[j] - C[j] @ w + C[j, j] * w[j]
            w[j] = max(0.0, rho / (C[j, j] + ridge))
    return w


def corr(w: np.ndarray, s: dict) -> float:
    C, c, vy = _cov(s)
    v = w @ C @ w
    return float(w @ c / np.sqrt(v * vy)) if v > 0 and vy > 0 else float("nan")


def main(path: str) -> int:
    people = {}
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            people[row["person"]] = _stats(json.loads(row["regression_stats"]))
    hand = np.array([config.SCORE_WEIGHTS[m] for m in METRICS])
    print(f"{'':10}" + "".join(f"{n:>8}" for n in NAMES) + "   当てはまり  今の重みだと")
    for p, s in people.items():
        w = fit(s)
        t = w.sum()
        ws = "".join(f"{x / t:>10.2f}" for x in w) if t > 0 else "  （決められない）"
        print(f"{p}（{int(s['n'])}件）{ws}   {corr(w, s) if t > 0 else float('nan'):+.2f}      {corr(hand, s):+.2f}")
    use = [p for p, s in people.items() if s["n"] >= MIN_REPORTS]
    team = pool_within([people[p] for p in use])
    w = fit(team)
    w = w / w.sum()
    print(f"\nチームの重み（{'・'.join(use)}、{int(team['n'])}件）：" + "  ".join(f"{n} {x:.2f}" for n, x in zip(NAMES, w)))
    print("\nほかの人のデータで作った重みで、その人を当てる（相関）")
    for p in use:
        w2 = fit(pool_within([people[q] for q in use if q != p]))
        print(f"  {p}：ほかの人の重み {corr(w2, people[p]):+.2f}   今の重み {corr(hand, people[p]):+.2f}")
    print("\nconfig.SCORE_WEIGHTS に入れるとき：")
    print("{" + ", ".join(f'"{m}": {x:.2f}' for m, x in zip(METRICS, w)) + "}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        raise SystemExit(1)
    raise SystemExit(main(sys.argv[1]))
