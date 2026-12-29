-- Run against temporary tables with integration_health.sql installed in pg_temp.
insert into health
select source, 1, null, now(), now(), now()
from unnest(array['apple','calls','signal','whatsapp','contacts','facebook','wechat',
 'discord','strava','codex','claude-code','claude-web','chrome/Default','sensor']) source;
insert into status values (1,'foreground',null,now(),now());
insert into sensors values ('sensor');
insert into mail_checks(day,accounts) values ((now() at time zone 'Pacific/Auckland' - interval '6 hours')::date-1,1);
insert into chat_reviews select day, provider, 'complete', '[]'::jsonb
from mail_checks cross join unnest(array['claude','chatgpt']) provider;
insert into chat_review_attempts select day,provider,coverage,now(),'stored' from chat_reviews;
insert into runs values ('Plan');

do $$
begin
 if (select report from runs) is distinct from E'🟢 All collectors successful.\nPlan' then
   raise exception 'Expected green, got %', pg_temp.integration_line();
 end if;
 update chat_review_attempts set outcome='retained' where provider='chatgpt';
 if pg_temp.integration_line() <> '🔴 Collection failed — ChatGPT' then
   raise exception 'Latest review was rejected';
 end if;
 update chat_review_attempts set outcome='replay' where provider='chatgpt';
 update health set error='SessionExpiredError' where source='strava';
 if pg_temp.integration_line() <> '🔴 Collection failed — Strava' then
   raise exception 'Missing Strava failure';
 end if;
 insert into health values ('strava-chrome',1,null,now(),now(),now());
 if pg_temp.integration_line() <> '🟢 All collectors successful.' then
   raise exception 'Missing verified extension sync';
 end if;
 update health set error='Offline' where source in ('facebook','chrome/Default');
 update health set last_success=now()-interval '2 hours' where source='calls';
 delete from health where source='apple';
 update chat_reviews set coverage='partial',items='[{"basis":"excerpt"}]' where provider='chatgpt';
 delete from mail_checks;
 if pg_temp.integration_line() <> '🔴 Collection failed — ChatGPT, Chrome, Facebook Messenger, Gmail, Phone, SMS / iMessage / RCS' then
   raise exception 'Unexpected failures %', pg_temp.integration_line();
 end if;
 insert into unused_sources(source) values ('apple'),('calls');
 if pg_temp.integration_line() <> '🔴 Collection failed — ChatGPT, Chrome, Facebook Messenger, Gmail' then
   raise exception 'Expected only enrolled failures %', pg_temp.integration_line();
 end if;
 delete from unused_sources where source='apple';
 if not exists(select from integration_failures where label='SMS / iMessage / RCS') then
   raise exception 'Re-enrolled source missing';
 end if;
end $$;
