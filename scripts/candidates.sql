-- みまもりん：とっているデータ全部から、自己申告（疲れ）と一緒に動くものを探す（12/19）
-- Supabase の SQL Editor にそのまま貼って Run。出るのは集計した数字（相関）だけ。人は A・B・C…、最後の行が全員
-- 自己申告の前15分の値と、自己申告（0〜100）の相関を、人ごとに出す（人ごとの相関なので、普段の基準はいらない）
-- 全員の行は、人ごとの相関を申告の数で重みづけした平均
with r as (            -- 自己申告（聞いた時刻。自分から申告したものは答えた時刻）
  select user_id, id, coalesce(prompt_ms, answer_ms) as t, fatigue::float8 as y
  from public.self_reports
  where fatigue is not null and response in ('answered', 'self')
),
k as (
  select user_id, down_ms, up_ms, key_detail,
         down_ms - lag(down_ms) over (partition by user_id order by down_ms) as iki
  from public.key_presses
),
f as (                 -- 自己申告の前15分の、いろいろな値（100回以上打っていた分だけ）
  select r.user_id, r.id, r.y, r.t,
         -- 今の6つ
         avg((k.key_detail in ('backspace', 'delete'))::int::float8)                                   as delete_rate,
         percentile_cont(0.75) within group (order by k.iki) filter (where k.iki < 5000)
           - percentile_cont(0.25) within group (order by k.iki) filter (where k.iki < 5000)          as rhythm_iqr,
         percentile_cont(0.5) within group (order by k.iki) filter (where k.iki < 5000)               as iki_median,
         percentile_cont(0.5) within group (order by (k.up_ms - k.down_ms))                           as hold_median,
         count(*) filter (where k.iki >= 5000)::float8                                               as long_pauses,
         -- キーの種類・量（今は使っていない）
         count(*)::float8 / 15                                                                       as keys_per_min,
         avg((k.key_detail = 'enter')::int::float8)                                                    as enter_rate,
         avg((k.key_detail = 'space')::int::float8)                                                    as space_rate,
         avg((k.key_detail = 'arrow')::int::float8)                                                    as arrow_rate,
         avg((k.key_detail in ('cmd', 'control', 'option'))::int::float8)                              as shortcut_rate,
         avg((k.key_detail in ('eisu', 'kana'))::int::float8)                                          as ime_switch_rate,
         avg((k.key_detail = 'tab')::int::float8)                                                      as tab_rate,
         avg(k.iki) filter (where k.iki < 5000)                                                        as iki_mean,
         stddev(k.iki) filter (where k.iki < 5000)                                                     as iki_sd,
         count(*) filter (where k.iki between 2000 and 4999)::float8                                   as short_pauses
  from r join k on k.user_id = r.user_id and k.down_ms >= r.t - 900000 and k.down_ms < r.t
  group by r.user_id, r.id, r.y, r.t having count(*) >= 100
),
g as (                 -- マウス・アプリ・続けた時間・時間帯
  select f.*,
         (select count(*) from public.app_switches a where a.user_id = f.user_id and a.ts_ms >= f.t - 900000 and a.ts_ms < f.t)::float8 as app_switches,
         (select count(*) from public.mouse_clicks c where c.user_id = f.user_id and c.ts_ms >= f.t - 900000 and c.ts_ms < f.t)::float8 as clicks,
         (select count(*) from public.mouse_scrolls s where s.user_id = f.user_id and s.ts_ms >= f.t - 900000 and s.ts_ms < f.t)::float8 as scrolls,
         (select coalesce(sum(abs(s.dy)), 0) from public.mouse_scrolls s where s.user_id = f.user_id and s.ts_ms >= f.t - 900000 and s.ts_ms < f.t)::float8 as scroll_amount,
         -- 最後に休んでから（セッションの始まり・止まっていた時間の終わりのうち新しい方）何分たったか
         (f.t - greatest(
            coalesce((select max(se.start_ms) from public.sessions se where se.user_id = f.user_id and se.start_ms <= f.t), 0),
            coalesce((select max(ga.end_ms) from public.gaps ga where ga.user_id = f.user_id and ga.end_ms <= f.t), 0)
          ))::float8 / 60000                                                                          as minutes_since_break,
         extract(hour from to_timestamp(f.t / 1000.0) at time zone 'Asia/Tokyo')::float8              as hour_of_day
  from f
),
who as (
  select user_id, chr(64 + dense_rank() over (order by count(*) desc)::int) as person
  from public.key_presses group by 1
),
per as (               -- 人ごとの相関
  select who.person, count(*) as n,
         corr(delete_rate, y) as delete_rate, corr(rhythm_iqr, y) as rhythm_iqr, corr(iki_median, y) as iki_median,
         corr(hold_median, y) as hold_median, corr(long_pauses, y) as long_pauses, corr(app_switches, y) as app_switches,
         corr(keys_per_min, y) as keys_per_min, corr(enter_rate, y) as enter_rate, corr(space_rate, y) as space_rate,
         corr(arrow_rate, y) as arrow_rate, corr(shortcut_rate, y) as shortcut_rate, corr(ime_switch_rate, y) as ime_switch_rate,
         corr(tab_rate, y) as tab_rate, corr(iki_mean, y) as iki_mean, corr(iki_sd, y) as iki_sd,
         corr(short_pauses, y) as short_pauses, corr(clicks, y) as clicks, corr(scrolls, y) as scrolls,
         corr(scroll_amount, y) as scroll_amount, corr(minutes_since_break, y) as minutes_since_break,
         corr(hour_of_day, y) as hour_of_day
  from g join who using (user_id) group by who.person
),
cols as (              -- 縦に並べる（指標 × 人）
  select person, n, m, v from per,
  lateral (values
    ('1 今：打ち間違い', delete_rate), ('1 今：リズムの乱れ', rhythm_iqr), ('1 今：打つ間隔', iki_median),
    ('1 今：押す長さ', hold_median), ('1 今：手が止まる(5秒〜)', long_pauses), ('1 今：アプリ切替', app_switches),
    ('2 打つ量（回/分）', keys_per_min), ('2 Enter の割合', enter_rate), ('2 スペースの割合', space_rate),
    ('2 矢印キーの割合', arrow_rate), ('2 ⌘・ctrl・option の割合', shortcut_rate), ('2 英数・かなの割合', ime_switch_rate),
    ('2 Tab の割合', tab_rate), ('2 打つ間隔の平均', iki_mean), ('2 打つ間隔のばらつき(SD)', iki_sd),
    ('2 少し止まる(2〜5秒)', short_pauses), ('3 クリック回数', clicks), ('3 スクロール回数', scrolls),
    ('3 スクロール量', scroll_amount), ('4 休んでからの分', minutes_since_break), ('4 時間帯（時）', hour_of_day)
  ) x(m, v)
)
select m as "指標（自己申告との相関）",
       round((sum(v * n) filter (where v is not null) / nullif(sum(n) filter (where v is not null), 0))::numeric, 2) as "全員",
       round((max(v) filter (where person = 'A'))::numeric, 2) as "A",
       round((max(v) filter (where person = 'B'))::numeric, 2) as "B",
       round((max(v) filter (where person = 'C'))::numeric, 2) as "C",
       round((max(v) filter (where person = 'D'))::numeric, 2) as "D",
       round((max(v) filter (where person = 'E'))::numeric, 2) as "E",
       sum(n) filter (where v is not null) as "申告の数"
from cols group by m order by m;
