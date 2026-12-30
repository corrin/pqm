-- Count each stored Messenger event in both Auckland day inputs.
-- Adjust the start date to bound the cost of rebuilding day inputs.
with messages as (
 select (at at time zone 'Pacific/Auckland')::date d, at,
 jsonb_build_array('message',app,account_id,chat_id,message_id) id
 from messages.sent_received where app='facebook' and at >= timestamptz '2026-12-22 00:00:00+13'
), days as (select distinct d from messages),
r as (select d,id,at,count(*) n from days cross join lateral public.reconstruction_input(d)
 where source='facebook' and id->>0='message' group by 1,2,3),
p as (select d,e->'id' id,count(*) n from days cross join lateral jsonb_array_elements(public.day_input(d)->'events') e
 where e->'id'->>0='message' and e->'id'->>1='facebook' group by 1,2)
select count(*) stored,count(*) filter(where r.n=1) reconstructed_once,
 count(*) filter(where p.n=1) planner_once
from messages left join r using(d,id,at) left join p using(d,id);
