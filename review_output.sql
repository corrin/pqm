create or replace function public.review_output(d date) returns jsonb language sql stable as $$
with events as materialized (select * from public.reconstruction_input(d)),
report as materialized (select public.day_input(d) j),
displayed as (
  select value->'id' id from report,jsonb_array_elements(j->'events')
  union all
  select value->'id' from report,jsonb_array_elements(j->'review_topics') where value->>'sent_at' is null
),
coverage as (
  select source, count(*) events, count(at) timed, count(nullif(detail->>'body','')) bodies,
         count(nullif(detail->>'title','')) titles, count(nullif(detail->>'snippet','')) snippets
  from events group by source
), versions as (
  select version, sheet->'reconstruction' r from public.day_sheets where day=d order by version desc limit 2
), results as (
  select version, round(sum(minutes),3) total,
         round(sum(minutes) filter(where status='unknown'),3) unresolved,
         round(sum(minutes) filter(where status='assigned'),3) assigned,
         jsonb_array_length(r#>'{timeline,highlights}') highlights,
         jsonb_array_length(r->'possible_done') possible_done,
         jsonb_array_length(r->'possible_new') possible_new,
         r#>'{timeline,missing_subjects}' missing_subjects
  from versions join public.day_time using(version) where day=d group by version,r
), latest as (select r from versions order by version desc limit 1),
leads as (select value item from latest, jsonb_array_elements((r->'possible_done')||(r->'possible_new'))),
notes as (select value item from public.reconstruction_notes, jsonb_array_elements(items) where day=d),
refs as (select distinct k from (select item from notes union all select item from leads) n,
         jsonb_array_elements(item->'evidence') x(k))
select jsonb_build_object(
 'sources',(select jsonb_agg(to_jsonb(c) order by source) from coverage c),
 'duplicate_ids',(select count(*)-count(distinct id) from events),
 'assistant_outcomes',(select count(*) from events where id->>0='outcome'),
 'missing_from_report',(select count(*) from (select id from events where id->>0<>'outcome'
                                             except all select id from displayed) x),
 'extra_in_report',(select count(*) from (select id from displayed except all select id from events) x),
 'missing_ids',(select count(*) from refs where not exists(select from events where id=k)),
 'unsupported_leads',(select count(*) from leads l where not exists (
     select from notes n where n.item->'evidence'=l.item->'evidence'
       and l.item->>'description' in (n.item->>'possible_done',n.item->>'possible_new'))),
 'versions',(select jsonb_agg(to_jsonb(v) order by version desc) from results v))
$$;
revoke all on function public.review_output(date) from public;
