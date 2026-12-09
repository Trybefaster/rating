#!/bin/bash
# Новая версия кабинета из GitHub (ветка server): запускается таймером каждые 2 минуты.
set -euo pipefail
cd /opt/rating
exec 9>/var/lock/rating-update.lock
flock -n 9 || exit 0
git fetch -q origin server
L=$(git rev-parse HEAD); R=$(git rev-parse origin/server)
[ "$L" = "$R" ] && exit 0
git reset -q --hard origin/server
chmod +x ops/*.sh
echo "$(date -Is) обновление ${L:0:7} -> ${R:0:7}" >> /var/log/rating-update.log
if APP_VERSION=$(git rev-parse --short HEAD) docker compose up -d --build --remove-orphans >> /var/log/rating-update.log 2>&1; then
  echo "$(date -Is) готово" >> /var/log/rating-update.log
else
  echo "$(date -Is) ОШИБКА сборки, возвращаю ${L:0:7}" >> /var/log/rating-update.log
  git reset -q --hard "$L"
  APP_VERSION=$(git rev-parse --short HEAD) docker compose up -d --build >> /var/log/rating-update.log 2>&1 || true
fi
docker image prune -f >/dev/null 2>&1 || true
