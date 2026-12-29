create table if not exists collector.mail_checks (
 day date primary key,
 accounts integer not null check (accounts > 0),
 checked_at timestamptz not null default now()
);

-- Enrolment spans hosts. A missing heartbeat cannot distinguish an outage from an unused source.
create table if not exists collector.unused_sources (
 source text primary key check (source in (
   'apple','calls','signal','whatsapp','contacts','facebook','wechat','discord',
   'codex','claude-code','claude-web','strava','foreground','chrome','home','chatgpt','gmail'))
);

create or replace view collector.integration_failures as
with bounds as (
 select (now() at time zone 'Pacific/Auckland' - interval '6 hours')::date - 1 as day
), required(source,label,minutes) as (
 values ('apple','SMS / iMessage / RCS',90), ('calls','Phone',90),
 ('signal','Signal',90), ('whatsapp','WhatsApp',60), ('contacts','Contacts',90),
 ('facebook','Facebook Messenger',15), ('wechat','WeChat',60),
 ('discord','Discord export',1440),
 ('codex','Codex',1440), ('claude-code','Claude Code',1440),
 ('claude-web','Claude Web',1500)
), checks(source,label,ok) as (
 select r.source, r.label, h.error is null and h.last_success between
   now() - make_interval(mins => r.minutes) and now() + interval '5 minutes'
   and (h.last_success at time zone 'Pacific/Auckland')::date > b.day as ok
 from required r cross join bounds b left join collector.health h using(source)
 union all
 select 'strava','Strava', exists (
   select from collector.health h cross join bounds b
   where h.source in ('strava','strava-chrome') and h.error is null
     and (h.last_success at time zone 'Pacific/Auckland')::date > b.day
     and h.last_success <= now() + interval '5 minutes'
 )
 union all
 select 'foreground','Foreground', f.error is null and f.latest_event >= w.until_at - interval '24 hours'
    and f.last_success between
    now() - interval '24 hours' and now() + interval '5 minutes'
 from collector.health w left join collector.status f on f.machine=w.machine and f.source='foreground'
 where w.source='codex'
 union all
 select 'chrome','Chrome', bool_and(error is null and coalesce(last_success between
    now() - interval '90 minutes' and now() + interval '5 minutes',false))
 from collector.health where source like 'chrome/%'
 union all
 select 'home','Home Assistant', bool_and(h.error is null and coalesce(h.last_success between
    now() - interval '90 minutes' and now() + interval '5 minutes',false))
 from home.sensors s left join lateral (
   select error,last_success from collector.health where source=s.registry_id
   order by received_at desc limit 1
 ) h on true
 union all
 select case when p.provider='claude' then 'claude-web' else p.provider end,
    p.label, a.coverage='complete' and a.outcome in ('stored','replay') and r.coverage='complete'
    and not exists (select from jsonb_array_elements(r.items) item
                    where item->>'basis' is distinct from 'conversation' or not (item ? 'body'))
 from (values ('chatgpt','ChatGPT'),('claude','Claude Web')) p(provider,label)
 cross join bounds b left join public.chat_reviews r on r.provider=p.provider and r.day=b.day
 left join lateral (
   select coverage,outcome from public.chat_review_attempts where provider=p.provider and day=b.day
   order by attempted_at desc limit 1
 ) a on true
 union all
 select 'gmail','Gmail', m.accounts >= (select count(distinct account) from activity.email)
 from bounds b left join collector.mail_checks m using(day)
)
select distinct label from checks where ok is not true
 and not exists (select from collector.unused_sources u where u.source=checks.source);

create or replace function collector.integration_line() returns text
language sql stable as $$
 select coalesce('🔴 Collection failed — ' || string_agg(label, ', ' order by label), '🟢 All collectors successful.')
 from collector.integration_failures
$$;

create or replace function collector.stamp_report() returns trigger
language plpgsql as $$
declare line text;
begin
 begin
   line := collector.integration_line();
 exception when others then
   line := '🔴 PQM · Integration check failed';
 end;
 new.report := line || E'\n' || new.report;
 return new;
end $$;

create or replace trigger pqm_integration_status before insert on public.runs
for each row execute function collector.stamp_report();
