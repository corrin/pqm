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
      select from public.chat_review_attempts where day=d and outcome='replay' and coverage='complete')
  then raise exception 'Missing complete replay'; end if;
  if collector.claude_export(d,a,1) is distinct from 1 then raise exception 'Partial export refused'; end if;
  if not exists (
      select from public.chat_reviews where day=d and provider='claude' and coverage='partial')
  then raise exception 'Unreadable record hidden'; end if;
  if collector.claude_export(d,replace(a::text,'"msg"','"other"')::jsonb,0) is not null
  then raise exception 'Lost evidence'; end if;
  if (select count(*) from public.reconstruction_input(d)
      where source='claude' and detail->>'body'='test') <> 1
  then raise exception 'Expected one Claude turn in reconstruction input'; end if;
  perform public.submit_chat_review(d,'claude','complete','reviewed',a);
  if collector.claude_export(d,a,0) is not null then raise exception 'Overwrote review'; end if;
  d := d+1;
  perform public.submit_chat_review(d,'claude','partial','legacy',
    '[{"topic":"prior","source_id":"chat","message_id":"0","basis":"conversation","body":"question"}]');
  update public.chat_reviews set reviewed_at=now() where day=d and provider='claude';
  a := '[{"topic":"new","source_id":"chat","message_id":"native","basis":"conversation","body":"question",
          "sent_at":"1900-01-03T00:00:00Z","reply_at":"1900-01-03T00:01:00Z","reply_id":"result","reply_body":"tested"}]';
  if collector.claude_export(d,replace(a::text,'question','different')::jsonb,0) is not null
  then raise exception 'Changed evidence accepted'; end if;
  if collector.claude_export(d,a,0) is distinct from 1 or collector.claude_export(d,a,0) is distinct from 1
  then raise exception 'Enrichment failed'; end if;
  if not exists (select from public.chat_reviews where day=d and reviewed_at=now() and items->0->>'topic'='prior')
    or (select count(*) from public.reconstruction_input(d)
        where at='1900-01-03T00:00:00Z' and detail->>'reply_body'='tested' and detail->>'message_id'='native')<>1
  then raise exception 'Wrong timeline or lost review'; end if;
end $test$;
rollback;
