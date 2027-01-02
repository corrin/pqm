#!/bin/sh
# Run test_integration_health.sql in a throwaway Postgres. Needs initdb and psql. The cluster is data only and is deleted afterwards.
set -eu
cd "$(dirname "$0")"
PATH=$(ls -d /usr/lib/postgresql/*/bin 2>/dev/null | tail -1):$PATH
run=$HOME/.cache/pqm-health-test
rm -rf "$run"; mkdir -p "$run"
initdb -D "$run/data" -A trust --no-locale -E UTF8 >/dev/null
pg_ctl -w -D "$run/data" -o "-k $run -c listen_addresses=''" -l "$run/log" start >/dev/null
trap 'pg_ctl -D "$run/data" stop >/dev/null; rm -rf "$run"' EXIT
export PGHOST="$run" PGDATABASE=postgres PGOPTIONS='-c client_min_messages=warning'
# Only the columns that the status view reads.
psql -Xq -v ON_ERROR_STOP=1 <<'SQL'
create schema collector; create schema messages; create schema activity; create schema home; create schema ai_chats;
create table collector.health(source text,machine uuid,computer text,last_success timestamptz,until_at timestamptz,received_at timestamptz,error text,samples integer);
create table collector.status(computer text,source text,latest_event timestamptz);
create table collector.user_screen(source text,at timestamptz);
create table messages.sent_received(app text,at timestamptz);
create table activity.calls(at timestamptz);
create table activity.email(email_ts timestamptz,account text);
create table home.sensors(registry_id text);
create table home.history(at timestamptz);
create table ai_chats.sessions(id integer,tool text);
create table ai_chats.messages(session_id integer,at timestamptz);
create table public.exercise(source text,start_at timestamptz);
create table public.current_proposals(day date,provider text,ref text);
create table public.runs(report text);
SQL
for f in chat_reviews.sql integration_health.sql; do psql -Xq -v ON_ERROR_STOP=1 -f "$f"; done
PGOPTIONS="$PGOPTIONS -c search_path=collector,messages,home,public" psql -Xq -1 -v ON_ERROR_STOP=1 -f test_integration_health.sql
echo "integration_health.sql: ok"
