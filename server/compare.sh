#!/bin/sh
# Compare two databases: every table's row count and content checksum, sequences, columns, constraints, indexes,
# triggers, views, functions and extensions. Prints only table and object names, counts and hashes.
#   compare.sh 'service=neon' 'dbname=pqm'
set -eu
here=$(dirname "$0")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
PGOPTIONS='-c statement_timeout=0' psql -XAtq -f "$here/compare.sql" "$1" >"$work/source"
psql -XAtq -f "$here/compare.sql" "$2" >"$work/target"
diff "$work/source" "$work/target" || { echo "DIFFERENT: < is the source, > is the target" >&2; exit 1; }
echo "same: $(grep -c ^rows "$work/source") tables, $(awk '/^rows/ {n += $3} END {print n+0}' "$work/source") rows, $(wc -l <"$work/source") facts"
