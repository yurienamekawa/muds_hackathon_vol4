"""ダミーデータを作る。本物と同じテーブル構造で、「だんだん疲れていく」様子を仕込む。

本物の記録がたまるまでの間に、スコアの計算・パネルの画面・デモの早送り再生を作るためのもの。

- 書き込み先は data/dummy.db（本物の data/fatigue.db とは別のファイル）。user_id は "dummy"
- Supabase には送らない
- 1日の流れ：9時ごろ開始 → 10時半ごろ短い休憩 → 12時ごろ昼休み（スリープ）→ 15時半ごろ短い休憩 → 18時半ごろ終了
  夜の間は app_off、昼休みは sleep、日によっては休憩を一時停止（paused）にする
- 疲れ（0〜1）は作業を続けるほど上がり、休憩で下がる。14時ごろに少し上がる（昼のあとの眠気）
  疲れが大きいほど：キー間隔が長くばらつく、押している時間が長い、デリートが増える、
  手が止まる時間が増える、アプリの切り替えが増える、マウスがぶれる
- 自己申告（1〜9）も1時間ごとに入れる（疲れ＋ゆらぎ。ときどき「反応なし」）
- 答え合わせ用に、分ごとの本当の疲れを data/dummy_truth.csv に書く

使い方:
    python -m demo.make_dummy_data                 # 3日分（昨日までの3日）
    python -m demo.make_dummy_data --days 5 --seed 7
    python -m demo.make_dummy_data --start 2026-12-01 --days 2 --no-mouse-moves

画面やAPIをダミーで動かすときは、.env を DB_PATH=data/dummy.db、USER_ID=dummy にする。
"""

from __future__ import annotations

import argparse
import csv
import math
import random
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from core.storage.db import DATA_DIR, Database

JST = ZoneInfo("Asia/Tokyo")
MIN_MS = 60_000

APPS = ["Code", "Google Chrome", "Slack", "Terminal", "Notion", "zoom.us", "Finder"]
APP_WEIGHTS = [30, 30, 12, 10, 8, 4, 6]


def ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


class DayPlan:
    """1日の予定（作業の区間と休憩）と、分ごとの疲れ。"""

    def __init__(self, rng: random.Random, day: date, carry: float, paused_break: bool) -> None:
        def at(h, m, jitter_min=(0, 0)):
            base = datetime(day.year, day.month, day.day, h, m, tzinfo=JST)
            return base + timedelta(minutes=rng.uniform(*jitter_min))

        self.start = at(9, 0, (-20, 30))
        self.end = at(18, 30, (-30, 75))
        b1 = at(10, 30, (-15, 20)); b1e = b1 + timedelta(minutes=rng.uniform(8, 15))
        lunch = at(12, 0, (-10, 20)); lunch_e = lunch + timedelta(minutes=rng.uniform(45, 70))
        b2 = at(15, 30, (-20, 20)); b2e = b2 + timedelta(minutes=rng.uniform(8, 15))

        # 休憩：(始まり, 終わり, gaps に書く理由。None は記録したまま手を止めるだけ)
        self.breaks = [
            (b1, b1e, None),
            (lunch, lunch_e, "sleep"),
            (b2, b2e, "paused" if paused_break else None),
        ]
        self.workload = rng.uniform(0.8, 1.4)   # その日の忙しさ

        # 分ごとの疲れを計算する
        self.minutes: list[tuple[datetime, float, bool]] = []   # (時刻, 疲れ, 作業中か)
        f = 0.08 + carry
        t = self.start
        while t < self.end:
            brk = next((b for b in self.breaks if b[0] <= t < b[1]), None)
            if brk is None:
                f += self.workload * 0.0016 * (1 + 0.8 * f)          # 続けるほど上がりやすい
            else:
                tau = 45 if brk[2] == "sleep" else 18                   # 休むと下がる
                f *= math.exp(-1 / tau)
            hour = t.hour + t.minute / 60
            dip = 0.12 * math.exp(-((hour - 14.3) / 0.9) ** 2)       # 昼のあとの眠気
            self.minutes.append((t, min(1.0, max(0.0, f + dip)), brk is None))
            t += timedelta(minutes=1)
        self.final_f = f

    def fatigue_at(self, ts_ms: int) -> float:
        i = (ts_ms - ms(self.start)) // MIN_MS
        i = max(0, min(len(self.minutes) - 1, int(i)))
        return self.minutes[i][1]

    def work_intervals(self) -> list[tuple[int, int]]:
        out, cur = [], ms(self.start)
        for b0, b1, _ in self.breaks:
            out.append((cur, ms(b0)))
            cur = ms(b1)
        out.append((cur, ms(self.end)))
        return [(a, b) for a, b in out if b > a]


class Generator:
    def __init__(self, rng: random.Random, mouse_moves: bool) -> None:
        self.rng = rng
        self.mouse_moves_on = mouse_moves
        self.keys: list[tuple] = []
        self.moves: list[tuple] = []
        self.clicks: list[tuple] = []
        self.scrolls: list[tuple] = []
        self.apps: list[tuple] = []
        self.pos = [800.0, 500.0]
        self.app = "Code"

    # --- キー ---------------------------------------------------------
    def _key_kind(self, f: float) -> str:
        r = self.rng.random()
        table = [
            (0.04 + 0.06 * f, "backspace"), (0.004 + 0.004 * f, "delete"),
            (0.15, "space"), (0.03, "enter"), (0.025 + 0.02 * f, "arrow"),
            (0.012, "shift"), (0.012, "cmd"), (0.003, "option"), (0.003, "control"),
            (0.012, "eisu"), (0.012, "kana"), (0.006, "tab"), (0.002 + 0.003 * f, "esc"),
            (0.004, "other"),
        ]
        acc = 0.0
        for p, kind in table:
            acc += p
            if r < acc:
                return kind
        return "char"

    def typing(self, t: int, until: int, f: float) -> int:
        rng = self.rng
        median_iki = 170 * (1 + 0.7 * f)                 # キー間隔の中央値（ミリ秒）
        sigma = 0.35 + 0.30 * f                           # ばらつき
        hold_mean, hold_sd = 92 + 30 * f, 14 + 14 * f     # 押している時間
        burst_end = min(until, t + int(rng.uniform(4, 45) * 1000))
        while t < burst_end:
            kind = self._key_kind(f)
            n = 1
            if kind == "backspace":                       # 消すときは何回か続けて消す
                n = 1 + int(rng.expovariate(1 / (0.4 + 1.6 * f)))
            for _ in range(n):
                hold = max(35, int(rng.gauss(hold_mean, hold_sd)))
                self.keys.append((t, t + hold, kind))
                t += max(40, int(median_iki * math.exp(rng.gauss(0, sigma))))
                if kind == "backspace":
                    t -= int(median_iki * 0.4)            # 連続した消去は速い
            if rng.random() < 0.01 + 0.03 * f:            # ふと手が止まる
                t += int(rng.uniform(1.5, 6) * 1000)
        return t

    # --- マウス -------------------------------------------------------
    def mouse(self, t: int, until: int, f: float) -> int:
        rng = self.rng
        end = min(until, t + int(rng.uniform(2, 15) * 1000))
        while t < end:
            target = (rng.uniform(0, 1600), rng.uniform(0, 1000))
            steps = int(rng.uniform(6, 30) * (1 + 0.4 * f))   # 疲れると狙うのに時間がかかる
            x0, y0 = self.pos
            for i in range(1, steps + 1):
                a = i / steps
                ease = a * a * (3 - 2 * a)
                jitter = 2 + 10 * f
                x = x0 + (target[0] - x0) * ease + rng.gauss(0, jitter)
                y = y0 + (target[1] - y0) * ease + rng.gauss(0, jitter)
                if self.mouse_moves_on:
                    self.moves.append((t, int(x), int(y)))
                t += 50
            self.pos = [target[0], target[1]]
            r = rng.random()
            if r < 0.55:
                self.clicks.append((t, "left"))
                if rng.random() < 0.08:                   # ダブルクリック
                    self.clicks.append((t + 120, "left"))
            elif r < 0.60:
                self.clicks.append((t, "right"))
            elif r < 0.85:                                # スクロール
                direction = rng.choice([-1, -1, 1])
                for _ in range(int(rng.uniform(3, 25))):
                    self.scrolls.append((t, int(rng.gauss(0, 2)), direction * int(abs(rng.gauss(12, 6)) + 1)))
                    t += 50
            t += int(rng.uniform(150, 900))
        return t

    def switch_app(self, t: int) -> None:
        new = self.rng.choices(APPS, APP_WEIGHTS)[0]
        if new != self.app:
            self.app = new
            self.apps.append((t, new))

    # --- 作業の区間 ---------------------------------------------------
    def work(self, plan: DayPlan, start: int, end: int) -> None:
        rng = self.rng
        self.apps.append((start, self.app))      # 区間の始まり（起動・復帰）に今のアプリを書く
        t = start
        while t < end:
            f = plan.fatigue_at(t)
            if rng.random() < 0.06 + 0.12 * f:
                self.switch_app(t)
                t += int(rng.uniform(300, 1500))
            r = rng.random()
            if r < 0.45:
                t = self.typing(t, end, f)
            elif r < 0.80:
                t = self.mouse(t, end, f)
            else:                                 # 考えている・読んでいる（手が止まる）
                t += int(rng.uniform(2, 25) * 1000 * (1 + 1.5 * f))
            t += int(rng.uniform(200, 3000) * (1 + f))


def main() -> None:
    parser = argparse.ArgumentParser(description="疲れていく様子を仕込んだダミーデータを作る")
    parser.add_argument("--days", type=int, default=3, help="何日分作るか（初期値 3）")
    parser.add_argument("--start", type=str, default=None, help="最初の日（YYYY-MM-DD、日本時間）。初期値は「昨日までの days 日」")
    parser.add_argument("--seed", type=int, default=42, help="乱数の種（同じ値なら同じデータになる）")
    parser.add_argument("--out", type=Path, default=DATA_DIR / "dummy.db", help="書き込み先（初期値 data/dummy.db）")
    parser.add_argument("--user-id", default="dummy", help='user_id（初期値 "dummy"）')
    parser.add_argument("--no-mouse-moves", action="store_true", help="マウスの移動を入れない（ファイルを小さくする）")
    args = parser.parse_args()

    out: Path = args.out
    if out.resolve() == (DATA_DIR / "fatigue.db").resolve():
        sys.exit("本物の記録のファイル（data/fatigue.db）には書き込みません。--out で別のファイルを指定してください")
    if out.exists():
        if "dummy" not in out.name:
            sys.exit(f"{out} はすでにあります。ダミー用の新しいファイル名を指定してください")
        for suffix in ("", "-wal", "-shm"):
            Path(str(out) + suffix).unlink(missing_ok=True)

    rng = random.Random(args.seed)
    first = (date.fromisoformat(args.start) if args.start
             else datetime.now(JST).date() - timedelta(days=args.days))
    db = Database(user_id=args.user_id, path=out)
    gen = Generator(rng, mouse_moves=not args.no_mouse_moves)
    truth_rows = []
    carry, prev_end = 0.0, None

    for i in range(args.days):
        day = first + timedelta(days=i)
        plan = DayPlan(rng, day, carry, paused_break=(i % 2 == 1))
        start_ms, end_ms = ms(plan.start), ms(plan.end)

        if prev_end is not None:
            db.add_gap("app_off", start_ms=prev_end, end_ms=start_ms)   # 夜の間
        sid = db.start_session("builtin", start_ms=start_ms)
        for b0, b1, reason in plan.breaks:
            if reason is not None:
                db.add_gap(reason, start_ms=ms(b0), end_ms=ms(b1))
        for a, b in plan.work_intervals():
            gen.work(plan, a, b)
        db.end_session(sid, end_ms=end_ms)

        # 自己申告：1時間ごと（作業中のときだけ聞く）
        t = start_ms + int(rng.uniform(20, 50) * MIN_MS)
        while t < end_ms:
            in_work = any(a <= t < b for a, b in plan.work_intervals())
            if in_work:
                f = plan.fatigue_at(t)
                if rng.random() < 0.12 + 0.1 * f:
                    db.add_ignored_report(prompt_ms=t)
                else:
                    level = max(1, min(9, round(1 + 8 * f + rng.gauss(0, 0.8))))
                    db.add_answered_report(prompt_ms=t, level=level, answer_ms=t + int(rng.uniform(2, 25) * 1000))
            t += int(rng.uniform(55, 65) * MIN_MS)

        for m_dt, f, working in plan.minutes:
            truth_rows.append((ms(m_dt), m_dt.strftime("%Y-%m-%d %H:%M"), round(f, 4), int(working)))
        carry = 0.15 * plan.final_f
        prev_end = end_ms

    db.add_key_presses(gen.keys)
    db.add_mouse_moves(gen.moves)
    # クリック・スクロール・アプリは1行ずつ書くと遅いので、まとめて書く
    db._insert_many("mouse_clicks", ("ts_ms", "button"), gen.clicks)
    db._insert_many("mouse_scrolls", ("ts_ms", "dx", "dy"), gen.scrolls)
    db._insert_many("app_switches", ("ts_ms", "app_name"), gen.apps)

    truth_path = out.with_name(out.stem + "_truth.csv")
    with truth_path.open("w", newline="", encoding="utf-8") as fp:
        w = csv.writer(fp)
        w.writerow(["ts_ms", "jst", "fatigue", "working"])
        w.writerows(truth_rows)

    print(f"作りました: {out}（user_id={args.user_id}、{first} から {args.days} 日分、seed={args.seed}）")
    for table in ("sessions", "gaps", "key_presses", "mouse_moves", "mouse_clicks",
                  "mouse_scrolls", "app_switches", "self_reports"):
        print(f"  {table:14s} {db.count(table):>9,d} 行")
    print(f"答え合わせ用の分ごとの疲れ: {truth_path}")
    db.close()


if __name__ == "__main__":
    main()
