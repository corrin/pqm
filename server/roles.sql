-- The database, its roles and every grant. Run as the postgres superuser before and after copy.sh. Safe to repeat.
--   psql -Xq -v ON_ERROR_STOP=1 -d postgres -f roles.sql
--
--   pqm            owns everything and cannot log in, so a function that runs as its owner is not a superuser
--   pqm_prompts    what chatlog.py may do: add prompts and replies, and read the morning's brief
--   pqm_collector  what the collectors may do: add activity
--   pqm_gateway    PostgREST's login. Each request becomes the machine role in its token. Alone it can do nothing
--   pqm_agent      the planner and the other agents: read, add and update rows. No deleting, no change to the tables
--   pqm_backup     reads everything for pg_dump
-- machine.py adds one role per machine.
select format('create role %I', r) from unnest('{pqm,pqm_prompts,pqm_collector,pqm_gateway,pqm_agent,pqm_backup}'::text[]) r
where not exists (select from pg_roles where rolname = r) \gexec
alter role pqm_gateway login noinherit connection limit 20;
alter role pqm_agent login connection limit 10;
alter role pqm_backup login connection limit 2;
alter role pqm_gateway set statement_timeout = '15s';
alter role pqm_agent set statement_timeout = '5min';
-- A failed statement is written to the server log with the values in it. The caller gets the error anyway.
alter role pqm_gateway set log_min_messages = 'fatal';
alter role pqm_agent set log_min_messages = 'fatal';
alter role pqm_gateway set log_statement = 'none';
alter role pqm_agent set log_statement = 'none';
alter role pqm_gateway set log_min_duration_statement = -1;
alter role pqm_agent set log_min_duration_statement = -1;

select 'create database pqm owner pqm template template0 encoding ''UTF8'' locale ''C.UTF-8'''
where not exists (select from pg_database where datname = 'pqm') \gexec
revoke all on database pqm from public;
grant connect on database pqm to pqm_gateway, pqm_agent, pqm_backup;

\connect pqm
create temp view ours as select oid, nspname from pg_namespace where nspname !~ '^(pg_|information_schema)';
revoke all on schema public from public;
select format('grant usage on schema %I to pqm_agent, pqm_backup', nspname) from ours \gexec
select format('grant select, insert, update on all tables in schema %I to pqm_agent', nspname) from ours \gexec
select format('grant usage on all sequences in schema %I to pqm_agent', nspname) from ours \gexec
select format('grant select on all tables in schema %I to pqm_backup', nspname) from ours \gexec
select format('grant select on all sequences in schema %I to pqm_backup', nspname) from ours \gexec
alter default privileges for role pqm grant usage on schemas to pqm_agent, pqm_backup;
alter default privileges for role pqm grant select, insert, update on tables to pqm_agent;
alter default privileges for role pqm grant usage on sequences to pqm_agent;
alter default privileges for role pqm grant select on tables to pqm_backup;
alter default privileges for role pqm grant select on sequences to pqm_backup;
alter default privileges for role pqm revoke execute on functions from public;
alter default privileges for role pqm grant execute on functions to pqm_agent;

-- Postgres lets everyone call a new function. Only the grants below remain.
select format('revoke execute on function %s from public, pqm_prompts, pqm_collector; grant execute on function %1$s to pqm_agent', p.oid::regprocedure)
from pg_proc p join ours on ours.oid = p.pronamespace
where not exists (select from pg_depend d where d.objid = p.oid and d.deptype = 'e') \gexec
select format('grant usage on schema %I to %I; grant execute on function %s to %2$I', w.schema, w.role, p.oid::regprocedure)
from (values ('pqm_prompts', 'ai_chats', '{record,record_outcomes,job_brief}'::text[]),
             ('pqm_collector', 'collector', '{submit,register_chrome,chat_batch}'),
             ('pqm_collector', 'activity', '{ingest,label_handles,label_facebook,email_batch}')) w(role, schema, functions)
join ours on ours.nspname = w.schema
join pg_proc p on p.pronamespace = ours.oid and p.proname = any(w.functions) \gexec
-- The backup reports each success as a scan, so that a missing one shows in collector.health.
grant pqm_collector to pqm_backup;
-- PostgREST keeps a list of the functions it may call.
notify pgrst, 'reload schema';
