-- Run against a disposable database with outcomes.sql and source_words.sql installed.
begin;
set local role chat_writer;
select ai_chats.record_outcomes('test', '[
 {"tool":"codex","session":"example","answer_id":"one","at":"2026-12-23T11:00Z","origin":"stop","body":"Tests passed"},
 {"tool":"codex","session":"example","answer_id":"one","at":"2026-12-23T11:00Z","origin":"log","body":"Tests passed"},
 {"tool":"claude-code","session":"example","answer_id":"two","at":"2026-12-23T11:01Z","origin":"stop","withheld":"possible_credential"}
]');
do $$
begin
    perform 1 from ai_chats.outcomes;
    raise exception 'Writer can read outcomes';
exception when insufficient_privilege then null;
end $$;
reset role;
do $$
begin
    if (select count(*) from public.reconstruction_input('2026-12-24')
        where id->>0='outcome' and detail->>'computer'='test' and detail->>'role'='assistant') <> 2
       or exists (select from public.reconstruction_input('2026-12-23')
                  where id->>0='outcome' and detail->>'computer'='test')
       or exists (select from ai_chats.messages) then
        raise exception 'Outcome identity, Auckland day or prompt isolation failed';
    end if;
end $$;
rollback;
