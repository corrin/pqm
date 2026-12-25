create table public.review_context (
    day date not null,
    ref text not null,
    parent_ref text,
    label text not null,
    primary key(day,ref)
);

-- Publish compact context once per NZ day. The catalog contains reviewed IDs only.
create table public.review_catalog (
    ref text primary key,
    parent_ref text,
    label text not null
);

insert into public.review_catalog(ref,label) values
    ('purpose:cooking','Preparing food'),
    ('purpose:calls','Phone conversations'),
    ('purpose:leisure','Games and leisure browsing'),
    ('purpose:admin','Personal administration');

create function public.review_options(d date) returns jsonb language plpgsql as $$
declare opts jsonb;
begin
  perform pg_advisory_xact_lock(76121,d-date '2000-01-01');
  if not exists(select from public.review_context where day=d) then
    insert into public.review_context(day,ref,parent_ref,label)
    select d,ref,parent_ref,label from public.review_catalog;
  end if;
  select jsonb_agg(jsonb_build_array(ref,label,parent_ref) order by ref)
    into opts from public.review_context where day=d;
  if opts is null then raise exception 'No reviewed purpose catalog'; end if;
  return opts;
end $$;

revoke all on function public.review_options(date) from public;

create table public.review_proposals (
    day date not null,
    provider text not null,
    revision timestamptz not null,
    position integer not null check(position > 0),
    ref text,
    primary key(day,provider,revision,position),
    foreign key(day,ref) references public.review_context(day,ref),
    foreign key(day,provider) references public.chat_reviews(day,provider)
);

create view public.current_proposals as
select p.*, r.items->(p.position-1)->>'source_id' as source_id
from public.review_proposals p join public.chat_reviews r using(day,provider)
where r.submitted_at=p.revision and p.position<=jsonb_array_length(r.items);
