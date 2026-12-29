#!/bin/sh
# Writes one copy of the database into /backups. With "forever": now, and then every night at 02:30 UTC.
set -eu
umask 077
copy() {
    name="/backups/clipforge-$(date -u +%Y%m%d-%H%M%S).dump"
    pg_dump --format=custom --file="$name.part"
    pg_restore --list "$name.part" > /dev/null  # it can be read
    mv "$name.part" "$name"
    find /backups -name 'clipforge-*.dump*' -mtime "+${KEEP_DAYS:-14}" -delete
    echo "saved $name"
}
[ "${1:-}" = forever ] || { copy; exit; }
while true; do
    copy || echo "THE BACKUP FAILED" >&2
    now=$(date -u +%s)
    sleep $(( 86400 - (now - 9000) % 86400 ))
done
