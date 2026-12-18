"""Передача заявок кабинета в amoCRM по API v4 с долгосрочным токеном частной интеграции.

Две воронки создаются сами при первом подключении:
- «Рейтинг: продажи» - регистрации, подтверждение компании, добавление компании, Instagram-аккаунты;
- «Рейтинг: обращения» - уточнение данных, удаление, логотипы и фото.
Номера воронок, этапов и полей храним в таблице settings, чтобы не создавать их повторно.
Токен и адрес аккаунта лежат на сервере: в /opt/rating/.env или в настройках, которые владелец ввел на странице администратора.
"""
import logging
import os
import re

import httpx

log = logging.getLogger("amo")

SALES = "Рейтинг: продажи"
SERVICE = "Рейтинг: обращения"
# цвета этапов только из набора amoCRM
SALES_STAGES = [("Новая заявка", "#c1e0ff"), ("Связались", "#98cbff"), ("Аудит назначен", "#fffd7f"),
                ("Аудит проведен", "#ffdc7f"), ("КП отправлено", "#deff81"), ("Счет выставлен", "#87f2c0")]
SERVICE_STAGES = [("Новое", "#c1e0ff"), ("Проверяем", "#fffd7f"), ("Ждем ответа", "#ffdc7f"), ("Готово на сайте", "#87f2c0")]
FIELDS = [("Источник заявки", "text"), ("Страница в рейтинге", "url")]

# вид события -> (воронка, подпись в названии сделки, метка)
KINDS = {
    "registration": (SALES, "Регистрация в кабинете", "регистрация"),
    "company_link": (SALES, "Подтверждение компании", "компания"),
    "add_company": (SALES, "Добавить компанию", "добавить компанию"),
    "ig_add": (SALES, "Instagram: добавить аккаунт", "instagram"),
    "correction": (SERVICE, "Уточнить данные", "уточнение"),
    "removal": (SERVICE, "Удаление из рейтинга", "удаление"),
    "media": (SERVICE, "Логотип или фото на проверку", "изображение"),
}


_load = None  # читает сохраненные настройки amoCRM из базы: токен вводит владелец на странице администратора


def use_settings(load):
    global _load
    _load = load


def _conf():
    sub, tok = os.environ.get("AMO_SUBDOMAIN", "").strip(), os.environ.get("AMO_TOKEN", "").strip()
    if sub and tok:
        return sub, tok
    try:
        v = _load() if _load else None
    except Exception:
        v = None
    v = v or {}
    return (v.get("subdomain") or sub or "").strip(), (v.get("token") or tok or "").strip()


def token():
    return _conf()[1]


def subdomain():
    s = _conf()[0].lower()
    s = re.sub(r"^https?://", "", s)
    s = s.split("/")[0]
    return s.split(".")[0] if s else ""


def base_url():
    sub = subdomain()
    host = os.environ.get("AMO_HOST", "amocrm.ru").strip() or "amocrm.ru"
    return f"https://{sub}.{host}" if sub else ""


def enabled():
    return bool(subdomain() and token())


class AmoError(Exception):
    pass


def _client(transport=None):
    return httpx.Client(base_url=base_url(), timeout=20, transport=transport,
                        headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json"})


def _check(r):
    if r.status_code >= 400:
        raise AmoError(f"{r.request.method} {r.request.url.path}: {r.status_code} {r.text[:300]}")
    return r.json() if r.content else {}


def setup(load, save, transport=None):
    """Находит или создает воронки, этапы и поля. load()/save(dict) - хранение номеров. Повторный вызов ничего не дублирует."""
    ids = load() or {}
    if ids.get("ready"):
        return ids
    with _client(transport) as c:
        have = {p["name"]: p for p in _check(c.get("/api/v4/leads/pipelines")).get("_embedded", {}).get("pipelines", [])}
        for name, stages in ((SALES, SALES_STAGES), (SERVICE, SERVICE_STAGES)):
            p = have.get(name)
            if not p:
                body = [{"name": name, "is_main": False, "is_unsorted_on": False, "sort": 900 if name == SALES else 910,
                         "_embedded": {"statuses": [{"name": n, "sort": 10 * (i + 1), "color": col} for i, (n, col) in enumerate(stages)]}}]
                p = _check(c.post("/api/v4/leads/pipelines", json=body))["_embedded"]["pipelines"][0]
            sts = p.get("_embedded", {}).get("statuses", [])
            first = next((s for s in sorted(sts, key=lambda s: s.get("sort", 0)) if s["name"] == stages[0][0]), None)
            if not first:
                first = next((s for s in sorted(sts, key=lambda s: s.get("sort", 0)) if s.get("type", 0) == 0 and s["id"] not in (142, 143)), None)
            ids[name] = {"pipeline_id": p["id"], "status_id": first["id"] if first else None}
        fields = {f["name"]: f for f in _check(c.get("/api/v4/leads/custom_fields", params={"limit": 250})).get("_embedded", {}).get("custom_fields", [])}
        ids["fields"] = {}
        for name, typ in FIELDS:
            f = fields.get(name)
            if not f:
                f = _check(c.post("/api/v4/leads/custom_fields", json=[{"name": name, "type": typ}]))["_embedded"]["custom_fields"][0]
            ids["fields"][name] = f["id"]
    ids["ready"] = True
    save(ids)
    log.info("amoCRM: воронки и поля готовы")
    return ids


def lead_body(kind, p, ids):
    """Сделка с контактом и полями для /api/v4/leads/complex."""
    pipe, label, tag = KINDS.get(kind, (SERVICE, kind, kind))
    who = p.get("entity_name") or p.get("who") or p.get("handle") or p.get("email") or ""
    lead = {"name": f"{label}: {who}"[:250], "pipeline_id": ids[pipe]["pipeline_id"],
            "_embedded": {"tags": [{"name": "рейтинг"}, {"name": tag}]}}
    if ids[pipe].get("status_id"):
        lead["status_id"] = ids[pipe]["status_id"]
    cf = [{"field_id": ids["fields"]["Источник заявки"], "values": [{"value": "Кабинет рейтинга: " + label}]}]
    if p.get("page"):
        cf.append({"field_id": ids["fields"]["Страница в рейтинге"], "values": [{"value": p["page"]}]})
    lead["custom_fields_values"] = cf
    contact = {"name": (p.get("name") or p.get("email") or who or "Без имени")[:250], "custom_fields_values": []}
    if p.get("email"):
        contact["custom_fields_values"].append({"field_code": "EMAIL", "values": [{"value": p["email"], "enum_code": "WORK"}]})
    if p.get("phone"):
        contact["custom_fields_values"].append({"field_code": "PHONE", "values": [{"value": p["phone"], "enum_code": "WORK"}]})
    if p.get("role"):
        contact["custom_fields_values"].append({"field_code": "POSITION", "values": [{"value": p["role"]}]})
    if not contact["custom_fields_values"]:
        del contact["custom_fields_values"]
    lead["_embedded"]["contacts"] = [contact]
    return lead


def note_text(kind, p):
    label = KINDS.get(kind, (None, kind, None))[1]
    names = {"entity_name": "Кто в рейтинге", "who": "Кто", "name": "Заявитель", "role": "Должность", "email": "Почта", "phone": "Телефон",
             "text": "Текст", "why": "Основание", "site": "Сайт", "sector": "Отрасль", "page": "Страница", "handle": "Instagram",
             "domain_match": "Почта на домене компании", "admin": "Где посмотреть", "request_id": "Заявка в кабинете"}
    rows = [label]
    for k, v in p.items():
        if v in (None, "", [], {}):
            continue
        if isinstance(v, bool):
            v = "да" if v else "нет"
        rows.append(f"{names.get(k, k)}: {v}")
    return "\n".join(rows)[:9000]


def push(kind, payload, ids, transport=None):
    """Создает сделку с контактом и примечание. Возвращает номер сделки."""
    with _client(transport) as c:
        res = _check(c.post("/api/v4/leads/complex", json=[lead_body(kind, payload, ids)]))
        item = res[0] if isinstance(res, list) else (res.get("_embedded", {}).get("leads") or [res])[0]
        lead_id = item.get("id")
        if lead_id:
            _check(c.post(f"/api/v4/leads/{lead_id}/notes", json=[{"note_type": "common", "params": {"text": note_text(kind, payload)}}]))
        return lead_id
