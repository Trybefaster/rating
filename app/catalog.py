"""Справочник рейтинга: компании, люди, отрасли и официальные домены компаний.

Берем из data/catalog.json (кладется в репозиторий при сборке сайта) и раз в час
обновляем с сайта rating.panpro.agency/assets/catalog.json, если он там новее.
"""
import json
import os
import threading
import time

import httpx

HERE = os.path.dirname(os.path.abspath(__file__))
LOCAL = os.environ.get("CATALOG_FILE", os.path.join(HERE, "..", "data", "catalog.json"))
REMOTE = os.environ.get("SITE_URL", "https://rating.panpro.agency").rstrip("/") + "/assets/catalog.json"

_lock = threading.Lock()
_state = {"data": None, "loaded_at": 0.0, "version": ""}


def _index(data):
    ents = {}
    for c in data.get("companies", []):
        ents[c["e"]] = c
    for p in data.get("people", []):
        ents[p["e"]] = p
    data["_ents"] = ents
    data["_sectors"] = {s["id"]: s for s in data.get("sectors", [])}
    return data


def _load_local():
    with open(LOCAL, encoding="utf-8") as f:
        return _index(json.load(f))


def get():
    """Текущий справочник; при необходимости обновляется с сайта не чаще раза в час."""
    with _lock:
        if _state["data"] is None:
            _state["data"] = _load_local()
            _state["version"] = _state["data"].get("version", "")
            _state["loaded_at"] = time.time()
        need = time.time() - _state["loaded_at"] > 3600 and os.environ.get("CATALOG_REMOTE", "1") == "1"
        if need:
            _state["loaded_at"] = time.time()
    if need:
        try:
            r = httpx.get(REMOTE, timeout=10)
            if r.status_code == 200:
                d = r.json()
                if d.get("version", "") >= _state["version"]:
                    with _lock:
                        _state["data"] = _index(d)
                        _state["version"] = d.get("version", "")
        except Exception:
            pass
    return _state["data"]


def entity(e):
    return get()["_ents"].get(e or "")


def companies():
    return get().get("companies", [])


def sectors():
    return get().get("sectors", [])


def email_domain(email):
    return (email or "").rsplit("@", 1)[-1].strip().lower()


def domain_match(email, e):
    """Почта на домене компании (или ее поддомене)? Для человека смотрим домены его компании."""
    ent = entity(e)
    if not ent:
        return False
    if e.startswith("p:"):
        ent = entity(ent.get("company") or "")
        if not ent:
            return False
    d = email_domain(email)
    for dom in ent.get("domains", []):
        dom = dom.lower().strip()
        if dom and (d == dom or d.endswith("." + dom)):
            return True
    return False
