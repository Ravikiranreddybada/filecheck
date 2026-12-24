#!/usr/bin/env bash
# Restore a backup made by backup.sh (runbook: laptop switch, step 1).
#   ./restore.sh path/to/filecheck-....sql.gz.age path/to/age-private-key.txt
# The stack's postgres must be running: docker compose -f docker-compose.yml up -d postgres
set -euo pipefail
cd "$(dirname "$0")"
FILE=${1:?backup file}
KEY=${2:?age private key file (from your password manager)}

age -d -i "$KEY" "$FILE" | gunzip | docker compose -f docker-compose.yml exec -T postgres psql -q -U filecheck filecheck
docker compose -f docker-compose.yml run --rm migrate
echo "restored $FILE"
