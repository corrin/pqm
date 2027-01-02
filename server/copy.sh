#!/bin/sh
# Copy a whole database into an empty pqm, then compare the two. Run as the postgres user after roles.sql.
#   copy.sh 'service=neon'
# The connection string comes from ~/.pg_service.conf and ~/.pgpass, so that no password is on a command line.
# The newest installed pg_dump must be at least as new as the source server. This server may be older than it.
set -eu
here=$(dirname "$0")
umask 077
if [ "$(psql -XAtd pqm -c "select count(*) from pg_tables where schemaname !~ '^(pg_|information_schema)'")" != 0 ]; then
    echo "pqm already has tables. Nothing was copied." >&2
    exit 1
fi
dump=$(mktemp)
trap 'rm -f "$dump"' EXIT
newest=$(ls -d /usr/lib/postgresql/*/bin | sort -V | tail -1)
"$newest/pg_dump" --format=custom --no-owner --no-acl --exclude-table=ai_chats.install_key --file="$dump" "$1"
# Two things stop psql reading the dump as it is. Postgres 16 has no transaction_timeout. And psql takes the name in
# CREATE FUNCTION followup.begin for the start of a BEGIN ... END body, then never sees the end of the statement.
"$newest/pg_restore" --no-owner --no-acl --role=pqm --file=- "$dump" |
    sed '/^SET transaction_timeout = 0;$/d; s/^CREATE FUNCTION followup\.begin(/CREATE FUNCTION followup."begin"(/' |
    psql -Xq -v ON_ERROR_STOP=1 --single-transaction -o /dev/null -d pqm
psql -Xq -v ON_ERROR_STOP=1 -o /dev/null -d postgres -f "$here/roles.sql"
"$here/compare.sh" "$1" 'dbname=pqm'
