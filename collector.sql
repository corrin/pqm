create table if not exists home.observations (
 sensor_id int references home.sensors,
 at timestamptz not null,
 changed_at timestamptz not null,
 state text not null,
 lat double precision, lon double precision, accuracy double precision,
 recorded_at timestamptz not null default now(),
 primary key(sensor_id,at)
);
create table if not exists home.scans (
 id bigint generated always as identity primary key,
 sensor_id int not null references home.sensors,
 since timestamptz not null, until_at timestamptz not null,
 completed_at timestamptz not null default clock_timestamp(),
 samples int not null check(samples>=0),
 check(until_at>since)
);
create or replace function home.collect(reg text, entity text, payload jsonb)
returns int language plpgsql as $$
declare sid int; metric text; n int;
begin
 select id,metric_id into strict sid,metric from home.sensors where registry_id=reg;
 update home.sensors set entity_id=entity where id=sid and entity_id<>entity;
 insert into home.observations(sensor_id,at,changed_at,state,lat,lon,accuracy)
 select sid,(x->>0)::timestamptz,(x->>1)::timestamptz,x->>2,
 (x->>3)::float8,(x->>4)::float8,(x->>5)::float8
 from jsonb_array_elements(payload) x on conflict do nothing;
 get diagnostics n=row_count;
 if metric='position' then
 insert into home.positions(sensor_id,at,lat,lon,accuracy)
 select sid,at,lat,lon,accuracy from home.observations where sensor_id=sid
 and at in (select (x->>0)::timestamptz from jsonb_array_elements(payload) x)
 and lat is not null and lon is not null on conflict do nothing;
 else
 insert into home.readings(sensor_id,at,value,state)
 select sid,at,case when metric='watts' and state ~ '^[+-]?[0-9]+([.][0-9]+)?$' then state::float8 end,state
 from home.observations where sensor_id=sid
 and at in (select (x->>0)::timestamptz from jsonb_array_elements(payload) x)
 on conflict do nothing;
 end if;
 return n;
end $$;
create or replace view home.health as
select s.id,s.registry_id,s.entity_id,t.name,c.since,c.until_at,c.completed_at,c.samples,
 (select max(at) from home.observations where sensor_id=s.id) newest
from home.sensors s join things t on t.id=s.thing_id
left join lateral (select * from home.scans where sensor_id=s.id order by id desc limit 1) c on true;
create schema if not exists collector;
create table if not exists collector.scans (
 id bigint generated always as identity primary key,
 machine uuid not null, computer text not null, source text not null, label text not null,
 since timestamptz, until_at timestamptz not null, samples int,
 error text, received_at timestamptz not null default clock_timestamp()
);
create table if not exists collector.screen (
 machine uuid, computer text not null, source text, label text not null,
 event_id text, at timestamptz not null, app_id text not null, app text not null,
 end_at timestamptz, open_us bigint, foreground_us bigint,
 chat_tool text, chat_uuid uuid,
 received_at timestamptz not null default clock_timestamp(),
 primary key(machine,source,event_id,at)
);
alter table collector.screen add column if not exists title text, add column if not exists withheld text,
 add column if not exists search_terms jsonb;
create table if not exists collector.monitors (machine uuid primary key);
create table if not exists collector.chrome_devices (
 origin text primary key check(origin ~ '^[0-9a-f]{24}$'),
 machine uuid, source text, name text, os text, form text
);
create or replace function collector.register_chrome(m uuid,s text,local_ids text[],devices jsonb)
returns void language plpgsql security definer set search_path=pg_catalog as $$
begin
 if s not like 'chrome/%' then raise exception 'Expected Chrome profile'; end if;
 insert into collector.chrome_devices(origin,machine,source)
 select distinct id,m,s from unnest(local_ids) id
 on conflict(origin) do update set machine=m,source=s;
 insert into collector.chrome_devices(origin,name,os,form)
 select key,nullif(value->>0,''),nullif(value->>1,''),nullif(value->>2,'')
 from jsonb_each(devices)
 on conflict(origin) do update set name=excluded.name,os=excluded.os,form=excluded.form;
end $$;
revoke all on function collector.register_chrome(uuid,text,text[],jsonb) from public;
grant execute on function collector.register_chrome(uuid,text,text[],jsonb) to chat_writer;
create index if not exists screen_visit_match on collector.screen(at,event_id,app)
 where source like 'chrome/%';
create or replace view collector.user_screen as
select s.machine,
 case when s.event_id like 'sync:%' then
 coalesce(nullif(concat_ws(' / ',device.name,device.os,device.form),''),'Chrome Sync '||split_part(s.event_id,':',2))
 else s.computer end as computer,
 s.source,s.label,s.event_id,s.at,s.app_id,s.app,s.end_at,s.open_us,s.foreground_us,
 s.chat_tool,s.chat_uuid,s.received_at,s.title,s.withheld,s.search_terms
from collector.screen s
left join collector.chrome_devices device on s.event_id like 'sync:%'
 and device.origin=split_part(s.event_id,':',2)
where not exists (select from collector.monitors m where m.machine=s.machine)
   or (s.source like 'chrome/%' and s.event_id like 'sync:%'
       and not exists (select from collector.monitors m where m.machine=device.machine)
       and not exists (
         select from collector.screen d
         where d.machine=device.machine and d.source=device.source and d.at=s.at
           and d.event_id=split_part(s.event_id,':',3)
           and not exists (select from collector.monitors m where m.machine=d.machine)
       ));
create or replace view collector.health as
select distinct on (machine,source) machine,computer,source,label,until_at,samples,error,received_at,
 max(until_at) filter(where error is null) over(partition by machine,source) last_success
from collector.scans order by machine,source,id desc;
create or replace function collector.submit(m uuid,c text,s text,l text,kind text,p jsonb)
returns int language plpgsql security definer set search_path=pg_catalog,pg_temp as $$
declare n int;
begin
 if kind='screen' then
 insert into collector.screen(machine,computer,source,label,event_id,at,app_id,app,end_at,open_us,foreground_us,chat_tool,chat_uuid,title,withheld,search_terms)
 select m,c,s,l,x->>0,(x->>1)::timestamptz,x->>2,x->>3,(x->>4)::timestamptz,(x->>5)::bigint,(x->>6)::bigint,x->>7,(x->>8)::uuid,x->>9,x->>10,x->11
 from jsonb_array_elements(p) x
 on conflict(machine,source,event_id,at) do update set
 chat_tool=excluded.chat_tool,chat_uuid=excluded.chat_uuid,
 title=excluded.title,withheld=excluded.withheld,search_terms=excluded.search_terms,
 end_at=coalesce(excluded.end_at,screen.end_at),open_us=coalesce(excluded.open_us,screen.open_us),
 foreground_us=coalesce(excluded.foreground_us,screen.foreground_us)
 where (screen.end_at,screen.open_us,screen.foreground_us,screen.chat_tool,screen.chat_uuid,screen.title,screen.withheld,screen.search_terms) is distinct from
 (excluded.end_at,excluded.open_us,excluded.foreground_us,excluded.chat_tool,excluded.chat_uuid,excluded.title,excluded.withheld,excluded.search_terms);
 elsif kind='strava' then
 insert into public.exercise(source,source_id,start_at,end_at,label)
 select 'strava',x->>0,(x->>1)::timestamptz,(x->>2)::timestamptz,x->>3
 from jsonb_array_elements(p) x on conflict(source,source_id) do update set
 start_at=excluded.start_at,end_at=excluded.end_at,label=excluded.label
 where (exercise.start_at,exercise.end_at,exercise.label) is distinct from
 (excluded.start_at,excluded.end_at,excluded.label);
 elsif kind='ha' then
 if l !~ '^(device_tracker|sensor|light)[.][a-z0-9_]+$' then raise exception 'entity'; end if;
 return home.collect(s,l,p);
 elsif kind='scan' then
 insert into collector.scans(machine,computer,source,label,since,until_at,samples,error)
 values(m,c,s,l,(p->>0)::timestamptz,(p->>1)::timestamptz,(p->>2)::int,p->>3);
 if p->>3 is null then
 insert into home.scans(sensor_id,since,until_at,samples)
 select id,(p->>0)::timestamptz,(p->>1)::timestamptz,(p->>2)::int from home.sensors where registry_id=s;
 end if;
 else raise exception 'kind';
 end if;
 get diagnostics n=row_count;
 return n;
end $$;
revoke all on function collector.submit(uuid,text,text,text,text,jsonb) from public;
grant usage on schema collector to chat_writer;
grant execute on function collector.submit(uuid,text,text,text,text,jsonb) to chat_writer;
create or replace view collector.status as
select h.*,x.latest_event, s.id sensor_id, t.name thing
from collector.health h
left join home.sensors s on s.registry_id=h.source
left join public.things t on t.id=s.thing_id
left join lateral (
 select max(at) latest_event from collector.screen e
 where e.machine=h.machine and e.source=h.source
) x on true;
create or replace view home.history as
select o.at,o.changed_at,o.sensor_id,s.registry_id,s.entity_id,s.thing_id,t.name,s.metric_id,
 o.state,o.lat,o.lon,o.accuracy,o.recorded_at
from home.observations o join home.sensors s on s.id=o.sensor_id
join public.things t on t.id=s.thing_id;
create index if not exists screen_at on collector.screen(machine,source,at desc);
