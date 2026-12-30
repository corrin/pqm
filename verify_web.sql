-- Run after a scan. Compare individual visit IDs, including repeated visits
-- within a minute. The planner's site summary intentionally groups those.
with bounds as (
 select d::date as nz_day, d::timestamp at time zone 'Pacific/Auckland' as lo,
        (d::date+1)::timestamp at time zone 'Pacific/Auckland' as hi
 from generate_series(timestamp '2026-12-15',
      (now() at time zone 'Pacific/Auckland')::date::timestamp, interval '1 day') d
), evidence as (
 select nz_day, jsonb_build_array('visit',machine,source,event_id,extract(epoch from at)) id,
        'screen' as stage
 from bounds join collector.user_screen on at>=lo and at<hi
 where source like 'chrome/%'
 union all
 select nz_day,id,'reconstruction'
 from bounds cross join lateral public.reconstruction_input(nz_day)
 where id->>0='visit'
 union all
 select nz_day,e->'id','planner'
 from bounds cross join lateral jsonb_array_elements(public.day_input(nz_day)->'events') e
 where e->'id'->>0='visit'
), checks as (
 select nz_day,id,count(*)=3 and count(distinct stage)=3 as matched
 from evidence group by nz_day,id
)
select nz_day,count(id) as visit_ids,count(*) filter(where matched is false) as mismatches
from bounds left join checks using(nz_day)
group by nz_day order by nz_day;
