create table if not exists activity.contact_names (
 computer text not null, handle text not null, contact_id text not null, name text not null,
 primary key(computer,handle)
);

create or replace function activity.label_handles(machine text, batch jsonb) returns integer
language plpgsql security definer set search_path=pg_catalog,pg_temp as $$
declare n integer;
begin
 if jsonb_array_length(batch)>10000 then raise exception 'too many labels'; end if;
 delete from activity.contact_names where computer=machine;
 insert into activity.contact_names(computer,handle,contact_id,name)
 select machine,b.handle,b.contact_id,b.name from jsonb_to_recordset(batch) as b(handle text,contact_id text,name text)
 where exists(select 1 from activity.calls c where c.computer=machine and c.address=b.handle)
 or exists(select 1 from messages.sent_received m where m.computer=machine and m.app in ('imessage','sms','rcs')
 and (m.person_id=b.handle or (split_part(m.chat_id,';',2)='-' and split_part(m.chat_id,';',3)=b.handle)));
 get diagnostics n=row_count;
 return n;
end $$;
revoke all on function activity.label_handles(text,jsonb) from public;
grant execute on function activity.label_handles(text,jsonb) to chat_writer;

create table if not exists activity.facebook_names (
 account_id text not null, user_id text not null, name text not null,
 primary key(account_id,user_id)
);

create or replace function activity.label_facebook(machine text, batch jsonb) returns integer
language plpgsql security definer set search_path=pg_catalog,pg_temp as $$
declare n integer;
begin
 if jsonb_array_length(batch)>100 then raise exception 'too many labels'; end if;
 insert into activity.facebook_names as f(account_id,user_id,name)
 select b.account_id,b.user_id,b.name from jsonb_to_recordset(batch) b(account_id text,user_id text,name text)
 where exists (select from messages.sent_received m where m.app='facebook' and m.computer=machine
  and m.account_id=b.account_id and b.user_id in (m.chat_id,m.person_id))
 on conflict(account_id,user_id) do update set name=excluded.name where f.name is distinct from excluded.name;
 get diagnostics n=row_count;
 return n;
end $$;
revoke all on function activity.label_facebook(text,jsonb) from public;
grant execute on function activity.label_facebook(text,jsonb) to chat_writer;

-- A direct thread can have a different ID from its peer (e.g. Signal).
-- Confirmed bindings survive replacement of the Mac's handle snapshot.
create table if not exists activity.contact_links (
 computer text not null, app text not null, account_id text not null,
 kind text not null check (kind in ('sender','direct')),
 external_id text not null check (external_id <> ''),
 contact_id text not null check (contact_id <> ''),
 primary key (computer,app,account_id,kind,external_id)
);

create or replace view activity.events as
select m.at, m.computer, m.app, case when m.from_me then 'sent' else 'received' end as event,
 jsonb_build_array('message',m.app,m.account_id,m.chat_id,m.message_id) as id,
 case when m.chat_id is not null then jsonb_build_array(m.app,m.account_id,m.chat_id) end as conversation_id,
 case when m.person_id is not null then jsonb_build_array(m.app,m.account_id,m.person_id) end as sender_id,
 case when coalesce(n.contact_id,l.contact_id) is not null
      then jsonb_build_array(m.computer,coalesce(n.contact_id,l.contact_id)) end as contact_id,
 coalesce(n.name,l.name) as contact,case when m.app='facebook' then author.name else m.person end as sender,
 case when m.app='facebook' and peer.user_id is not null then peer.name else m.chat end as conversation,m.chars,null::float8 as seconds,
 null::jsonb as page_id,null::text as site,m.recorded_at,
 null::text as provider,null::boolean as answered,null::text as call_party,
 m.is_group,null::text as app_id,null::text as application,null::text as origin
from messages.sent_received m
left join activity.facebook_names author on m.app='facebook' and author.account_id=m.account_id and author.user_id=m.person_id
left join activity.facebook_names peer on m.app='facebook' and peer.account_id=m.account_id and peer.user_id=m.chat_id
left join activity.contact_names n on n.computer=m.computer and m.app in ('imessage','sms','rcs')
 and n.handle=case when not m.from_me then m.person_id
                   when split_part(m.chat_id,';',2)='-' then split_part(m.chat_id,';',3) end
left join (
 select b.computer,b.app,b.account_id,b.kind,b.external_id,b.contact_id,min(c.name) as name
 from activity.contact_links b join activity.contact_names c using(computer,contact_id)
 group by b.computer,b.app,b.account_id,b.kind,b.external_id,b.contact_id
 having count(distinct c.name)=1
) l on l.computer=m.computer and l.app=m.app and l.account_id=m.account_id
 and l.kind=case when m.from_me then 'direct' else 'sender' end
 and l.external_id=case when not m.from_me then m.person_id
                        when m.is_group=false or (m.app='facebook' and m.is_group is null)
                        then m.chat_id end
union all
select c.at,c.computer,'phone',case when c.from_me then 'outgoing call' when not c.from_me and c.answered then 'incoming call'
 when not c.from_me and not c.answered then 'missed call' else 'call' end,
 jsonb_build_array('call',c.computer,c.call_id),null,null,
 case when n.contact_id is not null then jsonb_build_array(n.computer,n.contact_id) end,
 n.name,null,null,null,c.seconds,null,null,c.recorded_at,c.provider,c.answered,c.person,null,null,null,null
from activity.calls c left join activity.contact_names n on n.computer=c.computer and n.handle=c.address
union all
select s.at,s.computer,'chrome','visit',jsonb_build_array('visit',s.machine,s.source,s.event_id,extract(epoch from s.at)),
 case when s.chat_uuid is not null then jsonb_build_array(s.chat_tool,s.chat_uuid) end,
 null,null,null,null,null,null,nullif(s.open_us,0)/1000000.0,jsonb_build_array(s.machine,s.source,s.app_id),s.app,s.received_at,null,null,null,null,null,s.chat_tool,null
from collector.user_screen s where s.source like 'chrome/%'
union all
select s.at,s.computer,'foreground','sample',jsonb_build_array('sample',s.machine,s.source,s.event_id,extract(epoch from s.at)),
 null,null,null,null,null,null,null,extract(epoch from s.end_at-s.at),null,null,s.received_at,null,null,null,null,s.app_id,s.app,null
from collector.user_screen s where s.source='foreground'
union all
select m.at,s.computer,s.tool,'prompt',jsonb_build_array('prompt',s.id,extract(epoch from m.at)),
 jsonb_build_array(s.tool,s.computer,s.session),null,null,null,null,null,m.chars,null,null,null,
 null,null,null,null,null,null,null,m.origin
from ai_chats.messages m join ai_chats.sessions s on s.id=m.session_id;

create or replace view home.cooking as
with power as (
 select r.sensor_id,r.at,r.value>s.working_above as hot
 from home.readings r join home.sensors s on s.id=r.sensor_id
 where s.metric_id='watts' and r.value is not null
), marked as (
 select *,lag(hot) over(partition by sensor_id order by at) as prior from power
), edges as (
 select *,lead(at) over(partition by sensor_id order by at) as finish
 from marked where hot is distinct from prior
), cycles as (
 select *,at-lag(finish) over(partition by sensor_id order by at) as gap
 from edges where hot and finish is not null
), runs as (
 select *,count(*) filter(where gap>interval '15 minutes') over(partition by sensor_id order by at) as run
 from cycles
)
select sensor_id,min(at) as started,max(finish) as finished
from runs group by sensor_id,run having max(finish)-min(at)>=interval '3 minutes';

create table if not exists activity.event_subjects (
 id jsonb primary key check(id->>0 in ('prompt','visit')),
 subject text not null check(length(trim(subject)) between 1 and 240),
 reviewed_at timestamptz not null default clock_timestamp()
);

create or replace view home.brushing as
with transitions as (
 select sensor_id,at,state,lead(at) over w stopped,lead(state) over w next_state,
        count(*) filter(where state not in ('running','idle')) over w dock
 from home.readings r join home.sensors s on r.sensor_id=s.id
 where s.metric_id='brushing'
 window w as (partition by sensor_id order by at)
), runs as (
 select *, at-lag(stopped) over(partition by sensor_id,dock order by at) pause
 from transitions where state='running'
), batches as (
 select *,count(*) filter(where pause is null or pause>interval '2 minutes')
   over(partition by sensor_id,dock order by at) batch
 from runs
)
select sensor_id,min(at) started,count(*) bursts,
 case when bool_and(stopped is not null and next_state in ('idle','charging')
                    and stopped-at<=interval '10 minutes') then max(stopped) end finished,
 case when bool_and(stopped is not null and next_state in ('idle','charging')
                    and stopped-at<=interval '10 minutes') then sum(extract(epoch from stopped-at)) end seconds
from batches group by sensor_id,dock,batch;

create or replace view activity.timeline_events as
with readings as (
 select r.at,r.sensor_id,s.thing_id,t.name,r.state as reading
 from home.readings r join home.sensors s on s.id=r.sensor_id join things t on t.id=s.thing_id
 where s.metric_id='light'
), changes as (
 select *,lag(reading) over(partition by sensor_id order by at) as prior from readings
)
select e.at,e.id,jsonb_strip_nulls(to_jsonb(e)||jsonb_build_object('subject',s.subject)) as detail
from activity.events e left join activity.event_subjects s on e.id=s.id
union all
select (item->>'sent_at')::timestamptz,k.id,jsonb_strip_nulls(jsonb_build_object(
 'id',k.id,'at',item->>'sent_at','app',r.provider,'event','prompt','subject',item->>'topic',
 'conversation_id',jsonb_build_array(r.provider,item->>'source_id'),'message_id',item->>'message_id'))
from public.chat_reviews r cross join lateral jsonb_array_elements(r.items) with ordinality q(item,n)
cross join lateral (select jsonb_build_array('review',r.provider,r.day,extract(epoch from r.submitted_at),n) id) k
where item ? 'sent_at'
union all
select c.at,k.id,jsonb_strip_nulls(jsonb_build_object('id',k.id,'at',c.at,'app','home',
 'event',case when prior is null then 'initial reading' else 'state change' end,
 'sensor_id',c.sensor_id,'thing_id',c.thing_id,'device',c.name,'state',c.reading,
 'previous',prior))
from changes c cross join lateral (select jsonb_build_array('reading',c.sensor_id,extract(epoch from c.at)) id) k
where prior is distinct from reading
union all
select b.started,k.id,jsonb_strip_nulls(jsonb_build_object('id',k.id,'at',b.started,'end_at',b.finished,
 'app','home','event','brushing','sensor_id',b.sensor_id,'seconds',b.seconds,'bursts',b.bursts))
from home.brushing b cross join lateral (select jsonb_build_array('brushing',b.sensor_id,extract(epoch from b.started)) id) k
union all
select c.started,k.id,jsonb_build_object('id',k.id,'at',c.started,'end_at',c.finished,'app','home',
 'event','cooking','sensor_id',c.sensor_id,'device',t.name,'thing_id',t.id,
 'seconds',extract(epoch from c.finished-c.started))
from home.cooking c join home.sensors s on s.id=c.sensor_id join things t on t.id=s.thing_id
cross join lateral (select jsonb_build_array('cooking',c.sensor_id,extract(epoch from c.started)) id) k
union all
select p.at,k.id,jsonb_strip_nulls(jsonb_build_object('id',k.id,'at',p.at,'app',case when t.kind='phone' then 'location' else 'vehicle' end,
 'event','position','sensor_id',p.sensor_id,'thing_id',s.thing_id,'device',t.name,
 'lat',p.lat,'lon',p.lon,'accuracy',p.accuracy,'place_id',area.place_id,'place',area.name))
from home.positions p join home.sensors s on p.sensor_id=s.id join things t on s.thing_id=t.id
cross join lateral (select jsonb_build_array('position',p.sensor_id,extract(epoch from p.at)) id) k
left join lateral (
 select min(a.thing_id) place_id,min(g.name) name from place_areas a join things g on g.id=a.thing_id
 where p.accuracy>=0 and 6371000*sqrt(power(radians(a.lat-p.lat),2)+
       power(radians(a.lon-p.lon)*cos(radians((p.lat+a.lat)/2)),2))+p.accuracy<=a.radius
 having count(*)=1
) area on true
where t.kind in ('phone','vehicle')
union all
select x.start_at,k.id,jsonb_build_object('at',x.start_at,'id',k.id,'app','strava','event','workout',
 'sport',x.label,'seconds',extract(epoch from x.end_at-x.start_at))
from exercise x cross join lateral (select jsonb_build_array('workout',x.source,x.source_id) id) k
where x.source='strava';
