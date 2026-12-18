"""Письмо администратору из служебных сценариев сервера (ежемесячное обновление, резервные копии).
Запуск: python notify.py "Тема" < текст. Ключ почты берется так же, как в приложении: из окружения или из настроек в базе."""
import os
import sys

import psycopg
from psycopg.rows import dict_row

import mail


def main():
    subject = sys.argv[1] if len(sys.argv) > 1 else "Рейтинг публичности: сообщение сервера"
    text = sys.stdin.read()
    key = sender = None
    try:
        with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as c:
            r = c.execute("select value from settings where key='secret:resend'").fetchone()
            if r and isinstance(r["value"], dict):
                key, sender = (r["value"].get("key") or None), (r["value"].get("from") or None)
    except Exception as e:  # база недоступна: письмо все равно пробуем отправить ключом из окружения
        print("настройки почты из базы не прочитаны:", e, file=sys.stderr)
    to = os.environ.get("NOTIFY_EMAIL", "fedor@panpro.agency")
    ok = mail.send(to, subject, text, key=key, sender=sender)
    print("письмо отправлено" if ok and mail.configured() or key else "ключа почты нет: письмо записано только в журнал")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
