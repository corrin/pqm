create table if not exists collector.mail_checks (
 day date primary key,
 accounts integer not null check (accounts > 0),
 checked_at timestamptz not null default now()
);

create table if not exists collector.unused_sources (
 source text primary key check (source in (
   'apple','calls','signal','whatsapp','contacts','facebook','wechat','discord',
   'codex','claude-code','claude-web','strava','foreground','chrome','home','chatgpt','gmail'))
);

-- Retiring one Chrome directory preserves its history and the checks for its peers.
create table if not exists collector.retired_profiles (
 machine uuid not null, source text not null check (source like 'chrome/%'),
 primary key(machine,source)
);

create or replace view collector.integration_status as
with bounds as (
 select (now() at time zone 'Pacific/Auckland' - interval '6 hours')::date - 1 as day
), period as (
 select day, day::timestamp at time zone 'Pacific/Auckland' a,
        (day+1)::timestamp at time zone 'Pacific/Auckland' b from bounds
), required(source,label,minutes) as (
 values ('apple','SMS / iMessage / RCS',90), ('calls','Phone',90),
 ('signal','Signal',90), ('whatsapp','WhatsApp',60), ('contacts','Contacts',90),
 ('facebook','Facebook Messenger',90), ('wechat','WeChat',60),
 ('discord','Discord export',1440), ('codex','Codex',1440),
 ('chatgpt','ChatGPT',90),
 ('claude-code','Claude Code',1440), ('claude-web','Claude Web',1500),
 ('strava','Strava',1500), ('foreground','Foreground',1440),
 ('chrome','Chrome',90), ('home','Home Assistant',90)
), current_scans as (
 select h.* from collector.health h
 where not exists (select from collector.retired_profiles r where r.machine=h.machine and r.source=h.source)
), targets as (
 select r.*,h.until_at,h.error,h.last_success,h.samples,h.computer,h.source feed
 from required r left join current_scans h on
   (case when r.source='chrome' then h.source like 'chrome/%'
         when r.source='strava' then h.source='strava-chrome'
         when r.source='chatgpt' then h.source='chatgpt-web'
         when r.source='foreground' then h.source='foreground' and exists
           (select from current_scans w where w.machine=h.machine and w.source='codex')
         else h.source=r.source end)
 where r.source <> 'home'
 union all
 select r.*,h.until_at,h.error,h.last_success,h.samples,h.computer,s.registry_id
 from required r left join home.sensors s on true left join lateral (
   select cs.* from current_scans cs where cs.source=s.registry_id order by received_at desc limit 1
 ) h on true where r.source='home'
), scans as (
 select t.source,t.label,t.until_at checked_at,
 case
  when t.error in ('ClaudePartial','ClaudeReviewRetained','ClaudeAutomationOnly') then 'partial'
  when t.error is not null then 'failed'
  when t.until_at is null or t.last_success is null then 'missing'
  when t.last_success > now()+interval '5 minutes' then 'failed'
  when t.last_success < p.b or t.last_success < now()-make_interval(mins=>t.minutes) then 'stale'
  when t.source='wechat' then 'partial'
  when t.source='foreground' and not exists (
    select from collector.status f where f.source='foreground' and f.computer=t.computer
      and f.latest_event >= t.until_at-interval '24 hours') then 'stale'
  else 'checked' end state,
 case t.error
  when 'WeChatConversationListOnly' then 'conversation list visible, message history inaccessible'
  when 'WeChatMessageIDsUnavailable' then 'visible messages lack stable IDs'
  when 'NoMessageIdentifiers' then 'visible messages lack stable IDs'
  when 'WeChatInspectionIncomplete' then 'inspection stopped before history could be verified'
  when 'WeChatMessageViewUnavailable' then 'message view inaccessible'
  when 'WeChatHistoryUnverified' then 'message view visible, history unverified'
  when 'NoMessageRows' then 'history unreadable, message count unknown'
  when 'WeChatClosed' then 'app closed'
  when 'AccessibilityRequired' then 'Accessibility permission required'
  when 'DiscordExportMissing' then 'export missing'
  when 'WhatsAppDatabaseMissing' then 'desktop database missing'
  when 'PermissionError' then 'access denied'
  when 'OperationalError' then 'database read failed'
  when 'Unread' then 'unread Messenger chats deferred'
  when 'UnmappedHistory' then 'Messenger history lacks a verified chat match'
  when 'UnverifiedSequence' then 'Messenger message order unverified'
  when 'ChatUnavailable' then 'Messenger chat unavailable'
  when 'NoLiveFeed' then 'live reader inactive'
  when 'ClaudePartial' then 'partial conversation coverage'
  when 'ClaudeAutomationOnly' then 'only automated prompts found, coverage unverified'
  when 'ClaudeReviewRetained' then 'prior review retained'
  when 'ClaudeExportPending' then 'export pending'
  when 'ClaudeSignInRequired' then 'sign-in required'
  when 'SignInRequired' then 'sign-in required'
  when 'SignIn' then 'sign-in required'
  when 'WrongAccount' then 'account mismatch'
  else case when t.error is not null then
     case when t.error ~ '^[A-Za-z][A-Za-z0-9_]{0,48}$' then 'scan failed ('||t.error||')' else 'scan failed' end
   when t.until_at is null or t.last_success is null then 'no successful check'
   when t.last_success > now()+interval '5 minutes' then 'invalid check time'
   when t.last_success < p.b or t.last_success < now()-make_interval(mins=>t.minutes) then 'check overdue'
   when t.source='wechat' then 'history unverified'
   when t.source='foreground' then 'no recent foreground samples' end
 end reason
 from targets t cross join period p
), reviews as (
 select v.source,v.label,a.attempted_at,
 case when a.attempted_at is null then 'missing'
      when a.outcome not in ('stored','replay') or r.day is null then 'failed'
      when a.coverage is distinct from 'complete' or r.coverage is distinct from 'complete'
        or exists (select from jsonb_array_elements(r.items) item
                   where item->>'basis' is distinct from 'conversation' or not (item ? 'body'))
      then 'partial' else 'checked' end,
 case when a.attempted_at is null then 'no review received'
      when a.outcome not in ('stored','replay') or r.day is null then 'latest review not stored'
      else 'partial conversation coverage' end
 from (values ('chatgpt','ChatGPT','chatgpt'),('claude-web','Claude Web','claude')) v(source,label,provider)
 cross join period p left join public.chat_reviews r on r.provider=v.provider and r.day=p.day
 left join lateral (select * from public.chat_review_attempts where provider=v.provider and day=p.day
                    order by attempted_at desc limit 1) a on true
), checks as (
 select * from scans
 union all select * from reviews
 union all
 select 'gmail','Gmail',m.checked_at,
 case when m.day is null then 'missing' when m.accounts < (select count(distinct account) from activity.email)
 then 'partial' else 'checked' end,
 case when m.day is null then 'no mailbox receipt' else 'mailboxes missing' end
 from period p left join collector.mail_checks m using(day)
), summary as (
 select source,label,min(checked_at) checked_at,
 (array_agg(state order by array_position(array['failed','missing','stale','partial','checked'],state)))[1] state,
 string_agg(distinct reason,', ' order by reason) filter(where state <> 'checked') reason
 from checks group by source,label
), counts as (
 select case when app in ('sms','imessage','rcs') then 'apple' else app end source,count(*) n
 from messages.sent_received,period where at>=a and at<b group by 1
 union all select 'calls',count(*) from activity.calls,period where at>=a and at<b
 union all select 'gmail',count(*) from activity.email,period where email_ts>=a and email_ts<b
 union all select 'strava',count(*) from public.exercise,period where source='strava' and start_at>=a and start_at<b
 union all select 'home',count(*) from home.history,period where at>=a and at<b
 union all select case when source like 'chrome/%' then 'chrome' else source end,count(*)
 from collector.user_screen,period where at>=a and at<b and (source like 'chrome/%' or source='foreground') group by 1
 union all select s.tool,count(*) from ai_chats.messages m join ai_chats.sessions s on s.id=m.session_id
 cross join period where m.at>=a and m.at<b group by 1
 union all select case r.provider when 'claude' then 'claude-web' else r.provider end,
   jsonb_array_length(r.items) - (select count(*) from public.current_proposals cp
     where cp.day=r.day and cp.provider=r.provider and cp.ref='purpose:automation')
 from public.chat_reviews r join period using(day) where r.provider in ('claude','chatgpt')
), results as (
 select p.day,s.*,case when s.source<>'contacts' then coalesce(c.n,0) end stored
 from summary s cross join period p left join counts c using(source)
 where not exists (select from collector.unused_sources u where u.source=s.source)
)
select day,source,label,checked_at,stored,
 case when state='checked' and stored=0 and source in
 ('apple','calls','gmail','strava','whatsapp','chrome','home','chatgpt','claude-web','facebook')
 then 'checked_empty' else state end status,
 coalesce(reason,case
  when source='contacts' then 'contact lookup completed'
  when source in ('codex','claude-code') then 'hook check only, prompt completeness unverified'
  when source='whatsapp' then 'desktop database checked, phone sync unverified'
  when source='discord' then 'sent-message archive only'
  when source='facebook' then 'Messenger web index checked, enrolled direct chats only'
  when stored=0 then 'check completed, no records in scope'
  else 'check completed' end) detail
from results;

create or replace view collector.integration_failures as
 select label from collector.integration_status where status not in ('checked','checked_empty');

create or replace function collector.integration_line() returns text
language sql stable as $$
 select coalesce('🔴 Collection failed — ' || string_agg(label||' ('||detail||')', ', ' order by label),
                 '🟢 All collector checks passed.')
 from collector.integration_status where status not in ('checked','checked_empty')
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
