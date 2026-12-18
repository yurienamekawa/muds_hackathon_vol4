-- =====================================================================
-- スマホのバーのページ（mobile/index.html）から、自己申告の答えを受け取る場所（Slack から開く。docs/slack.md）
--   ・PC が Slack に送るリンクに、毎回ちがう長いランダムな鍵（key）を入れる
--   ・スマホのページは submit_mobile_answer(key, 値) で答えを置くだけ（ログインなし。公開キーで呼ぶ）
--   ・PC は take_mobile_answer(key) で答えを受け取り、自分の self_reports に記録する（受け取った行は消える）
--   ・テーブルそのものは誰も直接読めない（RLS を有効にして、ポリシーを作らない）。鍵を知らないと答えは読めない
--   ・置いたまま受け取られなかった答えは1日で消える
-- =====================================================================

create table if not exists public.mobile_answers (
  key          uuid        primary key,
  fatigue      integer     not null check (fatigue between 0 and 100),
  answered_at  timestamptz not null default now()
);
alter table public.mobile_answers enable row level security;

-- スマホ：答えを置く。同じ鍵で2回目は置かない（先に答えた値が残る）。置けたら true
create or replace function public.submit_mobile_answer(p_key uuid, p_fatigue integer)
returns boolean
language plpgsql
security definer
set search_path = public
as $$
declare
  n integer;
begin
  if p_key is null or p_fatigue is null or p_fatigue < 0 or p_fatigue > 100 then
    return false;
  end if;
  delete from public.mobile_answers where answered_at < now() - interval '1 day';
  insert into public.mobile_answers (key, fatigue) values (p_key, p_fatigue)
    on conflict (key) do nothing;
  get diagnostics n = row_count;
  return n = 1;
end;
$$;

-- PC：答えを受け取る（受け取ったら消す）。まだなければ null
create or replace function public.take_mobile_answer(p_key uuid)
returns integer
language sql
security definer
set search_path = public
as $$
  delete from public.mobile_answers where key = p_key returning fatigue;
$$;

revoke all on function public.submit_mobile_answer(uuid, integer) from public;
revoke all on function public.take_mobile_answer(uuid) from public;
grant execute on function public.submit_mobile_answer(uuid, integer) to anon, authenticated;
grant execute on function public.take_mobile_answer(uuid) to anon, authenticated;
