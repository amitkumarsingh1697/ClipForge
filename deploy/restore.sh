#!/usr/bin/env bash
# Puts a copy back in place of the database:  ./restore.sh backups/clipforge-20270301-023000.dump
# What was written since that copy is gone, so it first makes a copy of how things are now.
set -euo pipefail
file=$(realpath "${1:?which file?}")
cd "$(dirname "$0")"
if [ "${YES:-}" != 1 ]; then
    read -rp "This replaces the whole database with $(basename "$file"). Type 'replace' to go on: " answer
    [ "$answer" = replace ] || exit 1
fi
sql() { docker compose exec -T db psql -v ON_ERROR_STOP=1 -qtAU postgres "$@"; }
docker compose stop proxy api worker courier
docker compose run --rm --no-deps -T backup sh /backup.sh
sql -d clipforge -c "SELECT workspace FROM erased_workspaces" > erased.txt || true  # they come back with an old copy
sql -d postgres -c "DROP DATABASE IF EXISTS clipforge WITH (FORCE)" -c "CREATE DATABASE clipforge"
sql -d postgres -c "DO \$\$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'clipforge_app') THEN CREATE ROLE clipforge_app NOLOGIN; END IF; END \$\$"
docker compose exec -T db pg_restore -U postgres -d clipforge --exit-on-error < "$file"
while read -r id; do  # deleted again. The courier erases them
    [ -z "$id" ] || sql -d clipforge -c "UPDATE organizations SET deleted_at = now() - interval '31 days' WHERE id = '$id'"
done < erased.txt
rm -f erased.txt
docker compose up -d
echo "Done. Accounts that people deleted since then exist again: delete them by hand."
