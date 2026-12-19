#!/bin/bash
# Ежемесячное обновление рейтинга без участия человека: сбор статей, пересчет, проверка, публикация сайта, загрузка в базу.
# Запускает таймер rating-monthly.timer: 1 числа в 03:00 по Алматы и повторно 2-5 числа, если обновление не закончено.
# Расчет лежит в /opt/rating/private (в открытый репозиторий не попадает). Пока этой папки нет, сценарий ничего не делает.
set -uo pipefail
cd /opt/rating
exec 8>/var/lock/rating-monthly.lock
# до 15 минут ждем, если в эту минуту обновляется приложение (ops/update.sh держит тот же замок); дольше занят только другой расчет
flock -w 900 8 || exit 0
LOG=/var/log/rating-monthly.log
M="${RP_MONTH:-$(date -d "$(date +%Y-%m-01) -1 day" +%Y-%m)}"
STATE="private/rp/monthly/$M"
[ -d private/rp/work ] || { echo "$(date -Is) расчет не установлен (нет private/rp): пропуск" >> "$LOG"; exit 0; }
[ -f "$STATE/all.done" ] && [ -f "$STATE/import.done" ] && exit 0

notify() {  # notify "Тема" <файл с текстом>
  docker compose exec -T app python notify.py "$1" < "$2" >> "$LOG" 2>&1 || echo "$(date -Is) письмо не отправлено: $1" >> "$LOG"
}

echo "$(date -Is) обновление за $M: запуск" >> "$LOG"
mkdir -p state private/rating private/ssh private/lk-data private/out "$STATE"
if [ ! -f "$STATE/all.done" ]; then
  docker compose --profile pipeline build pipeline >> "$LOG" 2>&1
  if ! RP_MONTH="$M" docker compose --profile pipeline run --rm -e RP_MONTH="$M" pipeline >> "$LOG" 2>&1; then
    {
      echo "Ежемесячное обновление рейтинга за $M остановлено. Сайт и база остались прежними."
      echo
      echo "Причина: $(cat "$STATE/error.txt" 2>/dev/null || echo 'смотрите журнал')"
      echo
      echo "Последние строки журнала:"
      tail -n 25 "$STATE/monthly.log" 2>/dev/null
      echo
      echo "Сценарий повторит попытку завтра в 03:00 и продолжит с места остановки."
    } > /tmp/rating-monthly-mail.txt
    # одно письмо на одну причину: повторные попытки с той же ошибкой не шлют его снова
    SIG=$(md5sum < "$STATE/error.txt" 2>/dev/null | cut -c1-12)
    if [ "$(cat "$STATE/notified.txt" 2>/dev/null)" != "$SIG" ]; then
      notify "Рейтинг: обновление за $M остановлено" /tmp/rating-monthly-mail.txt
      echo "$SIG" > "$STATE/notified.txt"
    fi
    echo "$(date -Is) обновление за $M: остановлено" >> "$LOG"
    exit 1
  fi
fi

# расчет готов и опубликован: загружаем его в базу кабинета
if docker compose exec -T app python rating_import.py /state/bundle >> "$LOG" 2>&1; then
  date -Is > "$STATE/import.done"
  {
    echo "Рейтинг обновлен за $M: статьи собраны, показатели пересчитаны, сайт опубликован, база кабинета обновлена."
    echo
    cat "$STATE/report.txt" 2>/dev/null
    echo
    echo "Сайт: https://rating.panpro.agency"
  } > /tmp/rating-monthly-mail.txt
  notify "Рейтинг обновлен за $M" /tmp/rating-monthly-mail.txt
  echo "$(date -Is) обновление за $M: готово" >> "$LOG"
else
  echo "Сайт обновлен за $M, но загрузка расчета в базу кабинета не прошла. Сценарий повторит ее завтра в 03:00." > /tmp/rating-monthly-mail.txt
  notify "Рейтинг: база кабинета не обновлена за $M" /tmp/rating-monthly-mail.txt
  echo "$(date -Is) обновление за $M: загрузка в базу не прошла" >> "$LOG"
  exit 1
fi
