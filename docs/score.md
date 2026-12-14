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

## 疲労スコア（scores、Issue #10）

計算：`core/analysis/score.py`。記録中は API の1分ごとの計算（`run_pipeline`）が `update_scores(user_id, now_ms)` を呼び、直近10分を計算し直して scores に保存する。
読むのは `get_latest_score(user_id)`（`GET /status`）と `get_scores(user_id, from_ms, to_ms)`（`GET /history`）。
まとめて作り直すときは `python -m core.analysis.score`。

### 計算の流れ（1分ごと）

1. 指標ごとのズレ：z = (今の値 − 普段の中央値) ÷ MAD。MAD が小さすぎる（0 のこともある）ときは、指標ごとの最低の幅（`SCORE_MIN_SCALE`）で割る
2. 向きをそろえる：6つとも「大きいほど疲れ」（打ち間違い↑、打つのがゆっくり↑、リズムの乱れ↑、押している時間↑、手が止まる↑、切り替え↑）。ズレは −3〜+3 に切る
3. 重みつきで足す（ズレの合計 deviation）。値が空の指標は飛ばし、残りの重みで割り直す
4. シグモイド関数で 0〜100 にする（score_raw）：`100 ÷ (1 + exp(−1.5 × (deviation − 1)))`
   - 普段どおり（deviation 0）で約18、普段の範囲（±MAD）くらいズレると 50、2つ分ズレると約82
5. 直近5分の score_raw を平均する（score）。アイコンがチカチカ変わらないように。判定保留の分は平均に入れない
6. score を5つの段階に分ける
7. 理由の1行：ズレが 1 以上（/metrics の「普段の範囲」の外）の指標のうち、重み×ズレが一番大きいもの。どれも範囲内なら「普段どおりのペース」で top_metric は空

| 指標 | 重み | 最低の幅 | 理由の1行 |
|---|---|---|---|
| delete_rate | 0.30 | 0.01 | 普段より打ち間違いが多め |
| iki_iqr_ms | 0.20 | 10 ms | 普段より打つリズムが乱れ気味 |
| iki_median_ms | 0.15 | 10 ms | 普段より打つのがゆっくり |
| hold_median_ms | 0.15 | 5 ms | 普段よりキーを長く押している |
| long_pause_count | 0.10 | 1 回 | 普段より手が止まることが多め |
| app_switch_count | 0.10 | 1 回 | 普段よりアプリの切り替えが多め |

### 段階（level）

0〜100 を 20 ずつ均等に5つに分ける。境目の値は上の段階に入る（例：40.0 は tired）。

| level | スコア | 画面の言葉（例） |
|---|---|---|
| `calm` | 0〜20 | 元気 |
| `slightly_tired` | 20〜40 | 少し疲れ |
| `tired` | 40〜60 | 疲れ |
| `very_tired` | 60〜80 | かなり疲れ |
| `exhausted` | 80〜100 | 限界 |

### scores の列

| 列 | 意味 | 単位 |
|---|---|---|
| user_id | 匿名ID | |
| minute_ms | features_1min の minute_ms と同じ | ms |
| deviation | ズレの合計（重みつき。0 = 普段どおり） | |
| score_raw | その分だけで出したスコア | 0〜100 |
| score | 直近5分を平均したスコア（画面に出すのはこちら） | 0〜100 |
| level | 段階の英語名 | |
| reason | 理由の1行 | |
| top_metric | 一番ズレた指標（普段どおりなら空） | |
| pending | 1 = 判定保留（score などは空） | 0/1 |

ルール
- 判定保留（pending = 1）の分は、行は作るが score・level・reason・top_metric は空
- 基準（baseline）ができる前は行を作らない。`get_latest_score` は `{"baseline_ready": False}` を返す
- 自己申告（#5）も 0〜100 の疲れ（VAS）なので、検証ではスコアと同じ目盛りで比べられる
- 重み、最低の幅、シグモイドの形、5分、段階の区切り、理由の言葉は `core/config.py` の `SCORE_*`。どれも論文からは決められない仮の値なので、3人のデータと自己申告を見て調整する

ダミーデータ（`demo/make_dummy_data.py` の3日分）で試した結果：スコアが出た1634分のうち、元気 852・少し疲れ 309・疲れ 171・かなり疲れ 130・限界 172 分。ダミーの「答え合わせ用の疲れ」との順位相関は 0.96（ダミーは作り物なので、動きの確認だけ）。
