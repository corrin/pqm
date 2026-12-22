-- Install in the database with chatlog.sql. chat_writer has execute-only access.
begin;
create schema if not exists browsing;
create schema if not exists messages;
create schema if not exists activity;

create table if not exists browsing.visits (
    computer text not null, profile text not null, at timestamptz not null,
    site text not null check (site ~ '^[a-z0-9.-]{1,253}$'),
    title text, seconds_open int check (seconds_open >= 0),
    seconds_in_front int check (seconds_in_front >= 0), from_device text,
    recorded_at timestamptz not null default clock_timestamp(),
    primary key (computer, profile, at, site)
);

-- Chrome can finish measuring a visit long after it appears in History.
create table if not exists browsing.timings (
    computer text not null, profile text not null, at timestamptz not null, site text not null,
    seconds_open int check (seconds_open >= 0), seconds_in_front int check (seconds_in_front >= 0),
    recorded_at timestamptz not null default clock_timestamp(),
    foreign key (computer,profile,at,site) references browsing.visits,
    unique nulls not distinct (computer,profile,at,site,seconds_open,seconds_in_front)
);
create or replace view browsing.latest as
select v.computer,v.profile,v.at,v.site,v.title,
       greatest(v.seconds_open,t.seconds_open) as seconds_open,
       greatest(v.seconds_in_front,t.seconds_in_front) as seconds_in_front,
       v.from_device,greatest(v.recorded_at,t.recorded_at) as recorded_at
from browsing.visits v left join (
    select computer,profile,at,site,max(seconds_open) seconds_open,
           max(seconds_in_front) seconds_in_front,max(recorded_at) recorded_at
    from browsing.timings group by computer,profile,at,site
) t using(computer,profile,at,site);

-- A provider can reuse message IDs in different chats or accounts.
create table if not exists messages.sent_received (
    app text not null, message_id text not null, at timestamptz not null,
    account_id text not null, chat_id text not null, chat text,
    person_id text, person text, from_me boolean not null, is_group boolean,
    chars int check (chars >= 0), computer text not null,
    recorded_at timestamptz not null default clock_timestamp(),
    primary key(app,account_id,chat_id,message_id)
);
create index if not exists sent_received_at on messages.sent_received(at);
create index if not exists visits_at on browsing.visits(at);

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
    if feed='chrome' then
        insert into browsing.visits(computer,profile,at,site,title,seconds_open,seconds_in_front,from_device)
        select machine,profile,at,site,title,seconds_open,seconds_in_front,from_device
        from jsonb_to_recordset(batch) as e(profile text,at timestamptz,site text,title text,
            seconds_open int,seconds_in_front int,from_device text)
        on conflict do nothing;
        get diagnostics added = row_count;
        insert into browsing.timings(computer,profile,at,site,seconds_open,seconds_in_front)
        select machine,e.profile,e.at,e.site,e.seconds_open,e.seconds_in_front
        from jsonb_to_recordset(batch) as e(profile text,at timestamptz,site text,
            seconds_open int,seconds_in_front int)
        join browsing.visits v on v.computer=machine and v.profile=e.profile and v.at=e.at and v.site=e.site
        where (e.seconds_open,e.seconds_in_front) is distinct from (v.seconds_open,v.seconds_in_front)
        on conflict do nothing;
    elsif feed='messages' then
        insert into messages.sent_received(computer,app,message_id,at,account_id,chat_id,chat,
                                            person_id,person,from_me,is_group,chars)
        select machine,app,message_id,at,account_id,chat_id,chat,person_id,person,from_me,is_group,chars
        from jsonb_to_recordset(batch) as e(app text,message_id text,at timestamptz,account_id text,
            chat_id text,chat text,person_id text,person text,from_me boolean,is_group boolean,chars int)
        on conflict do nothing;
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
select computer,profile,'chrome'::text as app,max(at) newest,count(*) as rows
from browsing.visits group by computer,profile
union all
select computer,null,app,max(at),count(*) from messages.sent_received group by computer,app
union all
select computer,null,'calls',max(at),count(*) from activity.calls group by computer;

-- PQM is a reader. Synced visits also arrive on the originating computer.
create or replace view activity.timeline_input as
select timezone('Pacific/Auckland',m.at) as at,app as tool,
       app || '/' || coalesce(nullif(chat,''),chat_id) as folder,
       jsonb_build_array(app,account_id,chat_id)::text as session,recorded_at
from messages.sent_received m where from_me
union all
select timezone('Pacific/Auckland',v.at),'chrome','chrome/' || site,
       jsonb_build_array(computer,profile,site)::text,recorded_at
from browsing.visits v where from_device is null
union all
select timezone('Pacific/Auckland',at),'calls','calls/' || coalesce(person,address,call_id),
       jsonb_build_array(computer,call_id)::text,recorded_at
from activity.calls where answered or from_me;
commit;
