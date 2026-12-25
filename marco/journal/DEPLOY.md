# Как включить журнал на journal.panpro.agency

Журнал - готовая папка файлов `public/`. Базы, ключей и программ на сервере ему не нужно. Денег не стоит: место есть на сервере PANPRO (78.140.246.15).

## Что нужно от Фёдора

1. «Да» на публикацию.
2. DNS: в кабинете PS.kz, домен panpro.agency, добавить запись `A journal -> 78.140.246.15`.

## Шаги на стороне сервера (делает Claude)

1. Журнал и бот выкладываются одним изменением: см. `server/DEPLOY.md`. Папка `marco/journal/public` в ветке `server` репозитория Trybefaster/rating.
2. В `docker-compose.yml`, служба `caddy`, раздел `volumes`, добавить строку:
   `- ./marco/journal/public:/srv/journal:ro`
3. В `caddy/Caddyfile` добавить блок:

```
journal.panpro.agency {
	import common
	root * /srv/journal
	@md path *.md
	header @md Content-Type "text/markdown; charset=utf-8"
	@txt path /llms.txt /llms-full.txt /robots.txt
	header @txt Content-Type "text/plain; charset=utf-8"
	@long path /og/* /img/* /fonts/*
	header @long Cache-Control "public, max-age=604800"
	file_server
	handle_errors {
		@404 expression {err.status_code} == 404
		handle @404 {
			rewrite * /404.html
			file_server
		}
	}
}
```

4. Сервер сам заберёт изменения за 2 минуты и получит сертификат HTTPS.
5. Проверка: `curl -I https://journal.panpro.agency/`, главная, одна статья, `sitemap.xml`, `llms.txt`, неизвестный адрес (должен быть 404).

## Сразу после включения

- Google Search Console и Яндекс Вебмастер: добавить сайт (подтверждение записью TXT в PS.kz), отправить `sitemap.xml`.
- Bing Webmaster Tools: то же самое. Там же видно, на какие страницы ссылается Copilot.
- Ссылка на журнал с panpro.agency и из профилей @tryberegular: поисковикам нужен первый вход.
- Кнопка «Подобрать тур в Telegram» открывает мини-приложение сразу, только если у бота включено главное мини-приложение: BotFather, /mybots, @marco_exotic_bot, Bot Settings, Configure Mini App, адрес приложения. Пока оно не включено, Telegram откроет пустой чат с ботом.

## Как менять журнал

- Статьи лежат в `content/articles/*.md`, сборка `python3 build.py`, проверка `python3 check.py`.
- Таблица сезонов для главной страницы: `content/seasons.json`.
- Картинки для соцсетей: `python3 og.py` (нужен Chrome, на сервере не нужен).
