"""Источники туров. У каждого один и тот же вход и выход, чтобы подключать их по одному.

Вход: Query. Выход: список словарей с полями hotel, stars, place, date (ГГГГ-ММ-ДД), nights, meal, adults, kids, price (целое, тенге), url.
Пока доступа нет, источник говорит об этом сам: connected() возвращает False, fetch() поднимает NotConnected. Выдуманных туров здесь нет.
"""
import os
from dataclasses import dataclass, field


class NotConnected(Exception):
    pass


@dataclass
class Query:
    place: str
    month: int
    year: int
    nights: tuple = (7, 9)
    adults: int = 2
    kids: list = field(default_factory=list)


class Source:
    id = name = env = need = ""

    def connected(self):
        return bool(self.env and os.environ.get(self.env))

    def fetch(self, q: Query):
        raise NotConnected(self.need)


class Tourvisor(Source):
    """Поиск сразу по операторам Казахстана. 10 дней бесплатно, дальше от 4 500 тенге в месяц.
    Ключ: кабинет pro.tourvisor.ru, «Настройка», «Интеграции», «Показать токены». Лимит для знакомства - 300 запросов в сутки.
    Порядок: создать поиск, подождать 5-10 секунд, забрать результат, сопоставить курорт с place, цену взять в тенге."""
    id, name, env = "tourvisor", "Tourvisor", "TOURVISOR_TOKEN"
    need = "Нужна регистрация агентства в Tourvisor и токен из раздела «Интеграции»"


class Kompas(Source):
    """Выгрузку спросить у менеджера: XML или доступ к поиску."""
    id, name, env = "kompas", "Kompas", "KOMPAS_TOKEN"
    need = "Нужны договор и доступ к выгрузке цен"


class Selfie(Source):
    id, name, env = "selfie", "Selfie Travel", "SELFIE_TOKEN"
    need = "Нужны договор и доступ к выгрузке цен"


class ITour(Source):
    id, name, env = "itour", "iTour", "ITOUR_TOKEN"
    need = "Нужны договор и доступ к выгрузке цен"


ALL = [Tourvisor(), Kompas(), Selfie(), ITour()]
