-- =====================================================================
-- self_reports を SQLite（Issue #2）に合わせる
--   ・kss → level（範囲は 1〜9 のまま、名前だけそろえる）
--   ・response は answered（答えた）／ignored（反応なし）の2つだけにする
--   ・自己申告は必ず通知で聞くので、prompt_ms を必須にする
--   ・答えたときは level と answer_ms が必須、反応がなかったときはどちらも空
--   ・sessions の app_version は使わないので消す
-- =====================================================================

alter table public.sessions drop column if exists app_version;

do $$
begin
  if exists (
    select 1 from information_schema.columns
    where table_schema = 'public' and table_name = 'self_reports' and column_name = 'kss'
  ) then
    alter table public.self_reports rename column kss to level;
  end if;
end $$;

-- 古いルールを外す
alter table public.self_reports drop constraint if exists self_reports_kss_check;
alter table public.self_reports drop constraint if exists self_reports_check;
alter table public.self_reports drop constraint if exists self_reports_response_check;
alter table public.self_reports drop constraint if exists self_reports_level_check;
alter table public.self_reports drop constraint if exists self_reports_level_required;
alter table public.self_reports drop constraint if exists self_reports_answer_consistency;

-- 新しいルール
alter table public.self_reports alter column prompt_ms set not null;

alter table public.self_reports
  add constraint self_reports_level_check check (level between 1 and 9);

alter table public.self_reports
  add constraint self_reports_response_check check (response in ('answered', 'ignored'));

alter table public.self_reports
  add constraint self_reports_answer_consistency check (
    (response = 'answered' and level is not null and answer_ms is not null)
    or (response = 'ignored' and level is null and answer_ms is null)
  );
