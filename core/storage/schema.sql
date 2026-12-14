-- =====================================================================
-- fatigue-log : パソコンの中の SQLite のテーブル定義（Issue #2）
--
-- Supabase（supabase/migrations/）と同じ形。違いは次のとおり。
--   ・synced_at の列はない（Supabase 側で自動で入る）
--   ・mouse_moves はここにだけある（容量のため Supabase には送らない）
--   ・送信の管理のための sync_state テーブルと dirty 列がある
--
-- 共通のルール
--   ・すべてのテーブルに user_id（Supabase Auth のユーザーID＝匿名ID）と
--     id（自動の通し番号）がある
--   ・時刻はすべて UTC のミリ秒の整数。列の名前に _ms をつける
--   ・すべてのテーブルに「user_id＋時刻」の索引がある
--   ・打った文字そのもの、ウィンドウのタイトル、URL、画面の内容の列は作らない
--
-- 送信のしくみ
--   ・あとから書き換えない記録（key_presses, mouse_clicks, mouse_scrolls, app_switches）
--       → sync_state.last_synced_id より大きい id を送る
--   ・あとから書き換える記録（sessions, gaps, self_reports）
--       → dirty = 1 の行を上書きで送り、送れたら dirty = 0 に戻す
--       → 行を書き換えると、トリガーで自動的に dirty = 1 に戻る
-- =====================================================================

PRAGMA journal_mode = WAL;


-- sessions：記録の単位（起動してから終わるまで）
CREATE TABLE IF NOT EXISTS sessions (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id      TEXT    NOT NULL,
  start_ms     INTEGER NOT NULL,
  end_ms       INTEGER,                      -- 記録中は空。終了時に更新する
  keyboard     TEXT    NOT NULL CHECK (keyboard IN ('builtin', 'external')),
  dirty        INTEGER NOT NULL DEFAULT 1    -- 1 = まだ送っていない変更がある
);
CREATE INDEX IF NOT EXISTS sessions_user_start_idx ON sessions (user_id, start_ms);
CREATE INDEX IF NOT EXISTS sessions_dirty_idx      ON sessions (dirty);


-- key_presses：キー（押して離した1回を1行。離したときに書き込む）
CREATE TABLE IF NOT EXISTS key_presses (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id     TEXT    NOT NULL,
  down_ms     INTEGER NOT NULL,
  up_ms       INTEGER,                       -- 離す前にスリープした場合などは空
  key_detail  TEXT    NOT NULL CHECK (key_detail IN (
                'char', 'backspace', 'delete', 'enter', 'space',
                'arrow', 'cmd', 'shift', 'option', 'control',
                'eisu', 'kana', 'tab', 'esc', 'other'
              )),
  CHECK (up_ms IS NULL OR up_ms >= down_ms)
);
CREATE INDEX IF NOT EXISTS key_presses_user_down_idx ON key_presses (user_id, down_ms);


-- self_reports：自己申告。「今、どれくらい頭が疲れていますか」を 0〜100 のバー（VAS）で聞いた値（fatigue）
--   0 = まったく疲れていない、100 = これ以上ないほど疲れている（#5。前は 1〜9 の level だった）
CREATE TABLE IF NOT EXISTS self_reports (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id    TEXT    NOT NULL,
  prompt_ms  INTEGER NOT NULL,               -- 通知で聞いた時刻
  answer_ms  INTEGER,                        -- 答えた時刻（反応がなかったときは空）
  fatigue    INTEGER CHECK (fatigue BETWEEN 0 AND 100),  -- 答えた値 0〜100（反応がなかったときは空）
  response   TEXT    NOT NULL CHECK (response IN ('answered', 'ignored')),
  dirty      INTEGER NOT NULL DEFAULT 1,
  -- 答えたときは値と答えた時刻が必須、反応がなかったときはどちらも空
  CHECK (
    (response = 'answered' AND fatigue IS NOT NULL AND answer_ms IS NOT NULL)
    OR (response = 'ignored' AND fatigue IS NULL AND answer_ms IS NULL)
  )
);
CREATE INDEX IF NOT EXISTS self_reports_user_prompt_idx ON self_reports (user_id, prompt_ms);
CREATE INDEX IF NOT EXISTS self_reports_user_answer_idx ON self_reports (user_id, answer_ms);
CREATE INDEX IF NOT EXISTS self_reports_dirty_idx       ON self_reports (dirty);


-- gaps：記録が止まっていた時間
CREATE TABLE IF NOT EXISTS gaps (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id    TEXT    NOT NULL,
  start_ms   INTEGER NOT NULL,
  end_ms     INTEGER,                        -- 止まっている間は空。再開時に更新する
  reason     TEXT    NOT NULL CHECK (reason IN ('sleep', 'paused', 'app_off')),
  dirty      INTEGER NOT NULL DEFAULT 1,
  CHECK (end_ms IS NULL OR end_ms >= start_ms)
);
CREATE INDEX IF NOT EXISTS gaps_user_start_idx ON gaps (user_id, start_ms);
CREATE INDEX IF NOT EXISTS gaps_dirty_idx      ON gaps (dirty);


-- mouse_moves：マウスの移動（50ミリ秒おき）※ Supabase には送らない
CREATE TABLE IF NOT EXISTS mouse_moves (
  id       INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id  TEXT    NOT NULL,
  ts_ms    INTEGER NOT NULL,
  x        INTEGER NOT NULL,
  y        INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS mouse_moves_user_ts_idx ON mouse_moves (user_id, ts_ms);


-- mouse_clicks：クリック
CREATE TABLE IF NOT EXISTS mouse_clicks (
  id       INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id  TEXT    NOT NULL,
  ts_ms    INTEGER NOT NULL,
  button   TEXT    NOT NULL CHECK (button IN ('left', 'right', 'middle'))
);
CREATE INDEX IF NOT EXISTS mouse_clicks_user_ts_idx ON mouse_clicks (user_id, ts_ms);


-- mouse_scrolls：スクロール
CREATE TABLE IF NOT EXISTS mouse_scrolls (
  id       INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id  TEXT    NOT NULL,
  ts_ms    INTEGER NOT NULL,
  dx       INTEGER NOT NULL,
  dy       INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS mouse_scrolls_user_ts_idx ON mouse_scrolls (user_id, ts_ms);


-- app_switches：最前面のアプリの切り替え
CREATE TABLE IF NOT EXISTS app_switches (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id   TEXT    NOT NULL,
  ts_ms     INTEGER NOT NULL,
  app_name  TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS app_switches_user_ts_idx ON app_switches (user_id, ts_ms);


-- sync_state：あとから書き換えない記録を、どの id まで Supabase に送ったか
CREATE TABLE IF NOT EXISTS sync_state (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id         TEXT    NOT NULL,
  table_name      TEXT    NOT NULL,
  last_synced_id  INTEGER NOT NULL DEFAULT 0,
  updated_ms      INTEGER,                   -- 最後に送った時刻
  UNIQUE (user_id, table_name)
);
CREATE INDEX IF NOT EXISTS sync_state_user_updated_idx ON sync_state (user_id, updated_ms);


-- あとから書き換える記録：中身が変わったら dirty を 1 に戻す
-- （送信のしくみが dirty だけを 0 にしたときは発動しない）
CREATE TRIGGER IF NOT EXISTS sessions_mark_dirty
AFTER UPDATE OF start_ms, end_ms, keyboard ON sessions
BEGIN
  UPDATE sessions SET dirty = 1 WHERE id = NEW.id;
END;

CREATE TRIGGER IF NOT EXISTS self_reports_mark_dirty
AFTER UPDATE OF prompt_ms, answer_ms, fatigue, response ON self_reports
BEGIN
  UPDATE self_reports SET dirty = 1 WHERE id = NEW.id;
END;

CREATE TRIGGER IF NOT EXISTS gaps_mark_dirty
AFTER UPDATE OF start_ms, end_ms, reason ON gaps
BEGIN
  UPDATE gaps SET dirty = 1 WHERE id = NEW.id;
END;


-- features_1min：1分ごとの特徴（Issue #8）。記録から計算で作るので、何度作り直してもよい
--   minute_ms の時刻で終わる直近15分（config.FEATURE_WINDOW_MIN）の窓で計算した値
--   列の意味は docs/score.md
CREATE TABLE IF NOT EXISTS features_1min (
  id                INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id           TEXT    NOT NULL,
  minute_ms         INTEGER NOT NULL,          -- 窓の終わり（1分の区切り）
  active_ms         INTEGER NOT NULL,          -- 窓のうち gaps を除いた長さ
  n_keys            INTEGER NOT NULL,          -- 窓の中の打鍵数
  delete_rate       REAL,                      -- (backspace + delete) ÷ 全打鍵
  iki_median_ms     REAL,                      -- キー間隔の中央値
  iki_iqr_ms        REAL,                      -- キー間隔の四分位範囲（75% − 25%）
  hold_median_ms    REAL,                      -- 押している時間の中央値
  long_pause_count  INTEGER NOT NULL,          -- 5秒以上のキー間隔の回数
  app_switch_count  INTEGER NOT NULL,          -- アプリの切り替えの回数
  pending           INTEGER NOT NULL CHECK (pending IN (0, 1)),  -- 1 = 打鍵が少なく判定保留
  -- ここから下は検証・発表の分析用（論文 de Jong 2020 と同じ条件）。アプリのスコアには使わない
  iki_mean_ms       REAL,                      -- キー間隔の平均（5秒より長い間隔は除く）
  continuous_min    INTEGER NOT NULL DEFAULT 0, -- この分まで何分続けて打っているか（45以上が論文の条件）
  UNIQUE (user_id, minute_ms)
);
CREATE INDEX IF NOT EXISTS features_1min_user_minute_idx ON features_1min (user_id, minute_ms);


-- suggestions：出した提案と「やってみる」を押したか（Issue #11）
--   同じ提案を出しているあいだは行を増やさない（切り替わったときだけ1行）
CREATE TABLE IF NOT EXISTS suggestions (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id    TEXT    NOT NULL,
  shown_ms   INTEGER NOT NULL,                 -- 出し始めた時刻
  level      TEXT    NOT NULL,                 -- 疲れの段階（#10。種類は core/config.py の SUGGEST_BY_LEVEL）
  kind       TEXT    NOT NULL,                 -- 提案の種類（core/config.py の SUGGEST_TEXT）
  tried_ms   INTEGER                           -- 「やってみる」を押した時刻。押していなければ空
);
CREATE INDEX IF NOT EXISTS suggestions_user_shown_idx ON suggestions (user_id, shown_ms);

-- baseline：普段の基準（Issue #9）。本人×指標ごとに1行。作り直すたびに上書きする
--   features_1min の判定保留でない分から、指標ごとに中央値と MAD を計算した値
--   MAD（中央絶対偏差）= |値 − 中央値| の中央値。1.4826 倍などの補正はしていない
CREATE TABLE IF NOT EXISTS baseline (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id     TEXT    NOT NULL,
  metric      TEXT    NOT NULL CHECK (metric IN (
                'delete_rate', 'iki_median_ms', 'iki_iqr_ms', 'hold_median_ms',
                'long_pause_count', 'app_switch_count'
              )),
  median      REAL    NOT NULL,                -- 中央値
  mad         REAL    NOT NULL,                -- 中央絶対偏差（0 のこともある）
  n_minutes   INTEGER NOT NULL,                -- 計算に使った分の数
  from_ms     INTEGER NOT NULL,                -- 計算に使った最初の minute_ms
  to_ms       INTEGER NOT NULL,                -- 計算に使った最後の minute_ms
  created_ms  INTEGER NOT NULL,                -- 作った時刻
  UNIQUE (user_id, metric)
);
CREATE INDEX IF NOT EXISTS baseline_user_created_idx ON baseline (user_id, created_ms);


-- scores：疲労スコア（Issue #10）。1分に1行。features_1min と baseline から計算で作るので、何度作り直してもよい
--   計算は core/analysis/score.py、仕様は docs/score.md の「疲労スコア」
--   判定保留の分は pending = 1 で、score などは空（NULL）。基準ができる前は行を作らない
CREATE TABLE IF NOT EXISTS scores (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id     TEXT    NOT NULL,
  minute_ms   INTEGER NOT NULL,                -- features_1min の minute_ms と同じ
  deviation   REAL,                            -- ズレの合計（重みつき。0 = 普段どおり）
  score_raw   REAL,                            -- その分だけで出したスコア（0〜100）
  score       REAL,                            -- 直近5分を平均したスコア（0〜100）。画面に出すのはこちら
  level       TEXT,                            -- 段階の英語名（calm／slightly_tired／tired／very_tired／exhausted）
  reason      TEXT,                            -- 理由の1行（例：普段より打ち間違いが多め）
  top_metric  TEXT,                            -- 一番ズレた指標（普段どおりなら NULL）
  pending     INTEGER NOT NULL CHECK (pending IN (0, 1)),  -- 1 = 判定保留
  UNIQUE (user_id, minute_ms)
);
CREATE INDEX IF NOT EXISTS scores_user_minute_idx ON scores (user_id, minute_ms);
