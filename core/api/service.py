"""API が返すデータを作る部分（Issue #12）。FastAPI に依存しないので、ここだけでテストできる。

計算の中身は書かない。#8 features、#9 baseline、#10 score、#11 suggest の関数を呼んで、
docs/api.md の形にそろえるだけ。まだできていない関数は「まだない」として扱い、API は落とさない。

各関数が返すのは JSON にそのまま変えられる dict / list。キーは snake_case、時刻は UTC ミリ秒（*_ms）。
"""

from __future__ import annotations

import logging
import math
from datetime import date, timedelta
from typing import Any, Callable

from core import config
from core.storage.db import KEY_DETAILS, Database, now_ms

log = logging.getLogger(__name__)

LEVELS = tuple(name for name, _ in config.SCORE_LEVELS)   # calm〜exhausted の5段階（#10）
METRICS = ("delete_rate", "iki_median_ms", "iki_iqr_ms", "hold_median_ms", "long_pause_count", "app_switch_count")
DAY_MS = 24 * 60 * 60 * 1000
MIN_MS = 60_000


class ApiError(Exception):
    """docs/api.md のエラーの形 {"error": {"code", "message"}} で返すための例外。"""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


# ----------------------------------------------------------------------
# まだできていないかもしれない計算の関数を、あれば使う
# ----------------------------------------------------------------------
def _optional(module: str, name: str) -> Callable | None:
    try:
        mod = __import__(f"core.analysis.{module}", fromlist=[name])
    except ImportError:
        return None
    return getattr(mod, name, None)


def _clean(v: Any) -> Any:
    """NaN や numpy の数を、JSON にできる普通の値に直す。"""
    if v is None:
        return None
    if hasattr(v, "item"):
        v = v.item()
    if isinstance(v, float) and math.isnan(v):
        return None
    return v


class Service:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.user_id = db.user_id
        self.started_ms = now_ms()     # 記録（この API）を起動した時刻。「起動した直後は元気」に使う

    # ------------------------------------------------------------------
    # 記録の状態
    # ------------------------------------------------------------------
    @staticmethod
    def recording() -> bool:
        return not config.PAUSE_FLAG_PATH.exists()

    def pause(self) -> dict:
        config.PAUSE_FLAG_PATH.parent.mkdir(parents=True, exist_ok=True)
        config.PAUSE_FLAG_PATH.touch()
        return {"ok": True, "recording": False}

    def resume(self) -> dict:
        config.PAUSE_FLAG_PATH.unlink(missing_ok=True)
        return {"ok": True, "recording": True}

    # ------------------------------------------------------------------
    # 今の状態 GET /status
    # ------------------------------------------------------------------
    def _latest_score(self) -> dict | None:
        fn = _optional("score", "get_latest_score")
        if fn is None:
            return None
        try:
            return fn(self.user_id, db_path=self.db.path)
        except Exception:
            log.exception("get_latest_score でエラー")
            return None

    def _learning(self) -> dict:
        """基準（#9）ができるまでの進み具合。#9 の「最初の記録から1日」「判定保留でない分が120分」に合わせる。

        eta_ms：1日たつ時刻（判定保留でない最初の分 + 1日）。まだ1分もなければ None
        """
        with self.db._lock:
            first_ms, n = self.db._conn.execute(
                "SELECT MIN(minute_ms), COUNT(*) FROM features_1min WHERE user_id = ? AND pending = 0",
                (self.user_id,),
            ).fetchone()
        return {
            "eta_ms": None if first_ms is None else int(first_ms) + config.BASELINE_MIN_DAYS * DAY_MS,
            "minutes": int(n or 0),
            "minutes_needed": config.BASELINE_MIN_MINUTES,
        }

    def _held_score(self) -> dict | None:
        """起動してから出た、いちばん新しい「判定保留でない」スコア。なければ None。"""
        try:
            with self.db._lock:
                row = self.db._conn.execute(
                    "SELECT minute_ms, score, level, reason, top_metric FROM scores "
                    "WHERE user_id = ? AND pending = 0 AND score IS NOT NULL AND minute_ms >= ? "
                    "ORDER BY minute_ms DESC LIMIT 1",
                    (self.user_id, self.started_ms - config.FEATURE_WINDOW_MIN * 60_000),
                ).fetchone()
        except Exception:   # scores テーブルがまだない など
            return None
        if row is None:
            return None
        return dict(zip(("minute_ms", "score", "level", "reason", "top_metric"), row))

    def status(self) -> dict:
        s = self._latest_score() or {}
        baseline_ready = bool(s.get("baseline_ready", bool(s)))
        pending = bool(s.get("pending", False))
        has_score = baseline_ready and not pending and s.get("score") is not None
        shown = s if has_score else {}
        held = None
        # 打っていない（判定保留）ときも段階は出しておく（12/16 チームで決定）
        #   起動してからスコアが出ていれば、その前回の段階（held = "last"）
        #   起動した直後でまだ出ていなければ config.START_LEVEL（少し疲れ。held = "start"）。打ったデータがたまれば、いつも通りに変わる
        if baseline_ready and not has_score:
            last = self._held_score()
            if last is not None:
                shown, held = last, "last"
            else:
                shown, held = {"level": config.START_LEVEL}, "start"
        level = shown.get("level")
        if level is not None and level not in LEVELS:
            log.warning("知らない level です: %r", level)
        return {
            "score": _clean(shown.get("score")),
            "level": level,
            "reason": shown.get("reason"),
            "top_metric": shown.get("top_metric"),
            "pending": pending,
            # 判定保留のときに代わりに出している段階：last（前回の段階）／start（起動した直後）／None
            "held": held,
            "baseline_ready": baseline_ready,
            "baseline_team": bool(s.get("baseline_team")),   # 自分の基準ができるまで、チームの基準で比べている
            "updated_ms": _clean(s.get("minute_ms") or s.get("updated_ms")),
            "recording": self.recording(),
            # 基準がまだないときだけ：いつごろスコアが出るか（ある間は None）
            "learning": None if baseline_ready else self._learning(),
        }

    # ------------------------------------------------------------------
    # 今日の推移 GET /history
    # ------------------------------------------------------------------
    def history(self, from_ms: int | None = None, to_ms: int | None = None) -> list[dict]:
        to_ms = to_ms if to_ms is not None else now_ms()
        from_ms = from_ms if from_ms is not None else to_ms - DAY_MS
        if from_ms >= to_ms:
            raise ApiError(400, "bad_range", "from_ms は to_ms より前にしてください")
        fn = _optional("score", "get_scores")
        if fn is None:
            return []
        rows = fn(self.user_id, from_ms, to_ms, db_path=self.db.path)
        if hasattr(rows, "to_dict"):
            rows = rows.to_dict("records")
        return [
            {
                "minute_ms": _clean(r.get("minute_ms")),
                "score": _clean(r.get("score")),
                "level": r.get("level"),
                "pending": bool(r.get("pending", False)),
            }
            for r in rows
        ]

    # ------------------------------------------------------------------
    # ものさし GET /metrics
    # ------------------------------------------------------------------
    def _latest_features(self) -> dict | None:
        with self.db._lock:
            rows = self.db._conn.execute(
                "SELECT * FROM features_1min WHERE user_id = ? ORDER BY minute_ms DESC LIMIT 1", (self.user_id,)
            ).fetchall()
        return dict(rows[0]) if rows else None

    def metrics(self) -> dict:
        get_baseline = _optional("baseline", "get_baseline")
        base = get_baseline(self.user_id, db_path=self.db.path) if get_baseline else None
        feat = self._latest_features() or {}
        out = []
        for m in METRICS:
            b = (base or {}).get(m) or {}
            median, mad = _clean(b.get("median")), _clean(b.get("mad"))
            value = _clean(feat.get(m))
            z = None
            if value is not None and median is not None and mad:
                z = (value - median) / mad
            out.append({
                "metric": m,
                "value": value,
                "median": median,
                "mad": mad,
                # 普段の範囲：中央値 ± MAD（画面のものさしの帯に使う）
                "low": None if median is None or mad is None else median - mad,
                "high": None if median is None or mad is None else median + mad,
                "z": None if z is None else round(z, 3),
            })
        return {
            "minute_ms": _clean(feat.get("minute_ms")),
            "pending": bool(feat.get("pending", 0)),
            "baseline_ready": base is not None,
            "metrics": out,
        }

    # ------------------------------------------------------------------
    # 詳細画面 GET /detail（#17）、今日の休憩 GET /breaks
    # ------------------------------------------------------------------
    def detail(self, now: int | None = None) -> dict:
        fn = _optional("detail", "detail")
        if fn is None:
            raise ApiError(501, "not_ready", "詳細画面の計算（#17）はまだできていません")
        return fn(self.user_id, now if now is not None else now_ms(), db_path=self.db.path)

    def breaks(self, from_ms: int | None = None, to_ms: int | None = None) -> list[dict]:
        to_ms = to_ms if to_ms is not None else now_ms()
        from_ms = from_ms if from_ms is not None else to_ms - DAY_MS
        if from_ms >= to_ms:
            raise ApiError(400, "bad_range", "from_ms は to_ms より前にしてください")
        fn = _optional("detail", "breaks")
        if fn is None:
            return []
        return fn(self.user_id, from_ms, to_ms, db_path=self.db.path)

    # ------------------------------------------------------------------
    # 提案 GET /suggestion、POST /suggestion/try
    # ------------------------------------------------------------------
    def suggestion(self) -> dict:
        st = self.status()
        if st["level"] is None:
            return {"suggestion": None, "level": None}
        fn = _optional("suggest", "suggest")
        if fn is None:
            return {"suggestion": None, "level": st["level"]}
        s = fn(st["level"], user_id=self.user_id, db_path=self.db.path, assignments=self._assignments(),
               events=self._events()) or None
        return {"suggestion": s, "level": st["level"]}

    @staticmethod
    def _events() -> list[dict] | None:
        """カレンダーの予定（#37）。取れなくても提案は出す。"""
        try:
            from core import schedule

            return schedule.load_events(now_ms())
        except Exception:
            log.exception("カレンダーの予定を読めませんでした")
            return None

    @staticmethod
    def _assignments() -> list[dict] | None:
        """クラスルームの課題（#36）。取れなくても提案は出す。"""
        try:
            from core import classroom

            return classroom.load_assignments(now_ms())
        except Exception:
            log.exception("クラスルームの課題を読めませんでした")
            return None

    def open_assignment(self, body: dict) -> dict:
        """POST /assignments/open：課題のクラスルームのページをブラウザで開く。"""
        from core import classroom

        aid = body.get("id")
        if not isinstance(aid, str) or not aid:
            raise ApiError(400, "bad_request", "id（課題の番号）を入れてください")
        try:
            return {"ok": True, **classroom.open_in_browser(aid, now_ms())}
        except LookupError as e:
            raise ApiError(404, "not_found", str(e)) from e
        except ValueError as e:
            raise ApiError(400, "bad_request", str(e)) from e

    def try_suggestion(self, body: dict) -> dict:
        fn = _optional("suggest", "record_try")
        if fn is None:
            raise ApiError(501, "not_ready", "提案の記録（#11）はまだできていません")
        try:
            return {"ok": True, **(fn(self.user_id, body, db_path=self.db.path) or {})}
        except ValueError as e:
            raise ApiError(400, "bad_request", str(e)) from e
        except LookupError as e:
            raise ApiError(404, "not_found", str(e)) from e

    # ------------------------------------------------------------------
    # 自己申告 POST /self-report
    # ------------------------------------------------------------------
    def report_streak(self) -> dict:
        """今日が未回答なら昨日までの連続回答日数を返す。"""
        with self.db._lock:
            days = {row[0] for row in self.db._conn.execute(
                "SELECT DISTINCT date(answer_ms / 1000, 'unixepoch', 'localtime') "
                "FROM self_reports WHERE user_id = ? AND response = 'answered'",
                (self.user_id,),
            )}
        day = date.today()
        if day.isoformat() not in days:
            day -= timedelta(days=1)
        count = 0
        while day.isoformat() in days:
            count += 1
            day -= timedelta(days=1)
        return {"days": count}

    def self_report(self, body: dict) -> dict:
        response = body.get("response")
        prompt_ms = body.get("prompt_ms")
        if not isinstance(prompt_ms, int):
            raise ApiError(400, "bad_request", "prompt_ms（聞いた時刻、UTCミリ秒）を入れてください")
        if response == "answered":
            fatigue = body.get("fatigue")
            if not isinstance(fatigue, int) or isinstance(fatigue, bool) or not 0 <= fatigue <= 100:
                raise ApiError(400, "bad_request", "fatigue は 0〜100 の整数にしてください")
            answer_ms = body.get("answer_ms")
            rid = self.db.add_answered_report(prompt_ms=prompt_ms, fatigue=fatigue,
                                              answer_ms=answer_ms if isinstance(answer_ms, int) else None)
        elif response == "ignored":
            rid = self.db.add_ignored_report(prompt_ms=prompt_ms)
        else:
            raise ApiError(400, "bad_request", "response は answered か ignored にしてください")
        return {"ok": True, "id": rid}

    # ------------------------------------------------------------------
    # 生ログ GET /logs/recent（何を記録しているかを見せる）
    # ------------------------------------------------------------------
    def recent_logs(self, limit: int = 50) -> list[dict]:
        limit = max(1, min(int(limit), 500))
        rows = self.db.recent("key_presses", limit)
        return [{"down_ms": r["down_ms"], "up_ms": r["up_ms"], "key_detail": r["key_detail"]} for r in rows]

    @staticmethod
    def key_details() -> list[str]:
        return list(KEY_DETAILS)


# ----------------------------------------------------------------------
# 1分ごとの計算（#8 → #9 → #10 → #11）
# ----------------------------------------------------------------------
# 最後に基準（#9）を作り直そうとした時刻（user_id ごと）。起動した直後は1回目をすぐ行う
# まだ基準が1つもないあいだは、毎分ためす（条件がそろったらすぐスコアに切り替わるように）
_last_baseline_ms: dict[str, int] = {}


def run_pipeline(db: Database, now: int | None = None) -> dict:
    """直近の features_1min を計算して保存し、1時間に1回は基準を作り直し、スコアを更新する。
    まだない関数は飛ばす。何をしたかを返す。"""
    now = now if now is not None else now_ms()
    done: dict[str, Any] = {}
    compute = _optional("features", "compute_features")
    save = _optional("features", "save_features")
    if compute and save:
        # 前回から抜けた分も埋まるように、少し前から計算し直す（同じ分は上書きされる）
        start = now - 5 * MIN_MS
        df = compute(db.user_id, start, now, db_path=db.path)
        done["features"] = save(df, db_path=db.path)
    update_base = _optional("baseline", "update_baseline")
    get_base = _optional("baseline", "get_baseline")
    last = _last_baseline_ms.get(db.user_id)
    no_baseline_yet = get_base is not None and get_base(db.user_id, db_path=db.path, team=False) is None   # チームの基準で動いていても、自分の基準ができるまでは毎分試す
    if update_base and (last is None or no_baseline_yet or now - last >= config.BASELINE_UPDATE_MIN * MIN_MS):
        _last_baseline_ms[db.user_id] = now      # 失敗しても、次に試すのは1時間後（基準がまだないときは1分後）
        try:
            # データが足りないうちは None（何も書かない）
            done["baseline"] = update_base(db.user_id, now_ms=now, db_path=db.path) is not None
        except Exception:
            log.exception("update_baseline でエラー")
    update = _optional("score", "update_scores")
    if update:
        try:
            done["scores"] = update(db.user_id, now, db_path=db.path)
        except Exception:
            log.exception("update_scores でエラー")
    try:
        from core import classroom   # 1時間に1回、クラスルームの課題を取りなおす（#36）

        done["classroom"] = classroom.refresh_if_stale(now)
    except Exception:
        log.exception("クラスルームの課題の取りなおしでエラー")
    try:
        from core import schedule   # 10分に1回、カレンダーの予定を取りなおす（#37）

        done["calendar"] = schedule.refresh_if_stale(now)
    except Exception:
        log.exception("カレンダーの予定の取りなおしでエラー")
    return done
