#!/bin/bash
# Пересборка сайта без сбора и пересчета. Каждую ночь проверяет, не одобрены ли в кабинете новые удаления из рейтинга:
# если да, пересобирает и публикует сайт и обновляет базу. С ключом force пересобирает всегда (после новых данных Instagram).
#   sudo /opt/rating/ops/rebuild.sh [force]
set -uo pipefail
cd /opt/rating
exec 8>/var/lock/rating-monthly.lock
# до 15 минут ждем, если в эту минуту обновляется приложение (ops/update.sh держит тот же замок); дольше занят только другой расчет
flock -w 900 8 || exit 0
LOG=/var/log/rating-monthly.log
[ -d private/rp/work ] || exit 0
FORCE=0; [ "${1:-}" = "force" ] && FORCE=1
echo "$(date -Is) пересборка: запуск (force=$FORCE)" >> "$LOG"
if docker compose --profile pipeline run --rm -e RP_FORCE="$FORCE" pipeline rebuild >> "$LOG" 2>&1; then
  LAST=$(ls -d private/rp/monthly/rebuild-* 2>/dev/null | tail -1)
  if [ -n "$LAST" ] && [ -f "$LAST/all.done" ]; then
    docker compose exec -T app python rating_import.py /state/bundle >> "$LOG" 2>&1 || echo "$(date -Is) пересборка: загрузка в базу не прошла" >> "$LOG"
    echo "$(date -Is) пересборка: сайт обновлен" >> "$LOG"
  fi
  # старые папки пересборок без изменений не копим
  ls -d private/rp/monthly/rebuild-* 2>/dev/null | head -n -20 | xargs -r rm -rf
else
  LAST=$(ls -d private/rp/monthly/rebuild-* 2>/dev/null | tail -1)
  { echo "Пересборка сайта рейтинга остановлена. Сайт остался прежним."; echo; tail -n 25 "$LAST/monthly.log" 2>/dev/null; } > /tmp/rating-rebuild-mail.txt
  docker compose exec -T app python notify.py "Рейтинг: пересборка сайта остановлена" < /tmp/rating-rebuild-mail.txt >> "$LOG" 2>&1 || true
  exit 1
fi
