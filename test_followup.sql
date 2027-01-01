-- Run against a disposable database with chatlog.sql, outcomes.sql, chat_reviews.sql and followup.sql installed.
begin;
insert into ai_chats.sessions (tool, session, computer, folder) overriding system value values
 ('claude-code', 'pump-1', 'desk', 'C:\home'), ('claude-code', 'pump-1', 'desk', 'C:\other'),
 ('codex', 'pump-2', 'desk', 'C:\home'), ('claude-code', 'hook', 'desk', 'C:\home'), ('codex', 'cut', 'desk', 'C:\home');
insert into ai_chats.messages (session_id, at, origin, chars, body)
select s.id, x.at::timestamptz, x.origin, 1, x.body from (values
 ('pump-1', 'C:\home', '2026-12-20T00:00Z', 'cli', 'update the pump'), ('pump-1', 'C:\other', '2026-12-20T00:04Z', 'cli', 'and?'),
 ('pump-1', 'C:\home', '2026-12-20T00:11Z', 'cli:task-notification', 'task ended'),
 ('pump-1', 'C:\home', '2026-12-20T00:12Z', 'cli', '<agent-message from="x">Yes, go ahead</agent-message>'),
 ('pump-2', 'C:\home', '2026-12-20T02:00Z', 'vscode', 'is the pump updated?'), ('hook', 'C:\home', '2026-12-20T01:00Z', 'sdk-cli', 'review a diff'),
 ('cut', 'C:\home', '2026-12-20T03:00Z', 'vscode', 'stopped halfway')) x(session, folder, at, origin, body)
join ai_chats.sessions s on s.session = x.session and s.folder = x.folder;
insert into ai_chats.outcomes (computer, tool, session, answer_id, at, origin, body) values
 ('desk', 'claude-code', 'pump-1', 'a', '2026-12-20T00:05Z', 'stop', 'Install version 9. Shall I?'),
 ('desk', 'codex', 'pump-2', 'b', '2026-12-20T02:05Z', 'stop', 'Version 9 is for the new model. Yours needs 4. I emailed the maker.'),
 ('desk', 'claude-code', 'hook', 'c', '2026-12-20T01:01Z', 'stop', 'Looks fine');
insert into public.chat_reviews (day, provider, coverage, scope, items) values
 ('2026-12-20', 'chatgpt', 'partial', 'test', '[{"topic":"oven","basis":"conversation","source_id":"oven","message_id":"m","sent_at":"2026-12-20T01:00:00Z","body":"which oven?","reply_id":"r","reply_at":"2026-12-20T01:01:00Z","reply_body":"Next, measure the gap."}]'),
 ('2026-12-20', 'claude', 'unavailable', 'test', '[]');

do $$
declare r integer; r2 integer; got jsonb; doc jsonb; job integer;
begin
    r := followup.begin('2026-12-20T00:00+13', '2026-12-20T12:00Z');
    if (select string_agg(chat, ',' order by chat) from followup.reading where run_id = r) <> 'cut,oven,pump-1,pump-2' then
        raise exception 'Wrong chats to read'; end if;
    if (select distinct started from followup.turns where chat = 'pump-1') <> 'C:\home' then raise exception 'Wrong folder to reopen'; end if;
    if exists (select from followup.turns where role = 'user' and body like '%go ahead%') then raise exception 'An agent spoke for him'; end if;
    got := followup.unread('2026-12-20T00:00+13', '2026-12-20T12:00Z');
    if got <> '["Claude web: nothing collected for 20 Dec", "Codex: no saved reply at the end of \"stopped halfway\""]' then
        raise exception 'Unread chats misreported: %', got; end if;

    doc := '{"chats": [{"tool":"claude-code","chat":"pump-1","finding":"pump"},{"tool":"codex","chat":"pump-2","finding":"pump"},
        {"tool":"chatgpt","chat":"oven","finding":"oven"}], "jobs": [
        {"title":"Update the pump","state":"waiting","remaining":"Needs version 4","say":"The maker replied",
         "chats":[{"tool":"claude-code","chat":"pump-1"},{"tool":"codex","chat":"pump-2"}],"reopen":{"tool":"codex","chat":"pump-2"},
         "waiting_on":"The maker","watch":"mail from the maker","evidence":"codex reply","evidence_at":"2026-12-20T02:05:00Z","touched_at":"2026-12-20T02:00:00Z"},
        {"title":"Choose an oven","state":"open","remaining":"Measure the gap","say":"The gap is ...","chats":[{"tool":"chatgpt","chat":"oven"}],
         "reopen":{"tool":"chatgpt","chat":"oven"},"evidence":"reply","evidence_at":"2026-12-20T01:01:00Z","touched_at":"2026-12-20T01:00:00Z"}]}';
    begin perform followup.save(r, doc); raise exception 'A skipped chat was accepted';
    exception when raise_exception then if sqlerrm <> 'No finding for: codex cut' then raise; end if; end;
    doc := jsonb_insert(doc, '{chats,0}', '{"tool":"codex","chat":"cut","finding":"reply missing"}');
    got := followup.save(r, doc);
    if (got->>'open_before', got->>'open_after') <> ('0', '2') then raise exception 'Wrong counts: %', got; end if;
    select id into job from followup.jobs where title = 'Update the pump';
    if (select count(*) from followup.job_chats where job_id = job) <> 2 then raise exception 'The job lost a chat'; end if;
    if (select array_agg(title) from followup.due()) <> array['Choose an oven'] then raise exception 'A waiting job was shown'; end if;

    -- Seen chats are not read twice, and a late reply brings one back.
    insert into ai_chats.outcomes (computer, tool, session, answer_id, at, origin, body)
    values ('desk', 'codex', 'cut', 'late', '2026-12-20T03:01Z', 'log', 'Done');
    r2 := followup.begin('2026-12-20T00:00+13', '2026-12-20T13:00Z');
    if (select string_agg(chat, ',') from followup.reading where run_id = r2) <> 'cut' then raise exception 'Wrong chats the second time'; end if;
    begin perform followup.save(r2, '{"chats":[{"tool":"codex","chat":"cut","finding":"done"}],"jobs":[]}'); raise exception 'Unfinished jobs were forgotten';
    exception when raise_exception then if sqlerrm not like 'Unfinished jobs not rechecked:%' then raise; end if; end;
    doc := jsonb_build_object('chats', '[{"tool":"codex","chat":"cut","finding":"done"}]'::jsonb, 'jobs', (select jsonb_agg(
        x || jsonb_build_object('id', (select id from followup.jobs j where j.title = x->>'title'))) from jsonb_array_elements(doc->'jobs') x));
    begin perform followup.save(r2, jsonb_set(doc, '{jobs,0,evidence_at}', '"2026-12-20T00:05:00Z"')); raise exception 'Older evidence won';
    exception when raise_exception then if sqlerrm not like '%is newer' then raise; end if; end;
    begin perform followup.save(r2, jsonb_set(doc, '{jobs,0,touched_at}', '"2026-12-20T02:05:00Z"')); raise exception 'A reply passed as his message';
    exception when raise_exception then if sqlerrm not like 'touched_at%' then raise; end if; end;
    got := followup.save(r2, jsonb_set(doc, '{jobs,1,state}', '"done"'));
    if got->>'open_after' <> '1' then raise exception 'Nothing closed: %', got; end if;
end $$;

-- What he sees: three at most, once a day, and an ignored job without a deadline never again.
do $$
declare got jsonb; ids integer[];
begin
    insert into followup.jobs (title, state, remaining, say, tool, chat, rank, deadline, evidence, evidence_at, touched_at)
    select 'job ' || n, 'open', 'x', 'y', 'codex', 'cut', n, case when n = 1 then current_date + 5 end, 'e', now() - interval '1 day', now() - interval '1 day'
    from generate_series(1, 5) n;
    set local role chat_writer;
    got := ai_chats.job_brief('desk');
    if got->>'status' <> 'jobs' or jsonb_array_length(got->'jobs') <> 3 or got->'jobs'->0->>'title' <> 'job 1'
       or got->'jobs'->1->>'title' <> 'job 5' then raise exception 'Wrong brief: %', got; end if;
    if ai_chats.job_brief('laptop')->>'status' <> 'shown' then raise exception 'Shown twice in a day'; end if;
    begin perform 1 from followup.jobs; raise exception 'The writer can read jobs';
    exception when insufficient_privilege then null; end;
    reset role;
    if (select array_agg(title order by title) from followup.due()) <> array['job 2', 'job 3'] then raise exception 'Nagged'; end if;
    if not exists (select from followup.due(now() + interval '3 days') where title = 'job 1') then raise exception 'A deadline was dropped'; end if;
    update followup.jobs set touched_at = clock_timestamp() where title = 'job 5';
    if not exists (select from followup.due() where title = 'job 5') then raise exception 'A job he picked up again stayed hidden'; end if;
end $$;
rollback;
