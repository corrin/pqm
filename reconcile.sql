create table public.session_proposals (
    day date not null,
    session_id integer not null,
    first_at timestamptz not null,
    ref text not null,
    primary key(session_id,first_at),
    foreign key(session_id,first_at) references public.session_purpose(session_id,first_at),
    foreign key(day,ref) references public.review_context(day,ref),
    check (day=(first_at at time zone 'Pacific/Auckland')::date)
);

create table public.review_browsers (
    machine uuid not null,
    source text not null,
    app_id text not null,
    primary key(machine,source)
);

create table public.reconstruction_notes (
    day date primary key,
    items jsonb not null check(jsonb_typeof(items)='array'),
    reviewed_at timestamptz not null default clock_timestamp()
);

create or replace function public.review_intervals(d date)
returns table(source text, evidence_id text, ref text, started timestamptz, finished timestamptz, foreground boolean)
language sql stable as $$
with topics as (
  select r.provider, i->>'source_id' cid, p.ref, (i->>'sent_at')::timestamptz at_time,
         jsonb_build_array('review',r.provider,r.day,extract(epoch from r.submitted_at),n) eid
  from public.chat_reviews r cross join lateral jsonb_array_elements(r.items) with ordinality q(i,n)
  left join public.current_proposals p on (p.day,p.provider,p.position)=(r.day,r.provider,q.n)
  where r.day=d and i ? 'source_id'
), turns as (
  select *,lead(at_time) over w until_at,lead(ref) over w next_ref,
         lead(cid) over w next_cid,lead(provider) over w next_provider,lead(eid) over w next_eid,
         count(*) over(partition by at_time) simultaneous
  from topics where at_time is not null
  window w as (order by at_time,eid)
), pairs as (
  select *,lead(simultaneous) over(order by at_time,eid) next_count from turns
), single_purpose as (
  select provider,cid,min(ref) ref from topics group by provider,cid
  having count(*)=count(ref) and count(distinct ref)=1
), visits as (
  select v.machine,v.source,v.chat_tool,v.chat_uuid::text cid,v.at,b.app_id,
         lead(v.at) over w until_at,lead(v.chat_tool) over w next_tool,
         lead(v.chat_uuid::text) over w next_cid
  from collector.user_screen v join public.review_browsers b using(machine,source)
  where v.at>=d::timestamp at time zone 'Pacific/Auckland'
    and v.at<(d+1)::timestamp at time zone 'Pacific/Auckland'
  window w as (partition by v.machine,v.source order by v.at,v.event_id)
)
select s.tool, jsonb_build_array(s.id,extract(epoch from p.first_at))::text, a.ref, lower(span),upper(span),false
from public.purpose_spans(d) p join public.session_proposals a using(session_id,first_at)
join ai_chats.sessions s on s.id=p.session_id cross join lateral unnest(p.spans) span
union all
select 'confirmed', (i->'evidence'->0)::text, c.ref, (i->>'at')::timestamptz,
       (i->>'confirmed_end')::timestamptz,false
from public.reconstruction_notes n cross join lateral jsonb_array_elements(n.items) i
join public.review_context c on c.day=d and c.ref=i->>'ref'
where n.day=d and i ? 'confirmed_end'
union all
select provider,jsonb_build_array(eid,next_eid)::text,ref,at_time,until_at,false
from pairs
where simultaneous=1 and next_count=1 and provider=next_provider and cid=next_cid
  and ref=next_ref and until_at-at_time<=interval '15 minutes'
  and ref not in ('purpose:automation','task:' || {{friends}},'task:' || {{exercise}})
union all
select v.chat_tool, v.cid, p.ref, greatest(v.at,f.at),least(v.until_at,f.end_at),true
from visits v join single_purpose p on (p.provider,p.cid)=(v.chat_tool,v.cid)
join collector.user_screen f on f.machine=v.machine and f.source='foreground' and f.app_id=v.app_id
  and f.at<v.until_at and f.end_at>v.at and f.end_at>f.at
where v.cid=v.next_cid and v.chat_tool=v.next_tool and v.until_at>v.at
  and v.until_at-v.at<=interval '2 minutes'
  and p.ref not in ('purpose:automation','task:' || {{friends}},'task:' || {{exercise}})
$$;

-- Split at every boundary. Multiple simultaneous foreground purposes remain unresolved.
create or replace function public.reconciled_review(d date)
returns table(started timestamptz,finished timestamptz,ref text,decision text,refs text[],sources text[],evidence jsonb)
language sql stable as $$
with measured as materialized (select * from public.review_intervals(d)),
claims as (
 select * from measured
 union all
 select 'context', (i->'evidence'->0)::text, i->>'ref', lower(part),upper(part),false
 from public.reconstruction_notes n cross join lateral jsonb_array_elements(n.items) i
 cross join lateral unnest(
   tstzmultirange(tstzrange((i->>'at')::timestamptz,(i->>'estimated_end')::timestamptz,'[)'))
   - coalesce((select range_agg(tstzrange(started,finished,'[)')) from measured),'{}'::tstzmultirange)
 ) part
 where n.day=d and i ? 'estimated_end'
),
edges as (select started t from claims union select finished from claims),
pieces as (select t,lead(t) over(order by t) z from edges),
active as (
 select t,z,array_agg(distinct c.ref order by c.ref) all_refs,
        array_agg(distinct c.ref) filter(where c.foreground) fg,
        array_agg(distinct c.source order by c.source) src,
        jsonb_agg(distinct jsonb_build_array(c.source,c.evidence_id,c.ref)) ids
 from pieces join claims c on c.started<=t and c.finished>=z
 group by t,z
)
select t,z,case when cardinality(all_refs)=1 then all_refs[1]
                 when cardinality(fg)=1 then fg[1] end,
       case when cardinality(all_refs)=1 and cardinality(src)>1 then 'shared'
            when cardinality(all_refs)=1 then 'single'
            when cardinality(fg)=1 then 'foreground' else 'unresolved' end,
       all_refs,src,ids
from active order by t
$$;

create or replace function public.reconciliation(d date) returns jsonb language sql stable as $$
with r as materialized (select * from public.reconciled_review(d)),
spans as (
  select r.started, jsonb_build_object(
    'start',to_char(r.started at time zone 'Pacific/Auckland','YYYY-MM-DD"T"HH24:MI:SS.US'),
    'end',to_char(r.finished at time zone 'Pacific/Auckland','YYYY-MM-DD"T"HH24:MI:SS.US'),
    'ref',r.ref,'decision',r.decision,'sources',r.sources,'evidence',r.evidence,
    'allocation',case when r.ref is null then 'Conflicting purposes' else c.label end,
    'activity',case when r.ref is null then 'Unresolved overlap'
                    when 'confirmed'=any(r.sources) or 'context'=any(r.sources) then (
                      select i->>'activity' from public.reconstruction_notes n,jsonb_array_elements(n.items) i
                      where n.day=d and r.started>=(i->>'at')::timestamptz
                        and r.finished<=coalesce(i->>'estimated_end',i->>'confirmed_end')::timestamptz)
                    when local.session_id is not null then local.activity else c.label end,
    'purpose',local.purpose,'outcome',local.outcome,
    'todoist_id',a.todoist_id) val
  from r left join public.review_context c on c.day=d and c.ref=r.ref
  left join lateral (
    select p.* from jsonb_array_elements(r.evidence) j
    join public.session_purpose p on jsonb_build_array(p.session_id,extract(epoch from p.first_at))::text=j->>1
    where j->>0 in ('codex','claude-code') and j->>2=r.ref
    order by p.session_id,p.first_at limit 1
  ) local on true
  left join public.activities a on a.id=local.activity_id and 'task:'||a.todoist_id=r.ref
)
select jsonb_build_object(
  'findings',(select items from public.reconstruction_notes where day=d),
  'sessions',coalesce((select jsonb_agg(jsonb_build_object('id',p.session_id,'first_at',p.first_at,
      'last_at',p.last_at,'activity',p.activity,'ref',s.ref) order by p.first_at,p.session_id)
      from public.session_purpose p join public.session_proposals s using(session_id,first_at)
      where s.day=d),'[]'),
  'intervals',coalesce((select jsonb_agg(val order by started) from spans),'[]'::jsonb),
  'unclassified_sessions',(select count(distinct m.session_id) from ai_chats.messages m
     where m.at>=d::timestamp at time zone 'Pacific/Auckland'
       and m.at<(d+1)::timestamp at time zone 'Pacific/Auckland'
       and m.origin !~ '^(sdk|exec|subagent)' and m.origin not like '%:%'
       and not exists (select from public.session_purpose p join public.session_proposals sp using(session_id,first_at)
                       where m.session_id=p.session_id and m.at between p.first_at and p.last_at)),
  'reviewed_topics',(select count(*) from public.current_proposals where day=d),
  'received_topics',(select coalesce(sum(jsonb_array_length(items)),0) from public.chat_reviews where day=d),
  'providers',(select count(*) from public.chat_reviews where day=d and coverage<>'unavailable'),
  'conflicts',(select count(*) from r where decision='unresolved'))
$$;
