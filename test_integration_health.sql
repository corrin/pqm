-- Run in one transaction against temporary tables from the health check harness.
insert into health(source,machine,computer,last_success,until_at,received_at)
select source,'00000000-0000-0000-0000-000000000001','host',now(),now(),now()
from unnest(array['apple','calls','signal','whatsapp','contacts','facebook',
 'discord','strava-chrome','codex','claude-code','claude-web','chatgpt-web','chrome/Default','sensor','foreground']) source;
insert into status(computer,source,latest_event) values ('host','foreground',now());
insert into sensors(registry_id) values ('sensor');
insert into mail_checks(day,accounts) values ((now() at time zone 'Pacific/Auckland' - interval '6 hours')::date-1,1);
insert into chat_reviews(day,provider,coverage,items)
select day,provider,'complete','[]'::jsonb from mail_checks cross join unnest(array['claude','chatgpt']) provider;
insert into chat_review_attempts(day,provider,coverage,attempted_at,outcome)
select day,provider,coverage,now(),'stored' from chat_reviews;

do $$
begin
 if not exists(select from integration_status where source='wechat' and status='missing') then
   raise exception 'Missing check must not pass';
 end if;
 insert into health(source,error,until_at,last_success) values ('wechat','WeChatConversationListOnly',now(),now());
 if not exists(select from integration_status where source='wechat' and status='failed' and stored=0
    and detail like '%history inaccessible%') then raise exception 'Unreadable WeChat history'; end if;
 if not exists(select from integration_status where source='calls' and status='checked_empty' and stored=0) then
   raise exception 'Quiet day';
 end if;
 insert into unused_sources(source) values ('wechat');
 if exists(select from integration_failures) then raise exception 'Expected green, got %',pg_temp.integration_line(); end if;
 insert into runs(report) values ('Plan');
 if (select report from runs) is distinct from E'🟢 All collector checks passed.\nPlan' then
   raise exception 'Morning stamp failed';
 end if;
 update chat_review_attempts set outcome='retained' where provider='chatgpt';
 if not exists(select from integration_status where source='chatgpt' and status='failed') then
   raise exception 'Latest review was rejected';
 end if;
 update chat_review_attempts set outcome='replay' where provider='chatgpt';
 update health set error='SessionExpiredError' where source='strava-chrome';
 if pg_temp.integration_line() not like '%Strava%SessionExpiredError%' then raise exception 'Strava error'; end if;
 update health set error=null where source='strava-chrome';
 update health set error='Offline' where source in ('facebook','chrome/Default');
 update health set last_success=now()-interval '2 hours' where source='calls';
 update chat_reviews set coverage='partial',items='[{"basis":"excerpt"}]' where provider='chatgpt';
 insert into sent_received(app,at) select 'facebook',day::timestamp at time zone 'Pacific/Auckland' from mail_checks;
 delete from health where source='apple';
 delete from mail_checks;
 if not exists(select from integration_status where source='facebook' and status='failed' and stored=1)
    or not exists(select from integration_status where source='chatgpt' and status='partial' and stored=1)
    or not exists(select from integration_status where source='calls' and status='stale')
    or not exists(select from integration_status where source='gmail' and status='missing')
    or (select count(*) from integration_failures)<>6 then
   raise exception 'Unexpected failures %',pg_temp.integration_line();
 end if;
end $$;
