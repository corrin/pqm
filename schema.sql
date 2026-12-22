-- pqm state. Tasks, their targets, parked tasks and open questions live in
-- Todoist (labels `parked`, `pqm-question`); booked blocks live in the
-- calendar. This database holds everything else.

-- How Corrin spent his time, one row per session. Any run writes a row when
-- it learns a session happened: his check-in reply, a sent email, a calendar
-- event, a Todoist completion. One session seen twice (an email, then his
-- reply) updates its existing row for that day and node; it never adds a
-- second. Writes are upserts on (source, source_ref). kind 'rest' is
-- time with family, friends or off; it counts toward targets like any other
-- time. The latest row
-- of either kind on a task labelled `ongoing` is also when it was last done,
-- which sets its recency penalty in the planner. A day with no rows is unknown,
-- not zero work.
create table time_log (
    id          serial primary key,
    day         date not null,       -- NZ date
    minutes     numeric not null check (minutes > 0),
    node_id     text not null,       -- task:<todoist id> or project:<todoist id>
    project_id  text,                -- its top-level Todoist project
    kind        text not null default 'work' check (kind in ('work', 'rest')),
    source      text not null check (source in ('checkin', 'email', 'calendar', 'todoist', 'sheet', 'ai')),
    source_ref  text not null,       -- message id, event id, task id/completion date, <reply date>/<item>, ai/<day>/<node>, or the sheet's Entry ID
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

-- pqm's reading of ai_chats: minutes per NZ day and session. All machines and tools share one clock: from one
-- message to the next is time on the first one's session if the gap is 15 minutes or less, otherwise that
-- message gets 5. So agents side by side never count twice. Messages no person typed are left out.
create view ai_time_spent as
with m as (
    select session_id, at, lead(at) over (order by at, session_id) - at as gap
    from ai_chats.messages
    where origin !~ '^(sdk|exec|subagent)' and origin not like '%:%'
)
select (m.at at time zone 'Pacific/Auckland')::date as day, s.tool, s.computer, s.folder, s.session,
       min(m.at at time zone 'Pacific/Auckland')::time as first, max(m.at at time zone 'Pacific/Auckland')::time as last,
       count(*) as messages,
       sum(case when gap <= interval '15 min' then extract(epoch from gap) / 60 else 5 end) as minutes
from m join ai_chats.sessions s on s.id = m.session_id
group by 1, 2, 3, 4, 5;

-- Where he was, copied daily from Home Assistant, which only keeps it a week or so. His phone and his car only.
-- Facts, like ai_chats: no reading of what a place means.
create schema whereabouts;
create table whereabouts.seen (          -- what his phone reported
    at       timestamptz primary key,
    address  text not null,
    zone     text not null               -- home, a zone's name, or not_home
);
create table whereabouts.car (           -- km his car drove in the 5 minutes from `at`; no row when it didn't
    at  timestamptz primary key,
    km  numeric not null check (km > 0)
);

create extension if not exists btree_gist;

-- What a place or a folder means to pqm. Looked up or asked once, then known.
create table known (
    kind        text not null check (kind in ('address', 'folder')),
    pattern     text not null,           -- found anywhere in the address or folder; the longest match wins
    name        text not null,
    node_id     text,                    -- task:<todoist id>; null when it belongs to no project (his day job)
    project_id  text,                    -- its top-level Todoist project
    counts_as   text not null default 'work' check (counts_as in ('work', 'rest')),
    primary key (kind, pattern)
);

-- What he said about his time. Only ever added to; where two rows overlap the later one is right.
create table told (
    id          serial primary key,
    said_at     timestamptz not null default now(),
    start_at    timestamptz not null,
    end_at      timestamptz not null check (end_at > start_at),
    what        text not null,
    node_id     text,
    project_id  text,
    counts_as   text not null default 'work' check (counts_as in ('work', 'rest'))
);

-- Each day from waking to bed, built by the 6am run from every source at once (timeline.py drafts it).
-- Building a day again adds a version; `timeline_now` is the newest. Within a version no two rows overlap, so
-- nothing counts twice. certainty: solid = measured, likely = follows from it, told = he said so,
-- unknown = nobody knows yet. Unknown is never zero.
create table timeline (
    id          serial primary key,
    day         date not null,
    version     int not null,
    start_at    timestamptz not null,
    end_at      timestamptz not null check (end_at > start_at),
    what        text not null,
    node_id     text,
    project_id  text,
    counts_as   text not null default 'work' check (counts_as in ('work', 'rest')),
    basis       text not null default '',
    certainty   text not null check (certainty in ('solid', 'likely', 'told', 'unknown')),
    built_at    timestamptz not null default now(),
    exclude using gist (day with =, version with =, tstzrange(start_at, end_at) with &&)
);
create view timeline_now as
select t.*, extract(epoch from end_at - start_at) / 60 as minutes
from timeline t where version = (select max(version) from timeline l where l.day = t.day);

-- What the planner counts: the timeline where there is one, else time_log's older estimates.
create or replace view time_counted as
select id, day, minutes, node_id, kind, source, source_ref, note, created_at, project_id from time_log t
where not exists (select from timeline l where l.day = t.day)
  and not (source = 'email' and exists (select from time_log a
           where a.source = 'ai' and a.day = t.day and a.project_id = t.project_id))
union all
select id, day, minutes, node_id, counts_as, 'timeline', 'timeline/' || id, what, built_at, project_id
from timeline_now where certainty <> 'unknown' and project_id is not null;

-- How much of the last 4 weeks' waking time (15.5 hours a day) is accounted for, 0 to 1. The planner lets the log
-- move his percentages only this far.
create view coverage as
select least(1, coalesce(sum(minutes), 0) / (28 * 930)) as share from (
    select minutes from timeline_now
    where certainty <> 'unknown' and day >= (now() at time zone 'Pacific/Auckland')::date - 28
      and day < (now() at time zone 'Pacific/Auckland')::date
    union all
    select minutes from time_log t where day >= (now() at time zone 'Pacific/Auckland')::date - 28
      and not exists (select from timeline l where l.day = t.day)) x;

-- What pqm said to him unasked during the day, so it doesn't repeat itself and can learn what works.
create table nudges (
    id      serial primary key,
    at      timestamptz not null default now(),
    about   text not null,               -- task:<todoist id>, or a few words
    said    text not null,
    result  text                         -- what happened: did it, ignored, said why not
);

-- Places by their coordinates; radius in metres. This replaces the address rows in `known`.
create table places (
    name        text primary key,        -- one must be called home
    lat         numeric not null,
    lon         numeric not null,
    radius      numeric not null default 150 check (radius between 30 and 2000),
    node_id     text,
    project_id  text,
    counts_as   text not null default 'work' check (counts_as in ('work', 'rest'))
);

-- What each day is measured against: for every Todoist branch with a target, the minutes its target comes to that day and the
-- minutes the plan booked for it. The 06:00 run writes it from plan.json's day_targets; the chat tasks compare it with what happened.
create table if not exists day_targets (
    day         date not null,
    todoist_id  text not null,
    name        text not null,            -- for people; join on the id
    target_min  int not null,
    booked_min  int not null,
    primary key (day, todoist_id)
);
