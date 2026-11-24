#!/usr/bin/env bash
# Nightly online backup of the SQLite file (issue #64). Uses Python's sqlite3 backup API inside
# the running backend container (consistent even while the app writes), writes
# /opt/anywhere/backups/awp-YYYYMMDD.db, verifies it, and keeps 14 days.
# Run by awp-backup.timer (systemd); by hand: /opt/anywhere/backup.sh
set -euo pipefail
cd /opt/anywhere
stamp="$(date -u +%Y%m%d)"
target="awp-${stamp}.db"
docker compose exec -T backend python - "$target" <<'PY'
import sqlite3, sys
src = sqlite3.connect("/var/data/awp.db")
dst = sqlite3.connect(f"/backups/{sys.argv[1]}")
with dst:
    src.backup(dst)
dst.close(); src.close()
PY
check="$(sqlite3 "backups/${target}" 'PRAGMA integrity_check;')"
[ "$check" = "ok" ] || { echo "backup ${target} failed integrity check: ${check}" >&2; exit 1; }
find backups -name 'awp-*.db' -mtime +14 -delete
echo "backup ok: backups/${target} ($(du -h "backups/${target}" | cut -f1)); kept: $(ls backups | wc -l)"
