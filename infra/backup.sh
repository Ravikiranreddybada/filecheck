#!/usr/bin/env bash
# Daily encrypted database backup (PLAN.md 5.3). Run from cron on the server, e.g.
#   15 2 * * * /opt/filecheck/infra/backup.sh >> /var/log/filecheck-backup.log 2>&1
#
# Encrypts with `age` to a PUBLIC key, so the server cannot read its own backups.
# The private key stays in your password manager (runbook: laptop switch).
#   BACKUP_AGE_RECIPIENT  age public key (age1...), required
#   BACKUP_REMOTE         optional rclone target, e.g. oci:filecheck-backups
# Customer files are not in the backup. Each backup is deleted after 7 days (PLAN.md 9).
# If any step fails, backup-mark is not called, so the scheduler raises the "backup" alert.
set -euo pipefail

cd "$(dirname "$0")"
: "${BACKUP_AGE_RECIPIENT:?set BACKUP_AGE_RECIPIENT to the age public key}"
DIR=./backups
mkdir -p "$DIR"
OUT="$DIR/filecheck-$(date -u +%Y%m%dT%H%M%SZ).sql.gz.age"
DC=(docker compose -f docker-compose.yml)

"${DC[@]}" exec -T postgres pg_dump -U filecheck --clean --if-exists filecheck \
  | gzip -9 | age -r "$BACKUP_AGE_RECIPIENT" > "$OUT.part"
mv "$OUT.part" "$OUT"
test -s "$OUT"

if [[ -n "${BACKUP_REMOTE:-}" ]]; then
  rclone copy "$OUT" "$BACKUP_REMOTE"
  rclone delete --min-age 7d "$BACKUP_REMOTE"
fi
find "$DIR" -name 'filecheck-*.sql.gz.age' -mtime +7 -delete

"${DC[@]}" exec -T api python -m app.cli backup-mark
echo "backup ok: $OUT"
