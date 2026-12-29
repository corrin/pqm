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

-- Account exports supply user turns. Only the reviewer can assess tasks and certify coverage.
create or replace function collector.claude_export(d date, a jsonb, issues integer)
returns integer language plpgsql security definer set search_path=pg_catalog as $$
declare
  prior public.chat_reviews;
  note text;
  stamp timestamptz;
begin
  if d is null or a is null or issues is null or issues < 0 or jsonb_array_length(a)=0
     or exists (select from jsonb_array_elements(a) t
         where not (t ?& array['message_id','source_id','sent_at'])
            or not (t ? 'body' or t ? 'withheld')
            or t ?| array['possible_done','possible_new','ref']
            or t->>'basis' not in ('conversation','excerpt'))
  then raise exception 'Invalid Claude export'; end if;
  note := 'Claude export. Project and Duet coverage unverified. Tasks pending morning review. Issues ' || issues;
  select * into prior from public.chat_reviews where day=d and provider='claude' for update;
  if found and (prior.coverage='complete' or
      (prior.items <> '[]' and prior.scope not like 'Claude export.%') or
      (prior.reviewed_at is not null and (prior.items,prior.scope) is distinct from (a,note)))
  then return null; end if;
  stamp := public.submit_chat_review(d,'claude','partial',note,a);
  return (select jsonb_array_length(items) from public.chat_reviews
          where day=d and provider='claude' and submitted_at=stamp and items=a and scope=note);
end $$;
revoke all on function collector.claude_export(date,jsonb,integer) from public;
grant execute on function collector.claude_export(date,jsonb,integer) to chat_writer;
