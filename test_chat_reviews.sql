do $test$
declare
  d date := date '1900-01-01';
  a jsonb := '[{"topic":"test","basis":"title","ref":"purpose:test"}]';
  stamp timestamptz;
begin
  if exists (select from public.chat_reviews where day=d) then raise exception 'Fixture day occupied'; end if;
  begin
    insert into public.review_context(day,ref,label) values(d,'purpose:test','test');
    stamp := public.submit_chat_review(d,'claude','partial','test',a);
    if not exists(select from public.current_proposals where day=d and provider='claude'
                  and ref='purpose:test' and revision=stamp and position=1)
    then raise exception 'Missing proposal'; end if;
    begin
      perform public.submit_chat_review(d,'claude','partial','test',
          '[{"topic":"test","basis":"title","ref":"purpose:unlisted"}]');
      raise exception 'Accepted unknown purpose';
    exception when foreign_key_violation then null;
    end;
    update public.chat_reviews set reviewed_at=now() where day=d;
    if public.submit_chat_review(d,'claude','partial','test',a) is distinct from stamp
       or not exists (select from public.chat_reviews where day=d and reviewed_at is not null)
    then raise exception 'Replay changed receipt'; end if;
    begin
      perform public.submit_chat_review(d,'claude','partial','test',a || '[{"topic":"test","basis":"title","body":"test"}]'::jsonb);
      raise exception 'Accepted extra key' using errcode='P0004';
    exception when raise_exception then
      if sqlerrm <> 'Invalid review item' then raise; end if;
    end;
    perform public.submit_chat_review(d,'claude','unavailable','gap','[]');
    if not exists (select from public.chat_reviews where day=d and provider='claude'
        and items=a and coverage='partial' and submitted_at=stamp and reviewed_at is not null)
      or not exists (select from public.chat_review_attempts where day=d and provider='claude'
        and coverage='unavailable' and item_count=0 and outcome='retained')
      or not exists (select from public.chat_review_attempts where day=d and outcome='replay')
    then raise exception 'Missing attempt or lost evidence'; end if;
    perform public.submit_chat_review(d,'claude','complete','test',a);
    perform public.submit_chat_review(d,'chatgpt','unavailable','gap','[]');
    if (select count(*) from public.chat_reviews where day=d and reviewed_at is null) <> 2
    then raise exception 'Replacement or separate provider failed'; end if;
    raise exception 'Discard fixtures' using errcode='Z0001';
  exception when sqlstate 'Z0001' then null;
  end;
end $test$;
