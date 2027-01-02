#!/bin/sh
# Dump pqm, then copy the dumps off this server. Keeps two days of hourly dumps and a year of midnight ones.
# PQM_BACKUPS is the folder. PQM_REMOTE is an rclone remote of type crypt, which encrypts before sending.
set -eu
umask 077
name=$(TZ=Pacific/Auckland date +%Y%m%dT%H%M)
pg_dump --format=custom --username=pqm_backup --file="$PQM_BACKUPS/partial" pqm
mv "$PQM_BACKUPS/partial" "$PQM_BACKUPS/$name.dump"
find "$PQM_BACKUPS" -name '*.dump' ! -name '*T00*' -mmin +2880 -delete
find "$PQM_BACKUPS" -name '*.dump' -mtime +365 -delete
if [ -n "${PQM_REMOTE:-}" ]; then rclone copy "$PQM_BACKUPS" "$PQM_REMOTE"; fi
psql -XAtq -v ON_ERROR_STOP=1 -U pqm_backup -d pqm -c "select collector.submit('00000000-0000-0000-0000-000000000000',
    '$(hostname)', 'backup', 'Database backup', 'scan', jsonb_build_array(now() - interval '1 hour', now(), 1, null))" >/dev/null
