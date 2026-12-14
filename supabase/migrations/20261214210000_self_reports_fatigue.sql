-- =====================================================================
-- 自己申告を 0〜100 の「頭の疲れ」（VAS）に変える（Issue #5、12/14 チームで決定）
--   ・level（1〜9、KSS の眠気）→ fatigue（0〜100、頭の疲れ）
--     0 = まったく疲れていない、100 = これ以上ないほど疲れている
--   ・1〜9 で集めた分は 0〜100 と比べられないので、全員分を消す
--   ・列の名前を変えるので、古いコードのPCが 1〜9 の値を送ってきてもはじかれる（混ざらない）
-- =====================================================================

-- 1〜9 で集めた分を消す（全員分）
delete from public.self_reports;

-- 古いルールを外す
alter table public.self_reports drop constraint if exists self_reports_level_check;
alter table public.self_reports drop constraint if exists self_reports_answer_consistency;

-- level → fatigue（何度流しても安全なように、level があるときだけ変える）
do $$
begin
  if exists (
    select 1 from information_schema.columns
    where table_schema = 'public' and table_name = 'self_reports' and column_name = 'level'
  ) then
    alter table public.self_reports rename column level to fatigue;
  end if;
end $$;

-- 新しいルール
alter table public.self_reports drop constraint if exists self_reports_fatigue_check;
alter table public.self_reports
  add constraint self_reports_fatigue_check check (fatigue between 0 and 100);

alter table public.self_reports
  add constraint self_reports_answer_consistency check (
    (response = 'answered' and fatigue is not null and answer_ms is not null)
    or (response = 'ignored' and fatigue is null and answer_ms is null)
  );
