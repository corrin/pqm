-- The fixture runs in a subtransaction and rolls itself back.
do $test$
declare
  d date := date '1900-01-02';
  a jsonb := '[{"topic":"test","source_id":"chat","message_id":"msg","sent_at":"1900-01-02T02:00:00Z","body":"test","basis":"conversation","reply_id":"reply","reply_body":"done","reply_at":"1900-01-02T02:01:00Z"}]';
  rev timestamptz;
begin
  if exists(select from public.chat_reviews where day=d) then raise exception 'Fixture day occupied'; end if;
  begin
    rev := public.submit_chat_review(d,'chatgpt','partial','legacy',
         '[{"topic":"prior","basis":"excerpt","body":"test"}]');
    if collector.chatgpt_batch(d,a)<>1 or collector.chatgpt_batch(d,a)<>1 then
      raise exception 'Receipt failed';
    end if;
    if not exists (select from public.chat_reviews where day=d and submitted_at=rev and items->0->>'topic'='prior')
       or not exists(select from public.chat_review_attempts where day=d and outcome='replay') then
      raise exception 'Lost review';
    end if;
    if (select count(*) from public.reconstruction_input(d) where source='chatgpt' and detail->>'reply_id'='reply')<>1 then
      raise exception 'Wrong evidence';
    end if;
    perform collector.chatgpt_batch(d,'[{"topic":"second","source_id":"other","message_id":"another","sent_at":"1900-01-02T03:00:00Z","body":"question","basis":"conversation"}]');
    if (select coverage from public.chat_reviews where day=d)<>'complete' then raise exception 'Full turns reported partial'; end if;
    if (select count(*) from public.current_proposals where day=d)<>2 then raise exception 'Missing proposal'; end if;
    raise sqlstate 'ZX001';
  exception when sqlstate 'ZX001' then null;
  end;
end $test$;
