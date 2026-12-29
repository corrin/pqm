begin;
do $test$
declare
  d date := date '1900-01-02';
  a jsonb := '[{"topic":"test","source_id":"chat","message_id":"msg","sent_at":"1900-01-02T02:00:00Z","body":"test","basis":"conversation"}]';
begin
  if exists(select from public.chat_reviews where day=d) then raise exception 'Fixture day occupied'; end if;
  if collector.claude_export(d,a,0) is distinct from 1 then raise exception 'Missing export'; end if;
  if collector.claude_export(d,a,0) is distinct from 1 then raise exception 'Missing replay receipt'; end if;
  if not exists (
      select from public.chat_review_attempts where day=d and outcome='replay' and coverage='partial')
  then raise exception 'Missing partial replay'; end if;
  if collector.claude_export(d,replace(a::text,'"msg"','"other"')::jsonb,0) is not null
  then raise exception 'Lost evidence'; end if;
  if (select count(*) from public.reconstruction_input(d)
      where source='claude' and detail->>'body'='test') <> 1
  then raise exception 'Expected one Claude turn in reconstruction input'; end if;
  perform public.submit_chat_review(d,'claude','complete','reviewed',a);
  if collector.claude_export(d,a,0) is not null then raise exception 'Overwrote review'; end if;
end $test$;
rollback;
