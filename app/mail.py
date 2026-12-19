"""Отправка писем через Resend. Без ключа (локальная проверка) письма пишутся в журнал."""
import logging
import os

import httpx

log = logging.getLogger("lk.mail")
KEY = os.environ.get("RESEND_API_KEY", "").strip()
FROM = os.environ.get("MAIL_FROM", "Рейтинг публичности <no-reply@panpro.agency>")
# Куда попадает ответ на письмо: у адреса отправителя ящика нет, а в письмах есть слова «ответьте на это письмо».
REPLY_TO = os.environ.get("MAIL_REPLY_TO", os.environ.get("NOTIFY_EMAIL", "fedor@panpro.agency")).strip()
OUTBOX = []  # для проверок: последние письма, если ключа нет
_load = None  # читает сохраненные настройки почты из базы: ключ вводит владелец на странице настройки


def use_settings(load):
    global _load
    _load = load


def _conf():
    """(ключ, отправитель): из окружения сервера, иначе из настроек, сохраненных владельцем."""
    if KEY:
        return KEY, FROM
    try:
        v = _load() if _load else None
    except Exception:
        v = None
    v = v or {}
    return (v.get("key") or "").strip(), (v.get("from") or FROM)


def configured():
    return bool(_conf()[0])


def send(to, subject, text, key=None, sender=None, detail=False):
    """Отправить письмо. detail=True возвращает (успех, текст ошибки): нужно странице настройки, чтобы показать причину."""
    k, f = _conf()
    k, f = (key or k), (sender or f)
    if not k:
        OUTBOX.append({"to": to, "subject": subject, "text": text})
        del OUTBOX[:-50]
        log.warning("письмо без отправки (нет ключа): %s / %s", to, subject)
        return (True, "") if detail else True
    body = {"from": f, "to": [to], "subject": subject, "text": text}
    if REPLY_TO:
        body["reply_to"] = REPLY_TO
    try:
        r = httpx.post("https://api.resend.com/emails", timeout=15, headers={"Authorization": f"Bearer {k}"}, json=body)
        if r.status_code in (400, 422) and "reply_to" in body:
            # письмо важнее адреса для ответа: если отказ связан с этим полем, отправляем без него
            log.warning("Resend ответил %s, повтор без адреса для ответа: %s", r.status_code, r.text[:200])
            body.pop("reply_to")
            r = httpx.post("https://api.resend.com/emails", timeout=15, headers={"Authorization": f"Bearer {k}"}, json=body)
        if r.status_code >= 300:
            log.error("Resend ответил %s: %s", r.status_code, r.text[:300])
            return (False, f"Resend ответил {r.status_code}: {r.text[:300]}") if detail else False
        return (True, "") if detail else True
    except Exception as e:  # сеть, таймаут
        log.error("Resend недоступен: %s", e)
        return (False, f"Resend недоступен: {e}") if detail else False
