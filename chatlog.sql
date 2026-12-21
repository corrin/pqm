-- One record of every message Corrin sends an AI coding tool, on any machine. pqm reads it for time spent;
-- anything else may read it too. So it holds what happened and no one's reading of it: no time spent, no project,
-- no verdict on what counts. Those belong to whoever asks. Written only through ai_chats.record().
create schema ai_chats;

create table ai_chats.sessions (
    id        integer generated always as identity primary key,
    tool      text not null,              -- codex, claude-code
    session   text not null,              -- the tool's own id
    computer  text not null,
    folder    text not null,
    unique (tool, session, computer, folder)
);

create table ai_chats.messages (
    session_id integer not null references ai_chats.sessions,
    at         timestamptz not null,
    origin     text not null,             -- what the tool says started it: cli, vscode, exec, sdk-cli, subagent,
                                          -- cli:task-notification; log = read from an old log
    chars      integer not null,
    text       text,                      -- only while settings.save_text is on
    primary key (session_id, at)
);
create index messages_at on ai_chats.messages (at);

-- The switch for keeping message text. Every machine picks up a change with its next send.
create table ai_chats.settings (
    one       boolean primary key default true check (one),
    save_text boolean not null default false
);
insert into ai_chats.settings default values;

-- rows: [{"tool","session","folder","at","origin","chars","text"}, ...]. Sending a row twice does nothing.
create function ai_chats.record(p_computer text, p_rows jsonb) returns jsonb
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
declare
    keep_text boolean := (select save_text from ai_chats.settings);
    added integer;
begin
    if jsonb_array_length(p_rows) > 1000 then
        raise exception 'at most 1000 rows a call';
    end if;
    insert into ai_chats.sessions (tool, session, computer, folder)
    select distinct left(r->>'tool', 40), left(r->>'session', 100), left(p_computer, 100), left(coalesce(r->>'folder', ''), 500)
    from jsonb_array_elements(p_rows) r
    on conflict do nothing;
    insert into ai_chats.messages (session_id, at, origin, chars, text)
    select s.id, (r->>'at')::timestamptz, left(r->>'origin', 100), (r->>'chars')::integer,
           case when keep_text then left(r->>'text', 20000) end
    from jsonb_array_elements(p_rows) r
    join ai_chats.sessions s on s.tool = left(r->>'tool', 40) and s.session = left(r->>'session', 100)
        and s.computer = left(p_computer, 100) and s.folder = left(coalesce(r->>'folder', ''), 500)
    where (r->>'at')::timestamptz between '2020-01-01' and now() + interval '1 day'
    on conflict do nothing;
    get diagnostics added = row_count;
    return jsonb_build_object('added', added, 'save_text', keep_text);
end $$;
revoke all on function ai_chats.record(text, jsonb) from public;

-- The key each machine holds. It can call record() and nothing else. Made inside the database; read it with
--   select key from ai_chats.install_key;
create table ai_chats.install_key (key text not null);
do $$
declare pw text := replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', '');
begin
    execute format('create role chat_writer login noinherit connection limit 20 password %L', pw);
    execute 'alter role chat_writer set statement_timeout = ''15s''';
    insert into ai_chats.install_key values ('postgresql://chat_writer:' || pw
        || '@ep-crimson-bar-bfidxwry.c-5.us-west-2.aws.neon.tech/neondb?sslmode=require');
end $$;
grant usage on schema ai_chats to chat_writer;
grant execute on function ai_chats.record(text, jsonb) to chat_writer;
