-- Run in one transaction with temporary screen, chrome_devices and monitors tables and
-- the collector.user_screen definition bound to those tables.
do $$
declare
 monitor uuid := gen_random_uuid();
 desktop uuid := gen_random_uuid();
 t timestamptz := now();
begin
 insert into monitors values (monitor);
 insert into chrome_devices(origin,machine,source,name,os,form) values
 ('phone',null,null,'Personal','iOS','phone'),
 ('laptop',desktop,'chrome/Default','Work','Windows','computer');
 insert into screen(machine,computer,source,label,event_id,at,app_id,app) values
 (monitor,'server','foreground','sample','1',t,'app','chrome'),
 (monitor,'server','chrome/Default','browser','2',t,'chrome:1','example.org'),
 (monitor,'server','chrome/Default','browser','sync:phone:3',t,'chrome:1','example.org'),
 (monitor,'server','chrome/Default','browser','sync:laptop:4',t,'chrome:1','example.org');
 if (select count(*) from user_screen)<>2 or exists(select from user_screen where computer='server') then
   raise exception 'Unexpected monitor activity or missing remote visit';
 end if;
 insert into screen(machine,computer,source,label,event_id,at,app_id,app) values
 (desktop,'laptop','chrome/Default','browser','4',t,'chrome:25','example.org'),
 (desktop,'laptop','chrome/Default','browser','3',t,'chrome:25','example.org'),
 (desktop,'laptop','chrome/Default','browser','3',t+interval '1 microsecond','chrome:25','example.org');
 if (select count(*) from user_screen)<>4 or exists(select from user_screen where event_id='sync:laptop:4')
    or not exists(select from user_screen where event_id='sync:phone:3' and computer like 'Personal%iOS%phone') then
   raise exception 'Direct and synced visits did not reconcile';
 end if;
end $$;
