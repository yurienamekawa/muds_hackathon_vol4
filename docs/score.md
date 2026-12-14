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

ルール
- 5秒以上のキー間隔は、キー間隔の中央値・四分位範囲から外し、long_pause_count に数える
- gaps（sleep, paused, app_off）の中のキーとアプリ切り替えは数えない。gaps をまたぐキー間隔は使わない
- 窓がまるごと gaps の中の分は行を作らない
- 打鍵が0の窓では、delete_rate などは空（NULL）
- 15分・5秒・100打鍵は `core/config.py` の FEATURE_WINDOW_MIN、LONG_PAUSE_MS、MIN_KEYS_PER_WINDOW
