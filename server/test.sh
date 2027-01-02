#!/bin/sh
# Rehearse the move in throwaway Postgres clusters, then attack the result. Nothing outside ~/.cache/pqm-server-test is touched.
#   sh server/test.sh [SOURCE_VERSION] [SERVER_VERSION]
# Needs Postgres, openssl, and in .venv: server-tools/postgrest, server-tools/nginx and a Python with fastmcp and psycopg.
set -eu
cd "$(dirname "$0")/.."
here=$(pwd)
from=/usr/lib/postgresql/${1:-18}/bin
to=/usr/lib/postgresql/${2:-18}/bin
tools=$here/.venv/server-tools
python=$here/.venv/server/bin/python
run=$HOME/.cache/pqm-server-test
rm -rf "$run"; mkdir -p "$run/source" "$run/target" "$run/backups" "$run/nginx/logs"
pids=
stop() {
    for pid in $pids; do kill "$pid" 2>/dev/null || true; done
    for side in source target; do "$to/pg_ctl" -m immediate -D "$run/$side/data" stop >/dev/null 2>&1 || "$from/pg_ctl" -m immediate -D "$run/$side/data" stop >/dev/null 2>&1 || true; done
}
trap stop EXIT
start() {  # BIN SIDE PORT
    "$1/initdb" -D "$run/$2/data" -U postgres -A trust --no-locale -E UTF8 >/dev/null
    "$1/pg_ctl" -w -D "$run/$2/data" -o "-k $run -p $3 -c listen_addresses=''" -l "$run/$2/log" start >/dev/null
}
start "$from" source 5433
start "$to" target 5432
export PGHOST="$run" PGUSER=postgres PGOPTIONS='-c client_min_messages=warning'
PATH=$to:$PATH

echo "== source: the repo's schema with synthetic rows"
PGPORT=5433 psql -Xq -d postgres -c "create database neondb"
for f in chatlog outcomes schema ids activity chat_reviews review_context purpose collector reconcile events source_words \
         review_day live review_output chat_sync followup morning_log integration_health; do
    sed "s/{{neon_host}}/'ep-test.example.neon.tech'/; s/{{\([a-z_]*\)}}/'example-\1'/g" "$f.sql" |
        PGPORT=5433 psql -Xq -v ON_ERROR_STOP=1 -o /dev/null -d neondb || { echo "failed: $f.sql"; exit 1; }
done
PGPORT=5433 psql -Xq -v ON_ERROR_STOP=1 -o /dev/null -d neondb -f server/test_rows.sql

echo "== the move"
psql -Xq -v ON_ERROR_STOP=1 -o /dev/null -d postgres -f server/roles.sql
# Another tenant, set up closed to other logins.
psql -Xq -d postgres -c "create role tenant login" -c "create database tenant owner tenant" -c "revoke all on database tenant from public"
neon="host=$run port=5433 dbname=neondb user=postgres"
sh server/copy.sh "$neon"
if sh server/copy.sh "$neon" 2>/dev/null; then echo "a second copy must be refused"; exit 1; fi
psql -Xqd pqm -c "begin; update facts set rule = rule || '.' where id = 1" -c "commit"
if sh server/compare.sh "$neon" dbname=pqm >/dev/null 2>&1; then echo "compare.sh missed a changed row"; exit 1; fi
psql -Xqd pqm -c "update facts set rule = rtrim(rule, '.') where id = 1"
sh server/compare.sh "$neon" dbname=pqm
[ "$(psql -XAtd pqm -c "select pg_get_userbyid(datdba) || (select count(*) from pg_class c join pg_namespace n on n.oid = relnamespace
    where nspname !~ '^(pg_|information_schema)' and relkind in ('r', 'v') and relowner <> 'pqm'::regrole) from pg_database where datname = 'pqm'")" = pqm0 ]

echo "== the public face"
head -c 32 /dev/urandom | base64 | tr -d '\n' >"$run/jwt-secret"
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=localhost -addext subjectAltName=DNS:localhost \
    -keyout "$run/key.pem" -out "$run/cert.pem" 2>/dev/null
sed "s#@/run/credentials/pqm-api.service/jwt-secret#@$run/jwt-secret#; s#/run/pqm-api#$run#" server/postgrest.conf >"$run/postgrest.conf"
{ echo "pid $run/nginx/pid; error_log $run/nginx/logs/error.log; events {} http { access_log $run/nginx/logs/access.log;"
  for d in client_body proxy fastcgi uwsgi scgi; do echo "${d}_temp_path $run/nginx/$d;"; done
  sed "s#listen \[.*##; s#listen 80;#listen 127.0.0.1:8480;#; s#listen 443#listen 127.0.0.1:8443#; s#pqm.example.org#localhost#
       s#/etc/letsencrypt/live/example.org/fullchain.pem#$run/cert.pem#; s#/etc/letsencrypt/live/example.org/privkey.pem#$run/key.pem#
       s#/run/pqm-api#$run#; s#/run/pqm-connector#$run#" server/nginx.conf; echo "}"; } >"$run/nginx/nginx.conf"
"$tools/postgrest" "$run/postgrest.conf" >"$run/postgrest.log" 2>&1 &
pids="$pids $!"
PQM_AGENT_KEY=$(openssl rand -hex 32)
export PQM_AGENT_KEY
"$python" server/connector.py "$run/connector.sock" >"$run/connector.log" 2>&1 &
pids="$pids $!"
"$tools/nginx/usr/sbin/nginx" -c "$run/nginx/nginx.conf" -e "$run/nginx/logs/error.log" -g 'daemon off;' 2>/dev/null &
pids="$pids $!"
for _ in $(seq 60); do [ -S "$run/api.sock" ] && [ -S "$run/connector.sock" ] && break; sleep 1; done

export PQM_HOST=localhost:8443 PQM_HTTP_PORT=8480 PQM_CA=$run/cert.pem PQM_JWT_SECRET=$run/jwt-secret PQM_BACKUPS=$run/backups PQM_RUN=$run
export PQM_LOGS=$run/target/log:$run/nginx/logs/access.log:$run/nginx/logs/error.log:$run/postgrest.log:$run/connector.log
echo "== the collectors' own code"
SSL_CERT_FILE=$run/cert.pem "$python" server/client_test.py
echo "== attack it"
"$python" server/security_test.py
