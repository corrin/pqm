-- pqm state. Tasks and their targets live in Todoist; the calendar holds the
-- booked blocks. This database holds everything else.

-- How Corrin spent his time. One row per session.
-- kind 'rest' (family, friends, outings, rest blocks) is kept for the record
-- but excluded from the project target maths: rest is reserved separately.
create table time_log (
    id          serial primary key,
    day         date,                -- NZ date; null when the day is unknown
    minutes     integer not null check (minutes > 0),
    node_id     text not null,       -- task:<todoist id> or project:<todoist id>
    kind        text not null default 'work' check (kind in ('work', 'rest')),
    source      text not null check (source in ('checkin', 'calendar', 'email', 'corrin')),
    note        text not null default '',
    created_at  timestamptz not null default now()
);
create index time_log_day on time_log (day);

-- What the runs must know about Corrin. Ownership is an allow-list: an
-- obligation becomes a task only if it fits a 'mine' row; anything else,
-- including everything about a 'formerly_mine' role, is not his.
--   mine           an area he is responsible for
--   formerly_mine  a role he has left; its old mail still arrives
--   park           a Todoist task he has parked (todoist_id set)
--   bill           a recurring bill and its payee as it appears in Actual
--   constraint     a temporary limit on what can be booked, until active_until
create table facts (
    id            serial primary key,
    kind          text not null check (kind in ('mine', 'formerly_mine', 'park', 'bill', 'constraint')),
    subject       text not null,
    rule          text not null,
    todoist_id    text,
    active_until  date,              -- null means open-ended
    updated_at    timestamptz not null default now()
);

-- Things the morning run believes but cannot prove. The chat asks Corrin;
-- only his answer turns them into Todoist changes.
create table questions (
    id           serial primary key,
    asked_at     timestamptz not null default now(),
    kind         text not null check (kind in ('likely_done', 'likely_new', 'ownership')),
    todoist_id   text,
    text         text not null,
    evidence     text not null default '',
    status       text not null default 'open' check (status in ('open', 'answered', 'dropped')),
    answer       text,
    answered_at  timestamptz
);

-- One row per morning run. week holds today and tomorrow, the per-project
-- target-vs-actual table and anything Corrin must decide; the chat reads the
-- latest row.
create table runs (
    id      serial primary key,
    run_at  timestamptz not null default now(),
    ok      boolean not null,
    report  text not null,
    week    jsonb not null default '{}'
);

-- Work minutes per node over the last 28 days. The run rolls node_id up to
-- its top-level Todoist project and compares with the Todoist targets.
create view work_last_28_days as
select node_id, sum(minutes) as minutes
from time_log
where kind = 'work' and day >= current_date - 28
group by node_id;
