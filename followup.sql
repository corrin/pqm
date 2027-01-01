-- Jobs that AI chats left unfinished. followup.md is the run that fills this; job_brief.py shows it.
-- Apply after chatlog.sql, outcomes.sql and chat_reviews.sql. Todoist stays the store of the user's tasks:
-- a row here is a piece of work an AI started in a chat, and it closes on evidence without asking him.
create schema followup;

-- Every turn of every recorded chat. `started` is the folder the chat began in, which is where its tool can
-- reopen it; a chat that moves between folders has several ai_chats.sessions rows. The hooks record an agent's
-- message with the same origin as his own, so only its opening tag keeps it from passing as his approval.
create view followup.turns as
with coding as (
    select s.tool, s.session as chat, s.computer, m.at, s.folder, m.origin, m.body, m.withheld
    from ai_chats.messages m join ai_chats.sessions s on s.id = m.session_id
), first as (
    select distinct on (tool, chat) tool, chat, folder from coding order by tool, chat, at, folder
), web as (
    select r.provider, r.day, n, i, coalesce(nullif(i->>'source_id', ''), 'unidentified ' || r.day || ' ' || n) as chat,
           coalesce((i->>'sent_at')::timestamptz, (r.day + time '23:59') at time zone 'Pacific/Auckland') as sent_at
    from public.chat_reviews r cross join lateral jsonb_array_elements(r.items) with ordinality q(i, n)
)
select c.tool, c.chat, c.computer, f.folder as started, c.at,
       case when c.origin like '%:%' or c.origin ~ '^(sdk|exec|subagent)'
            or c.body ~ '^\s*(<(agent-message|teammate-message|task-notification|system-reminder|local-command|command)|Another Claude session sent)'
            then 'system' else 'user' end as role,
       c.body, c.withheld
from coding c join first f using (tool, chat)
union all
select o.tool, o.session, o.computer, f.folder, o.at, 'assistant', o.body, o.withheld
from ai_chats.outcomes o left join first f on (f.tool, f.chat) = (o.tool, o.session)
union all
select provider, chat, null, null, sent_at, 'user', i->>'body', i->>'withheld' from web
union all
select provider, chat, null, null, coalesce((i->>'reply_at')::timestamptz, sent_at + interval '1 second'),
       'assistant', i->>'reply_body', null
from web where i ? 'reply_body';

create table followup.runs (
    id          integer generated always as identity primary key,
    started_at  timestamptz not null default clock_timestamp(),
    since       timestamptz not null,
    until       timestamptz not null,
    saved_at    timestamptz,             -- null: the run never finished, so nothing may be read from it
    open_before integer not null,
    open_after  integer,
    unread      jsonb not null default '[]',
    check (since < until)
);

-- What each run was given to read. `turns` and `last_at` are how a later run knows a chat has moved on, including
-- when old turns arrive late.
create table followup.reading (
    run_id   integer not null references followup.runs,
    tool     text not null,
    chat     text not null,
    turns    integer not null,
    last_at  timestamptz not null,
    finding  text,                       -- what the run concluded, one line
    primary key (run_id, tool, chat)
);

create table followup.jobs (
    id           integer generated always as identity primary key,
    title        text not null,
    state        text not null check (state in ('open', 'waiting', 'done', 'dropped')),
    remaining    text,                   -- what is left, with the facts that are true now
    say          text,                   -- what to type into the reopened chat
    tool         text not null,          -- the chat to reopen
    chat         text not null,
    computer     text,
    folder       text,
    waiting_on   text,                   -- who or what owes the next move
    watch        text,                   -- where their answer will show: a mail search, a PR, an entity
    deadline     date,                   -- a date someone stated or a system enforces
    rank         integer not null default 50 check (rank between 0 and 100),
    approved     text,                   -- his own words allowing the rest of it, with the time he wrote them
    evidence     text not null,
    evidence_at  timestamptz not null,
    touched_at   timestamptz not null,   -- his latest message about this job
    opened_at    timestamptz not null default clock_timestamp(),   -- latest move into state 'open'
    closed_at    timestamptz,
    shown_at     timestamptz,
    times_shown  integer not null default 0,
    check (state <> 'open' or (remaining is not null and say is not null)),
    check (state <> 'waiting' or (remaining is not null and waiting_on is not null and watch is not null)),
    check ((state in ('done', 'dropped')) = (closed_at is not null))
);
create table followup.job_chats (
    job_id integer not null references followup.jobs,
    tool   text not null,
    chat   text not null,
    primary key (job_id, tool, chat)
);
create table followup.history (
    run_id   integer not null references followup.runs,
    job_id   integer not null references followup.jobs,
    state    text not null,
    evidence text not null,
    primary key (run_id, job_id)
);
create table followup.briefs (            -- one a day, on whichever computer opens Claude Code first
    day      date primary key,
    computer text not null,
    run_id   integer references followup.runs,
    jobs     integer[] not null,
    at       timestamptz not null default clock_timestamp()
);

-- Chats nobody can judge from Neon alone. Worked out here so that a run can't forget to say so.
create function followup.unread(since timestamptz, until timestamptz) returns jsonb
language sql stable set search_path = pg_catalog, pg_temp as $$
with t as (select * from followup.turns where at >= since and at < until),
last as (select distinct on (tool, chat) * from t where role <> 'system' order by tool, chat, at desc),
gaps as (select tool, chat, 'no saved reply at the end of ' as gap from last
         where role = 'user' and at < until - interval '10 min' and tool in ('codex', 'claude-code')),
named as (select g.tool, g.gap, row_number() over (partition by g.tool, g.gap order by f.at desc) as n,
                 '"' || coalesce(left(regexp_replace(f.body, '\s+', ' ', 'g'), 40), 'chat ' || left(g.chat, 8)) || '"' as name
          from gaps g cross join lateral (select at, body from followup.turns u
              where (u.tool, u.chat) = (g.tool, g.chat) and u.role = 'user' order by at limit 1) f),
days as (select d::date as day from generate_series((since at time zone 'Pacific/Auckland')::date,
         ((until - interval '6 hours') at time zone 'Pacific/Auckland')::date, interval '1 day') d),
web as (select p.provider, d.day from days d cross join (values ('claude'), ('chatgpt')) p(provider)
        left join public.chat_reviews r on (r.provider, r.day) = (p.provider, d.day)
        where r.day is null or r.coverage = 'unavailable'
           or (r.coverage = 'partial' and jsonb_array_length(r.items) = 0))
select coalesce(jsonb_agg(x.line order by x.line), '[]'::jsonb) from (
    select case tool when 'claude-code' then 'Claude Code' when 'codex' then 'Codex' when 'chatgpt' then 'ChatGPT' else 'Claude web' end
        || ': ' || gap || string_agg(name, ', ' order by n) filter (where n <= 3)
        || case when count(*) > 3 then ' and ' || count(*) - 3 || ' more' else '' end as line from named group by tool, gap
    union all select case provider when 'claude' then 'Claude web' else 'ChatGPT' end || ': nothing collected for '
        || string_agg(to_char(day, 'FMDD Mon'), ', ' order by day) from web group by provider
    union all select 'parts of ' || count(distinct (tool, chat)) || ' chats hidden as possible passwords' from t
        where withheld is not null or body like '%[possible credential omitted]%' having count(*) > 0
) x
$$;

-- Start a run and fix what it has to read: each chat with a person in it that has turns no saved run has seen.
-- After an outage `since` reaches back to the last saved run.
create function followup.begin(p_since timestamptz default null, p_until timestamptz default now()) returns integer
language plpgsql set search_path = pg_catalog, pg_temp as $$
declare r integer; s timestamptz;
begin
    s := coalesce(p_since, least(p_until - interval '2 days', (select max(until) from followup.runs where saved_at is not null)));
    insert into followup.runs (since, until, open_before)
    values (s, p_until, (select count(*) from followup.jobs where state in ('open', 'waiting'))) returning id into r;
    insert into followup.reading (run_id, tool, chat, turns, last_at)
    select r, c.* from (select tool, chat, count(*) as turns, max(at) as last_at from followup.turns
                        where at < p_until group by tool, chat having max(at) >= s and bool_or(role = 'user')) c
    where not exists (select from followup.reading o join followup.runs u on u.id = o.run_id
                      where u.saved_at is not null and (o.tool, o.chat) = (c.tool, c.chat)
                        and o.turns >= c.turns and o.last_at >= c.last_at);
    return r;
end $$;

-- Save a whole run or none of it. `doc` is {"chats": [...], "jobs": [...]}, described in followup.md.
create function followup.save(p_run integer, doc jsonb) returns jsonb
language plpgsql set search_path = pg_catalog, pg_temp as $$
declare run followup.runs; j jsonb; c jsonb; old followup.jobs; k integer; missing text; turn_folder text; turn_computer text;
        now_open integer; was_state text;
begin
    select * into run from followup.runs where id = p_run for update;
    if run.id is null or run.saved_at is not null then raise exception 'Run % is not waiting to be saved', p_run; end if;

    select string_agg(tool || ' ' || chat, ', ') into missing from followup.reading r
    where run_id = p_run and not exists (select from jsonb_array_elements(doc->'chats') x
        where x->>'tool' = r.tool and x->>'chat' = r.chat and length(trim(x->>'finding')) > 0);
    if missing is not null then raise exception 'No finding for: %', missing; end if;
    select string_agg(id::text, ', ') into missing from followup.jobs o
    where state in ('open', 'waiting') and not exists (select from jsonb_array_elements(doc->'jobs') x where (x->>'id')::integer = o.id);
    if missing is not null then raise exception 'Unfinished jobs not rechecked: %', missing; end if;

    update followup.reading r set finding = x->>'finding' from jsonb_array_elements(doc->'chats') x
    where r.run_id = p_run and (r.tool, r.chat) = (x->>'tool', x->>'chat');

    for j in select value from jsonb_array_elements(doc->'jobs') loop
        old := null;
        if j->>'id' is not null then
            select * into old from followup.jobs where id = (j->>'id')::integer;
            if old.id is null then raise exception 'No job %', j->>'id'; end if;
            if (j->>'evidence_at')::timestamptz < old.evidence_at then
                raise exception 'Job %: its stored evidence of % is newer', old.id, old.evidence_at; end if;
        end if;
        if (j->>'evidence_at')::timestamptz > clock_timestamp() then raise exception 'Evidence from the future: %', j->>'title'; end if;
        if jsonb_array_length(coalesce(j->'chats', '[]')) = 0 then raise exception 'No chats for %', j->>'title'; end if;
        for c in select value from jsonb_array_elements(j->'chats') loop
            if not exists (select from followup.turns where (tool, chat) = (c->>'tool', c->>'chat')) then
                raise exception 'Unknown chat % for %', c, j->>'title'; end if;
        end loop;
        if not exists (select from jsonb_array_elements(j->'chats') x
                       where (x->>'tool', x->>'chat') = (j->'reopen'->>'tool', j->'reopen'->>'chat')) then
            raise exception 'The chat to reopen must be one of the chats of %', j->>'title'; end if;
        if not exists (select from jsonb_array_elements(j->'chats') x join followup.turns t
                       on (t.tool, t.chat) = (x->>'tool', x->>'chat')
                       where t.role = 'user' and abs(extract(epoch from t.at - (j->>'touched_at')::timestamptz)) < 1) then
            raise exception 'touched_at is not a message of his in the chats of %', j->>'title'; end if;
        select started, computer into turn_folder, turn_computer from followup.turns
        where (tool, chat) = (j->'reopen'->>'tool', j->'reopen'->>'chat') order by at desc limit 1;
        was_state := old.state;

        if old.id is null then
            insert into followup.jobs (title, state, remaining, say, tool, chat, computer, folder, waiting_on, watch, deadline,
                                       rank, approved, evidence, evidence_at, touched_at, closed_at)
            values (j->>'title', j->>'state', j->>'remaining', j->>'say', j->'reopen'->>'tool', j->'reopen'->>'chat',
                    turn_computer, turn_folder, j->>'waiting_on', j->>'watch', (j->>'deadline')::date,
                    coalesce((j->>'rank')::integer, 50), j->>'approved', j->>'evidence', (j->>'evidence_at')::timestamptz,
                    (j->>'touched_at')::timestamptz, case when j->>'state' in ('done', 'dropped') then clock_timestamp() end)
            returning id into k;
        else
            k := old.id;
            update followup.jobs set title = j->>'title', state = j->>'state', remaining = j->>'remaining', say = j->>'say',
                tool = j->'reopen'->>'tool', chat = j->'reopen'->>'chat', computer = turn_computer, folder = turn_folder,
                waiting_on = j->>'waiting_on', watch = j->>'watch', deadline = (j->>'deadline')::date,
                rank = coalesce((j->>'rank')::integer, rank), approved = j->>'approved', evidence = j->>'evidence',
                evidence_at = (j->>'evidence_at')::timestamptz, touched_at = greatest(touched_at, (j->>'touched_at')::timestamptz),
                opened_at = case when j->>'state' = 'open' and was_state <> 'open' then clock_timestamp() else opened_at end,
                closed_at = case when j->>'state' in ('done', 'dropped') then coalesce(closed_at, clock_timestamp()) end
            where id = k;
        end if;
        insert into followup.job_chats select k, x->>'tool', x->>'chat' from jsonb_array_elements(j->'chats') x on conflict do nothing;
        insert into followup.history values (p_run, k, j->>'state', j->>'evidence');
    end loop;

    select count(*) into now_open from followup.jobs where state in ('open', 'waiting');
    update followup.runs set saved_at = clock_timestamp(), open_after = now_open,
        unread = coalesce(doc->'unread', '[]') || followup.unread(since, until) where id = p_run;
    return (select jsonb_build_object('run', id, 'open_before', open_before, 'open_after', open_after, 'unread', unread)
            from followup.runs where id = p_run);
end $$;

-- The jobs worth his attention, best first. Shown once and ignored means gone, unless it has a deadline, he has written
-- about it since, or it has come back from waiting. A deadline repeats weekly, then daily for its last three days.
create function followup.due(p_now timestamptz default now()) returns setof followup.jobs
language sql stable set search_path = pg_catalog, pg_temp as $$
select * from followup.jobs
where state = 'open' and (shown_at is null or touched_at > shown_at or opened_at > shown_at
    or deadline <= (p_now at time zone 'Pacific/Auckland')::date + 3
    or (deadline is not null and shown_at < p_now - interval '7 days'))
order by (deadline <= (p_now at time zone 'Pacific/Auckland')::date + 7) desc nulls last, rank desc, id
limit 3
$$;

-- What job_brief.py calls when Claude Code starts. The first call of an NZ day gets the jobs and later calls get
-- status "shown". Before 07:00 a missing run is only early; after that it is reported.
create function ai_chats.job_brief(p_computer text) returns jsonb
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
declare today date := (now() at time zone 'Pacific/Auckland')::date; run followup.runs; ids integer[]; out jsonb;
begin
    if exists (select from followup.briefs where day = today) then return jsonb_build_object('status', 'shown', 'day', today); end if;
    select * into run from followup.runs where saved_at is not null order by id desc limit 1;
    if run.id is null or (run.saved_at at time zone 'Pacific/Auckland')::date < today then
        if (now() at time zone 'Pacific/Auckland')::time < time '07:00' then return '{"status": "early"}'; end if;
        insert into followup.briefs (day, computer, jobs) values (today, left(p_computer, 100), '{}') on conflict do nothing;
        if not found then return jsonb_build_object('status', 'shown', 'day', today); end if;
        return jsonb_build_object('status', 'missing', 'day', today, 'last', run.saved_at);
    end if;
    select coalesce(array_agg(id), '{}') into ids from followup.due();
    insert into followup.briefs (day, computer, run_id, jobs) values (today, left(p_computer, 100), run.id, ids) on conflict do nothing;
    if not found then return jsonb_build_object('status', 'shown', 'day', today); end if;
    update followup.jobs set shown_at = clock_timestamp(), times_shown = times_shown + 1 where id = any(ids);
    select jsonb_agg(jsonb_build_object('id', j.id, 'title', j.title, 'remaining', j.remaining, 'say', j.say, 'tool', j.tool,
        'chat', j.chat, 'computer', j.computer, 'folder', j.folder, 'deadline', j.deadline) order by o.n)
    into out from unnest(ids) with ordinality o(id, n) join followup.jobs j on j.id = o.id;
    return jsonb_build_object('status', 'jobs', 'day', today, 'jobs', coalesce(out, '[]'), 'unread', run.unread, 'open', run.open_after,
        'before', (select open_after from followup.runs where (saved_at at time zone 'Pacific/Auckland')::date < today order by id desc limit 1),
        'waiting', (select count(*) from followup.jobs where state = 'waiting'));
end $$;
revoke all on function ai_chats.job_brief(text) from public;
grant execute on function ai_chats.job_brief(text) to chat_writer;
