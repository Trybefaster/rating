#!/bin/bash
# Ежемесячное обновление рейтинга: сбор статей -> пересчет -> проверка -> сборка сайта -> публикация -> набор для базы.
# Работает внутри контейнера pipeline, запускает его ops/monthly.sh по таймеру. Пути те же, что в рабочей среде расчета.
# Каждый шаг отмечается файлом, поэтому повторный запуск продолжает с места остановки.
#
# Переменные:
#   RP_MONTH=ГГГГ-ММ   за какой месяц обновляем (по умолчанию прошлый)
#   RP_SKIP="collect corpus count"   какие шаги пропустить (для проверки сценария)
#   RP_PUBLISH=git|none   git: отправить страницы в ветку main (по умолчанию); none: собрать без публикации
#   LK_URL             адрес кабинета: с ним кнопки сайта ведут в кабинет
set -euo pipefail
RP="${RP_DIR:-/home/claude/rp}"
DATA="${RP_DATA:-/mnt/user-data/uploads/Downloads/Рейтинг публичности/data}"
SITE_REPO="${RP_SITE_REPO:-/home/claude/rating}"
BUNDLE="${RP_BUNDLE:-/state/bundle}"
CATALOG="${RP_CATALOG:-/home/claude/lk/data/catalog.json}"
HERE="$(cd "$(dirname "$0")" && pwd)"
M="${RP_MONTH:-$(date -d "$(date +%Y-%m-01) -1 day" +%Y-%m)}"
START="$M-01"
WINDOW_START="$(date -d "$M-01 -5 months" +%Y-%m-01)"
UPDATED="$(date +%d.%m.%Y)"
STATE="$RP/monthly/$M"
mkdir -p "$STATE"
LOG="$STATE/monthly.log"
SKIP=" ${RP_SKIP:-} "
PUBLISH="${RP_PUBLISH:-git}"

say() { echo "$(date '+%F %T') $*" | tee -a "$LOG"; }
fail() { say "ОШИБКА: $*"; echo "$*" > "$STATE/error.txt"; exit 1; }
step() {  # step <имя> <функция>
  local name="$1"; shift
  if [[ "$SKIP" == *" $name "* ]]; then say "шаг $name: пропущен по RP_SKIP"; return 0; fi
  if [ -f "$STATE/$name.done" ]; then say "шаг $name: уже сделан"; return 0; fi
  say "шаг $name: начало"
  "$@" || fail "шаг $name не выполнен"
  date '+%F %T' > "$STATE/$name.done"
  say "шаг $name: готово"
}

# Внутри функций каждая важная команда заканчивается «|| return 1»: bash не останавливает функцию по set -e, когда она вызвана через ||.
collect() {
  cd "$RP/code" || return 1
  rm -f "$DATA/STOP" "$DATA/STOP_TG"
  mkdir -p "$DATA" || return 1
  python3 discover.py domains.txt "$DATA" "$START" >> "$DATA/monthly_discover.log" 2>&1 || return 1
  say "адреса новых статей найдены"
  python3 pass2.py "$DATA" "$START" >> "$DATA/monthly_pass2.log" 2>&1 || return 1
  say "второй проход по изданиям без карты сайта закончен"
  python3 fetch.py "$DATA" "$WINDOW_START" >> "$DATA/fetch.out" 2>&1 &
  local pid=$! t0 all
  t0=$(date +%s)
  while kill -0 "$pid" 2>/dev/null; do
    sleep "${RP_POLL_SECONDS:-300}"
    all=$(python3 -c "import json,sys; b=json.load(open(sys.argv[1])).get('by_site',{}); print('yes' if b and all(v.get('state')=='готово' for v in b.values()) else 'no')" "$DATA/progress.json" 2>/dev/null || echo no)
    if [ "$all" = "yes" ] || [ $(( $(date +%s) - t0 )) -gt "${RP_FETCH_SECONDS:-28800}" ]; then touch "$DATA/STOP"; fi
  done
  wait "$pid" || true   # сборщик останавливается по файлу STOP; полноту сбора проверяет шаг check
  rm -f "$DATA/STOP"
  say "статьи скачаны"
  python3 "$RP/work/tg_fetch.py" "$DATA" "$START" >> "$DATA/telegram.out" 2>&1 || return 1
  say "Telegram-каналы изданий собраны"
  date '+%F %T' > "$DATA/monthly_done_$M.txt"
}

exclusions() {  # одобренные в кабинете удаления из рейтинга: без них сборка покажет тех, кого убрали
  [ -n "${LK_INTERNAL:-}" ] || return 0
  if curl -fsS --max-time 20 "$LK_INTERNAL/api/public/exclusions.json" -o "$STATE/exclusions.json" \
     && python3 -c "import json,sys; d=json.load(open(sys.argv[1])); assert isinstance(d.get('entities'), list)" "$STATE/exclusions.json"; then
    cp "$STATE/exclusions.json" "$RP/gen/exclusions.json" || return 1
  else
    say "кабинет не ответил: список удалений остается прежним"
  fi
  return 0
}

corpus() { cd "$RP/work" && python3 build_corpus.py >> "$LOG" 2>&1; }

count() { cd "$RP/work" && RP_END="$M" RP_PROCS="${RP_PROCS:-2}" python3 count3.py corpus.jsonl hits_all.json >> "$LOG" 2>&1; }

telegram() { cd "$RP/work" && python3 tg_integrate.py "$DATA/telegram" >> "$LOG" 2>&1; }

data() {
  cd "$RP/work" || return 1
  if [ ! -f "$STATE/site_data_prev.json" ]; then cp site_data_v2.json "$STATE/site_data_prev.json" || return 1; fi
  RP_END="$M" RP_UPDATED="$UPDATED" python3 build_v2.py >> "$LOG" 2>&1 || return 1
}

check() {
  python3 "$HERE/check_month.py" "$STATE/site_data_prev.json" "$RP/work/site_data_v2.json" "$M" --corpus "$RP/work/corpus.jsonl" | tee -a "$LOG"
  return "${PIPESTATUS[0]}"
}

site() {
  cd "$RP/gen" || return 1
  python3 gen_v3.py >> "$LOG" 2>&1 || return 1
  PDF_OUT="$RP/pages3/pdf" python3 pdf_gen.py >> "$LOG" 2>&1 || return 1
  python3 verify_pdf_links.py "$RP/pages3/pdf" >> "$LOG" 2>&1 || return 1
  python3 "$HERE/check_site.py" "$RP/pages3" | tee -a "$LOG"
  return "${PIPESTATUS[0]}"
}

publish() {
  if [ "$PUBLISH" = "none" ]; then say "публикация выключена (RP_PUBLISH=none)"; return 0; fi
  [ -d "$SITE_REPO/.git" ] || { say "нет копии репозитория сайта в $SITE_REPO"; return 1; }
  cd "$SITE_REPO" || return 1
  git fetch -q origin main || return 1
  git reset -q --hard FETCH_HEAD || return 1
  find . -mindepth 1 -maxdepth 1 ! -name .git ! -name googlea7674d189a8036cf.html -exec rm -rf {} + || return 1
  cp -a "$RP/pages3/." . || return 1
  git add -A || return 1
  if git diff --cached --quiet; then say "страницы не изменились, публиковать нечего"; return 0; fi
  git -c user.name="Рейтинг публичности" -c user.email="no-reply@panpro.agency" commit -q -m "${COMMIT_MSG:-Обновление данных за $M} (автоматически, $(date +%d.%m.%Y))" || return 1
  git push -q origin HEAD:main || return 1
  say "опубликовано: $(git log -1 --format='%h %s')"
}

bundle() {
  cd "$RP/work" || return 1
  rm -rf "$BUNDLE.new"
  python3 "$HERE/export_bundle.py" --site-data site_data_v2.json --hits hits_all.json --catalog "$CATALOG" --official official_roles.json --ig-dir "$RP/ig" --out "$BUNDLE.new" --note "автоматически за $M" >> "$LOG" 2>&1 || return 1
  rm -rf "$BUNDLE.old"
  if [ -d "$BUNDLE" ]; then mv "$BUNDLE" "$BUNDLE.old" || return 1; fi
  mv "$BUNDLE.new" "$BUNDLE" || return 1
  mkdir -p "$RP/выгрузки" && cp site_data_v2.json "$RP/выгрузки/site_data_$M.json"
  return 0
}

if [ "${1:-}" = "rebuild" ]; then
  # Пересборка без сбора и пересчета: применяет одобренные удаления и свежие данные Instagram к уже посчитанному месяцу.
  M="$(python3 -c "import json; print(json.load(open('$RP/work/site_data_v2.json', encoding='utf-8'))['meta']['months'][-1])")"
  # 22.12.2026: дата обновления данных СМИ остается от последнего пересчета. Иначе каждое воскресное обновление Instagram
  # меняло бы «Обновлено ...» на сайте и добавляло в журнал изменений запись «Обновление данных», хотя публикации СМИ не менялись.
  UPDATED="$(python3 -c "import json; print(json.load(open('$RP/work/site_data_v2.json', encoding='utf-8'))['meta']['updated'])")"
  COMMIT_MSG="Пересборка сайта по данным за $M"
  STATE="$RP/monthly/rebuild-$(date +%Y%m%d-%H%M%S)"; mkdir -p "$STATE"; LOG="$STATE/monthly.log"
  say "пересборка сайта по данным за $M (публикация: $PUBLISH)"
  cp "$RP/gen/exclusions.json" "$STATE/exclusions_before.json" 2>/dev/null || echo '{"entities": []}' > "$STATE/exclusions_before.json"
  step exclusions exclusions
  if [ "${RP_FORCE:-0}" != "1" ] && cmp -s "$STATE/exclusions_before.json" "$RP/gen/exclusions.json" 2>/dev/null; then
    say "список удалений не изменился: пересборка не нужна"; echo same > "$STATE/nochange"; exit 0
  fi
  step data data
  step site site
  step publish publish
  step bundle bundle
  date '+%F %T' > "$STATE/all.done"
  say "пересборка: готово"
  exit 0
fi

rm -f "$STATE/error.txt"
say "обновление за $M: старт (окно с $WINDOW_START, публикация: $PUBLISH)"
step collect collect
step exclusions exclusions
step corpus corpus
step count count
step telegram telegram
step data data
step check check
step site site
step publish publish
step bundle bundle
python3 "$HERE/check_month.py" "$STATE/site_data_prev.json" "$RP/work/site_data_v2.json" "$M" --report > "$STATE/report.txt" 2>/dev/null || true
date '+%F %T' > "$STATE/all.done"
say "обновление за $M: готово"
