#!/usr/bin/env bash
# Nightly dumps of the three back-office databases and the HRMS site files.
# Run from the repo root by cron, e.g.
#   15 02 * * * cd /opt/back-office && ./ops/backup.sh >> /var/log/back-office-backup.log 2>&1
# Dumps land in $BACKUP_DIR/<date>/ and older folders are pruned after
# $BACKUP_RETENTION_DAYS days. Off-site copy is handled by the VM's restic job.

set -euo pipefail

cd "$(dirname "$0")/.."

if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi

BACKUP_DIR="${BACKUP_DIR:-$(pwd)/backups}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-30}"
STAMP="$(date +%Y-%m-%d_%H%M)"
TARGET="$BACKUP_DIR/$STAMP"
COMPOSE="docker compose"

mkdir -p "$TARGET"
chmod 700 "$BACKUP_DIR"

log() { printf '{"ts":"%s","level":"info","msg":"%s"}\n' "$(date -u +%FT%TZ)" "$1"; }

log "backup start target=$TARGET"

# Keycloak (Postgres)
$COMPOSE exec -T keycloak-db pg_dump -U keycloak --no-owner keycloak \
  | gzip -6 > "$TARGET/keycloak.sql.gz"
log "keycloak dumped"

# HRMS (MariaDB): all databases, since the site database name is derived from the site.
$COMPOSE exec -T -e MYSQL_PWD="$HRMS_DB_ROOT_PASSWORD" hrms-db \
  mariadb-dump -uroot --all-databases --single-transaction --quick --routines --events \
  | gzip -6 > "$TARGET/hrms.sql.gz"
log "hrms dumped"

# HRMS site files (uploads, site_config.json with the encryption key).
$COMPOSE exec -T hrms-backend tar -C /home/frappe/frappe-bench/sites \
  --exclude='*/logs' --exclude='*/.build' -cf - "$HRMS_SITE_NAME" \
  | gzip -6 > "$TARGET/hrms-site-files.tar.gz"
log "hrms site files archived"

# Akaunting (MariaDB)
$COMPOSE exec -T -e MYSQL_PWD="$BOOKS_DB_ROOT_PASSWORD" books-db \
  mariadb-dump -uroot --single-transaction --quick akaunting \
  | gzip -6 > "$TARGET/akaunting.sql.gz"
log "akaunting dumped"

# Akaunting attachments.
$COMPOSE exec -T books tar -C /var/www/html -cf - storage/app \
  | gzip -6 > "$TARGET/akaunting-storage.tar.gz"
log "akaunting storage archived"

chmod 600 "$TARGET"/*
( cd "$TARGET" && sha256sum ./* > SHA256SUMS )

# Prune: keep the last RETENTION_DAYS days.
find "$BACKUP_DIR" -mindepth 1 -maxdepth 1 -type d -mtime +"$RETENTION_DAYS" -print0 \
  | xargs -0 -r rm -rf

log "backup done size=$(du -sh "$TARGET" | cut -f1)"
