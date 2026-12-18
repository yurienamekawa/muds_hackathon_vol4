-- =====================================================================
-- スマホ（Slack）から自己申告に答える（docs/slack.md）
--
-- 流れ
--   1. 各自の Mac が、自分のログインで Edge Function（supabase/functions/slack-prompt）に「聞いて」と頼む
--   2. Edge Function が mobile_prompts に1行作り、Slack の DM に「バーで答える」リンクを送る
--      Slack の鍵（ボットのトークン）は Edge Function の Secrets にだけ置く。Mac には置かない
--   3. スマホのバーのページ（mobile/index.html）が submit_mobile_answer(鍵, 値) で答えを置く（ログインなし）
--   4. Mac が take_mobile_answer(鍵) で受け取り、自分の self_reports に記録する
--
-- 守り
--   ・どのテーブルも RLS を有効にし、書き込みのポリシーは作らない。書くのは下の関数と Edge Function（service_role）だけ
--   ・答えを置くには、DM のリンクにだけ入っている長いランダムな鍵がいる。締め切り後・2回目は置けない
--   ・答えを受け取れるのは、その問いを頼んだ本人のログインだけ（auth.uid() で確かめる）
--   ・Slack のつなぎ先は、本人の Slack に届いた「つなぐ」を押すまで使わない（他人の ID を入れても通知を送れない）
--
-- 12/18 の最初の版（mobile_answers）を手で流していても大丈夫なように、先に消してから作る
-- =====================================================================

drop function if exists public.submit_mobile_answer(uuid, integer);
drop function if exists public.take_mobile_answer(uuid);
drop function if exists public.confirm_slack_link(uuid);
drop table if exists public.mobile_answers;


-- Slack のつなぎ先（1人1つ）
create table if not exists public.slack_links (
  user_id        uuid        primary key references auth.users (id) on delete cascade,
  slack_user_id  text        not null check (slack_user_id ~ '^[UW][A-Z0-9]{2,}$'),
  confirm_token  uuid,                    -- 「つなぐ」のリンクの鍵。押したら空にする
  confirmed_at   timestamptz,             -- 「つなぐ」を押した時刻。空のうちは通知を送らない
  created_at     timestamptz not null default now()
);
alter table public.slack_links enable row level security;
drop policy if exists "自分のつなぎ先だけ読める" on public.slack_links;
create policy "自分のつなぎ先だけ読める" on public.slack_links
  for select to authenticated using (user_id = auth.uid());


-- 1回分の問い
create table if not exists public.mobile_prompts (
  key          uuid        primary key,   -- DM のリンクに入れる鍵
  user_id      uuid        not null references auth.users (id) on delete cascade,
  slack_channel text,
  slack_ts     text,
  status       text        not null default 'waiting'
               check (status in ('waiting', 'answered', 'skipped', 'taken', 'closed')),
  fatigue      integer     check (fatigue between 0 and 100),
  answered_at  timestamptz,
  expires_at   timestamptz not null,
  created_at   timestamptz not null default now()
);
create index if not exists mobile_prompts_user_created_idx on public.mobile_prompts (user_id, created_at);
alter table public.mobile_prompts enable row level security;   -- ポリシーなし＝直接は誰も読めない


-- スマホ：答えを置く。p_fatigue が null なら「今は答えない」。置けたら true
create or replace function public.submit_mobile_answer(p_key uuid, p_fatigue integer)
returns boolean
language plpgsql
security definer
set search_path = public
as $$
begin
  if p_key is null or (p_fatigue is not null and (p_fatigue < 0 or p_fatigue > 100)) then
    return false;
  end if;
  update public.mobile_prompts
     set status = case when p_fatigue is null then 'skipped' else 'answered' end,
         fatigue = p_fatigue,
         answered_at = now()
   where key = p_key and status = 'waiting' and expires_at > now();
  return found;
end;
$$;

-- Mac：自分の問いの答えを受け取る。まだなら null。{"fatigue": 60} か {"skipped": true}
create or replace function public.take_mobile_answer(p_key uuid)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  r public.mobile_prompts;
begin
  select * into r from public.mobile_prompts
   where key = p_key and user_id = auth.uid() and status in ('answered', 'skipped')
   for update;
  if not found then
    return null;
  end if;
  update public.mobile_prompts set status = 'taken' where key = p_key;
  if r.status = 'skipped' then
    return jsonb_build_object('skipped', true);
  end if;
  return jsonb_build_object('fatigue', r.fatigue);
end;
$$;

-- スマホ：Slack に届いた「つなぐ」を押した。つなげたら true（鍵は1日で切れる）
create or replace function public.confirm_slack_link(p_token uuid)
returns boolean
language plpgsql
security definer
set search_path = public
as $$
begin
  if p_token is null then
    return false;
  end if;
  update public.slack_links
     set confirmed_at = now(), confirm_token = null
   where confirm_token = p_token and created_at > now() - interval '1 day';
  return found;
end;
$$;

-- テーブルの権限。新しいプロジェクトでは、SQL で作ったテーブルに service_role（Edge Function）の権限が自動でつかないことがあるので、はっきり書く
-- anon・authenticated は直接は書けない（書くのは上の関数と Edge Function だけ）。authenticated は RLS で自分のつなぎ先だけ読める
revoke all on public.slack_links, public.mobile_prompts from anon, authenticated;
grant select, insert, update, delete on public.slack_links, public.mobile_prompts to service_role;
grant select on public.slack_links to authenticated;

revoke all on function public.submit_mobile_answer(uuid, integer) from public;
revoke all on function public.take_mobile_answer(uuid) from public;
revoke all on function public.confirm_slack_link(uuid) from public;
grant execute on function public.submit_mobile_answer(uuid, integer) to anon, authenticated;
grant execute on function public.take_mobile_answer(uuid) to authenticated;
grant execute on function public.confirm_slack_link(uuid) to anon, authenticated;
