create table if not exists activity.email (
 account text not null, id text not null, thread_id text not null,
 email_ts timestamptz not null, from_ text not null, "to" text[] not null, cc text[] not null,
 sent boolean not null, subject text, snippet text, withheld text,
 primary key(account,id)
);

create or replace function activity.email_batch(batch jsonb) returns int
language plpgsql security definer set search_path=pg_catalog,pg_temp as $$
declare n int;
begin
 if jsonb_array_length(batch)>500 then raise exception 'Too many messages'; end if;
 insert into activity.email
 select e.* from jsonb_populate_recordset(null::activity.email,batch) e
 on conflict (account,id) do nothing;
 get diagnostics n=row_count;
 return n;
end $$;
revoke all on function activity.email_batch(jsonb) from public;
grant execute on function activity.email_batch(jsonb) to chat_writer;

-- Exact observations are for reconstruction. The planner reads the saved day sheet.
create or replace function public.reconstruction_input(d date)
returns table(at timestamptz, id jsonb, source text, detail jsonb)
language sql stable security invoker as $$
with bounds as (select d::timestamp at time zone 'Pacific/Auckland' a,
 (d+1)::timestamp at time zone 'Pacific/Auckland' b),
words(at,id,source,detail) as (
select m.at,jsonb_build_array('message',m.app,m.account_id,m.chat_id,m.message_id),m.app,to_jsonb(m)
from messages.sent_received m,bounds where m.at>=a and m.at<b
union all
select m.at,jsonb_build_array('prompt',s.id,extract(epoch from m.at)),s.tool,to_jsonb(m)||to_jsonb(s)
from ai_chats.messages m join ai_chats.sessions s on s.id=m.session_id,bounds where m.at>=a and m.at<b
union all
select o.at,jsonb_build_array('outcome',o.id),o.tool,
       to_jsonb(o)||jsonb_build_object('event','outcome','role','assistant')
from ai_chats.outcomes o,bounds where o.at>=a and o.at<b
union all
select s.at,jsonb_build_array('visit',s.machine,s.source,s.event_id,extract(epoch from s.at)),'chrome',to_jsonb(s)
from collector.user_screen s,bounds where s.source like 'chrome/%' and s.at>=a and s.at<b
union all
select e.email_ts,jsonb_build_array('email',e.account,e.id),'gmail',to_jsonb(e)
from activity.email e,bounds where e.email_ts>=a and e.email_ts<b
union all
select c.at,jsonb_build_array('call',c.computer,c.call_id),'phone',to_jsonb(c)
from activity.calls c,bounds where c.at>=a and c.at<b
union all
select (item->>'sent_at')::timestamptz,jsonb_build_array('review',r.provider,r.day,extract(epoch from r.submitted_at),n),
 r.provider,item || jsonb_strip_nulls(jsonb_build_object(
   'purpose_ref',proposal.ref,
   'automated',case when proposal.ref='purpose:automation' then true end,
   'visit_ids',(select jsonb_agg(jsonb_build_array('visit',v.machine,v.source,v.event_id,extract(epoch from v.at))
                                  order by v.at,v.machine,v.source,v.event_id)
                from collector.user_screen v,bounds
                where v.at>=a and v.at<b and v.source like 'chrome/%'
                  and v.chat_tool=r.provider and v.chat_uuid::text=item->>'source_id')))
from public.chat_reviews r cross join lateral jsonb_array_elements(r.items) with ordinality q(item,n)
left join public.current_proposals proposal
  on (proposal.day,proposal.provider,proposal.position)=(r.day,r.provider,n)
where r.day=d
), facts as (
 select t.* from activity.timeline_events t,bounds
 where t.at>=a and t.at<b
)
select coalesce(w.at,f.at),coalesce(w.id,f.id),coalesce(w.source,f.detail->>'app'),
  coalesce(f.detail - 'subject','{}'::jsonb) || coalesce(w.detail,'{}'::jsonb)
from facts f full join words w on w.id=f.id
order by 1,2
$$;
revoke all on function public.reconstruction_input(date) from public;
