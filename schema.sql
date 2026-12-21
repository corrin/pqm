-- pqm state. Tasks, their targets, parked tasks and open questions live in
-- Todoist (labels `parked`, `pqm-question`); booked blocks live in the
-- calendar. This database holds everything else.

-- How Corrin spent his time, one row per session. Any run writes a row when
-- it learns a session happened: his check-in reply, a sent email, a calendar
-- event, a Todoist completion. One session seen twice (an email, then his
-- reply) updates its existing row for that day and node; it never adds a
-- second. Writes are upserts on (source, source_ref). kind 'rest' (family,
-- friends, outings) is kept for the record but excluded from the project
-- target maths: rest is reserved separately. The latest row
-- of either kind on a task labelled `ongoing` is also when it was last done,
-- which sets its recency penalty in the planner. A day with no rows is unknown,
-- not zero work.
create table time_log (
    id          serial primary key,
    day         date not null,       -- NZ date
    minutes     integer not null check (minutes > 0),
    node_id     text not null,       -- task:<todoist id> or project:<todoist id>
    kind        text not null default 'work' check (kind in ('work', 'rest')),
    source      text not null check (source in ('checkin', 'email', 'calendar', 'todoist', 'sheet')),
    source_ref  text not null,       -- message id, event id, task id/completion date, <reply date>/<item>, or the sheet's Entry ID
    note        text not null default '',
    created_at  timestamptz not null default now(),
    unique (source, source_ref)
);
create index time_log_day on time_log (day);

-- What the runs must know about Corrin. Ownership is an allow-list: an
-- obligation becomes a task only if it fits a 'mine' row; anything about a
-- 'formerly_mine' role is not his.
--   mine           an area he is responsible for
--   formerly_mine  a role he has left; its old mail still arrives
--   bill           a recurring bill and its payee as it appears in Actual
--   constraint     a temporary limit on what can be booked, until active_until
create table facts (
    id            serial primary key,
    kind          text not null check (kind in ('mine', 'formerly_mine', 'bill', 'constraint')),
    subject       text not null,
    rule          text not null,
    active_until  date,              -- null means open-ended
    updated_at    timestamptz not null default now(),
    unique (kind, subject)
);

-- One row per morning run. targets is the per-project target-vs-actual
-- table the chat reports; the plan itself is the calendar's pqm blocks.
create table runs (
    id       serial primary key,
    run_at   timestamptz not null default now(),
    ok       boolean not null,
    report   text not null,
    targets  jsonb not null default '[]'
);

-- Work minutes per node over the last 28 NZ days.
create view work_last_28_days as
select node_id, sum(minutes) as minutes
from time_log
where kind = 'work'
  and day >= (now() at time zone 'Pacific/Auckland')::date - 28
group by node_id;

-- Read-only history from the Google Sheet. Nothing writes these.
create table task_archive (          -- the pre-Todoist task tree, archived 2 Oct 2026
    node_id       text primary key,
    parent_id     text,
    title         text not null,
    status        text,
    next_action   text,
    due           date,
    waiting_on    text,
    notes         text,
    last_updated  date,
    path          text,
    depth         integer,
    todoist_node  text
);

create table review_history (        -- progress notes on tasks, Oct–Nov 2026
    id       serial primary key,
    day      date not null,
    node_id  text not null,
    note     text not null
);
