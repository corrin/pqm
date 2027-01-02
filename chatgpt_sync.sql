-- A revision and position identify a review item in saved day sheets.
-- Enrich exact matches in place and append additional native messages.
create or replace function collector.chatgpt_batch(d date, batch jsonb)
returns integer language plpgsql security definer set search_path=pg_catalog as $$
declare
  prior public.chat_reviews;
  merged jsonb;
  incoming jsonb;
  old_item jsonb;
  pos integer;
  matches integer;
  n integer;
  changed boolean;
  cov text;
begin
  if d is null or batch is null or jsonb_array_length(batch)=0 or
     exists (select from jsonb_array_elements(batch) i
       where not (i ?& array['message_id','source_id','sent_at'])
       or not (i ? 'body' or i ? 'withheld') or i->>'basis'<>'conversation'
       or i ?| array['ref','possible_new','possible_done']) then
    raise exception 'Invalid ChatGPT batch';
  end if;
  perform public.validate_chat_items(d,batch);
  insert into public.chat_reviews(day,provider,coverage,scope,items)
    values(d,'chatgpt','complete','Chrome account sync.','[]')
    on conflict do nothing;
  select * into strict prior from public.chat_reviews where day=d and provider='chatgpt' for update;
  merged := prior.items;
  for incoming in select value from jsonb_array_elements(batch) loop
    select count(*),min(ord) into matches,pos
      from jsonb_array_elements(merged) with ordinality q(v,ord)
      where (v->>'source_id',v->>'message_id')=(incoming->>'source_id',incoming->>'message_id');
    if matches=0 and incoming ? 'body' and
       (select count(*) from jsonb_array_elements(batch) b where b->>'body'=incoming->>'body')=1 then
      select count(*),min(ord) into matches,pos
        from jsonb_array_elements(merged) with ordinality q(v,ord)
        where v->>'body'=incoming->>'body' and not v ? 'sent_at'
          and (not v ? 'message_id' or v->>'message_id'='0')
          and (not v ? 'source_id' or v->>'source_id'=incoming->>'source_id');
    end if;
    if matches=1 then
      old_item := merged->(pos-1);
      if (old_item ? 'body' and old_item->>'body' is distinct from incoming->>'body')
        or (old_item ? 'sent_at' and (old_item->>'sent_at')::timestamptz<>(incoming->>'sent_at')::timestamptz)
        or (old_item ? 'reply_id' and incoming ? 'reply_id' and old_item->>'reply_id'<>incoming->>'reply_id') then
        raise exception 'Conflicting ChatGPT evidence';
      end if;
      merged := jsonb_set(merged,array[(pos-1)::text],
        (old_item - 'withheld') || (incoming - 'topic'));
    else
      merged := merged || jsonb_build_array(incoming);
    end if;
  end loop;
  perform public.validate_chat_items(d,merged);
  n := jsonb_array_length(merged);
  cov := case when exists (select from jsonb_array_elements(merged) i where i->>'basis'<>'conversation')
    then 'partial' else 'complete' end;
  changed := (prior.items,prior.coverage) is distinct from (merged,cov);
  if changed then
    update public.chat_reviews set items=merged,coverage=cov,
      reviewed_at=case when n=jsonb_array_length(prior.items) then prior.reviewed_at end
      where provider='chatgpt' and day=d;
    insert into public.review_proposals(day,provider,revision,position,ref)
      select d,'chatgpt',prior.submitted_at,k,null
      from generate_series(jsonb_array_length(prior.items)+1,n) k;
  end if;
  insert into public.chat_review_attempts(day,provider,coverage,item_count,outcome)
    values(d,'chatgpt',cov,n,
           case when changed then 'stored' else 'replay' end);
  return jsonb_array_length(batch);
end $$;
revoke all on function collector.chatgpt_batch(date,jsonb) from public;
grant execute on function collector.chatgpt_batch(date,jsonb) to chat_writer;
