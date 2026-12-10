#!/bin/bash
# Подключить или заменить amoCRM: sudo /opt/rating/ops/set-amo-key.sh
# Токен: amoCRM -> Настройки -> Интеграции -> Создать интеграцию -> вкладка с ключами -> долгосрочный токен.
set -euo pipefail
cd /opt/rating
read -r -p "Адрес аккаунта amoCRM, например panpro.amocrm.ru: " S </dev/tty
read -r -s -p "Долгосрочный токен amoCRM: " K </dev/tty; echo
[ -n "$S" ] && [ -n "$K" ] || { echo "Нужны адрес и токен"; exit 1; }
if grep -q '^AMO_SUBDOMAIN=' .env; then sed -i "s|^AMO_SUBDOMAIN=.*|AMO_SUBDOMAIN=$S|" .env; else echo "AMO_SUBDOMAIN=$S" >> .env; fi
if grep -q '^AMO_TOKEN=' .env; then sed -i "s|^AMO_TOKEN=.*|AMO_TOKEN=$K|" .env; else echo "AMO_TOKEN=$K" >> .env; fi
docker compose up -d app
echo "amoCRM подключен. Воронки «Рейтинг: продажи» и «Рейтинг: обращения» появятся в течение минуты, заявки из очереди уйдут следом."
