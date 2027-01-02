-- Invented rows for server/test.sh, written the way the collectors write them.
select ai_chats.record('desk', (select jsonb_agg(jsonb_build_object('tool','codex','session','s'||n%7,'folder','/w','at',timestamptz '2026-12-20 00:00Z'+n*interval '1 minute',
    'origin','cli','chars',n,'body','prompt '||n||' — ünïcode 好')) from generate_series(1,900) n));
select ai_chats.record_outcomes('desk', '[{"tool":"codex","session":"s1","at":"2026-12-20T00:05:00.123456Z","answer_id":"a1","origin":"stop","body":"done"}]');
select collector.submit('11111111-1111-1111-1111-111111111111','desk','chrome/Default','Chrome','screen',
    (select jsonb_agg(jsonb_build_array(n::text,timestamptz '2026-12-20 00:00Z'+n*interval '7 seconds','example.org','Example',null,n*1000,null,null,null,'title '||n,null,'["a","b"]'::jsonb)) from generate_series(1,2000) n));
select collector.submit('11111111-1111-1111-1111-111111111111','desk','chrome/Default','Chrome','scan','["2026-12-20T00:00Z","2026-12-20T05:00Z",2000,null]');
select activity.ingest('mac','messages','[{"app":"signal","message_id":"1","at":"2026-12-20T01:00Z","account_id":"me","chat_id":"c","chat":"Jo","person_id":"p","person":"Jo","from_me":false,"is_group":false,"chars":5,"body":"hello"}]');
select activity.ingest('mac','calls','[{"call_id":"1","at":"2026-12-20T02:00Z","provider":"p","call_type":1,"address":"021","person":"Jo","from_me":true,"answered":true,"seconds":12.345678901234567}]');
select activity.email_batch('[{"account":"a","id":"1","thread_id":"t","email_ts":"2026-12-20T03:00Z","from_":"Jo <jo@example.org>","to":["a@example.org","b, c"],"cc":[],"sent":false,"subject":"s","snippet":null}]');
insert into facts (kind, subject, rule) values ('mine', 'garden', 'weekly'), ('bill', 'power', 'monthly');
insert into time_log (day, minutes, node_id, source, source_ref) values ('2026-12-20', 32.5, 'task:1', 'checkin', 'x');
insert into runs (ok, report, targets) values (true, 'ok', '[{"a": 1.10}]');
insert into places (name, lat, lon) values ('home', -36.123456789012345, 174.5);
