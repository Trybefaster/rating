#!/bin/bash
# Ночная копия базы и загруженных изображений, хранится 14 дней.
set -euo pipefail
cd /opt/rating
D=/var/backups/rating; mkdir -p "$D"; chmod 700 "$D"
DAY=$(date +%F)
docker compose exec -T db pg_dump -U lk -d lk --no-owner | gzip -9 > "$D/db-$DAY.sql.gz.tmp"
mv "$D/db-$DAY.sql.gz.tmp" "$D/db-$DAY.sql.gz"
docker run --rm -v rating_media:/m:ro -v "$D":/b alpine tar czf "/b/media-$DAY.tgz" -C /m . 2>/dev/null || true
find "$D" -name 'db-*.sql.gz' -mtime +14 -delete
find "$D" -name 'media-*.tgz' -mtime +14 -delete
date -Is > /opt/rating/state/backup_last
