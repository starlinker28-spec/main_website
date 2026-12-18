#!/bin/sh
# Nightly copy of the enquiries database, kept for 30 days.
# Uses SQLite's own backup so the copy is consistent even mid-write.
# Install (as root):  crontab -e   then add:
#   15 2 * * * /opt/s2s-forms/backup.sh
set -eu
DB=${S2S_DB_PATH:-/var/lib/s2s-forms/db.sqlite3}
DIR=${S2S_BACKUP_DIR:-/var/backups/s2s-forms}
mkdir -p "$DIR"
STAMP=$(date +%Y-%m-%d)
python3 - "$DB" "$DIR/db-$STAMP.sqlite3" <<'PY'
import sqlite3, sys
src = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
dst.close()
PY
chmod 600 "$DIR/db-$STAMP.sqlite3"
find "$DIR" -name 'db-*.sqlite3' -mtime +30 -delete
# Optional off-box copy (needs the AWS CLI and a bucket):
# aws s3 cp "$DIR/db-$STAMP.sqlite3" s3://YOUR-BACKUP-BUCKET/s2s-forms/
