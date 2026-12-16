"""詳細画面の中身（Issue #17）：疲れ方のタイプ、疲れやすい時間、明日の予測、今日の休憩。

どれも記録（features_1min・baseline・scores・self_reports・gaps）を読んで計算するだけで、DB には何も書かない。
DB は読み取り専用で開くので、記録中のデータを壊さない。数の決まりは core/config.py の DETAIL_*。

疲れ方のタイプ（fatigue_type）
  ・「疲れているとき」＝ スコアが DETAIL_TIRED_SCORE 以上の分 ＋ 自己申告が DETAIL_TIRED_VAS 以上だった
    ときの、答える前の15分（DETAIL_REPORT_WINDOW_MIN）
  ・その分の6つの指標の「普段からのズレ」（#10 と同じ z。向きをそろえ ±3 に切る）を平均し、
    いちばん大きい指標でタイプを決める（タイプの名前は画面の format.js）
  ・基準がない、または「疲れているとき」が DETAIL_TYPE_MIN_MINUTES 分より少ないうちは「判定中」（learning）

疲れやすい時間（peak_hours）
  ・直近 DETAIL_PEAK_DAYS 日のスコアを、時間帯（日本時間）ごとに平均する。9時〜20時の12本
  ・棒の濃さ（level 0〜3）は、本人の時間帯の中で低い〜高いを4段階にしたもの

明日の予測（forecast）
  ・明日と同じ曜日の、過去 DETAIL_FORECAST_WEEKS 週ぶんのスコアを時間帯ごとに平均する（本人の過去データ）
  ・帯（low〜high）は、その時間帯の分ごとのスコアの 25%〜75%
  ・rest_hour：同じ曜日に、作業の途中で記録が止まっていた（休憩した）時間がいちばん長い時間帯
  ・カレンダーの予定（events）は core.schedule から（#37）。使っていなければ空のリスト

今日の休憩（breaks）
  ・gaps のうち DETAIL_BREAK_MIN 分以上のもの。今日のグラフの「休憩」の線に使う
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from core import config
from core.analysis.baseline import get_baseline
from core.analysis.score import z_scores

log = logging.getLogger(__name__)

MIN_MS = 60_000
DAY_MS = 24 * 60 * MIN_MS
METRICS = list(config.SCORE_WEIGHTS)


def _tz() -> ZoneInfo:
    return ZoneInfo(config.LOCAL_TZ)


def _connect(db_path: Path | str | None) -> sqlite3.Connection:
    """読み取り専用で開く（記録中の DB に書き込まない）。"""
    path = Path(db_path or config.DB_PATH).resolve()
    return sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)


def _query(db_path, sql: str, params: tuple) -> pd.DataFrame:
    conn = _connect(db_path)
    try:
        return pd.read_sql_query(sql, conn, params=params)
    except (sqlite3.OperationalError, pd.errors.DatabaseError):   # テーブルがまだない
        return pd.DataFrame()
    finally:
        conn.close()


def _local(ms: pd.Series) -> pd.Series:
    """UTC ミリ秒 → 日本時間の時刻。"""
    return pd.to_datetime(ms.astype("int64"), unit="ms", utc=True).dt.tz_convert(_tz())


def _round(v, digits: int = 1):
    return None if v is None or pd.isna(v) else round(float(v), digits)


# ----------------------------------------------------------------------
# 疲れ方のタイプ
# ----------------------------------------------------------------------
def _tired_minutes(user_id: str, since: int, until: int, db_path) -> set[int]:
    """「疲れているとき」の minute_ms の集まり（スコアが高い分 ＋ 自己申告が高かった前の15分）。"""
    scores = _query(
        db_path,
        "SELECT minute_ms FROM scores WHERE user_id = ? AND minute_ms > ? AND minute_ms <= ? "
        "AND pending = 0 AND score >= ?",
        (user_id, since, until, config.DETAIL_TIRED_SCORE),
    )
    tired = set(scores["minute_ms"].astype(int)) if not scores.empty else set()
    reports = _query(
        db_path,
        "SELECT answer_ms FROM self_reports WHERE user_id = ? AND response = 'answered' "
        "AND answer_ms > ? AND answer_ms <= ? AND fatigue >= ?",
        (user_id, since, until, config.DETAIL_TIRED_VAS),
    )
    window = config.DETAIL_REPORT_WINDOW_MIN * MIN_MS
    for answer_ms in (reports["answer_ms"].astype(int) if not reports.empty else []):
        end = answer_ms - answer_ms % MIN_MS            # 答えた時刻を含む分の区切り
        tired.update(range(end - window + MIN_MS, end + MIN_MS, MIN_MS))
    return tired


def fatigue_type(user_id: str, now_ms: int, db_path: Path | str | None = None) -> dict:
    """疲れているときに、普段からいちばんズレる指標。

    {"status": "ready"|"learning", "metric": "delete_rate"|None, "tired_minutes": 42,
     "minutes_needed": 30, "z": {"delete_rate": 1.8, ...}}
    """
    out = {"status": "learning", "metric": None, "tired_minutes": 0,
           "minutes_needed": config.DETAIL_TYPE_MIN_MINUTES, "z": {}}
    baseline = get_baseline(user_id, db_path=db_path)
    if not baseline:
        return out
    since = now_ms - config.DETAIL_TYPE_DAYS * DAY_MS
    tired = _tired_minutes(user_id, since, now_ms, db_path)
    if not tired:
        return out
    feats = _query(
        db_path,
        f"SELECT minute_ms, {', '.join(METRICS)} FROM features_1min "
        "WHERE user_id = ? AND minute_ms > ? AND minute_ms <= ? AND pending = 0",
        (user_id, since, now_ms),
    )
    if feats.empty:
        return out
    feats = feats[feats["minute_ms"].astype(int).isin(tired)]
    out["tired_minutes"] = len(feats)
    if not len(feats):
        return out
    z = pd.DataFrame([z_scores(rec, baseline) for rec in feats.to_dict("records")]).mean()
    out["z"] = {m: _round(z[m], 2) for m in METRICS if m in z and not pd.isna(z[m])}
    if len(feats) < config.DETAIL_TYPE_MIN_MINUTES or not out["z"]:
        return out
    top = max(out["z"], key=out["z"].get)
    if out["z"][top] <= 0:              # どの指標も普段と変わらないなら、まだ決めない
        return out
    out.update(status="ready", metric=top)
    return out


# ----------------------------------------------------------------------
# 疲れやすい時間
# ----------------------------------------------------------------------
def _scores_by_hour(user_id: str, since: int, until: int, db_path) -> pd.DataFrame:
    """スコアが出た分を読み、日本時間の date・weekday・hour をつける。"""
    df = _query(
        db_path,
        "SELECT minute_ms, score FROM scores WHERE user_id = ? AND minute_ms >= ? AND minute_ms < ? "
        "AND pending = 0 AND score IS NOT NULL",
        (user_id, since, until),
    )
    if df.empty:
        return pd.DataFrame(columns=["minute_ms", "score", "date", "weekday", "hour"])
    local = _local(df["minute_ms"])
    return df.assign(score=df["score"].astype(float), date=local.dt.date,
                     weekday=local.dt.weekday, hour=local.dt.hour)


def _levels(means: dict[int, float | None]) -> dict[int, int]:
    """時間帯ごとの平均を、本人の中で低い〜高いの4段階（0〜3）にする。データなしは 0。"""
    vals = [v for v in means.values() if v is not None]
    if not vals:
        return {h: 0 for h in means}
    lo, hi = min(vals), max(vals)
    out = {}
    for h, v in means.items():
        if v is None:
            out[h] = 0
        elif hi - lo < 1e-9:
            out[h] = 1
        else:
            out[h] = int(round(3 * (v - lo) / (hi - lo)))
    return out


def peak_hours(user_id: str, now_ms: int, db_path: Path | str | None = None) -> dict:
    """直近の時間帯ごとの平均スコア。

    {"status": "ready"|"learning", "peak_hour": 15, "minutes": 840, "minutes_needed": 60,
     "hours": [{"hour": 9, "mean": 31.2, "minutes": 70, "level": 0}, ...]}
    """
    hours = config.DETAIL_PEAK_HOURS
    df = _scores_by_hour(user_id, now_ms - config.DETAIL_PEAK_DAYS * DAY_MS, now_ms + 1, db_path)
    df = df[df["hour"].isin(hours)]
    grouped = df.groupby("hour")["score"].agg(["mean", "count"]) if len(df) else pd.DataFrame()
    means, counts = {}, {}
    for h in hours:
        n = int(grouped.loc[h, "count"]) if h in grouped.index else 0
        counts[h] = n
        means[h] = float(grouped.loc[h, "mean"]) if n >= config.DETAIL_HOUR_MIN_MINUTES else None
    levels = _levels(means)
    total = int(sum(counts.values()))
    ready = total >= config.DETAIL_PEAK_MIN_MINUTES and any(v is not None for v in means.values())
    peak = max((h for h in hours if means[h] is not None), key=lambda h: means[h], default=None)
    return {
        "status": "ready" if ready else "learning",
        "peak_hour": peak if ready else None,
        "minutes": total,
        "minutes_needed": config.DETAIL_PEAK_MIN_MINUTES,
        "hours": [{"hour": h, "mean": _round(means[h]), "minutes": counts[h], "level": levels[h] if ready else 0}
                  for h in hours],
    }


# ----------------------------------------------------------------------
# 明日の予測
# ----------------------------------------------------------------------
def _gaps(user_id: str, since: int, until: int, db_path) -> pd.DataFrame:
    """since〜until に重なる、DETAIL_BREAK_MIN 分以上の gaps（終わっていないものは until で切る）。"""
    df = _query(
        db_path,
        "SELECT start_ms, end_ms, reason FROM gaps WHERE user_id = ? AND start_ms < ? "
        "AND (end_ms IS NULL OR end_ms > ?) ORDER BY start_ms",
        (user_id, until, since),
    )
    if df.empty:
        return pd.DataFrame(columns=["start_ms", "end_ms", "reason", "ongoing"])
    df["ongoing"] = df["end_ms"].isna()
    df["end_ms"] = df["end_ms"].fillna(until).astype("int64")
    df["start_ms"] = df["start_ms"].astype("int64")
    return df[df["end_ms"] - df["start_ms"] >= config.DETAIL_BREAK_MIN * MIN_MS].reset_index(drop=True)


def _rest_hour(gaps: pd.DataFrame, scores: pd.DataFrame, hours: list[int], n_days: int) -> int | None:
    """作業の途中（その日の最初と最後のスコアの間）で記録が止まっていた時間が、いちばん長い時間帯。

    朝に記録を始める前や夜に止めたあと（作業していないだけ）は休憩に数えない。
    1日あたり平均 DETAIL_BREAK_MIN 分に満たなければ None。
    """
    if gaps.empty or scores.empty or not n_days:
        return None
    span = scores.groupby("date")["minute_ms"].agg(["min", "max"])
    tz = _tz()
    minutes = {h: 0 for h in hours}
    for g in gaps.itertuples():
        day = datetime.fromtimestamp(g.start_ms / 1000, tz).date()
        if day not in span.index or not (span.loc[day, "min"] < g.start_ms and g.end_ms < span.loc[day, "max"]):
            continue
        for t in range(int(g.start_ms) - int(g.start_ms) % MIN_MS, int(g.end_ms), MIN_MS):
            h = datetime.fromtimestamp(t / 1000, tz).hour
            if h in minutes:
                minutes[h] += 1
    best = max(hours, key=lambda h: minutes[h])
    return best if minutes[best] / n_days >= config.DETAIL_BREAK_MIN else None


def _events_for(day, hours: list[int], now_ms: int) -> list[dict]:
    """その日のカレンダーの予定（#37）。取れないときや使っていないときは空。予定の名前はパソコンの中だけで使う。"""
    try:
        from core import schedule

        return schedule.events_for_day(schedule.load_events(now_ms), day, hours)
    except Exception:
        log.exception("カレンダーの予定を読めませんでした")
        return []


def _wmean(values: pd.Series, weights: pd.Series) -> float:
    return float((values * weights).sum() / weights.sum())


def _wquantile(values: pd.Series, weights: pd.Series, q: float) -> float:
    """重みつきの分位点（重みの累積が q を超えたところの値）。"""
    order = values.argsort().to_numpy()
    v, w = values.to_numpy()[order], weights.to_numpy()[order]
    cum = w.cumsum() / w.sum()
    return float(v[min((cum >= q).argmax(), len(v) - 1)])


def _threshold() -> float:
    """「ここからかなり疲れ」の線：tired の上の区切り（very_tired の始まり）。"""
    return float(dict(config.SCORE_LEVELS)["tired"])


def forecast(user_id: str, now_ms: int, db_path: Path | str | None = None) -> dict:
    """明日（日本時間）の時間帯ごとの疲れの予測。

    過去8週の全部の日のスコアを使い、明日と同じ曜日の日は重みを DETAIL_FORECAST_WEEKDAY_WEIGHT 倍にした平均。
    同じ曜日のデータがなくても全部の日の平均になり、データが増えるほど同じ曜日の特徴が強く出る。
    basis：同じ曜日が DETAIL_FORECAST_WEEKDAY_MIN_DAYS 日以上あれば "weekday"（画面「いつもの○曜日」）、なければ "all"（「これまでの平均」）。
    明日のカレンダーの予定（events）は、予測が出せないときも返す。

    {"status": "ready"|"learning", "basis": "weekday"|"all"|None, "date": "2026-12-16", "weekday": 2, "days": 3,
     "minutes": 900, "minutes_needed": 60, "threshold": 60.0,
     "hours": [{"hour": 9, "mean": 22.0, "low": 17.0, "high": 29.0}, ...],
     "peak": {"hour": 17, "score": 72.0} | None, "rest_hour": 15 | None, "events": []}
    """
    tz = _tz()
    hours = config.DETAIL_FORECAST_HOURS
    tomorrow = datetime.fromtimestamp(now_ms / 1000, tz).date() + timedelta(days=1)
    tomorrow_start = datetime(tomorrow.year, tomorrow.month, tomorrow.day, tzinfo=tz)
    since = int((tomorrow_start - timedelta(weeks=config.DETAIL_FORECAST_WEEKS)).timestamp() * 1000)
    until = min(int(tomorrow_start.timestamp() * 1000), now_ms + 1)

    df = _scores_by_hour(user_id, since, until, db_path)
    df = df[df["hour"].isin(hours)].copy()
    same_weekday = df["weekday"] == tomorrow.weekday()
    df["w"] = same_weekday.map({True: config.DETAIL_FORECAST_WEEKDAY_WEIGHT, False: 1.0})

    rows = []
    for h in hours:
        g = df[df["hour"] == h]
        ok = len(g) >= config.DETAIL_HOUR_MIN_MINUTES
        rows.append({"hour": h,
                     "mean": _round(_wmean(g["score"], g["w"])) if ok else None,
                     "low": _round(_wquantile(g["score"], g["w"], 0.25)) if ok else None,
                     "high": _round(_wquantile(g["score"], g["w"], 0.75)) if ok else None})
    ready = len(df) >= config.DETAIL_FORECAST_MIN_MINUTES and any(r["mean"] is not None for r in rows)
    basis = "weekday" if df.loc[same_weekday, "date"].nunique() >= config.DETAIL_FORECAST_WEEKDAY_MIN_DAYS else "all"
    n_days = int(df["date"].nunique())
    peak = max((r for r in rows if r["mean"] is not None), key=lambda r: r["mean"], default=None)

    rest = None
    if ready:
        gaps = _gaps(user_id, since, until, db_path)
        if not gaps.empty:
            rest = _rest_hour(gaps[~gaps["ongoing"]], df, hours, n_days)

    return {
        "status": "ready" if ready else "learning",
        "basis": basis if ready else None,    # weekday = いつもの○曜日、all = これまでの平均
        "date": tomorrow.isoformat(),
        "weekday": tomorrow.weekday(),        # 0 = 月曜 … 6 = 日曜
        "days": n_days,
        "minutes": int(len(df)),
        "minutes_needed": config.DETAIL_FORECAST_MIN_MINUTES,
        "threshold": _threshold(),
        "hours": rows,
        "peak": {"hour": peak["hour"], "score": peak["mean"]} if ready and peak else None,
        "rest_hour": rest,
        "events": _events_for(tomorrow, hours, now_ms),   # 明日のカレンダーの予定（#37）
    }


# ----------------------------------------------------------------------
# 今日の休憩
# ----------------------------------------------------------------------
def breaks(user_id: str, from_ms: int, to_ms: int, db_path: Path | str | None = None) -> list[dict]:
    """from_ms〜to_ms に重なる、DETAIL_BREAK_MIN 分以上の記録の止まり（古い順）。"""
    df = _gaps(user_id, from_ms, to_ms, db_path)
    return [{"start_ms": int(r.start_ms), "end_ms": None if r.ongoing else int(r.end_ms), "reason": r.reason}
            for r in df.itertuples()]


def detail(user_id: str, now_ms: int, db_path: Path | str | None = None) -> dict:
    """詳細画面の全部（GET /detail）。"""
    return {
        "fatigue_type": fatigue_type(user_id, now_ms, db_path=db_path),
        "peak_hours": peak_hours(user_id, now_ms, db_path=db_path),
        "forecast": forecast(user_id, now_ms, db_path=db_path),
    }
