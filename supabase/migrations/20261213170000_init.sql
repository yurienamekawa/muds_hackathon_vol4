-- =====================================================================
-- fatigue-log : Supabase（PostgreSQL）のテーブル定義
--
-- 使い方：Supabaseのダッシュボード → SQL Editor → 全部貼り付けて Run
--
-- 方針
--   ・SQLiteと同じ構造。id はパソコンの中で自動でふった通し番号
--   ・主キーは (user_id, id)。送り直しても重複しない
--   ・時刻はすべて UTC のミリ秒（bigint）。列の名前に _ms をつける
--   ・user_id は Supabase Auth のユーザーID（uuid）＝匿名ID
--   ・RLS：自分の行だけ読める・書ける。削除はできない
--   ・mouse_moves は容量のため Supabase には作らない（SQLiteだけ）
--   ・打った文字そのもの、ウィンドウのタイトル、URL、画面の内容は保存しない
-- =====================================================================


-- ---------------------------------------------------------------------
-- sessions：記録の単位（起動してから終わるまで）
-- ---------------------------------------------------------------------
create table if not exists public.sessions (
  user_id      uuid    not null default auth.uid(),
  id           bigint  not null,
  start_ms     bigint  not null,
  end_ms       bigint,                       -- 記録中は空。終了時に更新する
  app_version  text    not null,
  keyboard     text    not null check (keyboard in ('builtin', 'external')),
  synced_at    timestamptz not null default now(),
  primary key (user_id, id)
);
create index if not exists sessions_user_start_idx on public.sessions (user_id, start_ms);


-- ---------------------------------------------------------------------
-- key_presses：キー（押して離した1回を1行）
-- ---------------------------------------------------------------------
create table if not exists public.key_presses (
  user_id     uuid    not null default auth.uid(),
  id          bigint  not null,
  down_ms     bigint  not null,
  up_ms       bigint,                        -- 離す前にスリープした場合などは空
  key_detail  text    not null check (key_detail in (
                'char', 'backspace', 'delete', 'enter', 'space',
                'arrow', 'cmd', 'shift', 'option', 'control',
                'eisu', 'kana', 'tab', 'esc', 'other'
              )),
  synced_at   timestamptz not null default now(),
  primary key (user_id, id),
  check (up_ms is null or up_ms >= down_ms)
);
create index if not exists key_presses_user_down_idx on public.key_presses (user_id, down_ms);


-- ---------------------------------------------------------------------
-- self_reports：自己申告（KSS 1〜9）
-- ---------------------------------------------------------------------
create table if not exists public.self_reports (
  user_id    uuid    not null default auth.uid(),
  id         bigint  not null,
  prompt_ms  bigint,                         -- 聞いた時刻。自分から申告したときは空
  answer_ms  bigint,                         -- 答えた時刻
  kss        smallint check (kss between 1 and 9),  -- 答えなかったときは空
  response   text    not null check (response in ('answered', 'later', 'ignored', 'self')),
  synced_at  timestamptz not null default now(),
  primary key (user_id, id),
  -- 答えたとき・自分から申告したときは kss が必須
  check (response not in ('answered', 'self') or kss is not null)
);
create index if not exists self_reports_user_prompt_idx on public.self_reports (user_id, prompt_ms);
create index if not exists self_reports_user_answer_idx on public.self_reports (user_id, answer_ms);


-- ---------------------------------------------------------------------
-- gaps：記録が止まっていた時間
-- ---------------------------------------------------------------------
create table if not exists public.gaps (
  user_id    uuid    not null default auth.uid(),
  id         bigint  not null,
  start_ms   bigint  not null,
  end_ms     bigint,                         -- 止まっている間は空。再開時に更新する
  reason     text    not null check (reason in ('sleep', 'paused', 'app_off')),
  synced_at  timestamptz not null default now(),
  primary key (user_id, id),
  check (end_ms is null or end_ms >= start_ms)
);
create index if not exists gaps_user_start_idx on public.gaps (user_id, start_ms);


-- ---------------------------------------------------------------------
-- mouse_clicks：クリック
-- ---------------------------------------------------------------------
create table if not exists public.mouse_clicks (
  user_id    uuid    not null default auth.uid(),
  id         bigint  not null,
  ts_ms      bigint  not null,
  button     text    not null check (button in ('left', 'right', 'middle')),
  synced_at  timestamptz not null default now(),
  primary key (user_id, id)
);
create index if not exists mouse_clicks_user_ts_idx on public.mouse_clicks (user_id, ts_ms);


-- ---------------------------------------------------------------------
-- mouse_scrolls：スクロール
-- ---------------------------------------------------------------------
create table if not exists public.mouse_scrolls (
  user_id    uuid    not null default auth.uid(),
  id         bigint  not null,
  ts_ms      bigint  not null,
  dx         integer not null,
  dy         integer not null,
  synced_at  timestamptz not null default now(),
  primary key (user_id, id)
);
create index if not exists mouse_scrolls_user_ts_idx on public.mouse_scrolls (user_id, ts_ms);


-- ---------------------------------------------------------------------
-- app_switches：最前面のアプリの切り替え
-- ---------------------------------------------------------------------
create table if not exists public.app_switches (
  user_id    uuid    not null default auth.uid(),
  id         bigint  not null,
  ts_ms      bigint  not null,
  app_name   text    not null,
  synced_at  timestamptz not null default now(),
  primary key (user_id, id)
);
create index if not exists app_switches_user_ts_idx on public.app_switches (user_id, ts_ms);


-- =====================================================================
-- 権限
--   作成時に「Grant API access to new tables automatically」をオフにしたので、
--   ログインしたユーザー（authenticated）にだけ、必要な操作を許可する。
--   ログインしていない（anon）には何も許可しない。削除は誰にも許可しない。
-- =====================================================================
grant usage on schema public to authenticated;

grant select, insert, update on
  public.sessions,
  public.key_presses,
  public.self_reports,
  public.gaps,
  public.mouse_clicks,
  public.mouse_scrolls,
  public.app_switches
to authenticated;

revoke all on
  public.sessions,
  public.key_presses,
  public.self_reports,
  public.gaps,
  public.mouse_clicks,
  public.mouse_scrolls,
  public.app_switches
from anon;


-- =====================================================================
-- RLS（行ごとのアクセス制限）：自分の行だけ読める・書ける・直せる
-- =====================================================================
do $$
declare
  t text;
begin
  foreach t in array array[
    'sessions', 'key_presses', 'self_reports', 'gaps',
    'mouse_clicks', 'mouse_scrolls', 'app_switches'
  ]
  loop
    execute format('alter table public.%I enable row level security', t);

    execute format('drop policy if exists "own rows: select" on public.%I', t);
    execute format('drop policy if exists "own rows: insert" on public.%I', t);
    execute format('drop policy if exists "own rows: update" on public.%I', t);

    execute format(
      'create policy "own rows: select" on public.%I for select to authenticated
         using (user_id = (select auth.uid()))', t);
    execute format(
      'create policy "own rows: insert" on public.%I for insert to authenticated
         with check (user_id = (select auth.uid()))', t);
    execute format(
      'create policy "own rows: update" on public.%I for update to authenticated
         using (user_id = (select auth.uid()))
         with check (user_id = (select auth.uid()))', t);
  end loop;
end $$;


-- =====================================================================
-- （任意）分析する人が全員分を読めるようにする
--   3人で同意してから、コメントを外して実行する。
--   'ここに分析担当のユーザーID' は Authentication → Users の UID に置き換える。
-- =====================================================================
-- do $$
-- declare
--   t text;
-- begin
--   foreach t in array array[
--     'sessions', 'key_presses', 'self_reports', 'gaps',
--     'mouse_clicks', 'mouse_scrolls', 'app_switches'
--   ]
--   loop
--     execute format('drop policy if exists "analyst: select all" on public.%I', t);
--     execute format(
--       'create policy "analyst: select all" on public.%I for select to authenticated
--          using ((select auth.uid()) = ''ここに分析担当のユーザーID''::uuid)', t);
--   end loop;
-- end $$;
