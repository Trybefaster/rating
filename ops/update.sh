#!/bin/bash
# Новая версия из GitHub: приложение (ветка server) и страницы рейтинга (ветка main, папка site).
# Запускается таймером каждые 2 минуты.
set -euo pipefail
cd /opt/rating
exec 9>/var/lock/rating-update.lock
flock -n 9 || exit 0
REPO=$(git config --get remote.origin.url)
LOG=/var/log/rating-update.log

# 1. Страницы рейтинга: ветка main. Папку отдает Caddy, из нее же приложение берет PDF-паспорта.
if [ -d site/.git ]; then
  if git -C site fetch -q --depth 1 origin main 2>>"$LOG"; then
    SL=$(git -C site rev-parse HEAD); SR=$(git -C site rev-parse FETCH_HEAD)
    if [ "$SL" != "$SR" ]; then
      git -C site reset -q --hard FETCH_HEAD
      echo "$(date -Is) сайт ${SL:0:7} -> ${SR:0:7}" >> "$LOG"
    fi
  fi
else
  rm -rf site.tmp
  if git clone -q --depth 1 --branch main --single-branch "$REPO" site.tmp 2>>"$LOG"; then
    rm -rf site && mv site.tmp site
    echo "$(date -Is) сайт получен $(git -C site rev-parse --short HEAD)" >> "$LOG"
  fi
fi

# 2. Приложение: ветка server
git fetch -q origin server
L=$(git rev-parse HEAD); R=$(git rev-parse origin/server)
[ "$L" = "$R" ] && exit 0
# Пока идет сбор, пересчет или пересборка сайта (замок rating-monthly), приложение не пересобираем:
# перезапуск контейнеров посреди расчета может его остановить. Обновление пройдет следующим запуском таймера.
# Замок держим до конца обновления: расчет, который стартует в эту минуту, подождет (ops/monthly.sh, ops/rebuild.sh).
exec 7>/var/lock/rating-monthly.lock
if ! flock -n 7; then
  if [ "$(cat /run/rating-update.deferred 2>/dev/null)" != "$R" ]; then
    echo "$(date -Is) обновление ${L:0:7} -> ${R:0:7} отложено: идет расчет" >> "$LOG"
    echo "$R" > /run/rating-update.deferred
  fi
  exit 0
fi
rm -f /run/rating-update.deferred
CADDY_CHANGED=$(git diff --name-only "$L" "$R" -- caddy docker-compose.yml | head -1)
git reset -q --hard origin/server
chmod +x ops/*.sh
echo "$(date -Is) обновление ${L:0:7} -> ${R:0:7}" >> "$LOG"
if APP_VERSION=$(git rev-parse --short HEAD) docker compose up -d --build --remove-orphans >> "$LOG" 2>&1; then
  if [ -n "$CADDY_CHANGED" ]; then
    docker compose exec -T caddy caddy reload --config /etc/caddy/Caddyfile >> "$LOG" 2>&1 || docker compose restart caddy >> "$LOG" 2>&1 || true
  fi
  echo "$(date -Is) готово" >> "$LOG"
else
  echo "$(date -Is) ОШИБКА сборки, возвращаю ${L:0:7}" >> "$LOG"
  git reset -q --hard "$L"
  APP_VERSION=$(git rev-parse --short HEAD) docker compose up -d --build >> "$LOG" 2>&1 || true
fi
docker image prune -f >/dev/null 2>&1 || true
