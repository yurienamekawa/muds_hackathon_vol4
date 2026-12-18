# APIの約束（v0.2）

本体（core/api/server.py）と、メニューバー（#13）・パネル（#15〜#17）の間のやりとりの約束です。
変えるときは1人に確認してもらう（共通の部分なので）。

v0.1 からの主な変更：疲れの段階を #10 に合わせて英語の5段階（スコアは 0〜100）に、自己申告を 0〜100 の疲れ度合い（`fatigue`）・`answered`／`ignored` に、
作業の登録（/tasks）はなし（#11「ToDoは入力させない」）、ものさし用の `/metrics` を追加。

## 共通ルール
- 接続先：`http://127.0.0.1:8765`（パソコンの中だけ。外からはつながらない）
- パネルの画面は FastAPI から配信する：pywebview は `http://127.0.0.1:8765/ui/` を開く（同じ場所なので CORS の設定はいらない）
- データの形：JSON。キーは snake_case
- 時刻：UTC のミリ秒の整数で、名前に `_ms` をつける（例：`updated_ms: 1765608000000`）。日本時間に直すのは画面側
- 値がないときは `null`（まだ計算できていない、判定保留など）
- エラーのとき：HTTP のステータスコード＋次の形
  ```json
  { "error": { "code": "bad_request", "message": "fatigue は 0〜100 の整数にしてください" } }
  ```
- 画面側からの呼び出しは、すべて `panel/web/js/api.js` にまとめる
- 動いているAPIの一覧と試し打ちは `http://127.0.0.1:8765/docs`

## 疲れの段階（level）
5段階（12/14 チームで決定）。スコア 0〜100 を20ずつに分ける（区切りは #10 の core/config.py SCORE_LEVELS）。
| level | スコア | 画面の言葉（例） | 提案（#11、`kind`） |
|---|---|---|---|
| `calm` | 0〜20 | 元気 | 深く考える（`deep`） |
| `slightly_tired` | 20〜40 | 少し疲れ | 考える・まとめる（`think`） |
| `tired` | 40〜60 | 疲れ | 手を動かす（`hands_on`） |
| `very_tired` | 60〜80 | かなり疲れ | 片付ける（`tidy`） |
| `exhausted` | 80〜100 | 限界 | 休む（`rest`） |

日本語は画面で出す（panel/web/js/format.js）。スコアと段階の区切りは #10（docs/score.md）で決める。
段階と提案の対応・言葉は core/config.py の SUGGEST_BY_LEVEL・SUGGEST_TEXT。

---|---|---|
| `calm` | 元気 | 考える |
| `slightly_tired` | 少し疲れ | 手を動かす |
| `tired` | 疲れ | 片付ける |
| `very_tired` | かなり疲れ | （#11 で決める） |
| `exhausted` | 限界 | 休む |

日本語は画面で出す。スコアは 0〜100（小数）で、20 ずつ5段階に分ける（くわしくは docs/score.md の「疲労スコア」）。

---

## 1. 今の状態　`GET /status`
メニューバーは1分ごと、パネルは開いている間30秒ごとに呼ぶ。
```json
{
  "score": 52.4,
  "level": "tired",
  "reason": "普段より打ち間違いが多め",
  "top_metric": "delete_rate",
  "pending": false,
  "held": null,
  "baseline_ready": true,
  "updated_ms": 1765608000000,
  "recording": true,
  "learning": null
}
```
- `baseline_ready: false`：普段の基準がまだない（最初の1〜2日）。画面は「普段のあなたを覚えています」
- `learning`：基準がまだないときだけ `{"eta_ms": ..., "minutes": 95, "minutes_needed": 120}`（ある間は `null`）。
  `eta_ms` は「判定保留でない最初の分 + 1日」＝スコアが出はじめる目安の時刻。`minutes` はこれまでの判定保留でない分の数（120分そろうのも条件）
- `pending: true`：打鍵が少なくて判定保留（直近15分のキーが100回未満）。そのときも段階は出しておく（12/16 チームで決定）：
  - `held: "last"`：起動してから出たいちばん新しいスコア（前回の段階）。`score`・`level`・`reason`・`top_metric` はそのときの値
  - `held: "start"`：起動した直後で、まだスコアが出ていない。`level` は `slightly_tired`（少し疲れ。config の START_LEVEL）、`score`・`reason`・`top_metric` は `null`。打ったデータがたまれば、いつも通りに変わる
  - 判定保留でないときと、基準がまだないときは `held: null`
- `recording: false`：一時停止中
- `top_metric` は 3. の `metric` のどれか

## 2. スコアの推移　`GET /history?from_ms=...&to_ms=...`
省略すると直近24時間。今日のグラフに使う。
```json
[
  { "minute_ms": 1765607940000, "score": 35.0, "level": "slightly_tired", "pending": false },
  { "minute_ms": 1765608000000, "score": null, "level": null, "pending": true }
]
```

## 3. ものさし　`GET /metrics`
指標ごとの、今の値と本人の普段の範囲（#17 の画面用）。
```json
{
  "minute_ms": 1765608000000,
  "pending": false,
  "baseline_ready": true,
  "metrics": [
    { "metric": "delete_rate", "value": 0.12, "median": 0.08, "mad": 0.02, "low": 0.06, "high": 0.10, "z": 2.0 },
    { "metric": "iki_median_ms", "value": 250, "median": 240, "mad": 20, "low": 220, "high": 260, "z": 0.5 }
  ]
}
```
- `metric`：`delete_rate`、`iki_median_ms`、`iki_iqr_ms`、`hold_median_ms`、`long_pause_count`、`app_switch_count`（docs/score.md の features_1min の列）
- `low`〜`high`：普段の範囲（中央値 ± MAD）。ものさしの帯に使う
- `z`：普段からのズレ（（今の値 − 中央値）÷ MAD）。基準がない指標は `null`
- 画面の言葉の例（#17）：delete_rate → 打ち間違い、iki_iqr_ms → リズムの乱れ

## 4. 提案　`GET /suggestion`
```json
{
  "level": "tired",
  "suggestion": {
    "id": 12, "kind": "tidy", "level": "tired", "shown_ms": 1765608000000, "tried": false,
    "title": "片付ける作業", "detail": "疲れが出ています。軽い作業で区切りをつけましょう",
    "examples": ["メールやチャットの返信", "ファイルの整理", "明日やることを書き出す"],
    "assignment": {
      "id": "123:456", "title": "レポート第3回", "course": "統計学Ⅱ", "due_ms": 1765626000000,
      "hours_left": 5.0, "urgent": true, "link": "https://classroom.google.com/c/.../a/.../details",
      "message": "〆切が近いです。まずは提出できる形にするところまで進めましょう"
    },
    "next_event": {
      "id": "ABC123", "title": "ゼミ", "start_ms": 1765610400000, "minutes_left": 40, "urgent": false,
      "message": "次の予定まであと40分。それまでに終わる大きさの作業にしましょう"
    }
  }
}
```
- `kind`：`deep`（深く考える）／`think`（考える・まとめる）／`hands_on`（手を動かす）／`tidy`（片付ける）／`rest`（休む）。言葉と例は core/config.py の SUGGEST_TEXT
- 一度出した提案は10分は変えない（「休む」に変わるときだけすぐ変わる）。同じ提案のあいだは `id` も同じ
- `tried`：「やってみる」をもう押したか
- スコアが出ていないとき（判定保留、基準がまだない）は `"suggestion": null`
- `assignment`：クラスルームの課題（#36、docs/classroom.md）。まだ出していない、〆切がまだ来ていない課題のうち一番近いもの。なければ `null`
  - `hours_left`：〆切までの残り時間（時間、小数1桁）。`urgent`：24時間を切っているか
  - `message`：疲れの段階 × `urgent` で変わる勧め方（core/config.py の ASSIGNMENT_TEXT）
  - 課題は毎回選びなおす（提出すると、次に取りなおしたとき＝最大1時間後に消える）。提案の10分の保持とは別
- `next_event`：もうすぐ始まるカレンダーの予定（#37、docs/calendar.md）。60分以内に始まる予定のうち一番近いもの。なければ `null`
  - `minutes_left`：始まるまでの分。`urgent`：15分を切っているか
  - `message`：「区切りのいいところで準備を」「それまでに終わる大きさの作業を」「それまで少し休みましょう（休むのとき）」
  - 予定の名前（`title`）はパソコンの中だけで使う（Supabase には送らない）

### 課題を開く　`POST /assignments/open`
送るもの：`{ "id": "123:456" }`　返すもの：`{ "ok": true, "id": "123:456" }`
本体が、その課題のクラスルームのページをいつものブラウザで開く（パネルの WebKit からは直接開けないため）。
クラスルーム（`https://classroom.google.com/`）以外の URL は開かない。id がないと 400、見つからないと 404。

### 「やってみる」を押した　`POST /suggestion/try`
送るもの：`{ "id": 12 }`　返すもの：`{ "ok": true, "id": 12 }`（id がないと 400、見つからないと 404）

## 5. 自己申告　`POST /self-report`
「疲れ度合い」を 0〜100 のバー（VAS）で聞き、答えた／反応がなかったときに送る（#5）。
```json
{ "prompt_ms": 1765608000000, "response": "answered", "fatigue": 63, "answer_ms": 1765608004500 }
```
```json
{ "prompt_ms": 1765608000000, "response": "ignored" }
```
- `fatigue`：疲れ度合い 0〜100 の整数（0 が疲れていない）。`answered` のときだけ必須
- `response`：`answered`（答えた）／`ignored`（反応がなく自動で閉じた）
- 返すもの：`{ "ok": true, "id": 12 }`

## 6. 生ログ（何を記録しているかの説明用）　`GET /logs/recent?limit=50`
新しい順。打った文字は返さない（そもそも保存していない）。
```json
[
  { "down_ms": 1765608000950, "up_ms": 1765608001020, "key_detail": "backspace" },
  { "down_ms": 1765608000123, "up_ms": 1765608000201, "key_detail": "char" }
]
```

## 7. 記録の一時停止
- `POST /recording/pause` → `{ "ok": true, "recording": false }`
- `POST /recording/resume` → `{ "ok": true, "recording": true }`

## 8. 詳細画面　`GET /detail`
「詳しく見る」の画面（#17）。疲れ方のタイプ、疲れやすい時間、明日の予測をまとめて返す。
計算は core/analysis/detail.py（記録を読むだけで DB には書かない）。数の決まりは core/config.py の `DETAIL_*`。
```json
{
  "fatigue_type": { "status": "ready", "metric": "delete_rate", "tired_minutes": 64, "minutes_needed": 30,
                    "z": { "delete_rate": 1.8, "iki_median_ms": 0.4 } },
  "peak_hours": { "status": "ready", "minutes": 840, "minutes_needed": 60, "days": 6,
                  "hours": [ { "hour": 0, "mean": null, "days": 0, "minutes": 0, "level": 0 },
                             { "hour": 15, "mean": 61.0, "days": 4, "minutes": 210, "level": 3 } ] },
  "forecast": { "status": "ready", "basis": "weekday", "date": "2026-12-16", "weekday": 2, "days": 3, "minutes": 900, "minutes_needed": 60,
                "threshold": 60.0, "hours": [ { "hour": 9, "mean": 22.0, "low": 17.0, "high": 29.0 } ],
                "peak": { "hour": 17, "score": 72.0 }, "rest_hour": 15, "events": [] }
}
```
- `status`：`ready`（出せる）／`learning`（データが足りない。画面は「判定中」「データをためています」）
- `fatigue_type`：疲れているとき（スコア60以上の分、自己申告60以上の前15分）に、普段からいちばんズレる指標（`metric`）。
  `z` はその平均（#10 と同じ向きをそろえたズレ）。タイプの名前は画面（format.js の FATIGUE_TYPES）
  （delete_rate うっかり／iki_median_ms スローダウン／iki_iqr_ms リズム崩れ／long_pause_count フリーズ／app_switch_count そわそわ／hold_median_ms ずっしり）
- `peak_hours`（#64）：全部の記録の、時間帯（日本時間 0〜23時の24個）ごとの平均スコア。**その日ごとに1時間ずつ平均してから、日をまたいで平均**（長く使った日に引っぱられない）。
  その時間を使った日（5分以上）が2日より少なければ `mean` は `null`（データなし）。ピークは決めない（画面は濃い・薄いのグラデーションだけ）。
  `level` はメニューバーの子と同じ5段階の区切り（0〜4）。`days` はその時間を使った日数
- `forecast`：明日の時間帯（9〜21時）ごとの、過去8週の全部の日のスコアの平均。**明日と同じ曜日の日は重み3倍**（config の DETAIL_FORECAST_WEEKDAY_WEIGHT）。
  `low`〜`high` は分ごとのスコアの（重みつき）25%〜75%。
  `basis`：`weekday` = 同じ曜日のデータが2日以上ある（画面は「いつもの○曜日」）／`all` = まだ少ない（画面は「これまでの平均」）／`learning` のときは `null`。
  `events` は `learning` のときも返す（予測が出せなくても明日の予定は並べる）。
  `weekday` は 0 = 月曜 … 6 = 日曜。`rest_hour` は**おすすめの休憩**：ピークが40（疲れ）以上なら、ピークの1〜3時間前のうち予定の入っていない一番近い時間（なければ `null`。画面は「ここで休憩」）。
  `threshold` は「ここからかなり疲れ」（very_tired の始まり）。`events` は明日のカレンダーの予定（#37）：`{"label": "ゼミ", "kind": "event", "start_hour": 14, "end_hour": 16}`（`end_hour` は含まない。名前は6文字まで）。カレンダーを使っていなければ空

## 9. 休憩　`GET /breaks?from_ms=...&to_ms=...`
記録が止まっていた時間（gaps）のうち5分以上のもの。今日のグラフの「休憩」の線に使う。省略すると直近24時間。
```json
[ { "start_ms": 1765605000000, "end_ms": 1765607400000, "reason": "sleep" } ]
```
- `reason`：`sleep`／`paused`／`app_off`。まだ続いているときは `end_ms` が `null`

---

## 計算とのつなぎ（API の中の話）
API は計算の中身を持たず、次の関数を呼ぶだけ。まだない関数は「まだない」として扱い、API は落ちない。

| 関数 | 担当 | API で使うところ |
|---|---|---|
| `features.compute_features(user_id, start_ms, end_ms, db_path)` ／ `save_features(df, db_path)` | #8 | 1分ごとの計算 |
| `baseline.get_baseline(user_id) -> {metric: {"median", "mad"}} \| None` | #9 | `/metrics` |
| `score.update_scores(user_id, now_ms, db_path)` | #10 | 1分ごとの計算（scores テーブルを更新） |
| `score.get_latest_score(user_id, db_path) -> dict` | #10 | `/status`（キー：`minute_ms`、`score`、`level`、`reason`、`top_metric`、`pending`、`baseline_ready`） |
| `score.get_scores(user_id, from_ms, to_ms, db_path) -> list[dict]` | #10 | `/history`（キー：`minute_ms`、`score`、`level`、`pending`） |
| `suggest.suggest(level, user_id, db_path) -> {"id", "kind", "title", "detail", "examples", ...}` | #11 | `/suggestion` |
| `suggest.record_try(user_id, body, db_path)` | #11 | `/suggestion/try` |
| `classroom.load_assignments(now)` ／ `classroom.open_in_browser(id, now)` | #36 | `/suggestion` の `assignment`、`/assignments/open` |
| `schedule.load_events(now)` ／ `schedule.events_for_day(events, day, hours)` | #37 | `/suggestion` の `next_event`、`/detail` の `forecast.events` |
| `detail.detail(user_id, now_ms, db_path)` ／ `detail.breaks(user_id, from_ms, to_ms, db_path)` | #17 | `/detail`、`/breaks` |

## 未決のこと
- デモの早送り再生の API（やるなら足す）
- `/status` を呼ぶ間隔（電池の減りを見て調整）
