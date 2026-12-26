-- Assistant statements are evidence for review. They never contribute prompt minutes.
create table if not exists ai_chats.outcomes (
    id bigint generated always as identity primary key,
    computer text not null,
    tool text not null check (tool in ('codex','claude-code')),
    session text not null,
    answer_id text not null,
    at timestamptz not null,
    recorded_at timestamptz not null default clock_timestamp(),
    origin text not null check (origin in ('stop','log')),
    body text,
    withheld text,
    unique (computer, tool, session, answer_id),
    check (num_nonnulls(body, withheld) = 1),
    check (length(trim(body)) between 1 and 32000),
    check (withheld in ('possible_credential','invalid_character','too_long'))
);
create index if not exists outcomes_at on ai_chats.outcomes(at);

create or replace function ai_chats.record_outcomes(machine text, batch jsonb)
returns jsonb language plpgsql security definer set search_path=pg_catalog,pg_temp as $$
declare n int;
begin
    if jsonb_array_length(batch)>100 then raise exception 'Too many outcomes'; end if;
    insert into ai_chats.outcomes(computer,tool,session,answer_id,at,origin,body,withheld)
    select machine,r.tool,r.session,r.answer_id,r.at,r.origin,r.body,r.withheld
    from jsonb_to_recordset(batch) as r(tool text,session text,answer_id text,at timestamptz,
                                       origin text,body text,withheld text)
    on conflict (computer,tool,session,answer_id) do nothing;
    get diagnostics n = row_count;
    return jsonb_build_object('added',n);
end $$;
revoke all on function ai_chats.record_outcomes(text,jsonb) from public;
grant execute on function ai_chats.record_outcomes(text,jsonb) to chat_writer;
