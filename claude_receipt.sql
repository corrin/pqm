create or replace function collector.claude_receipt(d date, since_at timestamptz)
returns integer language sql security definer stable set search_path=pg_catalog as $$
  select item_count from public.chat_review_attempts
  where provider='claude' and day=d and attempted_at>=since_at
    and coverage in ('partial','complete') and outcome in ('stored','replay')
  order by attempted_at desc limit 1
$$;
revoke all on function collector.claude_receipt(date,timestamptz) from public;
grant execute on function collector.claude_receipt(date,timestamptz) to chat_writer;

create or replace function collector.claude_delivery(d date, since_at timestamptz)
returns table(topics integer, coverage text) language sql security definer stable set search_path=pg_catalog as $$
  select a.item_count, a.coverage from public.chat_review_attempts a
  where a.provider='claude' and a.day=d and a.attempted_at>=since_at
    and a.outcome in ('stored','replay')
  order by a.attempted_at desc limit 1
$$;
revoke all on function collector.claude_delivery(date,timestamptz) from public;
grant execute on function collector.claude_delivery(date,timestamptz) to chat_writer;

-- Coverage is complete when every record of the day in the account export was readable.
create or replace function collector.claude_export(d date, a jsonb, issues integer)
returns integer language plpgsql security definer set search_path=pg_catalog as $$
declare
  prior public.chat_reviews;
  note text;
  cov text := case when issues=0 then 'complete' else 'partial' end;
  stamp timestamptz;
  old_item jsonb;
  incoming jsonb;
  enriched jsonb := '[]';
begin
  if d is null or a is null or issues is null or issues < 0 or jsonb_array_length(a)=0
     or exists (select from jsonb_array_elements(a) t
         where not (t ?& array['message_id','source_id','sent_at'])
            or not (t ? 'body' or t ? 'withheld')
            or t ?| array['possible_done','possible_new','ref']
            or t->>'basis' not in ('conversation','excerpt'))
  then raise exception 'Invalid Claude export'; end if;
  perform public.validate_chat_items(d,a);
  note := 'Claude export. Issues ' || issues;
  select * into prior from public.chat_reviews where day=d and provider='claude' for update;
  if found and prior.coverage='complete' and prior.scope not like 'Claude export.%' then return null; end if;
  if prior.items <> '[]' and (prior.reviewed_at is not null or prior.scope not like 'Claude export.%') then
    -- Review evidence IDs contain the revision and position. Only fill missing facts
    -- on a one-to-one match, keeping both stable and preserving human classifications.
    if jsonb_array_length(prior.items) <> jsonb_array_length(a) then return null; end if;
    for old_item in select value from jsonb_array_elements(prior.items) loop
      begin
        select t into strict incoming from jsonb_array_elements(a) t
        where t->>'source_id'=old_item->>'source_id' and t->>'body'=old_item->>'body'
          and (old_item->>'message_id'=t->>'message_id' or
               (old_item->>'message_id'='0' and not old_item ? 'sent_at'))
          and not exists (select from jsonb_each(old_item) f
            where f.key in ('sent_at','project_id','reply_id','reply_at','reply_body')
              and f.value is distinct from t->f.key);
      exception when no_data_found or too_many_rows then return null;
      end;
      enriched := enriched || jsonb_build_array(old_item || (incoming - 'topic' - 'basis'));
    end loop;
    perform public.validate_chat_items(d,enriched);
    update public.chat_reviews set items=enriched,coverage=cov
      where day=d and provider='claude' and (items,coverage) is distinct from (enriched,cov);
    insert into public.chat_review_attempts(day,provider,coverage,item_count,outcome)
      values(d,'claude',cov,jsonb_array_length(a),
             case when prior.items=enriched then 'replay' else 'stored' end);
    return jsonb_array_length(a);
  end if;
  stamp := public.submit_chat_review(d,'claude',cov,note,a);
  return (select jsonb_array_length(items) from public.chat_reviews
          where day=d and provider='claude' and submitted_at=stamp and items=a and scope=note);
end $$;
revoke all on function collector.claude_export(date,jsonb,integer) from public;
grant execute on function collector.claude_export(date,jsonb,integer) to chat_writer;
