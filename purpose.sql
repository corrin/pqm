-- Planner interpretations, anchored to the first and last observed prompts.
create table public.session_purpose (
  session_id integer not null,
  first_at timestamptz not null,
  last_at timestamptz not null,
  purpose text not null,
  activity text not null,
  allocation text not null,
  outcome text,
  activity_id integer references public.activities(id),
  primary key (session_id,first_at),
  exclude using gist (int8range(session_id,session_id,'[]') with &&, tstzrange(first_at,last_at,'[]') with &&),
  foreign key (session_id,first_at) references ai_chats.messages(session_id,at),
  foreign key (session_id,last_at) references ai_chats.messages(session_id,at),
  check (last_at >= first_at),
  check ((first_at at time zone 'Pacific/Auckland')::date = (last_at at time zone 'Pacific/Auckland')::date)
);

-- Reading all sessions on one clock prevents parallel threads earning the same minutes.
create or replace function public.purpose_spans(d date)
returns table(session_id integer, first_at timestamptz, last_at timestamptz,
  purpose text, activity text, allocation text, outcome text, prompts bigint, spans tstzmultirange)
language sql stable as $$
with prompts as (
  select m.session_id,m.at,lead(m.session_id) over w next_id,lead(m.at) over w next_at,
         lead(m.at) over (partition by m.session_id order by m.at) resumed,
         count(*) over (partition by m.at) simultaneous
  from ai_chats.messages m
  where m.at >= (d::timestamp at time zone 'Pacific/Auckland')
    and m.at < ((d+1)::timestamp at time zone 'Pacific/Auckland')
    and m.origin !~ '^(sdk|exec|subagent)' and m.origin not like '%:%'
  window w as (order by m.at,m.session_id)
), evidence as (
  select p.*,a.first_at,a.last_at,a.purpose,a.activity,a.allocation,a.outcome
  from prompts p left join public.session_purpose a on p.session_id=a.session_id
    and p.at between a.first_at and a.last_at
)
select e.session_id,e.first_at,e.last_at,e.purpose,e.activity,e.allocation,e.outcome,
       count(*),range_agg(tstzrange(e.at,e.next_at,'[)')) filter (
           where e.simultaneous=1 and e.resumed<=e.last_at and e.resumed-e.at<=interval '15 minutes'
             and (e.next_id=e.session_id or e.next_at-e.at<=interval '2 minutes'))
from evidence e
group by e.session_id,e.first_at,e.last_at,e.purpose,e.activity,e.allocation,e.outcome
order by min(e.at)
$$;

create or replace function public.purpose_timeline(d date)
returns table(session_id integer, first_at timestamptz, last_at timestamptz,
  purpose text, activity text, allocation text, outcome text, prompts bigint, estimated_min numeric)
language sql stable as $$
select p.session_id,p.first_at,p.last_at,p.purpose,p.activity,p.allocation,p.outcome,p.prompts,
       coalesce((select sum(extract(epoch from upper(t)-lower(t))/60) from unnest(p.spans) t),0)
from public.purpose_spans(d) p
$$;
