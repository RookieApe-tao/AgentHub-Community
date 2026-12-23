#!/bin/sh
# Run as root from the deployment directory. Dumps contain sensitive data.
set -eu
umask 077
if [ "${AGENTHUB_DRILL_QA:-}" = 1 ]; then
  dir=/tmp/agenthub-qa-backups
  db() { "$@"; }
else
  cd /opt/agenthub
  dir=/var/backups/agenthub
  db() { docker compose -p agenthub exec -T db "$@"; }
fi
install -d -m 700 "$dir"
case "${1:-backup}" in
  backup)
    keep=${2:-14}
    case "$keep" in ''|*[!0-9]*) exit 2;; esac
    [ "$keep" -ge 1 ] && [ "$keep" -le 3650 ] || exit 2
    stamp=$(date -u +%Y%m%dT%H%M%SZ)
    file="$dir/app-$stamp.dump"
    tmp=$(mktemp "$dir/backup.XXXXXXXX")
    trap 'rm -f "$tmp"' EXIT
    db pg_dump -U postgres -Fc app > "$tmp"
    db pg_restore --list < "$tmp" >/dev/null
    mv "$tmp" "$file"
    find "$dir" -maxdepth 1 -name 'app-*.dump' -type f -mtime "+$((keep-1))" -delete
    echo "Backup verified: $file"
    ;;
  drill)
    file=$(find "$dir" -maxdepth 1 -name 'app-*.dump' -type f | sort | tail -1)
    test -s "$file"
    target="restore_check_$$"
    db createdb -U postgres -T template0 "$target"
    trap 'db dropdb -U postgres "$target"' EXIT
    db pg_restore -U postgres --exit-on-error --single-transaction -d "$target" < "$file"
    db psql -U postgres -d "$target" -Xv ON_ERROR_STOP=1 -c 'SELECT version_num FROM alembic_version; SELECT count(*) FROM chatfile; SELECT count(*) AS accounts FROM account; SELECT count(*) AS tasks FROM task; SELECT count(*) AS messages FROM message;'
    echo "Restore drill passed: $file"
    ;;
  *) exit 2 ;;
esac
