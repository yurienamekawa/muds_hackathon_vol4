"""チーム全員の記録で、回帰と「あなたの疲れ方（○○型）」を確かめる（#55・#71。12/19）。

Supabase に入っている全員の生の記録（キー・アプリの切り替え・止まっていた時間・自己申告）を読み、
アプリと同じ計算（core/analysis）で 6つの指標 → 普段の基準 → スコア を人ごとに作り直して、
  1. 人ごとの回帰の重み（自己申告をいちばんよく当てる 6つの配分）
  2. 全員まとめた回帰の重みと、「ほかの人のデータで作った重みで、その人の疲れをどれくらい当てられるか」
  3. 自己申告と 6つの指標の、いっしょに動く度合い（相関）
  4. ○○型：今の決め方（スコア 60 以上の分）と、案 A（「疲れた（60 以上）」と答えた前 15 分）のちがい
を出す。

画面に出すのは集計した数字だけ。人は A・B・C… と名前を伏せる（user_id・打った内容・アプリ名は出さない）。
結果は data/analysis/team_*.csv にも保存する（data/ は GitHub に上げない）。

使い方（Mac で。データはこの Mac の中だけで計算する）
    pip install "psycopg[binary]"
    # .env に SUPABASE_DB_URL=（Supabase の画面の「Connect」→ Session pooler の URI。パスワード入り）を入れる
    python scripts/analyze_team.py

    # 自分の Mac の記録（data/fatigue.db）だけで試すとき（Supabase につながない）
    python scripts/analyze_team.py --sqlite data/fatigue.db
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import config  # noqa: E402  （.env もここで読む）
from core.analysis.baseline import compute_baseline, get_baseline, save_baseline  # noqa: E402
from core.analysis.features import compute_features, save_features  # noqa: E402
from core.analysis.score import compute_scores, z_scores  # noqa: E402
from core.analysis.weights import METRICS, fit_weights, training_samples  # noqa: E402
from core.storage.db import SCHEMA_PATH  # noqa: E402

MIN_MS = 60_000
TIRED = 60                      # 「疲れた」とみなす自己申告・スコア
TYPE_WINDOW_MIN = 15            # 自己申告の前、何分を「疲れているとき」とするか（今の detail.py と同じ）
TYPES = {
    "delete_rate": "うっかり型", "iki_median_ms": "スローダウン型", "iki_iqr_ms": "リズム崩れ型",
    "long_pause_count": "フリーズ型", "app_switch_count": "そわそわ型", "hold_median_ms": "ずっしり型",
}
SHORT = {
    "delete_rate": "打ち間違い", "iki_iqr_ms": "リズムの乱れ", "iki_median_ms": "打つ間隔",
    "hold_median_ms": "押す長さ", "long_pause_count": "手が止まる", "app_switch_count": "アプリ切替",
}


# ----------------------------------------------------------------------
# 1. 読む
# ----------------------------------------------------------------------
def load_postgres(url: str) -> dict[str, pd.DataFrame]:
    """Supabase（Postgres）から、計算に使う列だけを読む。アプリ名は読まない。"""
    import psycopg

    queries = {
        "key_presses": "SELECT user_id::text, id, down_ms, up_ms, key_detail FROM public.key_presses",
        "app_switches": "SELECT user_id::text, id, ts_ms FROM public.app_switches",
        "gaps": "SELECT user_id::text, id, start_ms, end_ms, reason FROM public.gaps",
        "self_reports": "SELECT user_id::text, id, prompt_ms, answer_ms, fatigue, response FROM public.self_reports",
    }
    out = {}
    with psycopg.connect(url) as conn:
        for name, sql in queries.items():
            with conn.cursor() as cur:
                cur.execute(sql)
                cols = [d.name for d in cur.description]
                out[name] = pd.DataFrame(cur.fetchall(), columns=cols)
    return out


def load_sqlite(path: str) -> dict[str, pd.DataFrame]:
    """自分の Mac の data/fatigue.db から読む（試すとき）。"""
    conn = sqlite3.connect(path)
    try:
        return {
            "key_presses": pd.read_sql_query("SELECT user_id, id, down_ms, up_ms, key_detail FROM key_presses", conn),
            "app_switches": pd.read_sql_query("SELECT user_id, id, ts_ms FROM app_switches", conn),
            "gaps": pd.read_sql_query("SELECT user_id, id, start_ms, end_ms, reason FROM gaps", conn),
            "self_reports": pd.read_sql_query(
                "SELECT user_id, id, prompt_ms, answer_ms, fatigue, response FROM self_reports", conn),
        }
    finally:
        conn.close()


def _person_db(data: dict[str, pd.DataFrame], uid: str, path: Path) -> None:
    """1人分を、アプリと同じ形の SQLite に入れる（計算はアプリの関数をそのまま使うため）。"""
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    k = data["key_presses"][data["key_presses"]["user_id"] == uid]
    conn.executemany("INSERT INTO key_presses (id, user_id, down_ms, up_ms, key_detail) VALUES (?, ?, ?, ?, ?)",
                     [(int(r.id), uid, int(r.down_ms), None if pd.isna(r.up_ms) else int(r.up_ms), r.key_detail)
                      for r in k.itertuples()])
    a = data["app_switches"][data["app_switches"]["user_id"] == uid]
    conn.executemany("INSERT INTO app_switches (id, user_id, ts_ms, app_name) VALUES (?, ?, ?, '')",
                     [(int(r.id), uid, int(r.ts_ms)) for r in a.itertuples()])
    g = data["gaps"][data["gaps"]["user_id"] == uid]
    conn.executemany("INSERT INTO gaps (id, user_id, start_ms, end_ms, reason) VALUES (?, ?, ?, ?, ?)",
                     [(int(r.id), uid, int(r.start_ms), None if pd.isna(r.end_ms) else int(r.end_ms), r.reason)
                      for r in g.itertuples()])
    s = data["self_reports"]
    s = s[(s["user_id"] == uid) & s["fatigue"].notna() & s["answer_ms"].notna()
          & s["response"].isin(["answered", "self"])]
    # 自分から申告した（聞かれていない）ものは、答えた時刻を聞いた時刻とみなす
    conn.executemany(
        "INSERT INTO self_reports (user_id, prompt_ms, answer_ms, fatigue, response) VALUES (?, ?, ?, ?, 'answered')",
        [(uid, int(r.answer_ms if pd.isna(r.prompt_ms) else r.prompt_ms), int(r.answer_ms), int(r.fatigue))
         for r in s.itertuples()])
    conn.commit()
    conn.close()


# ----------------------------------------------------------------------
# 2. 1人分を計算する
# ----------------------------------------------------------------------
def analyze_person(data: dict[str, pd.DataFrame], uid: str, workdir: Path) -> dict | None:
    keys = data["key_presses"][data["key_presses"]["user_id"] == uid]
    if keys.empty:
        return None
    path = workdir / f"{abs(hash(uid))}.db"
    _person_db(data, uid, path)
    start, end = int(keys["down_ms"].min()), int(keys["down_ms"].max()) + MIN_MS
    feats = compute_features(uid, start, end, db_path=path)
    save_features(feats, db_path=path)
    bl = compute_baseline(uid, now_ms=end, db_path=path)
    out = {"keys": len(keys), "days": int(pd.to_datetime(keys["down_ms"], unit="ms").dt.date.nunique()),
           "minutes": int((feats["pending"] == 0).sum()) if len(feats) else 0}
    if bl is None:
        out["note"] = "普段の基準が作れない（記録が少ない）"
        return out
    save_baseline(bl, db_path=path)
    baseline = get_baseline(uid, db_path=path)

    # 回帰（アプリと同じ：自己申告の前5分の指標のズレ → 自己申告の値）
    X, y = training_samples(uid, db_path=path, baseline=baseline)
    out.update(X=X, y=y, n=len(y))
    out["fit"] = fit_weights(X, y) if len(y) >= 5 else None

    # 1分ごとのズレ（z）と、手で決めた重みのスコア
    f = feats[feats["pending"] == 0]
    z = pd.DataFrame([z_scores(rec, baseline) for rec in f[list(METRICS)].to_dict("records")], index=f["minute_ms"].values)
    sc = compute_scores(uid, start, end, db_path=path, baseline=baseline, weights=config.SCORE_WEIGHTS)
    score = sc.set_index("minute_ms")["score"].dropna() if sc is not None and len(sc) else pd.Series(dtype=float)

    # ○○型：今の決め方（スコア 60 以上の分）
    tired_now = z.loc[z.index.isin(score[score >= TIRED].index)]
    # ○○型：案 A（「疲れた（60 以上）」と答えた前 15 分）
    s = data["self_reports"]
    s = s[(s["user_id"] == uid) & (s["fatigue"] >= TIRED) & s["answer_ms"].notna()]
    idx = np.asarray(z.index, dtype=np.int64)
    mask = np.zeros(len(idx), dtype=bool)
    for t in s["answer_ms"].astype(np.int64):
        mask |= (idx > t - TYPE_WINDOW_MIN * MIN_MS) & (idx <= t)
    tired_a = z.loc[mask]
    out.update(z_all=z.mean(), z_now=tired_now.mean(), n_now=len(tired_now),
               z_a=tired_a.mean(), n_a=len(tired_a), n_tired_reports=len(s))
    return out


def top_type(zmean: pd.Series | None, n: int, min_n: int = 30, min_z: float = 0.5) -> str:
    if zmean is None or n < min_n or zmean.dropna().empty:
        return f"判定中（{n}分）"
    m = zmean.dropna().idxmax()
    if zmean[m] < min_z:
        return f"安定型（いちばん {SHORT[m]} {zmean[m]:+.2f}）"
    return f"{TYPES[m]}（{SHORT[m]} {zmean[m]:+.2f}）"


# ----------------------------------------------------------------------
# 3. まとめて出す
# ----------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sqlite", help="Supabase ではなく、この SQLite（data/fatigue.db など）から読む")
    args = ap.parse_args()

    t0 = time.time()
    if args.sqlite:
        data = load_sqlite(args.sqlite)
    else:
        url = os.getenv("SUPABASE_DB_URL")
        if not url:
            print("SUPABASE_DB_URL が .env にありません（Supabase の画面の「Connect」→ Session pooler の URI）")
            return 1
        data = load_postgres(url)
    uids = sorted(data["key_presses"]["user_id"].unique(), key=lambda u: -int((data["key_presses"]["user_id"] == u).sum()))
    print(f"読み込み：{len(uids)}人、キー {len(data['key_presses']):,} 回、自己申告 {len(data['self_reports'])} 件（{time.time() - t0:.0f}秒）\n")

    people = {}
    with tempfile.TemporaryDirectory() as d:
        for i, uid in enumerate(uids):
            label = chr(ord("A") + i)
            print(f"{label} を計算中…", flush=True)
            people[label] = analyze_person(data, uid, Path(d))

    rows = []
    out_dir = config.DATA_DIR / "analysis"
    print("\n=== 1. 人ごと：記録の量と回帰（自己申告 60 件で回帰に切り替え。少ないうちは参考） ===")
    head = f"{'':3}{'日':>3}{'キー':>8}{'申告':>5}{'当てはまり':>10}  " + "".join(f"{SHORT[m]:>8}" for m in METRICS)
    print(head)
    print(f"{'手で決めた重み':<26}" + "".join(f"{config.SCORE_WEIGHTS[m]:>11.2f}" for m in METRICS))
    for label, p in people.items():
        if p is None:
            continue
        fit = p.get("fit")
        r = f"{fit['r']:.2f}" if fit and fit["r"] is not None else "−"
        w = "".join(f"{fit['weights'][m]:>11.2f}" for m in METRICS) if fit else "  （申告が少なくて回帰できない）"
        print(f"{label:3}{p['days']:>3}{p['keys']:>9,}{p.get('n', 0):>5}{r:>10}  {w}")
        rows.append({"person": label, "days": p["days"], "keys": p["keys"], "reports": p.get("n", 0),
                     "r": fit["r"] if fit else None, **({f"w_{m}": fit["weights"][m] for m in METRICS} if fit else {}),
                     "type_now": top_type(p.get("z_now"), p.get("n_now", 0)),
                     "type_a": top_type(p.get("z_a"), p.get("n_a", 0)),
                     "tired_reports": p.get("n_tired_reports", 0)})

    # 全員まとめて
    Xs = [(lab, p["X"], p["y"]) for lab, p in people.items() if p and p.get("n", 0) >= 5]
    print("\n=== 2. 全員まとめた回帰 ===")
    if len(Xs) >= 2:
        X = np.vstack([x for _, x, _ in Xs])
        y = np.concatenate([v for _, _, v in Xs])
        fit = fit_weights(X, y)
        print(f"使った自己申告：{len(y)} 件（{len(Xs)}人）  当てはまり（同じデータ）：{fit['r']:.2f}")
        print("全員の重み：" + "  ".join(f"{SHORT[m]} {fit['weights'][m]:.2f}" for m in METRICS))
        # ほかの人で作った重みで、その人を当てる（新しい人に使えるか）
        print("\nほかの人のデータで作った重みで、その人の自己申告をどれくらい当てられるか（相関）：")
        for lab, x, v in Xs:
            others = [(xx, vv) for l2, xx, vv in Xs if l2 != lab]
            f2 = fit_weights(np.vstack([o[0] for o in others]), np.concatenate([o[1] for o in others]))
            hand = x @ np.array([config.SCORE_WEIGHTS[m] for m in METRICS])
            pred = x @ np.array([f2["weights"][m] for m in METRICS]) if f2 else None
            r_other = np.corrcoef(pred, v)[0, 1] if pred is not None and pred.std() > 0 and v.std() > 0 else float("nan")
            r_hand = np.corrcoef(hand, v)[0, 1] if hand.std() > 0 and v.std() > 0 else float("nan")
            print(f"  {lab}：ほかの人の重み {r_other:+.2f}   手で決めた重み {r_hand:+.2f}   （{len(v)}件）")
        out_dir.mkdir(parents=True, exist_ok=True)
        pd.DataFrame([{"metric": m, "weight": fit["weights"][m], "coef": fit["coef"][m]} for m in METRICS]).to_csv(
            out_dir / "team_weights.csv", index=False)
        print("\n=== 3. 自己申告と、指標のズレのいっしょに動く度合い（全員、相関） ===")
        for j, m in enumerate(METRICS):
            c = np.corrcoef(X[:, j], y)[0, 1] if X[:, j].std() > 0 else float("nan")
            print(f"  {SHORT[m]:<8}{c:+.2f}")
    else:
        print("自己申告が 5 件以上ある人が 2人未満なので、まとめた回帰はできません")

    print("\n=== 4. ○○型：今の決め方（スコア 60 以上の分）と、案 A（「疲れた」と答えた前 15 分） ===")
    for row in rows:
        print(f"  {row['person']}：今 → {row['type_now']}   案A → {row['type_a']}   （「疲れた」の申告 {row['tired_reports']} 回）")
    out_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(out_dir / "team_people.csv", index=False)
    print(f"\n保存：{out_dir}/team_people.csv, team_weights.csv（{time.time() - t0:.0f}秒）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
