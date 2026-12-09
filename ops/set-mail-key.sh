#!/bin/bash
# Заменить ключ Resend: sudo /opt/rating/ops/set-mail-key.sh
set -euo pipefail
cd /opt/rating
read -r -s -p "Новый ключ Resend: " K </dev/tty; echo
[ -n "$K" ] || exit 1
sed -i "s|^RESEND_API_KEY=.*|RESEND_API_KEY=$K|" .env
docker compose up -d app
echo "Ключ обновлен"
