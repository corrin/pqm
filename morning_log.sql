create table public.morning_log (
    id bigint generated always as identity primary key,
    attempt uuid not null default gen_random_uuid(),
    logged_at timestamptz not null default clock_timestamp(),
    evidence_day date not null,
    stage text not null check (stage in (
        'start','reviews','inputs','build','save','tasks','plan','calendar','report','heartbeat'
    )),
    outcome text not null check (outcome in ('ok','partial','failed','skipped')),
    item_count integer check (item_count >= 0),
    run_id integer references public.runs(id),
    check ((stage = 'report' and outcome = 'ok') = (run_id is not null))
);
