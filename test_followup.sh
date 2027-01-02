#!/bin/sh
# Run test_followup.sql, then test_chatlog.py, in a throwaway Postgres. Needs initdb and psql. The cluster is data only and is deleted afterwards.
set -eu
cd "$(dirname "$0")"
PATH=$(ls -d /usr/lib/postgresql/*/bin 2>/dev/null | tail -1):$PATH
run=$HOME/.cache/pqm-followup-test
rm -rf "$run"; mkdir -p "$run"
initdb -D "$run/data" -A trust --no-locale -E UTF8 >/dev/null
pg_ctl -w -D "$run/data" -o "-k $run -c listen_addresses=''" -l "$run/log" start >/dev/null
trap 'pg_ctl -D "$run/data" stop >/dev/null; rm -rf "$run"' EXIT
export PGHOST="$run" PGDATABASE=postgres PGOPTIONS='-c client_min_messages=warning'
sed "s/{{neon_host}}/'ep-test.example.neon.tech'/" chatlog.sql | psql -Xq -v ON_ERROR_STOP=1
for f in outcomes.sql chat_reviews.sql followup.sql test_followup.sql; do psql -Xq -v ON_ERROR_STOP=1 -f "$f"; done
echo "followup.sql: ok"
CHATLOG_TEST_DB=postgres "${PYTHON:-python3}" -m unittest test_chatlog
