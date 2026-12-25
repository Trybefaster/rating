"""Marco Travel: сервер мини-приложения, базы направлений и отелей, заявок и контент-машины. Адрес: marco.panpro.agency"""
import csv
import hashlib
import hmac
import io
import json
import os
import re
import sqlite3
import threading
import time
import urllib.request
from collections import defaultdict, deque
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

import sources
from threads_api import Threads, ThreadsError

HERE = Path(__file__).parent
DATA = Path(os.environ.get("MARCO_DATA", "/data"))
DB = DATA / "marco.db"
APP_DIR = Path(os.environ.get("MARCO_APP", HERE / "public"))
ADMIN = os.environ.get("MARCO_ADMIN_SHA256", "").strip().lower()
FORWARD = os.environ.get("MARCO_LEADS_FORWARD", "")  # прежний приём заявок в Google: оттуда идут уведомления в бота и строка в таблице
KEEP_DAYS = int(os.environ.get("MARCO_KEEP_LEADS_DAYS", "365"))
VERSION = os.environ.get("APP_VERSION", "dev") or "dev"
ALMATY = timezone(timedelta(hours=5))
FEATURE_MIN = 0.5  # признаки отеля с меньшей уверенностью наружу не отдаём
now = lambda: datetime.now(ALMATY).isoformat(timespec="seconds")
clean = lambda v, n: re.sub(r"\s+", " ", str("" if v is None else v)).strip()[:n]


@contextmanager
def db():
    c = sqlite3.connect(DB, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    try:
        with c:
            yield c
    finally:
        c.close()


def rows(sql, *a):
    with db() as c:
        return [dict(r) for r in c.execute(sql, a)]


def upsert(c, table, key, row):
    keys = [key] if isinstance(key, str) else key
    cols = list(row)
    sets = ",".join(f"{k}=excluded.{k}" for k in cols if k not in keys) or f"{keys[0]}=excluded.{keys[0]}"
    vals = [json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v for v in row.values()]
    c.execute(f"INSERT INTO {table}({','.join(cols)}) VALUES({','.join('?' * len(cols))}) ON CONFLICT({','.join(keys)}) DO UPDATE SET {sets}", vals)


def init():
    DATA.mkdir(parents=True, exist_ok=True)
    with db() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript((HERE / "schema.sql").read_text(encoding="utf-8"))
        # Справочники обновляются из репозитория при каждом запуске
        for name, key in SEED:
            for r in seed(HERE / "seed" / f"{name}.json"):
                upsert(c, name, key, r)
        # План, посты и операторы в открытом репозитории не лежат: на сервер их загружает POST /api/admin/import, здесь они есть только в рабочей папке
        for name in PRIVATE:
            put_private(c, name, seed(HERE / "seed-private" / f"{name}.json"))


SEED = (("destinations", "id"), ("hotels", "id"), ("hotel_features", ["hotel_id", "feature"]))
PRIVATE = {"operators": ("id", "name", "status", "contract", "api", "share_almaty", "note", "updated"),
           "plan": ("code", "date", "persona", "title", "about", "rubric", "place", "cta", "link", "viral", "status"),
           "posts": ("code", "channel", "text", "image", "publish_at", "status", "note")}
seed = lambda f: json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


def put_private(c, name, data):
    """Операторы обновляются, план и посты только добавляются: решения Фёдора не затираем. Согласованным пост отсюда стать не может."""
    n = 0
    for r in data:
        r = {k: r.get(k) for k in PRIVATE[name] if r.get(k) is not None}
        if name == "operators":
            upsert(c, name, "id", r)
            n += 1
            continue
        if name == "posts":
            if r.get("status") not in ("черновик", "на согласовании"):
                r["status"] = "черновик"
            if c.execute("SELECT 1 FROM posts WHERE code=? AND code<>''", (r.get("code", ""),)).fetchone():
                continue
            r["created"] = now()
        n += c.execute(f"INSERT OR IGNORE INTO {name}({','.join(r)}) VALUES({','.join('?' * len(r))})", list(r.values())).rowcount
    return n


# ---------- фоновые задачи ----------
def log(job, ok, n=0, note=""):
    with db() as c:
        c.execute("INSERT INTO sync_log(started,job,ok,rows,note) VALUES(?,?,?,?,?)", (now(), job, int(ok), n, note[:300]))
        c.execute("DELETE FROM sync_log WHERE id < (SELECT MAX(id) FROM sync_log) - 2000")


def job_tours():
    """Обновляет цены у подключённых операторов: девять направлений, три ближайших месяца."""
    for s in sources.ALL:
        if not s.connected():
            continue
        total, today = 0, datetime.now(ALMATY)
        try:
            for d in rows("SELECT id, season FROM destinations"):
                season = json.loads(d["season"])
                for k in range(3):
                    m = (today.month - 1 + k) % 12
                    if season[m] == 0:
                        continue
                    found = s.fetch(sources.Query(place=d["id"], month=m + 1, year=today.year + (today.month - 1 + k) // 12))
                    with db() as c:
                        for t in found:
                            t = {**t, "operator": s.name, "updated": now()}
                            t["id"] = hashlib.sha256("|".join(str(t.get(x, "")) for x in ("operator", "hotel", "date", "nights", "meal", "adults", "kids")).encode()).hexdigest()[:20]
                            upsert(c, "tours", "id", t)
                            total += 1
            log(f"туры: {s.name}", True, total)
        except Exception as e:
            log(f"туры: {s.name}", False, total, f"{type(e).__name__}: {e}")
    with db() as c:
        c.execute("DELETE FROM tours WHERE updated < ?", ((datetime.now(ALMATY) - timedelta(hours=36)).isoformat(),))


def job_forward():
    """Приложение отправляет заявку в Google само, сюда попадают только те, что не дошли. До 20 повторов."""
    if not FORWARD:
        return
    for r in rows("SELECT id, payload, tries FROM leads WHERE forwarded='ждёт' AND tries < 20 ORDER BY id LIMIT 20"):
        ok = False
        try:
            req = urllib.request.Request(FORWARD, data=r["payload"].encode(), headers={"Content-Type": "text/plain;charset=utf-8"})
            with urllib.request.urlopen(req, timeout=25) as x:
                ok = json.loads(x.read()).get("ok") is True
        except Exception as e:
            if r["tries"] == 0:
                log("заявка в Google", False, 0, f"{type(e).__name__}: {getattr(e, 'reason', e)}")
        with db() as c:
            c.execute("UPDATE leads SET forwarded=?, tries=tries+1 WHERE id=?", ("передана" if ok else "ждёт", r["id"]))


KEYFILE = DATA / "threads.json"  # продлённый ключ: отдельный файл, в ночные копии базы не попадает
mark = lambda t: hashlib.sha256(t.encode()).hexdigest()[:16]


def threads():
    """Ключ вводит владелец в marco.env. Если он уже продлевался здесь, берём продлённый; новый ключ в marco.env важнее старого продлённого."""
    t, u = os.environ.get("THREADS_TOKEN", ""), os.environ.get("THREADS_USER_ID", "")
    if t and KEYFILE.exists():
        k = json.loads(KEYFILE.read_text())
        t = k["token"] if k.get("from") == mark(t) else t
    return Threads(t, u) if t and u else None


def job_token():
    """Раз в неделю продлевает ключ Threads."""
    api = threads()
    if not api or (KEYFILE.exists() and json.loads(KEYFILE.read_text()).get("from") == mark(os.environ["THREADS_TOKEN"]) and time.time() - KEYFILE.stat().st_mtime < 7 * 86400):
        return
    try:
        token, sec = api.refresh()
    except ThreadsError as e:
        return log("Threads: ключ", False, 0, str(e))
    tmp = KEYFILE.with_suffix(".tmp")
    tmp.touch(mode=0o600)
    tmp.write_text(json.dumps({"from": mark(os.environ["THREADS_TOKEN"]), "token": token}))
    tmp.replace(KEYFILE)
    log("Threads: ключ", True, 0, f"действует ещё {sec // 86400} дней")


def job_publish():
    """Публикует только посты со статусом «согласован» и наступившим временем. Один пост за проход."""
    api = threads()
    if not api:
        return
    with db() as c:
        r = c.execute("SELECT id, text, image FROM posts WHERE channel='threads' AND status='согласован' AND approved_at IS NOT NULL AND publish_at <= ? ORDER BY publish_at LIMIT 1", (now(),)).fetchone()
        if not r or not c.execute("UPDATE posts SET status='публикуется' WHERE id=? AND status='согласован'", (r["id"],)).rowcount:
            return
    try:
        rid = api.publish(r["text"], r["image"])
        with db() as c:
            c.execute("UPDATE posts SET status='опубликован', remote_id=?, published_at=?, note='' WHERE id=?", (rid, now(), r["id"]))
        log("Threads: публикация", True, 1)
    except ThreadsError as e:  # повторно сам не публикует: лучше спросить, чем выложить дважды
        with db() as c:
            c.execute("UPDATE posts SET status='ошибка', note=? WHERE id=?", (str(e)[:300], r["id"]))
        log("Threads: публикация", False, 0, str(e))


def job_replies():
    """Собирает ответы и показатели постов за последние 14 дней. Имена авторов не храним: только отпечаток, чтобы считать людей."""
    api = threads()
    if not api:
        return
    since = (datetime.now(ALMATY) - timedelta(days=14)).isoformat()
    n = 0
    for p in rows("SELECT id, remote_id FROM posts WHERE status='опубликован' AND remote_id IS NOT NULL AND published_at > ?", since):
        try:
            rep, met = api.replies(p["remote_id"]), api.metrics(p["remote_id"])
        except ThreadsError as e:
            log("Threads: ответы", False, 0, str(e))
            continue
        with db() as c:
            for r in rep:
                n += c.execute("INSERT OR IGNORE INTO replies(id,post_id,author,text,ts,added) VALUES(?,?,?,?,?,?)",
                               (r["id"], p["id"], hashlib.sha256(r.get("username", "").encode()).hexdigest()[:12], r.get("text", "")[:2000], r.get("timestamp"), now())).rowcount
            c.execute("INSERT OR REPLACE INTO metrics(post_id,ts,views,likes,replies,reposts,quotes,shares) VALUES(?,?,?,?,?,?,?,?)",
                      (p["id"], now()[:13], *[met.get(k) for k in ("views", "likes", "replies", "reposts", "quotes", "shares")]))
    log("Threads: ответы", True, n)


def job_night():
    """Ночью: копия базы (храним 7) и удаление старых заявок."""
    d = DATA / "backup"
    d.mkdir(exist_ok=True)
    src = sqlite3.connect(DB)
    dst = sqlite3.connect(d / f"marco-{datetime.now(ALMATY):%Y%m%d}.db")
    with dst:
        src.backup(dst)
    src.close(), dst.close()
    for f in sorted(d.glob("marco-*.db"))[:-7]:
        f.unlink()
    with db() as c:
        gone = c.execute("DELETE FROM leads WHERE created < ?", ((datetime.now(ALMATY) - timedelta(days=KEEP_DAYS)).isoformat(),)).rowcount
    log("ночь: копия и чистка", True, gone)


JOBS = [(job_forward, 60), (job_publish, 60), (job_replies, 3600), (job_tours, 1800), (job_token, 86400), (job_night, 86400)]


def scheduler(stop):
    due = {f: time.time() + (5 if f in (job_forward, job_publish) else 60) for f, _ in JOBS}
    while not stop.wait(2):
        for f, every in JOBS:
            if time.time() >= due[f]:
                due[f] = time.time() + every
                try:
                    f()
                except Exception as e:
                    log(f.__name__, False, 0, f"{type(e).__name__}: {e}")


@asynccontextmanager
async def life(_):
    init()
    stop = threading.Event()
    if os.environ.get("MARCO_JOBS", "1") == "1":
        threading.Thread(target=scheduler, args=(stop,), daemon=True).start()
    yield
    stop.set()


app = FastAPI(title="Marco Travel", docs_url=None, redoc_url=None, openapi_url=None, lifespan=life)
hits = defaultdict(deque)


def limit(req, what, n, sec):
    ip = (req.headers.get("x-forwarded-for") or (req.client.host if req.client else "")).split(",")[-1].strip()
    q, t = hits[(what, ip)], time.time()
    while q and q[0] < t - sec:
        q.popleft()
    if len(q) >= n:
        raise HTTPException(429, "слишком часто")
    q.append(t)
    if len(hits) > 20000:
        hits.clear()


async def body(req, size=20000):
    raw = await req.body()
    if len(raw) > size:
        raise HTTPException(413, "слишком много данных")
    try:
        d = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "не JSON") from None
    if not isinstance(d, dict):
        raise HTTPException(400, "нужен объект")
    return d


def admin(req):
    key = req.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not ADMIN or not key or not hmac.compare_digest(hashlib.sha256(key.encode()).hexdigest(), ADMIN):
        raise HTTPException(401, "нужен ключ")


@app.exception_handler(HTTPException)
async def http_error(_, e):
    return JSONResponse({"ok": False, "error": e.detail}, status_code=e.status_code)


# ---------- открытая часть ----------
@app.get("/health")
def health():
    with db() as c:
        n = {t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("destinations", "hotels", "hotel_features", "tours", "plan", "posts")}
        wait = c.execute("SELECT COUNT(*) FROM leads WHERE forwarded='ждёт'").fetchone()[0] if FORWARD else 0
    return {"ok": True, "version": VERSION, "tables": n, "leads_waiting": wait, "sources": {s.id: s.connected() for s in sources.ALL}, "threads": bool(threads())}


@app.get("/api/destinations")
def destinations(month: int | None = None):
    out = []
    for r in rows("SELECT * FROM destinations"):
        for k in ("season", "why", "notes", "sources"):
            r[k] = json.loads(r[k] or "null")
        out.append(r)
    if month is not None:
        if not 1 <= month <= 12:
            raise HTTPException(422, "месяц от 1 до 12")
        out.sort(key=lambda r: (-r["season"][month - 1], r["hours"]))
    return {"checked": max((r["checked"] for r in out), default=""), "destinations": out}


@app.get("/api/hotels")
def hotels(place: str = "", want: str = ""):
    """Отели с признаками из отзывов. want - признаки через запятую: сортирует по тому, сколько из них подтверждено."""
    wants = [w for w in want.split(",") if re.fullmatch(r"[a-z]{2,12}", w)]
    hs = rows("SELECT id, name, place, area, stars, updated FROM hotels" + (" WHERE place=?" if place else ""), *([place] if place else []))
    fs = defaultdict(list)
    for f in rows("SELECT * FROM hotel_features WHERE confidence >= ?", FEATURE_MIN):
        f["sources"] = json.loads(f["sources"])
        fs[f.pop("hotel_id")].append(f)
    for h in hs:
        h["features"] = sorted(fs[h["id"]], key=lambda f: -f["confidence"])
        h["match"] = sum(f["value"] * f["confidence"] for f in h["features"] if f["feature"] in wants)
    return {"hotels": sorted(hs, key=lambda h: (-h["match"], h["name"]))}


@app.get("/api/tours")
def tours(place: str = "", month: int | None = None, nights: str = "", adults: int = 2, kids: str = "", budget: int = 0, stars: str = "", meal: str = ""):
    on = [s.name for s in sources.ALL if s.connected()]
    if not on:
        return {"source": None, "updated": "", "tours": [], "note": "Живых цен пока нет: доступ туроператоров не подключён"}
    sql, a = "SELECT operator, hotel, stars, place, date, nights, meal, price, currency, url, updated FROM tours WHERE date >= ?", [now()[:10]]
    places = [p for p in place.split(",") if re.fullmatch(r"[a-z]{2,12}", p)]
    if places:
        sql += f" AND place IN ({','.join('?' * len(places))})"
        a += places
    if month:
        sql += " AND CAST(substr(date,6,2) AS INTEGER)=?"
        a.append(month)
    m = re.fullmatch(r"(\d{1,2})(?:-(\d{1,2})|\+)", nights)
    if m:
        sql += " AND nights BETWEEN ? AND ?"
        a += [int(m[1]), int(m[2] or 60)]
    if budget and budget < 99999:
        sql += " AND price <= ?"
        a.append(budget * 1000)
    if stars.isdigit():
        sql += " AND stars >= ?"
        a.append(int(stars))
    if meal:
        sql += " AND meal LIKE ?"
        a.append(f"%{meal[:30]}%")
    r = rows(sql + " ORDER BY price LIMIT 30", *a)
    return {"source": ", ".join(on), "updated": max((x["updated"] for x in r), default=""), "tours": r}


@app.post("/api/leads")
async def lead(req: Request):
    """Тот же формат, что у приёма в Google. Приложение шлёт заявку в Google и копию сюда: sent=да - дошла, sent=нет - передать должен сервер."""
    limit(req, "lead", 12, 3600)
    d = await body(req)
    r = dict(tour=clean(d.get("tour"), 60), name=clean(d.get("name"), 100), phone=clean(d.get("phone"), 30), people=clean(d.get("people"), 10), comment=clean(d.get("comment"), 1000),
             tg_id=clean(d.get("tg_id"), 20), tg_username=clean(d.get("tg_username"), 40), kind=clean(d.get("tour_id"), 20) or "tour")
    if not r["tour"] or not r["name"] or len(re.sub(r"\D", "", r["phone"])) < 10:
        return {"ok": False, "error": "invalid"}
    m = re.search(r"Откуда: ([A-Za-z0-9-]{1,40})", r["comment"])
    keep = {k: d.get(k, "") for k in ("tour", "tour_id", "name", "phone", "people", "comment", "tg_id", "tg_username", "init_data")}
    with db() as c:
        c.execute("INSERT INTO leads(created,src,forwarded,payload," + ",".join(r) + ") VALUES(?,?,?,?," + ",".join("?" * len(r)) + ")",
                  (now(), m[1] if m else "", "передана" if d.get("sent") == "да" else "ждёт", json.dumps(keep, ensure_ascii=False), *r.values()))
    return {"ok": True}


EVENTS = {"open", "pop", "exo", "check", "season", "when", "where", "who", "wish", "ask", "lead", "lead_check", "test"}


@app.post("/api/events")
async def event(req: Request):
    """Обезличенные счётчики по дням: какой шаг и с какой ссылки. Ни адресов, ни номеров, ни имён."""
    limit(req, "event", 400, 3600)
    d = await body(req, 500)
    if d.get("e") in EVENTS:
        src = clean(d.get("src"), 40)
        src = src if re.fullmatch(r"[A-Za-z0-9-]*", src) else ""
        with db() as c:
            c.execute("INSERT INTO events(day,event,src,tg,n) VALUES(?,?,?,?,1) ON CONFLICT(day,event,src,tg) DO UPDATE SET n=n+1", (now()[:10], d["e"], src, 1 if d.get("tg") else 0))
    return {"ok": True}


def num(v, lo, hi):
    try:
        v = int(v)
    except (TypeError, ValueError):
        return None
    return v if lo <= v <= hi else None


@app.post("/api/trips")
async def trip(req: Request):
    """«Сколько вышло». Показываем только после проверки человеком."""
    limit(req, "trip", 6, 3600)
    d = await body(req)
    place, tour = clean(d.get("place"), 40), num(d.get("tour_cost"), 10_000, 50_000_000)
    if not place or tour is None:
        raise HTTPException(422, "нужны место и цена тура в тенге")
    note = re.sub(r"\+?\d[\d\s()-]{8,}\d|\S+@\S+|@\w+", "[убрано]", clean(d.get("note"), 400))  # телефоны, почта и ники в открытую таблицу не попадают
    with db() as c:
        c.execute("INSERT INTO trips(created,place,month,nights,people,tour_cost,spent,note) VALUES(?,?,?,?,?,?,?,?)",
                  (now(), place, num(d.get("month"), 1, 12), num(d.get("nights"), 1, 120), clean(d.get("people"), 40), tour, num(d.get("spent"), 0, 50_000_000), note))
    return {"ok": True}


@app.get("/api/trips")
def trips():
    r = rows("SELECT place, month, nights, people, tour_cost, spent, note FROM trips WHERE status='проверена' ORDER BY id DESC LIMIT 500")
    by = defaultdict(list)
    for x in r:
        by[x["place"]].append(x["tour_cost"] + (x["spent"] or 0))
    med = lambda v: sorted(v)[len(v) // 2] if len(v) % 2 else sum(sorted(v)[len(v) // 2 - 1:len(v) // 2 + 1]) // 2
    return {"count": len(r), "trips": r, "medians": {k: {"trips": len(v), "total": med(v)} for k, v in by.items() if len(v) >= 3}}


# ---------- служебная часть, по ключу ----------
@app.get("/api/admin/summary")
def summary(req: Request, days: int = 30):
    admin(req)
    since = (datetime.now(ALMATY) - timedelta(days=min(max(days, 1), 365))).isoformat()
    ev = rows("SELECT src, event, SUM(n) AS n FROM events WHERE day >= ? GROUP BY src, event", since[:10])
    by = defaultdict(dict)
    for e in ev:
        by[e["src"] or "без метки"][e["event"]] = e["n"]
    for x in rows("SELECT src, COUNT(*) AS n FROM leads WHERE created >= ? GROUP BY src", since):
        by[x["src"] or "без метки"]["заявки"] = x["n"]
    return {"since": since[:10], "leads": rows("SELECT id, created, kind, tour, name, phone, people, comment, tg_username, src, status, forwarded FROM leads WHERE created >= ? ORDER BY id DESC LIMIT 200", since),
            "sources": by, "jobs": rows("SELECT job, ok, rows, note, MAX(started) AS last FROM sync_log GROUP BY job"), "trips_new": rows("SELECT * FROM trips WHERE status='новая'")}


@app.get("/api/admin/posts")
def posts(req: Request, status: str = ""):
    admin(req)
    p = rows("SELECT * FROM posts" + (" WHERE status=?" if status else "") + " ORDER BY COALESCE(publish_at,'9'), id", *([status] if status else []))
    for x in p:
        m = rows("SELECT * FROM metrics WHERE post_id=? ORDER BY ts DESC LIMIT 1", x["id"])
        x["metrics"] = m[0] if m else None
    return {"posts": p}


@app.post("/api/admin/posts")
async def post_edit(req: Request):
    """Действия: add, edit, approve, reject. Публикуется только согласованное; правка согласованного поста снимает согласование."""
    admin(req)
    d = await body(req)
    act = d.get("action")
    with db() as c:
        if act == "add":
            if not clean(d.get("text"), 5000):
                raise HTTPException(422, "пустой текст")
            i = c.execute("INSERT INTO posts(code,channel,text,image,publish_at,status,created) VALUES(?,?,?,?,?,'на согласовании',?)",
                          (clean(d.get("code"), 20), clean(d.get("channel"), 20) or "threads", str(d["text"]).strip()[:5000], clean(d.get("image"), 300), d.get("publish_at"), now())).lastrowid
            return {"ok": True, "id": i}
        r = c.execute("SELECT * FROM posts WHERE id=?", (d.get("id"),)).fetchone()
        if not r:
            raise HTTPException(404, "нет такого поста")
        if r["status"] in ("публикуется", "опубликован"):
            raise HTTPException(409, "пост уже вышел")
        if act == "edit":
            c.execute("UPDATE posts SET text=?, image=?, publish_at=?, status='на согласовании', approved_by=NULL, approved_at=NULL WHERE id=?",
                      (str(d.get("text", r["text"])).strip()[:5000], clean(d.get("image", r["image"]), 300), d.get("publish_at", r["publish_at"]), r["id"]))
        elif act == "approve":
            who, at = clean(d.get("by"), 60), d.get("publish_at") or r["publish_at"]
            if not who or not at:
                raise HTTPException(422, "нужно, кто согласовал и когда публиковать")
            if "[" in r["text"]:
                raise HTTPException(422, "в тексте остались места для заполнения")
            if r["channel"] == "threads" and len(r["text"]) > 500:
                raise HTTPException(422, "для Threads можно до 500 знаков")
            c.execute("UPDATE posts SET status='согласован', approved_by=?, approved_at=?, publish_at=?, note='' WHERE id=?", (who, now(), at, r["id"]))
        elif act == "reject":
            c.execute("UPDATE posts SET status='отклонён', note=? WHERE id=?", (clean(d.get("note"), 300), r["id"]))
        else:
            raise HTTPException(422, "действия: add, edit, approve, reject")
    return {"ok": True}


@app.get("/api/admin/replies")
def get_replies(req: Request, days: int = 7):
    admin(req)
    since = (datetime.now(ALMATY) - timedelta(days=min(max(days, 1), 90))).isoformat()
    return {"replies": rows("SELECT r.id, r.post_id, r.text, r.topic, r.ts, p.code, substr(p.text,1,80) AS post FROM replies r JOIN posts p ON p.id=r.post_id WHERE r.added >= ? ORDER BY r.ts", since)}


@app.post("/api/admin/insights")
async def add_insight(req: Request):
    admin(req)
    d = await body(req)
    with db() as c:
        for x in d.get("topics", []):
            c.execute("UPDATE replies SET topic=? WHERE id=?", (clean(x.get("topic"), 60), str(x.get("id"))))
        if d.get("text"):
            c.execute("INSERT INTO insights(week,text,created) VALUES(?,?,?)", (clean(d.get("week"), 10) or now()[:10], str(d["text"])[:8000], now()))
    return {"ok": True}


@app.post("/api/admin/trips")
async def trip_check(req: Request):
    admin(req)
    d = await body(req)
    if d.get("status") not in ("проверена", "отклонена"):
        raise HTTPException(422, "статус: проверена или отклонена")
    with db() as c:
        return {"ok": bool(c.execute("UPDATE trips SET status=? WHERE id=?", (d["status"], d.get("id"))).rowcount)}


@app.post("/api/admin/features")
async def features(req: Request):
    """Приём разбора отзывов: {hotel:{id,name,place,area,stars,links}, features:[{feature,value,confidence,mentions,note,months,sources,seen_from,seen_to}], reviews:[{source,url,published,gist,tags}]}"""
    admin(req)
    d = await body(req, 400_000)
    h = d.get("hotel") or {}
    if not re.fullmatch(r"[a-z0-9-]{3,60}", str(h.get("id", ""))) or not h.get("name") or not h.get("place"):
        raise HTTPException(422, "нужны id, название и направление отеля")
    try:
        with db() as c:
            upsert(c, "hotels", "id", {"id": h["id"], "name": clean(h["name"], 120), "place": h["place"], "area": clean(h.get("area"), 80), "stars": num(h.get("stars"), 1, 5), "links": h.get("links") or [], "updated": now()})
            for f in d.get("features", []):
                if not f.get("sources"):
                    raise HTTPException(422, f"признак {f.get('feature')} без источника")
                upsert(c, "hotel_features", ["hotel_id", "feature"], {"hotel_id": h["id"], "feature": clean(f["feature"], 12), "value": int(f["value"]), "confidence": float(f["confidence"]), "mentions": int(f.get("mentions", 0)),
                       "note": clean(f.get("note"), 300), "months": clean(f.get("months"), 60), "sources": f["sources"], "seen_from": f.get("seen_from"), "seen_to": f.get("seen_to"), "updated": now()})
            for r in d.get("reviews", []):
                c.execute("INSERT OR IGNORE INTO reviews_raw(hotel_id,source,url,published,gist,tags,added) VALUES(?,?,?,?,?,?,?)",
                          (h["id"], clean(r.get("source"), 40), clean(r.get("url"), 400), r.get("published"), clean(r.get("gist"), 500), json.dumps(r.get("tags") or [], ensure_ascii=False), now()))
    except (sqlite3.IntegrityError, KeyError, TypeError, ValueError) as e:
        raise HTTPException(422, f"данные не приняты: {e}") from None
    return {"ok": True}


@app.post("/api/admin/import/{table}")
async def import_table(req: Request, table: str):
    """Загрузка плана, постов и операторов: {rows:[...]}. Уже согласованное и вышедшее не меняется."""
    admin(req)
    if table not in PRIVATE:
        raise HTTPException(404, "загрузить можно: " + ", ".join(PRIVATE))
    d = await body(req, 2_000_000)
    try:
        with db() as c:
            return {"ok": True, "added": put_private(c, table, d.get("rows") or [])}
    except (sqlite3.Error, AttributeError, TypeError) as e:
        raise HTTPException(422, f"данные не приняты: {e}") from None


TABLES = ("destinations", "operators", "hotels", "hotel_features", "reviews_raw", "plan", "posts", "replies", "metrics", "insights", "trips", "events", "sync_log")


@app.get("/api/admin/export/{table}")
def export(req: Request, table: str, form: str = "json"):
    """Выгрузка таблицы для Claude или Excel. Заявок с телефонами здесь нет: они только в summary."""
    admin(req)
    if table not in TABLES:
        raise HTTPException(404, "нет такой таблицы")
    r = rows(f"SELECT * FROM {table}")
    if form == "csv":
        f = io.StringIO()
        w = csv.DictWriter(f, fieldnames=list(r[0]) if r else ["пусто"])
        w.writeheader(), w.writerows(r)
        return PlainTextResponse("\ufeff" + f.getvalue(), media_type="text/csv; charset=utf-8")
    return {"table": table, "rows": r}


@app.get("/config.js")
def config():
    """Настройки приложения: заявка идёт прямо в Google, как и раньше, а копия, туры и события - на этот сервер."""
    api, copy = (FORWARD, "/api/leads") if FORWARD else ("/api/leads", "")
    return PlainTextResponse(f"window.MARCO_API={json.dumps(api)};\nwindow.MARCO_COPY={json.dumps(copy)};\nwindow.MARCO_TOURS_API='/api/tours';\nwindow.MARCO_EVENTS='/api/events';\n", media_type="text/javascript; charset=utf-8", headers={"Cache-Control": "no-cache"})


if APP_DIR.exists():
    app.mount("/", StaticFiles(directory=APP_DIR, html=True), name="app")
