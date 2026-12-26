-- The first evidence ID anchors the highlight. Other IDs supply context only.
create or replace function public.review_day(d date, findings jsonb)
returns int language plpgsql as $$
declare
  notes jsonb;
  item jsonb;
  periods tstzmultirange := '{}';
  period tstzrange;
begin
  if findings is null or jsonb_typeof(findings)<>'array' then raise exception 'Expected array'; end if;
  with sources as materialized (select at,id,source from public.reconstruction_input(d)),
  groups as (
    select n, i, count(s.id) matched, count(distinct s.id) unique_ids,
           max(s.at) filter(where k=1) anchor, array_agg(distinct s.source order by s.source) apps
    from jsonb_array_elements(findings) with ordinality f(i,n)
    left join lateral jsonb_array_elements(i->'evidence') with ordinality ids(e,k) on true
    left join sources s on s.id=e
    group by n,i
  )
  select coalesce(jsonb_agg(i||jsonb_build_object('at',anchor,'sources',apps) order by n),'[]')
    into notes from groups where matched>0 and matched=unique_ids and matched=jsonb_array_length(i->'evidence');
  if jsonb_array_length(notes)<>jsonb_array_length(findings) then
    raise exception 'Missing, duplicate or stale evidence ID';
  end if;
  for item in select value from jsonb_array_elements(notes) loop
    if not item ? 'activity' or item - array['evidence','activity','possible_done','possible_new',
        'at','sources','confirmed_end','estimated_end','ref','automated'] <> '{}'
      or (item ? 'estimated_end' and item ?| array['confirmed_end','automated'])
      or exists (select from jsonb_each(item) t where t.key in ('activity','possible_done','possible_new')
         and (jsonb_typeof(t.value)<>'string' or length(trim(item->>t.key)) not between 1 and 240))
      or (item ? 'automated' and (item->'automated'<>'true'::jsonb or item ?| array['possible_done','possible_new','confirmed_end']))
    then raise exception 'Invalid finding'; end if;
    if item ?| array['confirmed_end','estimated_end'] then
      if item#>>'{evidence,0,0}' = 'outcome' then
        raise exception 'Assistant replies cannot anchor time spent';
      end if;
      if coalesce(item->>'estimated_end',item->>'confirmed_end') !~ '(Z|[+-][0-9]{2}:[0-9]{2})$'
        then raise exception 'Interval requires an offset'; end if;
      period := tstzrange((item->>'at')::timestamptz,coalesce(item->>'estimated_end',item->>'confirmed_end')::timestamptz,'[)');
      if isempty(period) or lower_inf(period) or upper_inf(period) or periods && period
        or upper(period) > ((d+1)::timestamp at time zone 'Pacific/Auckland')
        or not exists(select from review_context c where c.day=d and c.ref=item->>'ref'
                      and c.ref like 'purpose:%' and c.ref<>'purpose:automation')
      then raise exception 'Invalid reviewed interval'; end if;
      periods := periods + tstzmultirange(period);
    end if;
  end loop;
  insert into public.reconstruction_notes(day,items) values(d,notes)
  on conflict(day) do update set items=excluded.items,reviewed_at=clock_timestamp()
  where reconstruction_notes.items is distinct from excluded.items;
  return jsonb_array_length(notes);
end $$;
revoke all on function public.review_day(date,jsonb) from public;
