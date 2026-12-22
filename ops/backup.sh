#!/bin/bash
# Ночная копия базы и загруженных изображений, хранится 14 дней.
set -euo pipefail
cd /opt/rating
D=/var/backups/rating; mkdir -p "$D"; chmod 700 "$D"
DAY=$(date +%F)
docker compose exec -T db pg_dump -U lk -d lk --no-owner | gzip -9 > "$D/db-$DAY.sql.gz.tmp"
mv "$D/db-$DAY.sql.gz.tmp" "$D/db-$DAY.sql.gz"
docker run --rm -v rating_media:/m:ro -v "$D":/b alpine tar czf "/b/media-$DAY.tgz" -C /m . 2>/dev/null || true
# Ответы сервиса оценки креативов (SQLite, служба kreativy): согласованная копия средствами самой SQLite.
# Сбой здесь не должен мешать копии базы кабинета, поэтому ошибки этого шага не останавливают сценарий.
RUNNING=$(docker compose ps --status running --services 2>/dev/null || true)
if grep -qx kreativy <<<"$RUNNING"; then
  if docker compose exec -T kreativy python -c "import sqlite3; s=sqlite3.connect('/data/kreativy.db'); d=sqlite3.connect('/data/backup.db'); s.backup(d); d.close(); s.close()" \
     && docker compose exec -T kreativy cat /data/backup.db | gzip -9 > "$D/kreativy-$DAY.db.gz.tmp"; then
    mv "$D/kreativy-$DAY.db.gz.tmp" "$D/kreativy-$DAY.db.gz"
  else
    rm -f "$D/kreativy-$DAY.db.gz.tmp"
  fi
fi
find "$D" -name 'kreativy-*.db.gz' -mtime +14 -delete
find "$D" -name 'db-*.sql.gz' -mtime +14 -delete
find "$D" -name 'media-*.tgz' -mtime +14 -delete
date -Is > /opt/rating/state/backup_last
