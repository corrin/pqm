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
    status      text not null check (status in ('assigned', 'outside', 'unknown')),
    by_id       jsonb,                    -- the id that decided it, or that still needs a link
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

create function day_input(d date) returns jsonb language sql stable as $$
with t as (select (d::timestamp at time zone 'Pacific/Auckland') a, ((d + 1)::timestamp at time zone 'Pacific/Auckland') b),
nz as (select 'YYYY-MM-DD"T"HH24:MI:SS.US' f),
r as (   -- a cooker's reading matters when it starts, stops, or has gone on five minutes more
    select distinct on (x.sensor_id, date_bin('5 min', x.at, '2026-01-01'), x.value > s.working_above) x.*
    from home.readings x join home.sensors s on s.id = x.sensor_id, t
    where x.at >= t.a and x.at < t.b and s.metric_id = 'watts' and x.value is not null
    order by x.sensor_id, date_bin('5 min', x.at, '2026-01-01'), x.value > s.working_above, x.at),
l as (   -- a light: the first and last few changes are what getting up and going to bed need
    select x.* from home.readings x join home.sensors s on s.id = x.sensor_id, t
    where x.at >= t.a and x.at < t.b and s.metric_id = 'light' and x.state in ('on', 'off')
      and (extract(hour from x.at at time zone 'Pacific/Auckland') < 10 or extract(hour from x.at at time zone 'Pacific/Auckland') >= 20)),
v as (select distinct on (date_bin('1 min', c.at, '2026-01-01'), c.app) c.* from collector.screen c, t
    where c.source like 'chrome/%' and c.at >= t.a and c.at < t.b order by date_bin('1 min', c.at, '2026-01-01'), c.app, c.at),
j(k, v) as (
    select 'things', (select jsonb_agg(jsonb_build_object('id', id, 'kind', kind, 'name', name)) from things)
    union all select 'roles', (select jsonb_agg(to_jsonb(x)) from roles x)
    union all select 'place_areas', (select jsonb_agg(to_jsonb(x)) from place_areas x)
    union all select 'sensors', (select jsonb_agg(jsonb_build_object('id', id, 'metric_id', metric_id, 'thing_id', thing_id, 'working_above', working_above)) from home.sensors)
    union all select 'readings', (select jsonb_agg(jsonb_build_object('sensor_id', sensor_id, 'at', to_char(at at time zone 'Pacific/Auckland', f), 'value', value, 'state', case when value is null then state end))
        from (select * from r union all select * from l) x, nz)
    union all select 'positions', (select jsonb_agg(jsonb_build_object('sensor_id', p.sensor_id, 'at', to_char(p.at at time zone 'Pacific/Auckland', f), 'lat', p.lat, 'lon', p.lon, 'accuracy', p.accuracy))
        from home.positions p join home.sensors s on s.id = p.sensor_id join things g on g.id = s.thing_id, t, nz where g.kind = 'phone' and p.at >= t.a and p.at < t.b)
    union all select 'chats', (select jsonb_agg(jsonb_build_object('session_id', m.session_id, 'at', to_char(m.at at time zone 'Pacific/Auckland', f), 'thing_id', i.thing_id))
        from ai_chats.messages m join ai_chats.sessions s on s.id = m.session_id
        join thing_ids i on i.source = 'folder' and i.source_id = s.computer || '|' || s.folder, t, nz
        where m.at >= t.a and m.at < t.b and m.origin !~ '^(sdk|exec|subagent)' and m.origin not like '%:%')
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
    select coalesce(max(version), 0) + 1 into v from day_sheets where day = (j->>'day')::date;
    insert into day_sheets(day, version, sheet) values ((j->>'day')::date, v, j->'sheet');
    insert into day_time(day, version, start_at, minutes, todoist_id, project_id, kind, status, by_id)
    select (j->>'day')::date, v, (r->>'start')::timestamp at time zone 'Pacific/Auckland', (r->>'minutes')::numeric, r->>'todoist_id', r->>'project_id',
           r->>'kind', r->>'status', nullif(r->'by', 'null'::jsonb) from jsonb_array_elements(j->'time') r;
    return v;
end $$;

-- What the planner counts, best source first: a built day, else the old timeline, else time_log's estimates.
create or replace view time_counted as
select t.id, t.day, t.minutes, t.node_id, t.kind, t.source, t.source_ref, t.note, t.created_at, t.project_id from time_log t
where not exists (select from timeline l where l.day = t.day) and not exists (select from day_sheets s where s.day = t.day)
  and not (t.source = 'email' and exists (select from time_log a where a.source = 'ai' and a.day = t.day and a.project_id = t.project_id))
union all
select id, day, minutes, node_id, counts_as, 'timeline', 'timeline/' || id, what, built_at, project_id from timeline_now n
where certainty <> 'unknown' and project_id is not null and not exists (select from day_sheets s where s.day = n.day)
union all
select t.id, t.day, t.minutes, case when t.todoist_id = t.project_id then 'project:' else 'task:' end || t.todoist_id, t.kind, 'day', 'day_time/' || t.id,
       null::text, s.built_at, t.project_id
from day_time_now t join day_sheets s using (day, version) where t.status = 'assigned' and t.project_id is not null
  and t.todoist_id <> '6hgGX55pVjmH6Vh8';     -- the day job isn't free time: counted, it would make rest look tiny

create or replace view coverage as
select least(1, coalesce(sum(minutes), 0) / (28 * 930)::numeric) as share from (
    select minutes from day_time_now where status <> 'unknown' and day >= (now() at time zone 'Pacific/Auckland')::date - 28
    union all
    select minutes from timeline_now n where certainty <> 'unknown' and day >= (now() at time zone 'Pacific/Auckland')::date - 28
      and day < (now() at time zone 'Pacific/Auckland')::date and not exists (select from day_sheets s where s.day = n.day)
    union all
    select t.minutes from time_log t where t.day >= (now() at time zone 'Pacific/Auckland')::date - 28
      and not exists (select from timeline l where l.day = t.day) and not exists (select from day_sheets s where s.day = t.day)) x;
