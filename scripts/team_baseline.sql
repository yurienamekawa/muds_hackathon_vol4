-- みまもりん：チームの「普段の基準」（新しい人が自分の基準ができるまで使う。12/19）
-- Supabase の SQL Editor にそのまま貼って Run。出るのは指標ごとの数字だけ（人ごとの基準の真ん中）
with k as (            -- キー（となりのキーとの間隔つき）
  select user_id, down_ms, up_ms, key_detail,
         down_ms - lag(down_ms) over (partition by user_id order by down_ms) as iki
  from public.key_presses
),
blk as (               -- 普段：15分ごとの区切りの6つの指標（100回以上打った区切りだけ）
  select k.user_id, k.down_ms / 900000 as b,
         avg((k.key_detail in ('backspace', 'delete'))::int::float8)                                   as delete_rate,
         percentile_cont(0.75) within group (order by k.iki) filter (where k.iki < 5000)
           - percentile_cont(0.25) within group (order by k.iki) filter (where k.iki < 5000)          as iki_iqr_ms,
         percentile_cont(0.5) within group (order by k.iki) filter (where k.iki < 5000)               as iki_median_ms,
         percentile_cont(0.5) within group (order by (k.up_ms - k.down_ms))                           as hold_median_ms,
         count(*) filter (where k.iki >= 5000)::float8                                               as long_pause_count
  from k group by 1, 2 having count(*) >= 100
),
blk2 as (
  select blk.*, coalesce((select count(*) from public.app_switches a
                          where a.user_id = blk.user_id and a.ts_ms / 900000 = blk.b), 0)::float8 as app_switch_count
  from blk
),
vals as (
  select user_id, m, v from blk2,
  lateral (values ('delete_rate', delete_rate), ('iki_iqr_ms', iki_iqr_ms), ('iki_median_ms', iki_median_ms),
                  ('hold_median_ms', hold_median_ms), ('long_pause_count', long_pause_count),
                  ('app_switch_count', app_switch_count)) t(m, v)
  where v is not null
),
med as (select user_id, m, percentile_cont(0.5) within group (order by v) as med from vals group by 1, 2),
base as (              -- 普段の基準：中央値と MAD（小さすぎるときはアプリと同じ最小値で割る）
  select vals.user_id, vals.m, med.med,
         greatest(percentile_cont(0.5) within group (order by abs(vals.v - med.med)),
                  case vals.m when 'delete_rate' then 0.01 when 'iki_iqr_ms' then 10 when 'iki_median_ms' then 10
                              when 'hold_median_ms' then 5 else 1 end) as sc
  from vals join med using (user_id, m) group by 1, 2, 3
)
,
who as (               -- 記録（キーの数）が多い上位3人だけ（チームの3人）
  select user_id from public.key_presses group by 1 order by count(*) desc limit 3
)
select base.m as metric,
       count(*) as people,
       round(percentile_cont(0.5) within group (order by base.med)::numeric, 4) as median,
       round(percentile_cont(0.5) within group (order by base.sc)::numeric, 4)  as mad
from base join who using (user_id)
group by base.m order by base.m;
