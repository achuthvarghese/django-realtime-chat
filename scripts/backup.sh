#!/usr/bin/env bash
# Back up the Relay database (SQLite .backup or pg_dump) and prune old files.
#
#   scripts/backup.sh                 # run from the server checkout
#   BACKUP_DIR=/srv/backups BACKUP_KEEP_DAYS=30 scripts/backup.sh
#
# Reads BACKUP_DIR (default ./backups) and BACKUP_KEEP_DAYS (default 14) from
# the environment or .env. Uses the postgres service when DATABASE_URL points
# at Postgres, otherwise copies the SQLite file out of the app container with
# SQLite's online backup (safe while the app runs). Restore: docs/deploy.md.
set -euo pipefail

cd "$(dirname "$0")/.."
if [[ -f .env ]]; then
  while IFS='=' read -r key value; do
    case "$key" in
      BACKUP_DIR | BACKUP_KEEP_DAYS | DATABASE_URL | POSTGRES_USER | POSTGRES_DB | SQLITE_PATH)
        # Environment wins over .env.
        [[ -n "${!key:-}" ]] || export "$key=$(tr -d "\"'" <<<"$value")"
        ;;
    esac
  done < <(grep -E '^[A-Z_]+=' .env)
fi

backup_dir="${BACKUP_DIR:-./backups}"
keep_days="${BACKUP_KEEP_DAYS:-14}"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
compose=(docker compose -f docker-compose.prod.yml)
export RELAY_VERSION="${RELAY_VERSION:-backup}"

mkdir -p "$backup_dir"
umask 077

# Write to "<file>.partial" and rename only on success, so an interrupted or
# failed run never leaves something that looks like a good backup.
partial=""
cleanup() {
  [[ -n "$partial" ]] && rm -f -- "$partial"
  return 0
}
trap cleanup EXIT

if [[ "${DATABASE_URL:-}" == postgres* ]]; then
  out="$backup_dir/relay-$stamp.sql.gz"
  partial="$out.partial"
  # shellcheck disable=SC2016  # variables expand inside the container, on purpose
  "${compose[@]}" exec -T postgres \
    sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner' | gzip >"$partial"
else
  out="$backup_dir/relay-$stamp.sqlite3.gz"
  partial="$out.partial"
  db="${SQLITE_PATH:-/data/db.sqlite3}"
  tmp="/tmp/relay-backup-$stamp.sqlite3"
  # Python's sqlite3 backup API: consistent copy while the app is running.
  "${compose[@]}" exec -T app python - "$db" "$tmp" <<'PY'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1])
dst = sqlite3.connect(sys.argv[2])
with dst:
    src.backup(dst)
dst.close()
src.close()
PY
  "${compose[@]}" exec -T app cat "$tmp" | gzip >"$partial"
  "${compose[@]}" exec -T app rm -f "$tmp"
fi

mv -- "$partial" "$out"
partial=""

echo "Backup written: $out ($(du -h "$out" | cut -f1))"

# Prune: delete backups older than N days.
find "$backup_dir" -maxdepth 1 -type f -name 'relay-*' -mtime "+${keep_days}" -print -delete
