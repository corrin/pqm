-- One line per fact about a database. compare.sh runs it on two databases and shows what differs.
-- Owners and grants are left out, because roles.sql sets those. ai_chats.install_key holds Neon's own key.
\set ON_ERROR_STOP on
begin isolation level repeatable read read only;
set local timezone = 'UTC';
set local datestyle = 'ISO';
set local intervalstyle = 'postgres';
set local extra_float_digits = 1;
set local search_path = pg_catalog;

-- The sum of row hashes does not depend on row order, and a repeated row changes it.
select format('select ''rows %I.%I '' || count(*) || '' '' || coalesce(sum(hashtextextended(t::text, 0)), 0) from %1$I.%2$I t', schemaname, tablename)
from pg_tables where schemaname !~ '^(pg_|information_schema)' and tablename <> 'install_key' order by 1 \gexec
select format('select ''sequence %I.%I '' || last_value || '' '' || is_called from %1$I.%2$I', schemaname, sequencename)
from pg_sequences where schemaname !~ '^(pg_|information_schema)' order by 1 \gexec

with ours as (select c.oid, c.relkind, format('%I.%I', nspname, relname) as name
              from pg_class c join pg_namespace n on n.oid = relnamespace
              where nspname !~ '^(pg_|information_schema)' and relname !~ '^install_key'),
facts as (
    select 'column ' || o.name || '.' || attname || ' ' || format_type(atttypid, atttypmod) || ' ' || attnotnull || attidentity::text || attgenerated::text
           || ' ' || coalesce(pg_get_expr(adbin, adrelid), '') as fact
    from ours o join pg_attribute a on attrelid = o.oid and attnum > 0 and not attisdropped
    left join pg_attrdef d on adrelid = o.oid and adnum = attnum where relkind in ('r', 'v')
    union all
    -- Postgres 18 lists each NOT NULL as a constraint too. The column lines already cover them.
    select 'constraint ' || o.name || ' ' || conname || ' ' || pg_get_constraintdef(c.oid)
    from ours o join pg_constraint c on conrelid = o.oid where contype <> 'n'
    union all
    select 'index ' || pg_get_indexdef(indexrelid) from pg_index join ours o on o.oid = indrelid
    union all
    select 'trigger ' || o.name || ' ' || pg_get_triggerdef(t.oid) from ours o join pg_trigger t on tgrelid = o.oid where not tgisinternal
    union all
    -- A restored view says the same with fewer brackets, and names each bare constant after its type.
    select 'view ' || name || ' ' || md5(regexp_replace(regexp_replace(pg_get_viewdef(oid), '(::[a-z ]+) AS \w+', '\1', 'g'), '[()\s]', '', 'g'))
    from ours where relkind in ('v', 'm')
    union all
    select 'function ' || p.oid::regprocedure || ' ' || md5(pg_get_functiondef(p.oid))
    from pg_proc p join pg_namespace n on n.oid = pronamespace
    where nspname !~ '^(pg_|information_schema)' and not exists (select from pg_depend d where d.objid = p.oid and d.deptype = 'e')
    union all
    select 'extension ' || extname from pg_extension
)
select fact from facts order by fact collate "C";
commit;
