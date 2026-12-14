# スコアの計算の仕様（ゆりえが書く）

## 1分ごとの特徴（features_1min、Issue #8）

計算：`core/analysis/features.py` の `compute_features(user_id, start_ms, end_ms)`。
1分ごとに、その分の区切り（minute_ms）で終わる直近15分の窓 [minute_ms − 15分, minute_ms) を見る。

| 列 | 意味 | 単位 |
|---|---|---|
| user_id | 匿名ID | |
| minute_ms | 窓の終わり（1分の区切り、UTCミリ秒） | ms |
| active_ms | 窓のうち gaps を除いた長さ | ms |
| n_keys | 窓の中の打鍵数（gaps の中は数えない） | 回 |
| delete_rate | (backspace + delete) ÷ 全打鍵 | 0〜1 |
| iki_median_ms | キー間隔（となりのキーの押した時刻の差）の中央値 | ms |
| iki_iqr_ms | キー間隔の四分位範囲（75パーセンタイル − 25パーセンタイル） | ms |
| hold_median_ms | 押している時間（up_ms − down_ms）の中央値 | ms |
| long_pause_count | 5秒以上のキー間隔の回数 | 回 |
| app_switch_count | アプリの切り替えの回数（gaps の中は数えない） | 回 |
| pending | 1 = 打鍵が100未満で判定保留 | 0/1 |
| iki_mean_ms | 【検証用】キー間隔の平均（5秒より長い間隔は除く。論文と同じ） | ms |
| continuous_min | 【検証用】15分窓のキー間隔の平均が、この分まで何分続けて出ているか | 分 |

ルール
- 5秒以上のキー間隔は、キー間隔の中央値・四分位範囲から外し、long_pause_count に数える
- gaps（sleep, paused, app_off）の中のキーとアプリ切り替えは数えない。gaps をまたぐキー間隔は使わない
- 窓がまるごと gaps の中の分は行を作らない
- 打鍵が0の窓では、delete_rate などは空（NULL）
- continuous_min：その分の15分窓で iki_mean_ms が出ていて、その1分 [区切り − 1分, 区切り) が gaps と重ならなければ「続いている」として1増やし、途切れたら0に戻す（最大120分さかのぼって数える）。論文の「15分の平均が45回以上続いた区間」と同じ数え方で、1分くらい手が止まっても15分窓に打鍵が残っていれば途切れない
- 15分・5秒・100打鍵は `core/config.py` の FEATURE_WINDOW_MIN、LONG_PAUSE_MS、MIN_KEYS_PER_WINDOW

### アプリ用と検証用の使い分け

1つの表（features_1min）で両方に使う。

| | アプリ（メニューバーのスコア） | 検証・発表の分析 |
|---|---|---|
| 目的 | 今の状態をすぐ出す | 「先行研究と同じ条件で、自分たちのデータでも同じ傾向が出た」と言う |
| 使う行 | 全部（pending = 1 は判定保留） | `continuous_min >= 45` の行だけ（論文の「45分以上続けて打っていた時間だけ」） |
| キー間隔 | iki_median_ms（中央値、5秒以上を除く） | iki_mean_ms（平均、5秒より長いのを除く） |
| デリート率 | delete_rate | delete_rate |

論文（de Jong et al., PLOS ONE 2020）との対応

| 項目 | 論文 | アプリ用 | 検証用 |
|---|---|---|---|
| 窓 | 1分ごとに直近15分 | 同じ | 同じ |
| 5秒の境目 | 5秒より長い間隔を除く | 5秒以上を除く | 同じ |
| キー間隔 | 平均 | 中央値（たまたまの外れ値に引っ張られにくい） | 同じ（平均） |
| 消すキー | Backspace | backspace + delete（Mac の delete = 論文の Backspace。fn+delete も直す動作なので入れる） | アプリ用と同じ |
| データを使う条件 | 45分以上続けて打っていた時間だけ | 15分で100打鍵未満なら判定保留 | 同じ（continuous_min >= 45） |
| 論文にない指標 | なし | iki_iqr_ms、hold_median_ms、long_pause_count、app_switch_count（根拠は「疲労スコアの根拠」の Doc） | 使わない |

100打鍵の基準は、3人のデータで値がブレすぎるようなら config.py の MIN_KEYS_PER_WINDOW を変える。

## 普段の基準（baseline、Issue #9）

計算：`core/analysis/baseline.py` の `update_baseline(user_id)`。読むのは `get_baseline(user_id)`（まだなければ `None`）。
記録中は API の1分ごとの計算（`core/api/service.py` の `run_pipeline`）が、起動直後と、そのあと1時間に1回（`config.BASELINE_UPDATE_MIN`）呼ぶ。
features_1min の6つの指標ごとに、本人の中央値と MAD（中央絶対偏差 = |値 − 中央値| の中央値）を持つ。

| 列 | 意味 | 単位 |
|---|---|---|
| user_id | 匿名ID | |
| metric | 指標の名前（features_1min の列の名前と同じ） | |
| median | 中央値 | 指標と同じ |
| mad | 中央絶対偏差（1.4826 倍などの補正はしない。0 のこともある） | 指標と同じ |
| n_minutes | 計算に使った分の数 | 分 |
| from_ms / to_ms | 計算に使った最初と最後の minute_ms | ms |
| created_ms | 作った時刻 | ms |

ルール
- 判定保留（pending = 1）の分は使わない。値が空（NULL）の分は、その指標では使わない
- 最初の記録（判定保留でない分）から1日たち、判定保留でない分が120分以上あれば、はじめて作る
- 作るときは、いちばん新しい分から直近7日分を使う（7日に満たないうちは全部）
- 作り直すたびに、本人×指標の行を上書きする
- 1日・120分・7日は `core/config.py` の BASELINE_MIN_DAYS、BASELINE_MIN_MINUTES、BASELINE_WINDOW_DAYS

`get_baseline` の返り値の例：
```python
{"delete_rate": {"median": 0.084, "mad": 0.015, "n_minutes": 1634, "created_ms": 1797...}, ...}
```
