"""Отправка писем через Resend. Без ключа (локальная проверка) письма пишутся в журнал."""
import logging
import os

import httpx

log = logging.getLogger("lk.mail")
KEY = os.environ.get("RESEND_API_KEY", "").strip()
FROM = os.environ.get("MAIL_FROM", "Рейтинг публичности <no-reply@panpro.agency>")
OUTBOX = []  # для проверок: последние письма, если ключа нет


def configured():
    return bool(KEY)


def send(to, subject, text):
    if not KEY:
        OUTBOX.append({"to": to, "subject": subject, "text": text})
        del OUTBOX[:-50]
        log.warning("письмо без отправки (нет ключа): %s / %s", to, subject)
        return True
    try:
        r = httpx.post("https://api.resend.com/emails", timeout=15,
                       headers={"Authorization": f"Bearer {KEY}"},
                       json={"from": FROM, "to": [to], "subject": subject, "text": text})
        if r.status_code >= 300:
            log.error("Resend ответил %s: %s", r.status_code, r.text[:300])
            return False
        return True
    except Exception as e:  # сеть, таймаут
        log.error("Resend недоступен: %s", e)
        return False
