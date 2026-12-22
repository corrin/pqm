do $test$
declare a uuid; d date := date '1900-01-01';
begin
  begin
    insert into public.morning_log(evidence_day,stage,outcome) values(d,'start','ok') returning attempt into a;
    insert into public.morning_log(attempt,evidence_day,stage,outcome,item_count)
      values(a,d,'reviews','partial',0),(a,d,'inputs','failed',null);
    if (select count(*) from public.morning_log where attempt=a) <> 3 then raise exception 'Attempt not traceable'; end if;
    begin
      insert into public.morning_log(attempt,evidence_day,stage,outcome) values(a,d,'report','ok');
      raise exception 'Accepted success without a run';
    exception when check_violation then null;
    end;
    raise exception 'Discard fixtures' using errcode='Z0001';
  exception when sqlstate 'Z0001' then null;
  end;
end $test$;
