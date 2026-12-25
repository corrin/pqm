-- The test uses only synthetic intervals in the session running this transaction.
begin;
create temporary table trial_claims (
  source text, evidence_id text, ref text, started timestamptz, finished timestamptz, foreground boolean
) on commit drop;
insert into trial_claims values
 ('codex','1','pqm','2026-12-22 10:00+13','2026-12-22 11:00+13',false),
 ('claude','2','pqm','2026-12-22 10:30+13','2026-12-22 11:00+13',true),
 ('claude','3','pqm','2026-12-22 11:00+13','2026-12-22 11:30+13',true),
 ('codex','4','pqm','2026-12-22 12:00+13','2026-12-22 13:00+13',false),
 ('claude','5','writing','2026-12-22 12:30+13','2026-12-22 13:00+13',true),
 ('codex','6','pqm','2026-12-22 14:00+13','2026-12-22 15:00+13',false),
 ('claude-code','7','other','2026-12-22 14:00+13','2026-12-22 15:00+13',false);

do $test$
declare body text; result record;
begin
  select prosrc into strict body from pg_proc where oid='public.reconciled_review(date)'::regprocedure;
  if position('public.review_intervals(d)' in body)=0 then raise exception 'Missing input binding'; end if;
  execute 'with result(a,b,ref,decision,refs,sources,evidence) as (' ||
    replace(body,'public.review_intervals(d)','pg_temp.trial_claims') ||
    ') select sum(b-a) total, sum(b-a) filter(where decision=''shared'') shared,
        sum(b-a) filter(where decision=''unresolved'' and ref is null) unresolved,
        sum(b-a) filter(where ref=''writing'' and decision=''foreground'') writing,
        sum(b-a) filter(where ref=''pqm'') pqm from result' into result;
  if result.total is distinct from interval '210 minutes' or result.pqm is distinct from interval '120 minutes'
      or result.shared is distinct from interval '30 minutes' or result.writing is distinct from interval '30 minutes'
      or result.unresolved is distinct from interval '60 minutes' then raise exception 'Wrong allocation %',result; end if;
end $test$;
rollback;
