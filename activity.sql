-- Install in the database with chatlog.sql. chat_writer has execute-only access.
begin;
create schema if not exists messages;
create schema if not exists activity;

-- A provider can reuse message IDs in different chats or accounts.
create table if not exists messages.sent_received (
    app text not null, message_id text not null, at timestamptz not null,
    account_id text not null, chat_id text, chat text,
    person_id text, person text, from_me boolean not null, is_group boolean,
    chars int check (chars >= 0), computer text not null,
    recorded_at timestamptz not null default clock_timestamp(),
    unique nulls not distinct(app,account_id,chat_id,message_id)
);
create index if not exists sent_received_at on messages.sent_received(at);
alter table messages.sent_received add column if not exists body text, add column if not exists withheld text;
create table if not exists activity.calls (
    computer text not null, call_id text not null, at timestamptz not null,
    provider text, call_type integer, address text, person text,
    from_me boolean, answered boolean, seconds double precision,
    recorded_at timestamptz not null default clock_timestamp(),
    primary key (computer,call_id)
);
create index if not exists calls_at on activity.calls(at);

create or replace function activity.ingest(machine text, feed text, batch jsonb) returns integer
language plpgsql security definer set search_path=pg_catalog,pg_temp as $$
declare added integer;
begin
    if jsonb_array_length(batch)>500 then raise exception 'too many observations'; end if;
    if feed='messages' then
        insert into messages.sent_received(computer,app,message_id,at,account_id,chat_id,chat,
                                            person_id,person,from_me,is_group,chars,body,withheld)
        select machine,app,message_id,at,account_id,chat_id,chat,person_id,person,from_me,is_group,chars,body,withheld
        from jsonb_to_recordset(batch) as e(app text,message_id text,at timestamptz,account_id text,
            chat_id text,chat text,person_id text,person text,from_me boolean,is_group boolean,chars int,body text,withheld text)
        on conflict(app,account_id,chat_id,message_id) do update
        set body=excluded.body,withheld=excluded.withheld,chars=excluded.chars,recorded_at=clock_timestamp()
        where (excluded.body is not null or excluded.withheld is not null)
          and (sent_received.body,sent_received.withheld) is distinct from (excluded.body,excluded.withheld);
        get diagnostics added = row_count;
    elsif feed='calls' then
        insert into activity.calls(computer,call_id,at,provider,call_type,address,person,from_me,answered,seconds)
        select machine,call_id,at,provider,call_type,address,person,from_me,answered,seconds
        from jsonb_to_recordset(batch) as e(call_id text,at timestamptz,provider text,call_type integer,
            address text,person text,from_me boolean,answered boolean,seconds double precision)
        on conflict do nothing;
        get diagnostics added = row_count;
    else raise exception 'unknown feed';
    end if;
    return added;
end $$;
revoke all on function activity.ingest(text,text,jsonb) from public;
grant usage on schema activity to chat_writer;
grant execute on function activity.ingest(text,text,jsonb) to chat_writer;

create or replace view activity.status as
select computer,null::text as profile,app,max(at) as newest,count(*) as rows from messages.sent_received group by computer,app
union all
select computer,null,'calls',max(at),count(*) from activity.calls group by computer;

commit;
