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

create or replace view activity.events as
select m.at, m.computer, m.app, case when m.from_me then 'sent' else 'received' end as event,
 jsonb_build_array('message',m.app,m.account_id,m.chat_id,m.message_id) as id,
 case when m.chat_id is not null then jsonb_build_array(m.app,m.account_id,m.chat_id) end as conversation_id,
 case when m.person_id is not null then jsonb_build_array(m.app,m.account_id,m.person_id) end as sender_id,
 case when n.contact_id is not null then jsonb_build_array(n.computer,n.contact_id) end as contact_id,
 n.name as contact,m.person as sender,m.chat as conversation,m.chars,null::float8 as seconds,
 null::jsonb as page_id,null::text as site,m.recorded_at,
 null::text as provider,null::boolean as answered,null::text as call_party,
 m.is_group,null::text as app_id,null::text as application
from messages.sent_received m
left join activity.contact_names n on n.computer=m.computer and m.app in ('imessage','sms','rcs')
 and n.handle=case when not m.from_me then m.person_id
                   when split_part(m.chat_id,';',2)='-' then split_part(m.chat_id,';',3) end
union all
select c.at,c.computer,'phone',case when c.from_me then 'outgoing call' when not c.from_me and c.answered then 'incoming call'
 when not c.from_me and not c.answered then 'missed call' else 'call' end,
 jsonb_build_array('call',c.computer,c.call_id),null,null,
 case when n.contact_id is not null then jsonb_build_array(n.computer,n.contact_id) end,
 n.name,null,null,null,c.seconds,null,null,c.recorded_at,c.provider,c.answered,c.person,null,null,null
from activity.calls c left join activity.contact_names n on n.computer=c.computer and n.handle=c.address
union all
select s.at,s.computer,'chrome','visit',jsonb_build_array('visit',s.machine,s.source,s.event_id,extract(epoch from s.at)),
 null,null,null,null,null,null,null,nullif(s.open_us,0)/1000000.0,jsonb_build_array(s.machine,s.source,s.app_id),s.app,s.received_at,null,null,null,null,null,null
from collector.screen s where s.source like 'chrome/%'
union all
select s.at,s.computer,'foreground','sample',jsonb_build_array('sample',s.machine,s.source,s.event_id,extract(epoch from s.at)),
 null,null,null,null,null,null,null,null,null,null,s.received_at,null,null,null,null,s.app_id,s.app
from collector.screen s where s.source='foreground';
