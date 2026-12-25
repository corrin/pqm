do $test$
declare
  d date := date '1900-01-01';
  a jsonb := '[{"topic":"test","basis":"title","ref":"purpose:test"}]';
  stamp timestamptz;
  evidence jsonb;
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
    perform public.submit_chat_review(d,'claude','partial','test',
      '[{"basis":"conversation","topic":"test","sent_at":"1900-01-01T10:00:00+12:00","source_id":"x","message_id":"m"}]');
    if (select count(*) from activity.timeline_events where id->>0='review' and id->>2=d::text)<>1
    then raise exception 'Missing individual turn'; end if;
    select jsonb_build_array(id) into evidence from public.reconstruction_input(d) where source='claude';
    perform public.review_day(d,jsonb_build_array(jsonb_build_object('activity','Test',
        'evidence',evidence,'at','1900-01-01T00:00:00Z')));
    if (public.reconciliation(d)#>>'{findings,0,at}')::timestamptz is distinct from
        '1900-01-01T10:00:00+12:00'::timestamptz then raise exception 'Incorrect evidence time'; end if;
    begin
      perform public.review_day(d,jsonb_build_array(jsonb_build_object('activity','Test','evidence',evidence||evidence)));
      raise exception 'Duplicate evidence accepted' using errcode='Z0002';
    exception when raise_exception then
      if sqlerrm <> 'Missing, duplicate or stale evidence ID' then raise; end if;
    end;
    perform public.submit_chat_review(d,'claude','partial','test',
      '[{"basis":"conversation","topic":"one","sent_at":"1900-01-01T10:00:00+12:00","source_id":"x"},
        {"basis":"conversation","topic":"two","sent_at":"1900-01-01T10:15:00+12:00","source_id":"x"},
        {"basis":"conversation","topic":"three","source_id":"x"}]');
    update public.review_proposals p set ref='purpose:test'
    from public.chat_reviews r where p.day=d and r.day=d and p.provider='claude' and r.provider=p.provider
      and p.revision=r.submitted_at and p.position<=2;
    if (select sum(finished-started) from public.review_intervals(d)) is distinct from interval '15 minutes'
    then raise exception 'Timed pair missing in mixed topic chat'; end if;
    if (public.review_output(d)->>'missing_ids')::int is distinct from 1
      then raise exception 'Missing stale reference warning'; end if;
    select jsonb_build_array(id) into evidence from public.reconstruction_input(d)
      where source='claude' order by at limit 1;
    perform public.review_day(d,jsonb_build_array(jsonb_build_object('activity','Writing',
      'ref','purpose:test','evidence',evidence,'estimated_end','1900-01-01T10:22:00+12:00')));
    if (select sum(finished-started) from public.reconciled_review(d)) is distinct from interval '22 minutes'
       or (select sum(finished-started) from public.reconciled_review(d) where 'context'=any(sources))
          is distinct from interval '7 minutes'
       or public.reconciliation(d)#>>'{intervals,1,activity}' is distinct from 'Writing'
    then raise exception 'Context must cover only the remaining minutes'; end if;
    begin
      perform public.submit_chat_review(d,'claude','partial','test',
        '[{"basis":"conversation","topic":"test","sent_at":"1900-01-02T10:00:00+12:00","source_id":"x"}]');
      raise exception 'Accepted wrong date' using errcode='Z0002';
    exception when raise_exception then null;
    end;
    perform public.submit_chat_review(d,'claude','partial','test',
        jsonb_build_array(jsonb_build_object('topic','test','basis','conversation','body',repeat('a',401))));
    if not exists(select from public.reconstruction_input(d) t where t.source='claude'
        and t.at is null and t.detail->>'body'=repeat('a',401))
      then raise exception 'Untimed text missing'; end if;
    if exists(select from jsonb_array_elements(day_input(d)->'review_topics') i where i ? 'body')
      then raise exception 'Raw content leaked into report'; end if;
    raise exception 'Discard fixtures' using errcode='Z0001';
  exception when sqlstate 'Z0001' then null;
  end;
end $test$;
