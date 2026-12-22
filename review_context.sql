-- This trial reads existing provider summaries. No task or calendar writes.
create table public.review_context (
    day date not null,
    ref text not null,
    parent_ref text,
    label text not null,
    primary key(day,ref)
);

create function public.review_packet(d date, provider_name text)
returns jsonb language sql stable as $$
select jsonb_build_object(
    'context', (select jsonb_agg(jsonb_build_array(ref,label,parent_ref) order by ref)
                from public.review_context where day=d),
    'revision', submitted_at::text,
    'topics', (select jsonb_agg(jsonb_build_array(n,item->>'topic') order by n)
               from jsonb_array_elements(items) with ordinality t(item,n))
)
from public.chat_reviews where day=d and provider=provider_name
$$;

revoke all on function public.review_packet(date,text) from public;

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
