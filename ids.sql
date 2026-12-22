-- Everything joins on an ID. Names are labels: nothing may search or join on one.
create table activities (                 -- what time is spent on; one per Todoist branch or ongoing task
    id          serial primary key,
    todoist_id  text not null unique,
    name        text not null
);
create table things (                     -- a person, place, folder or appliance
    id           serial primary key,
    kind         text not null check (kind in ('person', 'place', 'workspace', 'web chat', 'phone', 'vehicle',
                                               'cooker', 'bedroom light')),
    name         text not null,
    activity_id  int references activities    -- null: not assigned yet, or it doesn't have one
);
create table thing_ids (                  -- the ids other systems know it by; several can be one thing
    source     text not null,             -- 'repo' (hash of its first commit), 'folder', 'claude.ai', 'signal', ...
    source_id  text not null,
    thing_id   int not null references things,
    primary key (source, source_id)
);
create table roles (                      -- the few things the code has to know
    role      text primary key check (role in ('me', 'home')),
    thing_id  int not null references things
);
create table place_areas (
    thing_id  int primary key references things,
    lat       double precision not null,
    lon       double precision not null,
    radius    real not null check (radius between 30 and 2000)      -- metres
);

-- Exercise is one thing whatever the sport: when, how long, and what to call it.
create table exercise (
    source       text not null,           -- 'strava', 'he said', ...
    source_id    text not null,
    start_at     timestamptz not null,
    end_at       timestamptz not null check (end_at > start_at),
    label        text not null,
    recorded_at  timestamptz not null default now(),
    primary key (source, source_id)
);

create schema home;
create table home.metrics (id text primary key, unit text not null);
create table home.sensors (               -- the register: a collector takes nothing that isn't in here
    id             serial primary key,
    registry_id    text unique,           -- Home Assistant's own id. The collector fills it once, then matches on it
    entity_id      text not null unique,  -- today's name; the collector updates it if it changes
    metric_id      text not null references home.metrics,
    thing_id       int not null references things,
    working_above  real                   -- watts that mean it's really on
);
create table home.readings (
    sensor_id    int not null references home.sensors,
    at           timestamptz not null,
    value        double precision,        -- the 5-minute mean, for watts
    state        text,
    recorded_at  timestamptz not null default now(),
    primary key (sensor_id, at),
    check (value is not null or state is not null)
);
create table home.positions (
    sensor_id    int not null references home.sensors,
    at           timestamptz not null,
    lat          double precision not null,
    lon          double precision not null,
    accuracy     real,                    -- metres
    recorded_at  timestamptz not null default now(),
    primary key (sensor_id, at)
);

create table clues (                      -- node 1 writes these
    id          bigserial primary key,
    day         date not null,
    kind        text not null check (kind in ('away', 'stop', 'chat', 'cooker on', 'light on', 'light off', 'did', 'exercise',
                                              'event', 'told')),
    label       text,                     -- free text for people to read, like 'bike ride'; never matched on
    thing_id    int references things,    -- null for a place that has no name yet
    start_at    timestamptz not null,
    end_at      timestamptz not null check (end_at >= start_at),
    source      text not null,            -- with source_key, exactly the raw row it came from
    source_key  text not null,
    unique (kind, source, source_key)
);
-- Node 2 writes these. A block says what he did: one answer, no maybes. Anything it can't settle is a row in
-- `questions`, which belongs to node 2 alone; no later node reads it.
create table blocks (
    id        bigserial primary key,
    day       date not null,
    version   int not null,
    start_at  timestamptz not null,
    end_at    timestamptz not null check (end_at > start_at),
    kind      text not null check (kind in ('away', 'computer', 'dinner', 'exercise', 'getting up', 'at home', 'told')),
    place_id  int references things,
    label     text,                       -- for exercise and what he said: free text to read, never matched on
    exclude using gist (day with =, version with =, tstzrange(start_at, end_at) with &&)
);
create table questions (
    id           bigserial primary key,
    kind         text not null check (kind in ('doing', 'place')),     -- what were you doing; what is this place
    start_at     timestamptz not null,
    end_at       timestamptz not null,
    lat          double precision,
    lon          double precision,
    asked_at     timestamptz,
    answered_at  timestamptz,             -- the answer itself is a `told` clue, or a new place
    unique (kind, start_at)
);
create table block_evidence (             -- the only join made by time; made once, then kept
    block_id  bigint not null references blocks,
    clue_id   bigint not null references clues,
    minutes   real not null default 0,    -- how much of the block this clue accounts for; 0: it only happened during it
    primary key (block_id, clue_id)
);
