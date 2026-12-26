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
declare report jsonb; evidence jsonb;
begin
    if (select count(*) from public.reconstruction_input('2026-12-24')
        where id->>0='outcome' and detail->>'computer'='test' and detail->>'role'='assistant') <> 2
       or exists (select from public.reconstruction_input('2026-12-23')
                  where id->>0='outcome' and detail->>'computer'='test')
       or exists (select from ai_chats.messages) then
        raise exception 'Outcome identity, Auckland day or prompt isolation failed';
    end if;
    select jsonb_build_array(id) into evidence from public.reconstruction_input('2026-12-24')
      where detail->>'body'='Tests passed' and id->>0='outcome';
    perform public.review_day('2026-12-24',jsonb_build_array(jsonb_build_object(
      'activity','Check tests','possible_done','Tests passed','evidence',evidence)));
    report := public.review_output('2026-12-24');
    if report->>'missing_ids'<>'0' or report->>'missing_from_report'<>'0'
       or report->>'assistant_outcomes'<>'2' then raise exception 'Invalid outcome coverage'; end if;
    begin
      perform public.review_day('2026-12-24',jsonb_build_array(jsonb_build_object(
        'activity','Check tests','evidence',evidence,'estimated_end','2026-12-23T11:05:00Z')));
      raise exception 'Assistant time accepted';
    exception when raise_exception then
      if sqlerrm <> 'Assistant replies cannot anchor time spent' then raise; end if;
    end;
end $$;
rollback;
