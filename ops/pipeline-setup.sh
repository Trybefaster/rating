#!/bin/bash
# Установка расчета на сервер, один раз:  sudo /opt/rating/ops/pipeline-setup.sh /root/rp_server.tar.gz
# Архив собирается в рабочей среде расчета: в нем папки rp (сборщик, справочники, правила, генератор сайта) и fonts.
# Скачанные статьи (папка data с Mac) копируются отдельно в /opt/rating/private/data.
set -euo pipefail
cd /opt/rating
ARCH="${1:-}"
mkdir -p private/rp private/fonts private/lk-data private/rating private/data private/out private/ssh state
chmod 700 private private/ssh
if [ -n "$ARCH" ]; then
  tar -xzf "$ARCH" -C private --no-same-owner
  echo "Расчет распакован в /opt/rating/private"
fi
if [ ! -f private/ssh/id_ed25519 ]; then
  ssh-keygen -q -t ed25519 -N "" -C "rating-server-publish" -f private/ssh/id_ed25519
fi
# ключи github.com берем из официального списка GitHub, а не с первого соединения
curl -fsS https://api.github.com/meta | python3 -c "import json,sys; [print('github.com', k) for k in json.load(sys.stdin)['ssh_keys']]" > private/ssh/known_hosts
export GIT_SSH_COMMAND="ssh -i /opt/rating/private/ssh/id_ed25519 -o IdentitiesOnly=yes -o UserKnownHostsFile=/opt/rating/private/ssh/known_hosts -o StrictHostKeyChecking=yes"
if [ ! -d private/rating/.git ]; then
  if git clone -q --branch main --single-branch git@github.com:Trybefaster/rating.git private/rating.tmp 2>/dev/null; then
    rmdir private/rating 2>/dev/null || true; mv private/rating.tmp private/rating
    echo "Копия сайта для публикации получена."
  else
    echo "Ключ публикации еще не добавлен в GitHub. Добавьте открытый ключ ниже и запустите этот сценарий еще раз."
  fi
fi
install -m 644 ops/rating-monthly.service ops/rating-monthly.timer ops/rating-rebuild.service ops/rating-rebuild.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now rating-monthly.timer rating-rebuild.timer
echo
echo "Открытый ключ для публикации сайта (GitHub: репозиторий rating -> Settings -> Deploy keys -> Add deploy key, с правом записи):"
cat private/ssh/id_ed25519.pub
echo
echo "Проверка без публикации:  cd /opt/rating && RP_PUBLISH=none docker compose --profile pipeline run --rm -e RP_SKIP='collect corpus count telegram' pipeline"
