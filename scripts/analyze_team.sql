-- みまもりん：全員の記録で「回帰」と「○○型」を確かめる（12/19）
-- Supabase の SQL Editor にそのまま貼って Run。出るのは集計した数字だけ（人は A・B・C…。打った内容・アプリ名は使わない）
-- アプリとのちがい（ざっくり版）：普段の基準は「15分ごとの区切り」の中央値・MAD（アプリは1分ずつずらした窓・直近7日）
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
),
r as (                 -- 自己申告（聞いた時刻。自分から申告したものは答えた時刻）
  select user_id, id, coalesce(prompt_ms, answer_ms) as t, fatigue::float8 as y
  from public.self_reports
  where fatigue is not null and response in ('answered', 'self')
),
rw as (                -- 自己申告の前15分の6つの指標（100回以上打っていた分だけ）
  select r.user_id, r.id, r.y,
         avg((k.key_detail in ('backspace', 'delete'))::int::float8)                                   as delete_rate,
         percentile_cont(0.75) within group (order by k.iki) filter (where k.iki < 5000)
           - percentile_cont(0.25) within group (order by k.iki) filter (where k.iki < 5000)          as iki_iqr_ms,
         percentile_cont(0.5) within group (order by k.iki) filter (where k.iki < 5000)               as iki_median_ms,
         percentile_cont(0.5) within group (order by (k.up_ms - k.down_ms))                           as hold_median_ms,
         count(*) filter (where k.iki >= 5000)::float8                                               as long_pause_count,
         (select count(*) from public.app_switches a
          where a.user_id = r.user_id and a.ts_ms >= r.t - 900000 and a.ts_ms < r.t)::float8         as app_switch_count
  from r join k on k.user_id = r.user_id and k.down_ms >= r.t - 900000 and k.down_ms < r.t
  group by r.user_id, r.id, r.y, r.t having count(*) >= 100
),
rz as (                -- 普段からのズレ（z。−3〜+3 に切る。大きいほど疲れ）
  select rw.user_id, rw.id, rw.y, x.m,
         least(3, greatest(-3, (x.v - base.med) / base.sc)) as z
  from rw
  cross join lateral (values ('delete_rate', rw.delete_rate), ('iki_iqr_ms', rw.iki_iqr_ms), ('iki_median_ms', rw.iki_median_ms),
                  ('hold_median_ms', rw.hold_median_ms), ('long_pause_count', rw.long_pause_count),
                  ('app_switch_count', rw.app_switch_count)) x(m, v)
  join base on base.user_id = rw.user_id and base.m = x.m
  where x.v is not null
),
s as (                 -- 1回の申告 = 1行（ズレがない指標は 0）
  select user_id, id, y,
         coalesce(max(z) filter (where m = 'delete_rate'), 0)      as z1,
         coalesce(max(z) filter (where m = 'iki_iqr_ms'), 0)       as z2,
         coalesce(max(z) filter (where m = 'iki_median_ms'), 0)    as z3,
         coalesce(max(z) filter (where m = 'hold_median_ms'), 0)   as z4,
         coalesce(max(z) filter (where m = 'long_pause_count'), 0) as z5,
         coalesce(max(z) filter (where m = 'app_switch_count'), 0) as z6
  from rz group by 1, 2, 3
),
who as (               -- 名前を伏せる：キーの多い順に A, B, C…
  select user_id, chr(64 + dense_rank() over (order by count(*) desc)::int) as person,
         count(*) as keys, count(distinct (down_ms / 86400000)) as days
  from public.key_presses group by 1
),
person as (select who.person, who.keys, who.days, s.* from s join who using (user_id))
select person, max(days) as days, max(keys) as keys, count(*) as reports,
       round(avg(y)::numeric, 1) as fatigue_mean,
       count(*) filter (where y >= 60) as tired_reports,
       -- 自己申告と、それぞれの指標のズレが一緒に動く度合い（相関）
       round(corr(z1, y)::numeric, 2) as r_delete, round(corr(z2, y)::numeric, 2) as r_rhythm,
       round(corr(z3, y)::numeric, 2) as r_speed,  round(corr(z4, y)::numeric, 2) as r_hold,
       round(corr(z5, y)::numeric, 2) as r_pause,  round(corr(z6, y)::numeric, 2) as r_app,
       -- ○○型（案A）：「疲れた（60以上）」と答えたときの、指標ごとのズレの平均
       round((avg(z1) filter (where y >= 60))::numeric, 2) as tired_delete, round((avg(z2) filter (where y >= 60))::numeric, 2) as tired_rhythm,
       round((avg(z3) filter (where y >= 60))::numeric, 2) as tired_speed,  round((avg(z4) filter (where y >= 60))::numeric, 2) as tired_hold,
       round((avg(z5) filter (where y >= 60))::numeric, 2) as tired_pause,  round((avg(z6) filter (where y >= 60))::numeric, 2) as tired_app,
       -- 回帰用の集計（これを貼ってもらえれば、重みを計算できる。ひとりひとりの値は戻せない）
       json_build_object(
         'n', count(*), 'sy', sum(y), 'syy', sum(y * y),
         'sz', json_build_array(sum(z1), sum(z2), sum(z3), sum(z4), sum(z5), sum(z6)),
         'szy', json_build_array(sum(z1*y), sum(z2*y), sum(z3*y), sum(z4*y), sum(z5*y), sum(z6*y)),
         'szz', json_build_array(
           json_build_array(sum(z1*z1), sum(z1*z2), sum(z1*z3), sum(z1*z4), sum(z1*z5), sum(z1*z6)),
           json_build_array(sum(z2*z1), sum(z2*z2), sum(z2*z3), sum(z2*z4), sum(z2*z5), sum(z2*z6)),
           json_build_array(sum(z3*z1), sum(z3*z2), sum(z3*z3), sum(z3*z4), sum(z3*z5), sum(z3*z6)),
           json_build_array(sum(z4*z1), sum(z4*z2), sum(z4*z3), sum(z4*z4), sum(z4*z5), sum(z4*z6)),
           json_build_array(sum(z5*z1), sum(z5*z2), sum(z5*z3), sum(z5*z4), sum(z5*z5), sum(z5*z6)),
           json_build_array(sum(z6*z1), sum(z6*z2), sum(z6*z3), sum(z6*z4), sum(z6*z5), sum(z6*z6)))
       ) as regression_stats
from person group by person order by person;
