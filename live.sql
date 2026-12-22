-- What the 06:00 run uses to build a day. One call in, one call out, so nothing has to be copied by hand:
--   select day_input('2026-12-21')        every fact about that day as one json, saved as input.json for day.py
--   select save_day('<saved.json>')       day.py's result: the sheet, and its minutes against Todoist ids
create table day_sheets (
    day       date not null,
    version   int not null,
    built_at  timestamptz not null default now(),
    sheet     jsonb not null,             -- what he did, questions included; the evidence can be rebuilt from day_input
    primary key (day, version)
);
create table day_time (                   -- the same day as minutes against Todoist ids
    id          serial primary key,
    day         date not null,
    version     int not null,
    start_at    timestamptz not null,
    minutes     numeric not null check (minutes >= 0),
    todoist_id  text,
    project_id  text,
    kind        text not null check (kind in ('work', 'rest')),
    status      text not null check (status in ('assigned', 'classified', 'outside', 'unknown')),
    by_id       jsonb,                    -- the id that decided it, or that still needs a link
    branch_ids  text[],                   -- todoist_id and every branch above it, so any branch can add up its own time
    foreign key (day, version) references day_sheets,
    check ((status = 'assigned') = (todoist_id is not null))
);
create view day_time_now as
select * from day_time t where version = (select max(version) from day_sheets s where s.day = t.day);
create table links (                      -- a sport or a website that always means one Todoist id. Folders and places: things.activity_id
    kind         text not null check (kind in ('sport', 'site')),
    key          text not null,
    activity_id  int not null references activities,
    primary key (kind, key)
);

insert into links select 'sport', k, id from activities, unnest(array['Walk', 'Ride', 'WeightTraining', 'Swim', 'Run', 'Workout']) k
where todoist_id = '6hgGRXhvm5Hc4XJ9';

create or replace function day_input(d date) returns jsonb language sql stable as $$
with t as (select (d::timestamp at time zone 'Pacific/Auckland') a, ((d + 1)::timestamp at time zone 'Pacific/Auckland') b),
nz as (select 'YYYY-MM-DD"T"HH24:MI:SS.US' f),
l as (   -- a light: the first and last few changes are what getting up and going to bed need
    select x.* from home.readings x join home.sensors s on s.id = x.sensor_id, t
    where x.at >= t.a and x.at < t.b and s.metric_id = 'light' and x.state in ('on', 'off')
      and (extract(hour from x.at at time zone 'Pacific/Auckland') < 10 or extract(hour from x.at at time zone 'Pacific/Auckland') >= 20)),
v as (select distinct on (date_bin('1 min', c.at, '2026-01-01'), c.app) c.* from collector.screen c, t
    where c.source like 'chrome/%' and c.at >= t.a and c.at < t.b order by date_bin('1 min', c.at, '2026-01-01'), c.app, c.at),
j(k, v) as (
    select 'reconciliation', public.reconciliation(d)
    union all select 'review_topics', (select jsonb_agg((item - 'body') || jsonb_build_object('provider',r.provider,
        'id',jsonb_build_array('review',r.provider,r.day,extract(epoch from r.submitted_at),ord),
        'source_id',item->>'source_id','topic',item->>'topic','visits',v.hits,
        'first_visit',v.first_visit,'last_visit',v.last_visit) order by r.provider,ord)
        from chat_reviews r cross join lateral jsonb_array_elements(r.items) with ordinality q(item,ord)
        cross join lateral (select count(*) hits,
          to_char(min(at) at time zone 'Pacific/Auckland','HH24:MI:SS') first_visit,
          to_char(max(at) at time zone 'Pacific/Auckland','HH24:MI:SS') last_visit
          from collector.screen,t where at>=t.a and at<t.b and chat_tool=r.provider
            and chat_uuid::text=item->>'source_id') v where r.day=d)
    union all select 'things', (select jsonb_agg(jsonb_build_object('id', id, 'kind', kind, 'name', name)) from things)
    union all select 'roles', (select jsonb_agg(to_jsonb(x)) from roles x)
    union all select 'place_areas', (select jsonb_agg(to_jsonb(x)) from place_areas x)
    union all select 'sensors', (select jsonb_agg(jsonb_build_object('id', id, 'metric_id', metric_id, 'thing_id', thing_id, 'working_above', working_above)) from home.sensors)
    union all select 'cooking', (select jsonb_agg(jsonb_build_object('sensor_id', c.sensor_id,
        'start', to_char(c.started at time zone 'Pacific/Auckland', f),'end', to_char(c.finished at time zone 'Pacific/Auckland', f)))
        from home.cooking c,t,nz where c.started>=t.a and c.started<t.b)
    union all select 'readings', (select jsonb_agg(jsonb_build_object('sensor_id', sensor_id, 'at', to_char(at at time zone 'Pacific/Auckland', f), 'value', value, 'state', case when value is null then state end))
        from l x, nz)
    union all select 'positions', (select jsonb_agg(jsonb_build_object('sensor_id', p.sensor_id, 'at', to_char(p.at at time zone 'Pacific/Auckland', f), 'lat', p.lat, 'lon', p.lon, 'accuracy', p.accuracy))
        from home.positions p join home.sensors s on s.id = p.sensor_id join things g on g.id = s.thing_id, t, nz where g.kind = 'phone' and p.at >= t.a and p.at < t.b)
    union all select 'chats', (select jsonb_agg(jsonb_build_object('session_id', m.session_id, 'at', to_char(m.at at time zone 'Pacific/Auckland', f), 'thing_id', i.thing_id))
        from ai_chats.messages m join ai_chats.sessions s on s.id = m.session_id
        join thing_ids i on i.source = 'folder' and i.source_id = s.computer || '|' || s.folder, t, nz
        where m.at >= t.a and m.at < t.b and m.origin !~ '^(sdk|exec|subagent)' and m.origin not like '%:%')
    union all select 'events', (select jsonb_agg(e.detail order by e.at,e.id)
        from (
          select at,id,detail from activity.timeline_events
          union all
          select m.email_ts,k.id,jsonb_build_object('id',k.id,'at',m.email_ts,'app','gmail',
              'event',case when m.sent then 'email sent' else 'email received' end,
              'sender',m.from_,'recipients',m."to",'conversation_id',jsonb_build_array('gmail',m.account,m.thread_id))
          from activity.email m cross join lateral (select jsonb_build_array('email',m.account,m.id) id) k
        ) e,t where e.at>=t.a and e.at<t.b)
    union all select 'visits', (select jsonb_agg(jsonb_build_object('id', v.machine || '|' || v.source || '|' || v.event_id || '|' || extract(epoch from v.at), 'at', to_char(v.at at time zone 'Pacific/Auckland', f), 'site', v.app)) from v, nz)
    union all select 'exercise', (select jsonb_agg(jsonb_build_object('source', e.source, 'source_id', e.source_id, 'start', to_char(e.start_at at time zone 'Pacific/Auckland', f), 'end', to_char(e.end_at at time zone 'Pacific/Auckland', f), 'sport', e.label))
        from exercise e, t, nz where e.start_at >= t.a and e.start_at < t.b)
    union all select 'told', (select jsonb_agg(jsonb_build_object('id', o.id, 'start', to_char(o.start_at at time zone 'Pacific/Auckland', f), 'end', to_char(o.end_at at time zone 'Pacific/Auckland', f),
        'todoist_id', regexp_replace(coalesce(o.node_id, o.project_id), '^(task|project):', ''), 'kind', o.counts_as) order by o.said_at) from told o, t, nz where o.start_at >= t.a and o.start_at < t.b)
    union all select 'links', (select jsonb_agg(x) from (select jsonb_build_object('thing_id', g.id, 'todoist_id', a.todoist_id) x from things g join activities a on a.id = g.activity_id
        union all select jsonb_build_object(l.kind, l.key, 'todoist_id', a.todoist_id) from links l join activities a on a.id = l.activity_id) y)
    union all select 'unregistered_folders', (select jsonb_agg(distinct s.computer || '|' || s.folder) from ai_chats.messages m join ai_chats.sessions s on s.id = m.session_id
        left join thing_ids i on i.source = 'folder' and i.source_id = s.computer || '|' || s.folder, t
        where m.at >= t.a and m.at < t.b and i.thing_id is null and m.origin !~ '^(sdk|exec|subagent)' and m.origin not like '%:%'))
select jsonb_object_agg(k, coalesce(v, '[]'::jsonb)) || jsonb_build_object('day', d) from j
$$;

create function save_day(j jsonb) returns int language plpgsql as $$
declare v int;
begin
    perform pg_advisory_xact_lock(76120,(j->>'day')::date - date '2000-01-01');
    if j->'reconciliation' is distinct from public.reconciliation((j->>'day')::date) then
        raise exception 'Missing or stale reconciliation. Rebuild this day.';
    end if;
    select coalesce(max(version), 0) + 1 into v from day_sheets where day = (j->>'day')::date;
    insert into day_sheets(day, version, sheet) values ((j->>'day')::date, v, j->'sheet');
    insert into day_time(day, version, start_at, minutes, todoist_id, project_id, kind, status, by_id, branch_ids)
    select (j->>'day')::date, v, (r->>'start')::timestamp at time zone 'Pacific/Auckland', (r->>'minutes')::numeric, r->>'todoist_id', r->>'project_id',
           r->>'kind', r->>'status', nullif(r->'by', 'null'::jsonb), (select array_agg(x) from jsonb_array_elements_text(r->'branch_ids') x) from jsonb_array_elements(j->'time') r;
    return v;
end $$;

create or replace view time_counted(id,day,minutes,node_id,kind,source,source_ref,note,created_at,project_id) as
select t.id, t.day, t.minutes, case when t.todoist_id = t.project_id then 'project:' else 'task:' end || t.todoist_id, t.kind, 'day', 'day_time/' || t.id,
       null::text, s.built_at, t.project_id
from day_time_now t join day_sheets s using (day, version) where t.status = 'assigned' and t.project_id is not null
  and t.todoist_id <> '6hgGX55pVjmH6Vh8';     -- the day job isn't free time: counted, it would make rest look tiny

create or replace view coverage as
select least(1, coalesce(sum(minutes), 0) / (28 * 930)::numeric) as share from (
    select minutes from day_time_now where status <> 'unknown' and day >= (now() at time zone 'Pacific/Auckland')::date - 28
) x;

-- The week, Monday to Sunday, is what counts: a day with none of something is fine if the week still gets there.
-- short_min: what neither the days so far nor the bookings to come will cover. Below zero: more than the target.
-- Today isn't in done_min until it is built tomorrow. days_not_built: past days this week with no sheet, so done_min is too low.
create view week_now as
with n as (select (now() at time zone 'Pacific/Auckland')::date as today),
w as (select today, date_trunc('week', today)::date as mon from n),
t as (select g.todoist_id, max(g.name) as name, sum(g.target_min) as target_min, sum(g.booked_min) filter (where g.day >= w.today) as to_come_min
      from day_targets g, w where g.day between w.mon and w.mon + 6 group by 1)
select t.todoist_id, t.name, t.target_min, coalesce(d.m, 0) as done_min, coalesce(t.to_come_min, 0) as to_come_min,
       t.target_min - coalesce(d.m, 0) - coalesce(t.to_come_min, 0) as short_min,
       (select count(*) from w, generate_series(w.mon, w.today - 1, interval '1 day') g where not exists (select from day_sheets s where s.day = g::date)) as days_not_built
from t left join lateral (select round(sum(x.minutes)) as m from day_time_now x, w
    where x.day between w.mon and w.today - 1 and t.todoist_id = any(x.branch_ids)) d on true;
