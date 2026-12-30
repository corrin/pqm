-- Compare timed ChatGPT evidence by its stable day-sheet ID across the three
-- read paths. Untimed excerpts stay available for the separate morning review.
with turns as (
  select day, jsonb_build_array('review','chatgpt',day,extract(epoch from submitted_at),n) id, i
  from public.chat_reviews cross join lateral jsonb_array_elements(items) with ordinality q(i,n)
  where provider='chatgpt' and day>=date '2026-12-15' and i ? 'sent_at'
), days as (
  select distinct day from turns
), reconstructed as (
  select id,detail from days cross join lateral public.reconstruction_input(day)
  where id->>0='review' and source='chatgpt'
), planner as (
  select e->'id' id from days cross join lateral jsonb_array_elements(public.day_input(day)->'events') e
  where e->'id'->>0='review' and e->'id'->>1='chatgpt'
)
select count(*) as turns, count(distinct (i->>'source_id',i->>'message_id')) as unique_keys,
       count(distinct i->>'source_id') as chats,
       count(*) filter(where i ? 'project_id') as project_turns,
       count(*) filter(where i ? 'reply_body') as replies,
       count(*) filter(where reconstructed.id is not null and not (detail ? 'visit_ids')) as without_visit,
       count(*) filter(where reconstructed.id is null or planner.id is null) as missing
from turns left join reconstructed using(id) left join planner using(id);
