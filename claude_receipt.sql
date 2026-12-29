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
