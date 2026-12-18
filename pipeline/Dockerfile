# Среда для ежемесячного пересчета и сборки сайта: Python, библиотеки, Chrome (картинки для соцсетей), шрифты, git.
# Сам расчет (сборщик статей, справочники, правила, генератор страниц) в образ не входит и в открытый репозиторий не кладется:
# он лежит на сервере в /opt/rating/private/rp и подключается к контейнеру как папка.
FROM python:3.13-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DEBIAN_FRONTEND=noninteractive TZ=Asia/Almaty
RUN apt-get update \
 && apt-get install -y --no-install-recommends git openssh-client ca-certificates curl fonts-dejavu-core tzdata \
 && ln -sf /usr/share/zoneinfo/Asia/Almaty /etc/localtime \
 && rm -rf /var/lib/apt/lists/*
COPY pipeline/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
 && playwright install --with-deps chrome \
 && rm -rf /var/lib/apt/lists/*
COPY pipeline/ /opt/pipeline/
RUN chmod +x /opt/pipeline/*.sh
WORKDIR /home/claude/rp
ENTRYPOINT ["/opt/pipeline/monthly.sh"]
