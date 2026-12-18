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
# когда расчет загружен в базу, справочник берется из нее; файл и сайт остаются запасным источником
_db = {"q": None, "data": None, "loaded_at": 0.0}
DB_TTL = 300
SITE = os.environ.get("SITE_URL", "https://rating.panpro.agency").rstrip("/")


def use_db(q):
    _db.update(q=q, data=None, loaded_at=0.0)


def reset():
    _state.update(data=None, loaded_at=0.0, version="")
    _db.update(data=None, loaded_at=0.0)


def _load_db():
    q = _db["q"]
    run = q("select id from rating_runs where published_at is not null order by period_end desc, built_at desc limit 1", one=True)
    if not run:
        return None
    rid = run["id"]
    secs = q("select id, title from sectors order by pos")
    comp = q(
        "select c.entity e, c.name, c.full_name, c.sector, s.title sector_title, c.slug, c.domains, sc.rank, sc.idx, "
        "(select count(*) from scores x where x.run_id=sc.run_id and x.pool=c.sector) n, "
        "(select pr.person from person_roles pr where pr.company=c.entity and pr.is_first limit 1) first_person "
        "from companies c join sectors s on s.id=c.sector join scores sc on sc.entity=c.entity and sc.run_id=%s "
        "where c.active and not exists (select 1 from exclusions x where x.entity=c.entity) order by s.pos, sc.rank", (rid,))
    ppl = q(
        "select p.entity e, p.name, p.slug, r.role, r.company from people p "
        "left join lateral (select role, company from person_roles r where r.person=p.entity order by r.is_first desc, r.company limit 1) r on true "
        "where p.active and not exists (select 1 from exclusions x where x.entity=p.entity) "
        "and exists (select 1 from scores sc where sc.run_id=%s and sc.entity=p.entity) order by p.name", (rid,))
    data = {
        "version": f"db:{rid}",
        "sectors": [{"id": s["id"], "title": s["title"]} for s in secs],
        "companies": [{"e": c["e"], "name": c["name"], "full": c["full_name"] or c["name"], "sector": c["sector"],
                       "sector_title": c["sector_title"], "rank": c["rank"], "n": c["n"], "index": c["idx"],
                       "url": f"{SITE}/{c['sector']}/{c['slug']}/", "first": c["first_person"], "domains": c["domains"] or []} for c in comp],
        "people": [{"e": p["e"], "name": p["name"], "role": p["role"], "company": p["company"], "url": f"{SITE}/lyudi/{p['slug']}/"} for p in ppl],
    }
    return _index(data)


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
    """Текущий справочник: из базы, если расчет в нее загружен, иначе из файла (с обновлением с сайта не чаще раза в час)."""
    if _db["q"] is not None:
        if _db["data"] is None or time.time() - _db["loaded_at"] > DB_TTL:
            try:
                d = _load_db()
            except Exception:
                d = None
            _db.update(data=d, loaded_at=time.time())
        if _db["data"] is not None:
            return _db["data"]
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


DOMAINS_FILE = os.environ.get("DOMAINS_FILE", os.path.join(os.path.dirname(os.path.abspath(LOCAL)), "domains_verified.json"))
_verified = {"data": None, "mtime": None}


def verified_domains():
    """Домены, проверенные по сайтам компаний (data/domains_verified.json). Только по ним связь подтверждается сама.
    Домены из справочника собираются автоматически (почта пресс-служб, ссылки в Instagram) и бывают чужими,
    поэтому без проверки они связь не подтверждают: такие заявки решает администратор."""
    try:
        mt = os.path.getmtime(DOMAINS_FILE)
    except OSError:
        return {}
    if _verified["data"] is None or _verified["mtime"] != mt:
        try:
            with open(DOMAINS_FILE, encoding="utf-8") as f:
                _verified.update(data=json.load(f).get("domains", {}), mtime=mt)
        except (OSError, ValueError):
            return {}
    return _verified["data"]


def domain_match(email, e):
    """Почта на проверенном домене компании (или его поддомене)? Для человека смотрим домены его компании."""
    ent = entity(e)
    if not ent:
        return False
    if e.startswith("p:"):
        ent = entity(ent.get("company") or "")
        if not ent:
            return False
    d = email_domain(email)
    for dom in verified_domains().get(ent["e"], []):
        dom = dom.lower().strip()
        if dom and (d == dom or d.endswith("." + dom)):
            return True
    return False
