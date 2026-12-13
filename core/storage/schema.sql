-- =====================================================================
-- fatigue-log : パソコンの中の SQLite のテーブル定義
--
-- Supabase（supabase/migrations/20261213170000_init.sql）とほぼ同じ構造。違いは次のとおり。
--   ・user_id の列はない（1台のパソコンには1人分しか入らないため。
--     Supabase に送るときに、ログインしている人のIDが自動で入る）
--   ・synced_at の列はない（Supabase 側で自動で入る）
--   ・mouse_moves はここにだけある（容量のため Supabase には送らない）
--   ・送信の管理のための sync_state テーブルと dirty 列がある
--
-- 送信のしくみ
--   ・あとから書き換えない記録（key_presses, mouse_clicks, mouse_scrolls, app_switches）
--       → sync_state.last_synced_id より大きい id を送る
--   ・あとから書き換える記録（sessions, gaps, self_reports）
--       → dirty = 1 の行を送り（上書き）、送れたら dirty = 0 に戻す
--       → 行を書き換えると、トリガーで自動的に dirty = 1 に戻る
--
-- 時刻はすべて UTC のミリ秒（整数）。列の名前に _ms をつける。
-- 打った文字そのもの、ウィンドウのタイトル、URL、画面の内容は保存しない。
-- =====================================================================

PRAGMA journal_mode = WAL;       -- 記録しながら読んでも止まりにくくする
PRAGMA foreign_keys = ON;


-- ---------------------------------------------------------------------
-- sessions：記録の単位（起動してから終わるまで）
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS sessions (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  start_ms     INTEGER NOT NULL,
  end_ms       INTEGER,                    -- 記録中は空。終了時に更新する
  app_version  TEXT    NOT NULL,
  keyboard     TEXT    NOT NULL CHECK (keyboard IN ('builtin', 'external')),
  dirty        INTEGER NOT NULL DEFAULT 1  -- 1 = まだ送っていない変更がある
);
CREATE INDEX IF NOT EXISTS sessions_start_idx ON sessions (start_ms);
CREATE INDEX IF NOT EXISTS sessions_dirty_idx ON sessions (dirty);


-- ---------------------------------------------------------------------
-- key_presses：キー（押して離した1回を1行。離したときに書き込む）
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS key_presses (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  down_ms     INTEGER NOT NULL,
  up_ms       INTEGER,                     -- 離す前にスリープした場合などは空
  key_detail  TEXT    NOT NULL CHECK (key_detail IN (
                'char', 'backspace', 'delete', 'enter', 'space',
                'arrow', 'cmd', 'shift', 'option', 'control',
                'eisu', 'kana', 'tab', 'esc', 'other'
              )),
  CHECK (up_ms IS NULL OR up_ms >= down_ms)
);
CREATE INDEX IF NOT EXISTS key_presses_down_idx ON key_presses (down_ms);


-- ---------------------------------------------------------------------
-- self_reports：自己申告（KSS 1〜9）
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS self_reports (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  prompt_ms  INTEGER,                      -- 聞いた時刻。自分から申告したときは空
  answer_ms  INTEGER,                      -- 答えた時刻
  kss        INTEGER CHECK (kss BETWEEN 1 AND 9),  -- 答えなかったときは空
  response   TEXT    NOT NULL CHECK (response IN ('answered', 'later', 'ignored', 'self')),
  dirty      INTEGER NOT NULL DEFAULT 1,
  CHECK (response NOT IN ('answered', 'self') OR kss IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS self_reports_prompt_idx ON self_reports (prompt_ms);
CREATE INDEX IF NOT EXISTS self_reports_answer_idx ON self_reports (answer_ms);
CREATE INDEX IF NOT EXISTS self_reports_dirty_idx  ON self_reports (dirty);


-- ---------------------------------------------------------------------
-- gaps：記録が止まっていた時間
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS gaps (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  start_ms   INTEGER NOT NULL,
  end_ms     INTEGER,                      -- 止まっている間は空。再開時に更新する
  reason     TEXT    NOT NULL CHECK (reason IN ('sleep', 'paused', 'app_off')),
  dirty      INTEGER NOT NULL DEFAULT 1,
  CHECK (end_ms IS NULL OR end_ms >= start_ms)
);
CREATE INDEX IF NOT EXISTS gaps_start_idx ON gaps (start_ms);
CREATE INDEX IF NOT EXISTS gaps_dirty_idx ON gaps (dirty);


-- ---------------------------------------------------------------------
-- mouse_moves：マウスの移動（50ミリ秒おき）※ Supabase には送らない
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mouse_moves (
  id     INTEGER PRIMARY KEY AUTOINCREMENT,
  ts_ms  INTEGER NOT NULL,
  x      INTEGER NOT NULL,
  y      INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS mouse_moves_ts_idx ON mouse_moves (ts_ms);


-- ---------------------------------------------------------------------
-- mouse_clicks：クリック
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mouse_clicks (
  id      INTEGER PRIMARY KEY AUTOINCREMENT,
  ts_ms   INTEGER NOT NULL,
  button  TEXT    NOT NULL CHECK (button IN ('left', 'right', 'middle'))
);
CREATE INDEX IF NOT EXISTS mouse_clicks_ts_idx ON mouse_clicks (ts_ms);


-- ---------------------------------------------------------------------
-- mouse_scrolls：スクロール
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mouse_scrolls (
  id     INTEGER PRIMARY KEY AUTOINCREMENT,
  ts_ms  INTEGER NOT NULL,
  dx     INTEGER NOT NULL,
  dy     INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS mouse_scrolls_ts_idx ON mouse_scrolls (ts_ms);


-- ---------------------------------------------------------------------
-- app_switches：最前面のアプリの切り替え
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS app_switches (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  ts_ms     INTEGER NOT NULL,
  app_name  TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS app_switches_ts_idx ON app_switches (ts_ms);


-- ---------------------------------------------------------------------
-- sync_state：あとから書き換えない記録を、どの id まで送ったか
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS sync_state (
  table_name      TEXT    PRIMARY KEY,
  last_synced_id  INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO sync_state (table_name) VALUES
  ('key_presses'), ('mouse_clicks'), ('mouse_scrolls'), ('app_switches');


-- ---------------------------------------------------------------------
-- あとから書き換える記録：中身が変わったら dirty を 1 に戻すトリガー
--   （送信のしくみが dirty だけを 0 にしたときは、何もしない）
-- ---------------------------------------------------------------------
CREATE TRIGGER IF NOT EXISTS sessions_mark_dirty
AFTER UPDATE OF start_ms, end_ms, app_version, keyboard ON sessions
BEGIN
  UPDATE sessions SET dirty = 1 WHERE id = NEW.id;
END;

CREATE TRIGGER IF NOT EXISTS self_reports_mark_dirty
AFTER UPDATE OF prompt_ms, answer_ms, kss, response ON self_reports
BEGIN
  UPDATE self_reports SET dirty = 1 WHERE id = NEW.id;
END;

CREATE TRIGGER IF NOT EXISTS gaps_mark_dirty
AFTER UPDATE OF start_ms, end_ms, reason ON gaps
BEGIN
  UPDATE gaps SET dirty = 1 WHERE id = NEW.id;
END;
