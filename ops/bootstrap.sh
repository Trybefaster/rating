#!/bin/bash
# Первая настройка сервера кабинета (Ubuntu 22.04/24.04, от root). Запускается один раз из «Настроить сервер рейтинга.command».
# Повторный запуск безопасен: ключи и база сохраняются.
set -euo pipefail
REPO=https://github.com/Trybefaster/rating.git
DIR=/opt/rating
say() { echo; echo "==> $*"; }
[ "$(id -u)" = 0 ] || { echo "Нужен вход под root"; exit 1; }
. /etc/os-release; echo "Система: ${PRETTY_NAME}"

RESEND_KEY=""
if [ ! -f "$DIR/.env" ]; then
  echo
  read -r -s -p "Вставьте ключ Resend (начинается с re_) и нажмите Enter: " RESEND_KEY </dev/tty; echo
  [ -n "$RESEND_KEY" ] || echo "Ключ не введен: письма с кодом не будут уходить. Добавить позже: /opt/rating/ops/set-mail-key.sh"
fi
AMO_SUB=""; AMO_KEY=""
if [ ! -f "$DIR/.env" ]; then
  echo
  read -r -p "amoCRM: адрес аккаунта, например panpro.amocrm.ru (Enter - подключить позже): " AMO_SUB </dev/tty
  if [ -n "$AMO_SUB" ]; then read -r -s -p "Долгосрочный токен amoCRM и Enter: " AMO_KEY </dev/tty; echo; fi
fi

say "Обновляю систему и ставлю пакеты, 5-10 минут"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get -y -q -o Dpkg::Options::=--force-confold upgrade
apt-get install -y -q docker.io docker-compose-v2 git ufw fail2ban unattended-upgrades curl ca-certificates openssl
systemctl enable --now docker

say "Защита: файрвол, блокировка перебора паролей, автоматические обновления безопасности"
ufw allow 22/tcp >/dev/null; ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null; ufw --force enable
cat >/etc/fail2ban/jail.d/sshd.local <<'J'
[sshd]
enabled = true
maxretry = 5
findtime = 10m
bantime = 1h
J
systemctl enable fail2ban >/dev/null 2>&1; systemctl restart fail2ban
echo 'APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";' > /etc/apt/apt.conf.d/20auto-upgrades
if ! swapon --show | grep -q .; then fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile && echo '/swapfile none swap sw 0 0' >> /etc/fstab; fi
timedatectl set-timezone Asia/Almaty || true

say "Код кабинета из GitHub"
if [ -d "$DIR/.git" ]; then git -C "$DIR" fetch -q origin server && git -C "$DIR" reset -q --hard origin/server
else git clone -q --branch server --single-branch "$REPO" "$DIR"; fi
mkdir -p "$DIR/state" /var/backups/rating
if [ ! -f "$DIR/.env" ]; then
  umask 077
  cat > "$DIR/.env" <<E
DB_PASSWORD=$(openssl rand -hex 24)
APP_SECRET=$(openssl rand -hex 32)
RESEND_API_KEY=${RESEND_KEY}
MAIL_FROM=Рейтинг публичности <no-reply@panpro.agency>
NOTIFY_EMAIL=fedor@panpro.agency
ADMIN_EMAILS=fedor@panpro.agency
AMO_SUBDOMAIN=${AMO_SUB}
AMO_TOKEN=${AMO_KEY}
BASE_URL=https://lk.rating.panpro.agency
SITE_URL=https://rating.panpro.agency
E
fi
chmod 600 "$DIR/.env"; chmod +x "$DIR"/ops/*.sh

say "Сборка и запуск, 3-5 минут"
cd "$DIR" && APP_VERSION=$(git rev-parse --short HEAD) docker compose up -d --build

say "Автообновление из GitHub каждые 2 минуты и копия базы каждую ночь"
install -m 644 "$DIR"/ops/rating-update.service "$DIR"/ops/rating-update.timer "$DIR"/ops/rating-backup.service "$DIR"/ops/rating-backup.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now rating-update.timer rating-backup.timer >/dev/null

say "Проверка"
ok=""
for i in $(seq 1 40); do
  if docker compose exec -T app python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)" >/dev/null 2>&1; then ok=1; break; fi
  sleep 5
done
docker compose ps
IP=$(curl -fsS --max-time 5 https://ifconfig.me 2>/dev/null || hostname -I | awk '{print $1}')
echo
if [ -n "$ok" ]; then
  echo "Готово. Сервер работает: http://$IP"
  echo "Когда запись DNS lk.rating.panpro.agency будет указывать на $IP, кабинет откроется на https://lk.rating.panpro.agency, сертификат выпустится сам."
else
  echo "Приложение пока не ответило. Пришлите в чат последние 30 строк вывода выше."
fi
