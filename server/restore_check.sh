#!/bin/sh
# Restore the newest dump into a scratch database, compare it with the live one and drop it. Run as the postgres user.
# Rows that arrived since the dump show as differences, so run backup.sh just before.
set -eu
here=$(dirname "$0")
dump=$(ls "$PQM_BACKUPS"/*.dump | tail -1)
trap 'dropdb --if-exists pqm_restore_check' EXIT
dropdb --if-exists pqm_restore_check
createdb --owner=pqm --template=template0 pqm_restore_check
psql -Xqd pqm_restore_check -c 'revoke all on database pqm_restore_check from public'
pg_restore --no-owner --no-acl --role=pqm --exit-on-error --single-transaction --dbname=pqm_restore_check "$dump"
echo "restored $(basename "$dump")"
"$here/compare.sh" 'dbname=pqm' 'dbname=pqm_restore_check'
