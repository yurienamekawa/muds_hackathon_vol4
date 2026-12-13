# APIの約束（たたき台 v0.1）

本体（core/api/server.py）とメニューバー・パネルの間のやりとりの約束です。
指標の名前や数は、ゆりえの「何を記録するか」が決まったら更新します（※仮 と書いてあるところ）。

## 共通ルール

- 接続先：`http://127.0.0.1:8765`（パソコンの中だけ。外からはつながらない）
- パネルの画面は FastAPI から配信する：pywebview は `http://127.0.0.1:8765/ui/` を開く
  - 画面とAPIが同じ場所になるので、CORS の設定がいらない
- データの形：JSON
- キーの名前：snake_case（例：`updated_at`）
- 時刻：UTC のミリ秒の数字（例：`1765608000000`）。表示するときに画面側で日本時間に直す
- エラーのとき：HTTP のステータスコード＋次の形
  ```json
  { "error": { "code": "not_found", "message": "作業が見つかりません" } }
  ```
- 画面側からのAPIの呼び出しは、すべて `panel/web/js/api.js` にまとめる

## 疲れの段階（モックに合わせた仮の区切り）

| level | 表示 | スコア |
|---|---|---|
| 0 | 元気 | 0〜30 |
| 1 | ふつう | 30〜55 |
| 2 | 疲れ気味 | 55〜75 |
| 3 | 限界・休もう | 75〜100 |

---

## 1. 今の状態　`GET /status`

メニューバーは1分ごと、パネルは開いている間30秒ごとに呼ぶ。

返すもの
```json
{
  "score": 62,
  "level": 2,
  "level_label": "疲れ気味",
  "window_minutes": 15,
  "updated_at": 1765608000000,
  "baseline_ready": true,
  "recording": true,
  "demo_mode": false,
  "deviations": [
    { "metric": "backspace_rate", "label": "デリート率", "ratio": 1.38, "status": "high", "text": "+38% 普段より多い" },
    { "metric": "iki_sd", "label": "打鍵間隔のばらつき", "ratio": 1.24, "status": "high", "text": "+24%" },
    { "metric": "pause_time", "label": "手が止まる時間", "ratio": 1.02, "status": "normal", "text": "ほぼ普段どおり" }
  ]
}
```
- `baseline_ready` が `false` のとき（最初の数日）：`score` は `null`、画面は「普段のあなたを覚えています」と表示
- `deviations` の `metric` の種類は ※仮（ゆりえの決定待ち）
- `status`：`high`（普段より悪い）／`normal`／`low`（普段より良い）

## 2. 作業の提案　`GET /suggestion`

返すもの
```json
{
  "task": { "id": 3, "title": "統計レポートの図のキャプションを整える", "weight": "light", "due_at": 1765700000000 },
  "message": "軽めの作業がはかどる状態です。考察の執筆は休憩のあとがおすすめ。",
  "rest_recommended": false,
  "available_minutes": 40
}
```
- 限界のとき：`task` は `null`、`rest_recommended` は `true`
- `available_minutes`：次の予定までの残り時間。カレンダー連携（拡張）までは `null`

## 3. 作業

### 一覧　`GET /tasks`
```json
[
  { "id": 3, "title": "統計レポートの図のキャプションを整える", "weight": "light", "due_at": 1765700000000, "source": "manual", "status": "todo" }
]
```
- `weight`：`heavy`（重い）／`normal`（ふつう）／`light`（軽い）
- `source`：`manual`（手で登録）／`classroom`（拡張）
- `status`：`todo`（未着手）／`doing`（作業中）／`done`（完了）

### 登録　`POST /tasks`
送るもの
```json
{ "title": "考察を書く", "weight": "heavy", "due_at": null }
```
返すもの：登録した作業（一覧の1件と同じ形）

### 変更　`PATCH /tasks/{id}`
送るもの（変える項目だけ）
```json
{ "status": "done" }
```

### 削除　`DELETE /tasks/{id}`
返すもの：`{ "ok": true }`

## 4. 自己申告　`POST /self-report`

送るもの
```json
{ "level": 3, "prompted": true }
```
- `level`：1 元気／2 ふつう／3 やや疲れ／4 限界
- `prompted`：通知で聞かれて答えたら `true`、自分から押したら `false`

返すもの：`{ "ok": true, "id": 12 }`

## 5. 生ログ（プライバシーの説明用）　`GET /logs/recent?limit=50`

返すもの
```json
[
  { "ts": 1765608000123, "action": "down", "key_category": "char" },
  { "ts": 1765608000201, "action": "up", "key_category": "char" },
  { "ts": 1765608000950, "action": "down", "key_category": "backspace" }
]
```
- 文字そのものは返さない（そもそも保存していない）
- `key_category` の種類は ※仮（ゆりえの決定待ち）

## 6. スコアの推移（グラフ・振り返り用）　`GET /history?from=...&to=...`

- `from` / `to`：UTC のミリ秒

返すもの
```json
[
  { "ts": 1765607940000, "score": 58, "level": 2 },
  { "ts": 1765608000000, "score": 62, "level": 2 }
]
```

## 7. 記録の一時停止

- `POST /recording/pause` → `{ "ok": true, "recording": false }`
- `POST /recording/resume` → `{ "ok": true, "recording": true }`

## 8. デモの早送り再生

- `POST /demo/start`　送るもの：`{ "user_id": "...", "date": "2026-12-16", "speed": 60 }`
- `POST /demo/stop`
- デモ中も `/status` と `/suggestion` は同じ形で返す（`demo_mode` が `true` になるだけ）ので、画面側は何も変えなくていい

---

## 未決のこと

- `deviations` の `metric` と `key_category` の種類（ゆりえの決定待ち）
- 疲れの段階の区切り（検証のあとに見直す）
- `/status` を呼ぶ間隔（電池の減りを見て調整）
