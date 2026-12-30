create table public.chat_reviews (
  day date not null,
  provider text not null check (provider in ('chatgpt','claude')),
  coverage text not null check (coverage in ('complete','partial','unavailable')),
  scope text not null check (length(trim(scope)) between 1 and 400),
  items jsonb not null check (jsonb_typeof(items)='array'),
  submitted_at timestamptz not null default clock_timestamp(),
  reviewed_at timestamptz,
  primary key(day,provider),
  check (coverage <> 'unavailable' or items='[]')
);

create table public.chat_review_attempts (
  attempted_at timestamptz not null default clock_timestamp(),
  day date not null,
  provider text not null,
  coverage text not null,
  item_count integer not null,
  outcome text not null check (outcome in ('stored','replay','retained')),
  foreign key (day,provider) references public.chat_reviews(day,provider)
);

create or replace function public.validate_chat_items(d date, a jsonb) returns void
language plpgsql set search_path=pg_catalog as $$
declare item jsonb;
begin
  for item in select value from jsonb_array_elements(a) loop
    if jsonb_typeof(item) <> 'object'
       or item - array['topic','basis','source_id','possible_done','possible_new','ref','sent_at','message_id','body','withheld','project_id','reply_id','reply_at','reply_body'] <> '{}'
       or (item ? 'project_id' and (not item ? 'source_id' or item->>'project_id' !~ '^[A-Za-z0-9_-]{1,128}$'))
       or (item ?| array['reply_id','reply_at','reply_body'] and (
           not item ?& array['sent_at','body','message_id','reply_id','reply_at','reply_body']
           or item->>'reply_id' !~ '^[A-Za-z0-9_-]{1,128}$'
           or item->>'reply_id'=item->>'message_id'
           or item->>'reply_at' !~ '^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)$'
           or (item->>'reply_at')::timestamptz < (item->>'sent_at')::timestamptz))
       or (item ? 'withheld' and (item->>'withheld'<>'possible_credential' or item ? 'body'))
       or (item ? 'body' and item->>'basis'='title')
       or (item ? 'message_id' and (not item ? 'source_id' or item->>'message_id' !~ '^[A-Za-z0-9_-]{1,128}$'))
       or (item ? 'sent_at' and (not item ? 'source_id' or item->>'basis'='title'
           or item->>'sent_at' !~ '^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)$'
           or ((item->>'sent_at')::timestamptz at time zone 'Pacific/Auckland')::date <> d))
       or not (item ?& array['topic','basis'])
       or item->>'basis' not in ('title','excerpt','conversation')
       or exists (select from jsonb_each(item) f where jsonb_typeof(f.value)<>'string'
                  or length(trim(item->>f.key)) not between 1 and (case when f.key='body' then 1000000 when f.key='reply_body' then 32000 else 240 end))
       or (item ? 'source_id' and (item->>'source_id') !~ '^[A-Za-z0-9_-]{1,128}$')
    then raise exception 'Invalid review item'; end if;
  end loop;
  if exists (select from jsonb_array_elements(a) i where i ? 'message_id'
             group by i->>'source_id', i->>'message_id' having count(*)>1)
  then raise exception 'Duplicate message ID'; end if;
end $$;

create or replace function public.submit_chat_review(d date, p text, c text, s text, a jsonb)
returns timestamptz language plpgsql as $$
declare receipt timestamptz; disposition text := 'stored'; attempt_time timestamptz;
begin
  perform public.validate_chat_items(d,a);
  insert into public.chat_reviews as r(day,provider,coverage,scope,items)
    values(d,p,c,s,a)
    on conflict(day,provider) do update
    set coverage=c,scope=s,items=a,submitted_at=clock_timestamp(),reviewed_at=null
    where (r.coverage,r.scope,r.items) is distinct from (c,s,a)
      and (c <> 'unavailable' or r.coverage='unavailable')
      and (a <> '[]' or r.items='[]')
      and not exists (
        select 1 from jsonb_array_elements(r.items) old_turn
        where old_turn ? 'body' and not exists (
          select 1 from jsonb_array_elements(a) new_turn
          where (old_turn->>'source_id',old_turn->>'message_id',old_turn->>'body')
            is not distinct from (new_turn->>'source_id',new_turn->>'message_id',new_turn->>'body')
            and (not old_turn ? 'reply_body' or new_turn @> jsonb_build_object(
                 'reply_body',old_turn->>'reply_body','reply_id',old_turn->>'reply_id','reply_at',old_turn->>'reply_at'))))
    returning submitted_at into receipt;
  if receipt is not null then
    insert into public.review_proposals(day,provider,revision,position,ref)
    select d,p,receipt,n,item_value->>'ref'
    from jsonb_array_elements(a) with ordinality i(item_value,n);
  end if;
  if receipt is null then
    select submitted_at into receipt from public.chat_reviews
      where day=d and provider=p and coverage=c and scope=s and items=a;
    disposition := case when found then 'replay' else 'retained' end;
  end if;
  insert into public.chat_review_attempts(day,provider,coverage,item_count,outcome)
    values(d,p,c,jsonb_array_length(a),disposition) returning attempted_at into attempt_time;
  if disposition='retained' then return attempt_time; end if;
  return receipt;
end $$;
revoke all on function public.submit_chat_review(date,text,text,text,jsonb) from public;
