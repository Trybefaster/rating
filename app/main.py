"""Личный кабинет рейтинга публичности (lk.rating.panpro.agency).

Вход по коду на почту, «Моя компания» с подтверждением по корпоративной почте, загрузка логотипа и фото
с согласием, 5 конкурентов, заявки на уточнение данных, удаление (с кодом на корпоративную почту) и добавление компании,
добавление аккаунта Instagram в рейтинг, передача всех заявок в amoCRM, страница администратора.
Персональные данные хранятся в PostgreSQL на сервере в Казахстане.
"""
import csv
import hashlib
import io
import json
import logging
import os
import re
import secrets
import sys
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from PIL import Image, ImageOps
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

import amo
import catalog
import mail

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("lk")

HERE = os.path.dirname(os.path.abspath(__file__))
DB_URL = os.environ.get("DATABASE_URL", "postgresql://lk:lk@localhost:5432/lk")
SECRET = os.environ.get("APP_SECRET", "")
DEV = os.environ.get("DEV") == "1"
if not SECRET:
    if not DEV:
        raise SystemExit("APP_SECRET не задан")
    SECRET = "dev-secret"
BASE_URL = os.environ.get("BASE_URL", "https://lk.rating.panpro.agency").rstrip("/")
SITE_URL = os.environ.get("SITE_URL", "https://rating.panpro.agency").rstrip("/")
NOTIFY = os.environ.get("NOTIFY_EMAIL", "fedor@panpro.agency")
# Первая настройка без входа на сервер: владелец открывает страницу с одноразовым ключом и сам вводит ключ почты.
# Страница работает, пока администратор ни разу не вошел в кабинет; дальше ключи меняются только в /admin.
SETUP_TOKEN = os.environ.get("SETUP_TOKEN", "").strip()
ADMINS = {x.strip().lower() for x in os.environ.get("ADMIN_EMAILS", "fedor@panpro.agency").split(",") if x.strip()}
MEDIA = os.environ.get("MEDIA_DIR", "/data/media")
STATE = os.environ.get("STATE_DIR", "/state")
VERSION = os.environ.get("APP_VERSION", "dev")
for _d in ("pending", "pub"):
    os.makedirs(os.path.join(MEDIA, _d), exist_ok=True)

pool = None


@asynccontextmanager
async def lifespan(_app):
    global pool
    pool = ConnectionPool(DB_URL, min_size=1, max_size=8, kwargs={"row_factory": dict_row, "autocommit": True}, open=False)
    pool.open(wait=True, timeout=60)
    migrate()
    catalog.use_db(q)
    mail.use_settings(lambda: setting("secret:resend"))
    amo.use_settings(lambda: setting("secret:amo"))
    cleanup()
    _stop.clear()
    worker = None
    if os.environ.get("CRM_WORKER", "1") != "0":
        worker = threading.Thread(target=crm_worker, name="crm", daemon=True)
        worker.start()
    yield
    _stop.set()
    if worker:
        worker.join(timeout=5)
    pool.close()


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static")
app.mount("/media/pub", StaticFiles(directory=os.path.join(MEDIA, "pub")), name="media")
T = Jinja2Templates(directory=os.path.join(HERE, "templates"))
T.env.globals.update(SITE=SITE_URL, BASE=BASE_URL)

COOKIE_S, COOKIE_C = "lk_s", "lk_c"
# куда вернуть человека после входа: страница компании или человека либо PDF-паспорт
NEXT_RE = re.compile(r"^(?:[cp]:[a-z0-9/_-]+|pdf:[a-z]+-[a-z0-9-]+)$")


def next_entity(nxt):
    """Сущность рейтинга, с которой человек пришел: "pdf:eda-danone" -> "c:eda/danone"."""
    if (nxt or "").startswith("pdf:"):
        sector, _, slug = nxt[4:].partition("-")
        return f"c:{sector}/{slug}"
    return nxt
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[a-z0-9.-]{1,190}\.[a-z]{2,24}$")
SESSION_DAYS = 30
MAX_UPLOAD = 5 * 1024 * 1024


# --- база: применяем миграции при старте
def migrate():
    with pool.connection() as c:
        c.execute("select pg_advisory_lock(727272)")  # два процесса приложения не применяют миграции одновременно
        try:
            _migrate(c)
        finally:
            c.execute("select pg_advisory_unlock(727272)")


def _migrate(c):
    if True:
        c.execute("create table if not exists schema_migrations (name text primary key, at timestamptz default now())")
        done = {r["name"] for r in c.execute("select name from schema_migrations").fetchall()}
        mdir = os.path.join(HERE, "migrations")
        for name in sorted(os.listdir(mdir)):
            if name.endswith(".sql") and name not in done:
                with c.transaction():
                    c.execute(open(os.path.join(mdir, name), encoding="utf-8").read())
                    c.execute("insert into schema_migrations (name) values (%s)", (name,))
                log.info("миграция применена: %s", name)


def cleanup():
    """Удаляем отработавшее: старые коды входа, истекшие сессии, события частоты старше двух суток."""
    q("delete from login_codes where created_at < now() - interval '1 day'")
    q("delete from sessions where expires_at < now()")
    q("delete from rate_events where at < now() - interval '2 days'")
    q("delete from requests where status='email_pending' and created_at < now() - interval '2 days'")


def q(sql, args=(), one=False):
    with pool.connection() as c:
        cur = c.execute(sql, args)
        if cur.description is None:
            return None
        return cur.fetchone() if one else cur.fetchall()


def audit(actor, action, details=None):
    q("insert into audit_log (actor, action, details) values (%s, %s, %s)", (actor, action, Jsonb(details or {})))


# --- amoCRM: каждое событие сначала ложится в очередь в базе, отправляет фоновый поток
_stop = threading.Event()


def crm(kind, payload):
    """Ставим заявку в очередь для amoCRM. Без токена она ждет в базе и уйдет, когда токен появится."""
    try:
        q("insert into crm_outbox (kind, payload) values (%s, %s)", (kind, Jsonb({k: v for k, v in payload.items() if v not in (None, "")})))
    except Exception:
        log.exception("crm: не удалось поставить в очередь")


def setting(key, value=None):
    if value is None:
        r = q("select value from settings where key=%s", (key,), one=True)
        return r["value"] if r else None
    q("insert into settings (key, value) values (%s, %s) on conflict (key) do update set value=excluded.value, updated_at=now()", (key, Jsonb(value)))
    return value


def crm_run_once(transport=None):
    """Одна итерация: при первом подключении создаем воронки и поля, затем отправляем до 10 заявок. Возвращает число отправленных."""
    if not amo.enabled():
        return 0
    with pool.connection() as c:
        c.execute("select pg_advisory_lock(727273)")  # два процесса приложения не создают воронки дважды
        try:
            ids = amo.setup(lambda: setting("amo"), lambda v: setting("amo", v), transport)
        finally:
            c.execute("select pg_advisory_unlock(727273)")
    sent = 0
    with pool.connection() as c:
        with c.transaction():
            rows = c.execute("select * from crm_outbox where status='pending' and next_at<=now() order by id limit 10 for update skip locked").fetchall()
            for r in rows:
                try:
                    lead = amo.push(r["kind"], r["payload"], ids, transport)
                    c.execute("update crm_outbox set status='sent', amo_lead_id=%s, sent_at=now(), last_error=null where id=%s", (lead, r["id"]))
                    sent += 1
                except Exception as e:
                    n = r["attempts"] + 1
                    c.execute("update crm_outbox set attempts=%s, status=%s, last_error=%s, next_at=now() + make_interval(secs => %s) where id=%s",
                              (n, "failed" if n >= 12 else "pending", str(e)[:500], min(60 * 2 ** n, 6 * 3600), r["id"]))
                    log.warning("crm: заявка %s не отправлена: %s", r["id"], e)
    return sent


def crm_worker():
    while not _stop.wait(20):
        try:
            crm_run_once()
        except Exception as e:
            log.warning("crm: сбой отправки: %s", e)


# --- безопасность: частота, хэши, сессии, CSRF
def h(*parts):
    return hashlib.sha256(("|".join([SECRET, *map(str, parts)])).encode()).hexdigest()


def ip_of(req: Request):
    return (req.headers.get("x-forwarded-for") or (req.client.host if req.client else "")).split(",")[0].strip()


def rate_ok(key, limit, seconds):
    """Не больше limit событий по ключу за seconds. Ключи хранятся хэшем, без почты и адреса в открытом виде."""
    k = h("rate", key)
    n = q("select count(*) n from rate_events where key=%s and at > now() - make_interval(secs => %s)", (k, seconds), one=True)["n"]
    if n >= limit:
        return False
    q("insert into rate_events (key) values (%s)", (k,))
    return True


def current_user(req: Request):
    tok = req.cookies.get(COOKIE_S)
    if not tok:
        return None, None
    s = q("select s.csrf, u.* from sessions s join users u on u.id=s.user_id where s.token_hash=%s and s.expires_at>now()", (h("s", tok),), one=True)
    if not s:
        return None, None
    return s, s["csrf"]


def csrf_value(req: Request, csrf_session):
    return csrf_session or req.cookies.get(COOKIE_C) or ""


def csrf_ok(req: Request, form_token, csrf_session):
    want = csrf_session or req.cookies.get(COOKIE_C)
    return bool(want) and secrets.compare_digest(str(want), str(form_token or ""))


def render(req: Request, name, ctx=None, status=200, user=None, csrf=None):
    ctx = dict(ctx or {})
    if user is None and csrf is None:
        user, csrf = current_user(req)
    new_cookie = None
    token = csrf_value(req, csrf)
    if not token:
        token = new_cookie = secrets.token_urlsafe(24)
    ctx.update(request=req, user=user, csrf=token)
    resp = T.TemplateResponse(req, name, ctx, status_code=status)
    if new_cookie:
        resp.set_cookie(COOKIE_C, new_cookie, httponly=True, secure=not DEV, samesite="lax", max_age=86400)
    return resp


def redirect(url):
    return RedirectResponse(url, status_code=303)


@app.middleware("http")
async def _headers(req: Request, call_next):
    # заголовки защиты дублируем на случай работы без Caddy
    resp = await call_next(req)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Content-Security-Policy",
                            "default-src 'self'; img-src 'self' data:; style-src 'self' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
                            "script-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'self'")
    return resp


def norm_email(s):
    return (s or "").strip().lower()


def clean(s, n=500):
    return re.sub(r"[\x00-\x08\x0b-\x1f]", "", (s or "").strip())[:n]


# --- служебное
@app.get("/health")
def health():
    db = True
    try:
        q("select 1")
    except Exception:
        db = False
    backup = None
    try:
        backup = open(os.path.join(STATE, "backup_last"), encoding="utf-8").read().strip()
    except Exception:
        pass
    return {"ok": db, "version": VERSION, "db": db, "mail": mail.configured(), "crm": amo.enabled(), "backup_last": backup,
            "catalog": catalog.get().get("version", ""), "time": datetime.now(timezone.utc).isoformat(timespec="seconds")}


@app.get("/robots.txt", response_class=PlainTextResponse)
def robots():
    return "User-agent: *\nDisallow: /\n"


@app.get("/api/public/media.json")
def public_media():
    rows = q("select entity, kind, file, source from media where status='approved' order by decided_at")
    out = {}
    for r in rows:
        out.setdefault(r["entity"], {})[r["kind"]] = {"url": f"{BASE_URL}/media/pub/{r['file']}", "source": r["source"] or ""}
    return JSONResponse(out, headers={"Access-Control-Allow-Origin": SITE_URL, "Cache-Control": "public, max-age=300"})


@app.get("/api/public/exclusions.json")
def public_exclusions():
    rows = q("select entity, created_at from exclusions order by created_at")
    return JSONResponse({"entities": [r["entity"] for r in rows],
                         "updated": rows[-1]["created_at"].isoformat(timespec="seconds") if rows else None},
                        headers={"Access-Control-Allow-Origin": SITE_URL, "Cache-Control": "public, max-age=300"})


# --- вход по коду на почту
@app.get("/", response_class=HTMLResponse)
def home(req: Request):
    user, csrf = current_user(req)
    if user:
        return redirect("/kabinet")
    return render(req, "home.html", user=user, csrf=csrf)


def setup_open(token):
    return bool(len(SETUP_TOKEN) >= 24 and secrets.compare_digest(token or "", SETUP_TOKEN) and not setting("setup_done"))


@app.get("/pervaya-nastroyka/{token}", response_class=HTMLResponse)
def setup_form(req: Request, token: str):
    if not setup_open(token):
        return render(req, "error.html", {"title": "Страница не найдена", "text": "Первая настройка уже выполнена или ссылка неверна."}, 404)
    return render(req, "setup.html", {"token": token, "mail_on": mail.configured(), "notify": NOTIFY, "sender_default": mail.FROM})


@app.post("/pervaya-nastroyka/{token}", response_class=HTMLResponse)
def setup_save(req: Request, token: str, key: str = Form(""), sender: str = Form("")):
    if not rate_ok("setup:" + ip_of(req), 12, 3600) or not setup_open(token):
        return render(req, "error.html", {"title": "Страница не найдена", "text": "Первая настройка уже выполнена или ссылка неверна."}, 404)
    key = (key or "").strip()
    sender = clean(sender, 120)
    ctx = {"token": token, "mail_on": mail.configured(), "notify": NOTIFY, "sender_default": mail.FROM}
    if not re.fullmatch(r"re_[A-Za-z0-9_-]{16,120}", key):
        return render(req, "setup.html", {**ctx, "err": "Ключ Resend начинается с re_ и не содержит пробелов. Скопируйте его целиком."}, 400)
    ok, why = mail.send(NOTIFY, "Рейтинг публичности: почта кабинета подключена",
                        "Это проверочное письмо. Вход в кабинет по коду теперь работает: " + BASE_URL + "/vhod",
                        key=key, sender=sender or None, detail=True)
    if not ok:
        return render(req, "setup.html", {**ctx, "err": "Проверочное письмо не ушло, ключ не сохранен. " + why}, 400)
    setting("secret:resend", {"key": key, **({"from": sender} if sender else {})})
    audit(None, "mail_key_set", {"via": "setup"})
    return render(req, "setup.html", {**ctx, "done": True, "mail_on": True})


@app.post("/admin/klyuchi")
def admin_keys(req: Request, what: str = Form(""), key: str = Form(""), sender: str = Form(""), subdomain: str = Form(""),
               token: str = Form(""), csrf: str = Form("")):
    """Заменить ключ почты или подключить amoCRM. Значения только записываются: на страницах они не показываются."""
    user, cs = need_admin(req)
    if not user or not csrf_ok(req, csrf, cs):
        return redirect("/admin")
    if what == "mail":
        key, sender = (key or "").strip(), clean(sender, 120)
        if not re.fullmatch(r"re_[A-Za-z0-9_-]{16,120}", key):
            return redirect("/admin?err=mailkey#klyuchi")
        ok, _why = mail.send(user["email"], "Рейтинг публичности: ключ почты заменен", "Это проверочное письмо: новый ключ работает.",
                             key=key, sender=sender or None, detail=True)
        if not ok:
            return redirect("/admin?err=mailsend#klyuchi")
        setting("secret:resend", {"key": key, **({"from": sender} if sender else {})})
        audit(user["id"], "mail_key_set", {"via": "admin"})
        return redirect("/admin?ok=mail#klyuchi")
    if what == "amo":
        sub = re.sub(r"^https?://", "", (subdomain or "").strip().lower()).split("/")[0]
        tok = (token or "").strip()
        if not re.fullmatch(r"[a-z0-9-]{2,60}(?:\.(?:amocrm\.ru|amocrm\.com|kommo\.com))?", sub) or not (40 <= len(tok) <= 4000) or re.search(r"\s", tok):
            return redirect("/admin?err=amo#klyuchi")
        setting("secret:amo", {"subdomain": sub, "token": tok})
        setting("amo", {})  # воронки и поля найдем заново под новым подключением
        audit(user["id"], "amo_key_set")
        return redirect("/admin?ok=amo#klyuchi")
    return redirect("/admin#klyuchi")


@app.get("/vhod", response_class=HTMLResponse)
def login_form(req: Request, e: str = ""):
    return render(req, "vhod.html", {"next": e})


@app.post("/vhod")
def login_send(req: Request, email: str = Form(""), csrf: str = Form(""), next: str = Form("")):
    if not csrf_ok(req, csrf, None):
        return render(req, "vhod.html", {"err": "Страница устарела. Обновите ее и попробуйте еще раз.", "email": email}, 400)
    email = norm_email(email)
    if not EMAIL_RE.match(email):
        return render(req, "vhod.html", {"err": "Проверьте адрес почты: в нем должен быть знак @ и домен, например name@company.kz.", "email": email}, 400)
    ip = ip_of(req)
    if not rate_ok("code-mail:" + email, 5, 3600) or not rate_ok("code-ip:" + ip, 20, 3600):
        return render(req, "vhod.html", {"err": "Слишком много запросов кода. Попробуйте через час.", "email": email}, 429)
    code = f"{secrets.randbelow(10 ** 6):06d}"
    q("insert into login_codes (email, code_hash, expires_at) values (%s, %s, now() + interval '10 minutes')", (email, h("code", email, code)))
    ok = mail.send(email, f"Код входа: {code}",
                   f"Код для входа в личный кабинет рейтинга публичности: {code}\n\nКод действует 10 минут. "
                   f"Если вы не запрашивали вход, просто удалите это письмо.\n\n{BASE_URL}")
    if not ok:
        return render(req, "vhod.html", {"err": "Не удалось отправить письмо. Попробуйте через несколько минут или напишите на " + NOTIFY + ".", "email": email}, 502)
    resp = redirect("/vhod/kod" + ("?e=" + next if next and NEXT_RE.match(next) else ""))
    resp.set_cookie("lk_e", email, httponly=True, secure=not DEV, samesite="lax", max_age=900)
    return resp


@app.get("/vhod/kod", response_class=HTMLResponse)
def code_form(req: Request, e: str = ""):
    email = req.cookies.get("lk_e", "")
    if not email:
        return redirect("/vhod")
    return render(req, "kod.html", {"email": email, "next": e})


@app.post("/vhod/kod")
def code_check(req: Request, code: str = Form(""), csrf: str = Form(""), consent: str = Form(""), next: str = Form("")):
    email = norm_email(req.cookies.get("lk_e", ""))
    if not email:
        return redirect("/vhod")
    if not csrf_ok(req, csrf, None):
        return render(req, "kod.html", {"email": email, "err": "Страница устарела. Обновите ее и введите код еще раз."}, 400)
    user = q("select * from users where email=%s", (email,), one=True)
    if not user and not consent:
        return render(req, "kod.html", {"email": email, "err": "Чтобы создать кабинет, отметьте согласие на обработку данных.", "code": code}, 400)
    row = q("select * from login_codes where email=%s and not used and expires_at>now() order by created_at desc limit 1", (email,), one=True)
    code = re.sub(r"\D", "", code or "")
    if not row or row["attempts"] >= 5:
        return render(req, "kod.html", {"email": email, "err": "Код устарел или попыток больше нет. Запросите новый код."}, 400)
    if not secrets.compare_digest(row["code_hash"], h("code", email, code)):
        q("update login_codes set attempts=attempts+1 where id=%s", (row["id"],))
        left = 4 - row["attempts"]
        return render(req, "kod.html", {"email": email, "err": f"Код не подходит. Осталось попыток: {max(left, 0)}."}, 400)
    q("update login_codes set used=true where id=%s", (row["id"],))
    if not user:
        user = q("insert into users (email, consent_at, is_admin) values (%s, now(), %s) returning *", (email, email in ADMINS), one=True)
        audit(user["id"], "user_created")
        ent0 = catalog.entity(next_entity(next)) if next and NEXT_RE.match(next) else None
        crm("registration", {"email": email, "entity_name": ent0["name"] if ent0 else None, "page": ent0.get("url") if ent0 else None,
                             "source": "PDF-паспорт" if (next or "").startswith("pdf:") else None})
    else:
        q("update users set last_login=now(), is_admin=%s where id=%s", (email in ADMINS, user["id"]))
    if email in ADMINS and not setting("setup_done"):
        setting("setup_done", {"at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        audit(user["id"], "setup_done")
    tok = secrets.token_urlsafe(32)
    q("insert into sessions (token_hash, user_id, csrf, expires_at) values (%s, %s, %s, now() + make_interval(days => %s))",
      (h("s", tok), user["id"], secrets.token_urlsafe(24), SESSION_DAYS))
    dest = "/kabinet"
    if next and NEXT_RE.match(next):
        if next.startswith("pdf:"):
            dest = "/pdf/" + next[4:] + ".pdf"
        elif catalog.entity(next):
            dest = ("/kabinet/kompaniya?e=" if next.startswith("c:") else "/kabinet/chelovek?e=") + next
    resp = redirect(dest)
    resp.set_cookie(COOKIE_S, tok, httponly=True, secure=not DEV, samesite="lax", max_age=SESSION_DAYS * 86400)
    resp.delete_cookie("lk_e")
    return resp


@app.post("/vyhod")
def logout(req: Request, csrf: str = Form("")):
    user, cs = current_user(req)
    if user and csrf_ok(req, csrf, cs):
        q("delete from sessions where token_hash=%s", (h("s", req.cookies.get(COOKIE_S)),))
    resp = redirect("/")
    resp.delete_cookie(COOKIE_S)
    return resp


# --- кабинет
def need_user(req):
    user, cs = current_user(req)
    return user, cs


def my_links(uid):
    rows = q("select * from company_links where user_id=%s order by created_at", (uid,))
    for r in rows:
        r["ent"] = catalog.entity(r["entity"])
    return rows


@app.get("/kabinet", response_class=HTMLResponse)
def cabinet(req: Request):
    user, cs = need_user(req)
    if not user:
        return redirect("/vhod")
    reqs = q("select * from requests where user_id=%s or email=%s order by created_at desc limit 20", (user["id"], user["email"]))
    for r in reqs:
        r["ent"] = catalog.entity(r["entity"]) if r["entity"] else None
    return render(req, "kabinet.html", {"links": my_links(user["id"]), "reqs": reqs, "saved": req.query_params.get("ok")}, user=user, csrf=cs)


@app.post("/kabinet/profil")
def profile_save(req: Request, name: str = Form(""), role: str = Form(""), phone: str = Form(""), csrf: str = Form("")):
    user, cs = need_user(req)
    if not user or not csrf_ok(req, csrf, cs):
        return redirect("/vhod")
    q("update users set name=%s, role=%s, phone=%s where id=%s", (clean(name, 120), clean(role, 160), clean(phone, 40), user["id"]))
    return redirect("/kabinet?ok=profil")


@app.get("/kabinet/kompaniya", response_class=HTMLResponse)
def company_pick(req: Request, e: str = ""):
    user, cs = need_user(req)
    if not user:
        return redirect("/vhod?e=" + e if e else "/vhod")
    ent = catalog.entity(e) if e.startswith("c:") else None
    if ent:
        link = q("select * from company_links where user_id=%s and entity=%s", (user["id"], e), one=True)
        if link:
            return company_page(req, user, cs, ent, link)
    return render(req, "pick.html", {"companies": catalog.companies(), "sectors": catalog.sectors(), "pre": ent}, user=user, csrf=cs)


@app.post("/kabinet/kompaniya")
def company_link(req: Request, e: str = Form(""), csrf: str = Form("")):
    user, cs = need_user(req)
    if not user or not csrf_ok(req, csrf, cs):
        return redirect("/vhod")
    ent = catalog.entity(e)
    if not ent or not e.startswith("c:"):
        return render(req, "pick.html", {"companies": catalog.companies(), "sectors": catalog.sectors(), "err": "Выберите компанию из списка."}, 400, user, cs)
    match = catalog.domain_match(user["email"], e)
    status, method = ("confirmed", "domain") if match else ("pending", "manual")
    q("insert into company_links (user_id, entity, status, method) values (%s, %s, %s, %s) on conflict (user_id, entity) do nothing", (user["id"], e, status, method))
    audit(user["id"], "company_link", {"entity": e, "status": status})
    crm("company_link", {"entity_name": ent["name"], "email": user["email"], "name": user.get("name"), "role": user.get("role"),
                         "phone": user.get("phone"), "page": ent.get("url"), "domain_match": match})
    if not match:
        mail.send(NOTIFY, f"Кабинет: подтвердить связь с компанией {ent['name']}",
                  f"{user['email']} ({user.get('name') or 'имя не указано'}, {user.get('role') or 'должность не указана'}) хочет управлять страницей {ent['name']}.\n"
                  f"Почта не на домене компании, нужна ручная проверка: {BASE_URL}/admin")
    return redirect("/kabinet/kompaniya?e=" + e)


def company_page(req, user, cs, ent, link):
    e = ent["e"]
    media = q("select * from media where entity=%s and status in ('approved','pending') order by created_at desc", (e,))
    first = catalog.entity(ent.get("first") or "") if ent.get("first") else None
    if first:
        media += q("select * from media where entity=%s and status in ('approved','pending') order by created_at desc", (first["e"],))
    comp = {r["competitor"] for r in q("select competitor from competitors where user_id=%s and entity=%s", (user["id"], e))}
    same = [c for c in catalog.companies() if c.get("sector") == ent.get("sector") and c["e"] != e]
    profile = q("select site, instagram, about, press_contact from companies where entity=%s", (e,), one=True) or {}
    return render(req, "company.html", {"ent": ent, "link": link, "media": media, "first": first, "comp": comp, "same": same, "profile": profile,
                                        "saved": req.query_params.get("ok"), "err": req.query_params.get("err")}, user=user, csrf=cs)


@app.post("/kabinet/konkurenty")
def competitors_save(req: Request, csrf: str = Form(""), e: str = Form(""), c: list[str] = Form([])):
    user, cs = need_user(req)
    if not user or not csrf_ok(req, csrf, cs):
        return redirect("/vhod")
    link = q("select * from company_links where user_id=%s and entity=%s and status='confirmed'", (user["id"], e), one=True)
    if not link:
        return redirect("/kabinet")
    picked = [x for x in dict.fromkeys(c) if catalog.entity(x) and x != e and x.startswith("c:")]
    if len(picked) > 5:
        return redirect("/kabinet/kompaniya?e=" + e + "&err=many")
    with pool.connection() as conn:
        with conn.transaction():
            conn.execute("delete from competitors where user_id=%s and entity=%s", (user["id"], e))
            for x in picked:
                conn.execute("insert into competitors (user_id, entity, competitor) values (%s, %s, %s)", (user["id"], e, x))
    return redirect("/kabinet/kompaniya?e=" + e + "&ok=konkurenty")


def save_image(data, kind):
    """Проверяем, что это картинка, пересобираем ее заново (убираем служебные данные) и сохраняем в WebP."""
    im = Image.open(io.BytesIO(data))
    im.verify()
    im = Image.open(io.BytesIO(data))
    if im.width * im.height > 40_000_000:
        raise ValueError("слишком большое изображение")
    im = ImageOps.exif_transpose(im)
    if kind == "logo":
        im = im.convert("RGBA")
        im.thumbnail((512, 512))
    else:
        im = im.convert("RGB")
        im.thumbnail((800, 800))
    name = secrets.token_hex(8) + ".webp"
    out = io.BytesIO()
    im.save(out, "WEBP", quality=86, method=5)
    with open(os.path.join(MEDIA, "pending", name), "wb") as f:
        f.write(out.getvalue())
    return name


@app.post("/kabinet/media")
def media_upload(req: Request, csrf: str = Form(""), e: str = Form(""), target: str = Form(""), kind: str = Form(""),
                       source: str = Form(""), consent: str = Form(""), file: UploadFile = File(None)):
    user, cs = need_user(req)
    if not user or not csrf_ok(req, csrf, cs):
        return redirect("/vhod")
    link = q("select * from company_links where user_id=%s and entity=%s and status='confirmed'", (user["id"], e), one=True)
    ent = catalog.entity(e)
    if not link or not ent:
        return redirect("/kabinet")
    target = target if target in (e, ent.get("first")) else e
    kind = "photo" if target.startswith("p:") else "logo"
    back = "/kabinet/kompaniya?e=" + e
    if not consent:
        return redirect(back + "&err=consent")
    if not rate_ok("upload:" + str(user["id"]), 20, 3600):
        return redirect(back + "&err=rate")
    data = file.file.read(MAX_UPLOAD + 1) if file else b""
    if not data or len(data) > MAX_UPLOAD:
        return redirect(back + "&err=size")
    try:
        name = save_image(data, kind)
    except Exception:
        return redirect(back + "&err=format")
    q("insert into media (entity, kind, file, source, consent, uploaded_by) values (%s, %s, %s, %s, true, %s)",
      (target, kind, name, clean(source, 300) or f"Предоставлено компанией ({user['email']})", user["id"]))
    audit(user["id"], "media_upload", {"entity": target, "kind": kind})
    mail.send(NOTIFY, f"Кабинет: новое изображение на проверку ({ent['name']})", f"{user['email']} загрузил {('логотип' if kind == 'logo' else 'фото')}. Проверить: {BASE_URL}/admin")
    crm("media", {"entity_name": ent["name"], "email": user["email"], "name": user.get("name"), "role": user.get("role"),
                  "page": ent.get("url"), "admin": BASE_URL + "/admin"})
    return redirect(back + "&ok=media")


# --- заявки: доступны и без входа
FORMS = {
    "utochnit": ("correction", "Уточнить данные", "Опишите, что исправить: тезка, чужая публикация, неверная должность или ссылка. Исправим в ближайшее обновление."),
    "udalenie": ("removal", "Запросить удаление из рейтинга", "Компания или сам человек может попросить удалить свою страницу. Проверяем, что запрос от компании или от самого человека, и отвечаем в течение 3 рабочих дней."),
    "dobavit": ("add_company", "Добавить компанию в рейтинг", "Найдем публикации о компании за полгода, покажем предварительное место и включим в рейтинг после проверки."),
    "dobavit-cheloveka": ("add_person", "Добавить человека в рейтинг", "Первое лицо, владелец или топ-менеджер компании. Проверим должность по открытым источникам, найдем публикации за полгода и включим в рейтинг после проверки."),
}


# --- администратор
def need_admin(req):
    user, cs = current_user(req)
    if not user or not user["is_admin"]:
        return None, None
    return user, cs


@app.get("/admin/", response_class=HTMLResponse)
@app.get("/admin", response_class=HTMLResponse)
def admin(req: Request):
    user, cs = need_admin(req)
    if not user:
        return redirect("/vhod")
    reqs = q("select r.*, u.email uemail, (x.entity is not null) excluded from requests r left join users u on u.id=r.user_id "
             "left join exclusions x on x.request_id=r.id where r.status <> 'email_pending' "
             "order by (r.status in ('new','in_work')) desc, r.created_at desc limit 300")
    links = q("select l.*, u.email, u.name, u.role from company_links l join users u on u.id=l.user_id order by (l.status='pending') desc, l.created_at desc limit 300")
    media = q("select m.*, u.email from media m left join users u on u.id=m.uploaded_by order by (m.status='pending') desc, m.created_at desc limit 300")
    for r in reqs + links + media:
        r["ent"] = catalog.entity(r.get("entity"))
    stats = q("select (select count(*) from users) users, (select count(*) from requests where status in ('new','in_work')) open_reqs, "
              "(select count(*) from company_links where status='pending') pend_links, (select count(*) from media where status='pending') pend_media", one=True)
    excl = q("select * from exclusions order by created_at desc")
    for r in excl:
        r["ent"] = catalog.entity(r["entity"])
    crm_st = q("select status, count(*) n, max(last_error) filter (where last_error is not null) err from crm_outbox group by status")
    ig = q("select * from ig_requests order by (status='new') desc, created_at desc limit 500")
    return render(req, "admin.html", {"reqs": reqs, "links": links, "media": media, "stats": stats, "excl": excl, "ig": ig,
                                      "crm": {r["status"]: r for r in crm_st}, "crm_on": amo.enabled(), "mail_on": mail.configured(), **RATING["admin_extra"]()},
                  user=user, csrf=cs)


@app.post("/admin/request/{rid}")
def admin_request(req: Request, rid: int, status: str = Form(""), note: str = Form(""), csrf: str = Form("")):
    user, cs = need_admin(req)
    if not user or not csrf_ok(req, csrf, cs) or status not in ("new", "in_work", "done", "rejected"):
        return redirect("/admin")
    q("update requests set status=%s, note=%s, decided_at=now(), decided_by=%s where id=%s", (status, clean(note, 1000), user["id"], rid))
    audit(user["id"], "request_status", {"id": rid, "status": status})
    return redirect("/admin#r" + str(rid))


@app.post("/admin/removal/{rid}")
def admin_removal(req: Request, rid: int, action: str = Form(""), note: str = Form(""), csrf: str = Form("")):
    """Решение по удалению после ручной проверки: убрать из рейтинга или отказать с объяснением."""
    user, cs = need_admin(req)
    if not user or not csrf_ok(req, csrf, cs) or action not in ("remove", "reject"):
        return redirect("/admin")
    r = q("select * from requests where id=%s and kind='removal' and status <> 'email_pending'", (rid,), one=True)
    if not r or not r["entity"]:
        return redirect("/admin")
    ent = catalog.entity(r["entity"]) or {"name": r["entity"], "url": SITE_URL}
    note = clean(note, 1000)
    if action == "remove":
        q("insert into exclusions (entity, request_id, decided_by) values (%s, %s, %s) on conflict (entity) do nothing", (r["entity"], rid, user["id"]))
        q("update requests set status='done', note=%s, decided_at=now(), decided_by=%s where id=%s", (note or "удалено из рейтинга", user["id"], rid))
        mail.send(r["email"], "Заявка на удаление одобрена", f"Здравствуйте!\n\nСтраница «{ent['name']}» будет убрана из рейтинга публичности "
                  f"при ближайшем обновлении сайта, обычно в течение суток.\n\nРейтинг публичности, PANPRO Agency\n{SITE_URL}")
        mail.send(NOTIFY, f"Одобрено удаление: {ent['name']}", f"Заявка № {rid}. {ent['name']} ({r['entity']}) в списке исключений: "
                  f"{BASE_URL}/api/public/exclusions.json. Сайт уберет страницу при ближайшей сборке.")
    else:
        if not note:
            return redirect(f"/admin?need_note={rid}#r{rid}")
        q("update requests set status='rejected', note=%s, decided_at=now(), decided_by=%s where id=%s", (note, user["id"], rid))
        mail.send(r["email"], "Заявка на удаление отклонена", f"Здравствуйте!\n\nМы не можем удалить страницу «{ent['name']}» по заявке № {rid}.\n"
                  f"Причина: {note}\n\nЕсли есть вопросы, ответьте на это письмо или напишите на {NOTIFY}.\n\nРейтинг публичности, PANPRO Agency")
    audit(user["id"], "removal_" + action, {"id": rid, "entity": r["entity"]})
    return redirect("/admin#r" + str(rid))


@app.post("/admin/crm")
def admin_crm(req: Request, action: str = Form(""), csrf: str = Form("")):
    user, cs = need_admin(req)
    if not user or not csrf_ok(req, csrf, cs):
        return redirect("/admin")
    if action == "retry":
        q("update crm_outbox set status='pending', attempts=0, next_at=now() where status='failed'")
    try:
        crm_run_once()
    except Exception as e:
        log.warning("crm: ручной запуск: %s", e)
        q("update crm_outbox set last_error=%s where status='pending'", (str(e)[:500],))
    return redirect("/admin#crm")


@app.post("/admin/ig/{iid}")
def admin_ig(req: Request, iid: int, status: str = Form(""), csrf: str = Form("")):
    user, cs = need_admin(req)
    if not user or not csrf_ok(req, csrf, cs) or status not in ("new", "collected", "published", "rejected", "removed"):
        return redirect("/admin")
    q("update ig_requests set status=%s, decided_at=now() where id=%s", (status, iid))
    audit(user["id"], "ig_" + status, {"id": iid})
    return redirect("/admin#ig" + str(iid))


@app.get("/api/public/ig_queue.json")
def public_ig_queue():
    """Открытые ники, которые люди сами добавили в Instagram-рейтинг с согласием на показ. Только ники, без имен и почты.
    Читает ночная задача по расписанию: новые ники собирает, ники, которых здесь больше нет (убраны по просьбе), снимает с сайта."""
    rows = q("select handle, source, created_at from ig_requests where status not in ('removed', 'rejected') order by id")
    return JSONResponse({"handles": [{"h": r["handle"], "src": r["source"]} for r in rows],
                         "updated": rows[-1]["created_at"].isoformat(timespec="seconds") if rows else None},
                        headers={"Cache-Control": "no-store"})


@app.get("/admin/ig.json")
def admin_ig_json(req: Request, status: str = "new"):
    """Список аккаунтов для сбора: читает задача по расписанию из браузера администратора."""
    user, cs = need_admin(req)
    if not user:
        return JSONResponse({"error": "нужен вход администратора"}, status_code=403)
    rows = q("select id, handle, name, source, status, created_at from ig_requests where status=%s order by id", (status,))
    return JSONResponse([{**r, "created_at": r["created_at"].isoformat(timespec="seconds")} for r in rows])


@app.post("/admin/link/{lid}")
def admin_link(req: Request, lid: int, status: str = Form(""), csrf: str = Form("")):
    user, cs = need_admin(req)
    if not user or not csrf_ok(req, csrf, cs) or status not in ("confirmed", "rejected"):
        return redirect("/admin")
    row = q("update company_links set status=%s, method=coalesce(method,'manual'), decided_at=now(), decided_by=%s where id=%s returning *", (status, user["id"], lid), one=True)
    if row:
        u = q("select email from users where id=%s", (row["user_id"],), one=True)
        ent = catalog.entity(row["entity"]) or {"name": row["entity"]}
        mail.send(u["email"], "Кабинет рейтинга: " + ("доступ к странице компании подтвержден" if status == "confirmed" else "доступ не подтвержден"),
                  (f"Здравствуйте! Доступ к странице {ent['name']} в личном кабинете подтвержден: {BASE_URL}/kabinet" if status == "confirmed"
                   else f"Здравствуйте! Мы не смогли подтвердить, что вы представляете {ent['name']}. Напишите нам с корпоративной почты: {NOTIFY}"))
        audit(user["id"], "link_" + status, {"id": lid})
    return redirect("/admin#l" + str(lid))


@app.post("/admin/media/{mid}")
def admin_media(req: Request, mid: int, status: str = Form(""), csrf: str = Form("")):
    user, cs = need_admin(req)
    if not user or not csrf_ok(req, csrf, cs) or status not in ("approved", "rejected"):
        return redirect("/admin")
    m = q("select * from media where id=%s", (mid,), one=True)
    if not m or m["status"] != "pending":
        return redirect("/admin")
    if status == "approved":
        slug = re.sub(r"[^a-z0-9-]", "-", m["entity"].replace(":", "-").replace("/", "-"))
        pub = f"{slug}-{m['kind']}-{m['id']}.webp"
        os.replace(os.path.join(MEDIA, "pending", m["file"]), os.path.join(MEDIA, "pub", pub))
        with pool.connection() as c:
            with c.transaction():
                c.execute("update media set status='replaced' where entity=%s and kind=%s and status='approved'", (m["entity"], m["kind"]))
                c.execute("update media set status='approved', file=%s, decided_at=now(), decided_by=%s where id=%s", (pub, user["id"], mid))
    else:
        q("update media set status='rejected', decided_at=now(), decided_by=%s where id=%s", (user["id"], mid))
    audit(user["id"], "media_" + status, {"id": mid})
    return redirect("/admin#m" + str(mid))


@app.get("/admin/media/{mid}/file")
def admin_media_file(req: Request, mid: int):
    user, cs = need_admin(req)
    m = q("select * from media where id=%s", (mid,), one=True) if user else None
    if not m:
        return Response(status_code=404)
    folder = "pub" if m["status"] in ("approved", "replaced") else "pending"
    try:
        data = open(os.path.join(MEDIA, folder, m["file"]), "rb").read()
    except FileNotFoundError:
        return Response(status_code=404)
    return Response(data, media_type="image/webp", headers={"Cache-Control": "private, no-store"})


@app.get("/admin/export.csv")
def admin_export(req: Request):
    user, cs = need_admin(req)
    if not user:
        return redirect("/vhod")
    rows = q("select id, kind, entity, email, domain_match, status, created_at, payload, note from requests order by id")
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["№", "вид", "кто", "почта", "почта на домене компании", "статус", "дата", "данные", "заметка"])
    for r in rows:
        ent = catalog.entity(r["entity"]) if r["entity"] else None
        w.writerow([r["id"], r["kind"], ent["name"] if ent else (r["payload"] or {}).get("who", ""), r["email"], "да" if r["domain_match"] else "нет",
                    r["status"], r["created_at"].strftime("%d.%m.%Y %H:%M"), json.dumps(r["payload"], ensure_ascii=False), r["note"] or ""])
    audit(user["id"], "export_requests")
    return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=zayavki.csv"})


# --- заявки (объявлены последними: их адреса не должны перекрывать /admin и /kabinet)
def form_get(slug):
    def handler(req: Request, e: str = ""):
        kind, title, lead = FORMS[slug]
        return render(req, "form.html", {"slug": slug, "kind": kind, "title": title, "lead": lead, "ent": catalog.entity(e), "f": {}})
    return handler


def form_post(slug):
    def handler(req: Request, csrf: str = Form(""), e: str = Form(""), who: str = Form(""), name: str = Form(""), role: str = Form(""),
                email: str = Form(""), phone: str = Form(""), text: str = Form(""), why: str = Form(""), site: str = Form(""),
                sector: str = Form(""), ok: str = Form("")):
        kind, title, lead = FORMS[slug]
        user, cs = current_user(req)
        f = {"e": clean(e, 120), "who": clean(who, 200), "name": clean(name, 120), "role": clean(role, 160), "email": clean(email, 200),
             "phone": clean(phone, 40), "text": clean(text, 2000), "why": clean(why, 2000), "site": clean(site, 200), "sector": clean(sector, 80), "ok": ok}
        ent = catalog.entity(f["e"])
        ctx = {"slug": slug, "kind": kind, "title": title, "lead": lead, "ent": ent, "f": f}
        if not csrf_ok(req, csrf, cs):
            return render(req, "form.html", {**ctx, "err": "Страница устарела. Обновите ее и отправьте еще раз."}, 400, user, cs)
        mail_to = norm_email(user["email"] if user else f["email"])
        need = ["name", "role"] + (["why"] if kind == "removal" else ["text"] if kind == "correction" else
                                   ["who", "text"] if kind == "add_person" else ["who", "site"])
        if not ent and kind not in ("add_company", "add_person"):
            need.append("who")
        if not user:
            need.append("email")
        miss = [k for k in need if not f.get(k)] + ([] if EMAIL_RE.match(mail_to) else ["email"])
        if miss or not f.get("ok"):
            return render(req, "form.html", {**ctx, "err": "Заполните отмеченные поля и отметьте согласие.", "miss": miss}, 400, user, cs)
        if not rate_ok("form-ip:" + ip_of(req), 10, 3600):
            return render(req, "form.html", {**ctx, "err": "Слишком много заявок с этого адреса. Попробуйте через час или напишите на " + NOTIFY + "."}, 429, user, cs)
        match = bool(ent) and catalog.domain_match(mail_to, ent["e"])
        payload = {k: v for k, v in f.items() if v and k not in ("ok", "e", "email")}
        if kind == "removal":
            return removal_start(req, user, cs, ctx, ent, mail_to, payload, match)
        row = q("insert into requests (kind, entity, email, payload, domain_match, user_id) values (%s, %s, %s, %s, %s, %s) returning id",
                (kind, ent["e"] if ent else None, mail_to, Jsonb(payload), match, user["id"] if user else None), one=True)
        who_name = ent["name"] if ent else f.get("who", "")
        crm(kind, {**payload, "entity_name": who_name, "email": mail_to, "page": (ent or {}).get("url"), "domain_match": match,
                   "request_id": row["id"], "admin": f"{BASE_URL}/admin#r{row['id']}"})
        labels = {"who": "Кто", "name": "Заявитель", "role": "Должность", "phone": "Телефон", "text": "Что исправить", "why": "Основание", "site": "Сайт", "sector": "Отрасль"}
        body = "\n".join([f"{title}: {who_name}", "", *[f"{labels.get(k, k)}: {v}" for k, v in payload.items()], f"Почта: {mail_to}",
                          f"Почта на домене компании: {'да' if match else 'нет, нужна проверка'}", "", f"Заявка № {row['id']}: {BASE_URL}/admin"])
        mail.send(NOTIFY, f"{title}: {who_name}", body)
        mail.send(mail_to, f"Заявка получена: {title.lower()}", f"Здравствуйте!\n\nМы получили заявку «{title}» ({who_name}). Номер заявки: {row['id']}.\n"
                  f"Ответим с почты {NOTIFY}.\n\nРейтинг публичности, PANPRO Agency\n{SITE_URL}")
        audit(user["id"] if user else None, "request_" + kind, {"id": row["id"]})
        return render(req, "done.html", {"title": title, "rid": row["id"], "match": match, "kind": kind}, 200, user, cs)
    return handler


# --- удаление из рейтинга: подтверждаем почту кодом из 5 цифр, решение принимает администратор после ручной проверки
RM_LABELS = {"who": "Кто", "name": "Заявитель", "role": "Должность", "phone": "Телефон", "why": "Основание"}


def removal_code(rid):
    code = f"{secrets.randbelow(10 ** 5):05d}"
    return code, h("rm", rid, code)


def removal_mail(to, code):
    return mail.send(to, f"Код подтверждения: {code}",
                     f"Здравствуйте!\n\nКод для подтверждения заявки на удаление из рейтинга публичности: {code}\n\n"
                     f"Код действует 15 минут. Если вы не отправляли заявку, просто удалите это письмо.\n\nРейтинг публичности, PANPRO Agency\n{SITE_URL}")


def removal_start(req, user, cs, ctx, ent, mail_to, payload, match):
    token = secrets.token_urlsafe(18)
    row = q("insert into requests (kind, entity, email, payload, domain_match, user_id, status, confirm_token) "
            "values ('removal', %s, %s, %s, %s, %s, 'email_pending', %s) returning id",
            (ent["e"] if ent else None, mail_to, Jsonb(payload), match, user["id"] if user else None, token), one=True)
    code, ch = removal_code(row["id"])
    q("insert into request_codes (request_id, code_hash, expires_at) values (%s, %s, now() + interval '15 minutes')", (row["id"], ch))
    if not removal_mail(mail_to, code):
        q("delete from requests where id=%s", (row["id"],))
        return render(req, "form.html", {**ctx, "err": "Не удалось отправить письмо с кодом. Проверьте адрес или напишите на " + NOTIFY + "."}, 502, user, cs)
    audit(user["id"] if user else None, "removal_code_sent", {"id": row["id"]})
    return redirect("/udalenie/kod?t=" + token)


def removal_by_token(t):
    if not t or len(t) > 64:
        return None
    return q("select * from requests where confirm_token=%s and kind='removal'", (t,), one=True)


@app.get("/udalenie/kod", response_class=HTMLResponse)
def removal_code_form(req: Request, t: str = "", sent: str = ""):
    r = removal_by_token(t)
    if not r:
        return render(req, "error.html", {"title": "Ссылка устарела", "text": "Отправьте заявку на удаление еще раз."}, 404)
    if r["status"] != "email_pending":
        return render(req, "done.html", {"title": "Запросить удаление из рейтинга", "rid": r["id"], "match": r["domain_match"], "kind": "removal"})
    return render(req, "rm_kod.html", {"t": t, "email": r["email"], "sent": sent})


@app.post("/udalenie/kod")
def removal_code_check(req: Request, t: str = Form(""), code: str = Form(""), csrf: str = Form("")):
    user, cs = current_user(req)
    r = removal_by_token(t)
    if not r:
        return render(req, "error.html", {"title": "Ссылка устарела", "text": "Отправьте заявку на удаление еще раз."}, 404)
    if r["status"] != "email_pending":
        return redirect("/udalenie/kod?t=" + t)
    ctx = {"t": t, "email": r["email"]}
    if not csrf_ok(req, csrf, cs):
        return render(req, "rm_kod.html", {**ctx, "err": "Страница устарела. Обновите ее и введите код еще раз."}, 400, user, cs)
    rc = q("select *, expires_at < now() as expired from request_codes where request_id=%s", (r["id"],), one=True)
    code = re.sub(r"\D", "", code or "")
    if not rc or rc["expired"] or rc["attempts"] >= 5:
        return render(req, "rm_kod.html", {**ctx, "err": "Код устарел или попыток больше нет. Отправьте новый код."}, 400, user, cs)
    if not secrets.compare_digest(rc["code_hash"], h("rm", r["id"], code)):
        q("update request_codes set attempts=attempts+1 where request_id=%s", (r["id"],))
        return render(req, "rm_kod.html", {**ctx, "err": f"Код не подходит. Осталось попыток: {max(4 - rc['attempts'], 0)}."}, 400, user, cs)
    q("update requests set status='new', email_confirmed_at=now() where id=%s", (r["id"],))
    q("delete from request_codes where request_id=%s", (r["id"],))
    ent = catalog.entity(r["entity"]) if r["entity"] else None
    p = r["payload"] or {}
    who_name = ent["name"] if ent else p.get("who", "")
    body = "\n".join([f"Запросить удаление из рейтинга: {who_name}", "", *[f"{RM_LABELS.get(k, k)}: {v}" for k, v in p.items()],
                      f"Почта: {r['email']} (подтверждена кодом)", f"Почта на домене компании: {'да' if r['domain_match'] else 'нет, нужна проверка'}",
                      "", f"Заявка № {r['id']}. Решение после ручной проверки: {BASE_URL}/admin#r{r['id']}"])
    mail.send(NOTIFY, f"Удаление из рейтинга: {who_name}", body)
    mail.send(r["email"], "Заявка на удаление получена", f"Здравствуйте!\n\nПочта подтверждена, заявка № {r['id']} ({who_name}) принята. "
              f"Проверим ее и ответим в течение 3 рабочих дней с почты {NOTIFY}.\n\nРейтинг публичности, PANPRO Agency\n{SITE_URL}")
    crm("removal", {**p, "entity_name": who_name, "email": r["email"], "page": (ent or {}).get("url"), "domain_match": r["domain_match"],
                    "request_id": r["id"], "admin": f"{BASE_URL}/admin#r{r['id']}"})
    audit(user["id"] if user else None, "request_removal", {"id": r["id"]})
    return render(req, "done.html", {"title": "Запросить удаление из рейтинга", "rid": r["id"], "match": r["domain_match"], "kind": "removal"}, 200, user, cs)


@app.post("/udalenie/kod/zanovo")
def removal_code_resend(req: Request, t: str = Form(""), csrf: str = Form("")):
    user, cs = current_user(req)
    r = removal_by_token(t)
    if not r or r["status"] != "email_pending" or not csrf_ok(req, csrf, cs):
        return redirect("/udalenie/kod?t=" + t)
    rc = q("select * from request_codes where request_id=%s", (r["id"],), one=True)
    if (rc and rc["sent_count"] >= 4) or not rate_ok("rm-resend:" + ip_of(req), 6, 3600):
        return render(req, "rm_kod.html", {"t": t, "email": r["email"], "err": "Код уже отправляли несколько раз. Попробуйте через час или напишите на " + NOTIFY + "."}, 429, user, cs)
    code, ch = removal_code(r["id"])
    q("insert into request_codes (request_id, code_hash, expires_at) values (%s, %s, now() + interval '15 minutes') "
      "on conflict (request_id) do update set code_hash=excluded.code_hash, expires_at=excluded.expires_at, attempts=0, sent_count=request_codes.sent_count + 1",
      (r["id"], ch))
    removal_mail(r["email"], code)
    return redirect("/udalenie/kod?t=" + t + "&sent=1")


# --- Instagram: человек сам добавляет свой аккаунт в рейтинг (с согласием)
IG_RE = re.compile(r"^(?!.*\.\.)(?!\.)[a-z0-9._]{1,30}(?<!\.)$")


def ig_handle(s):
    s = (s or "").strip().lower()
    s = re.sub(r"^(https?://)?(www\.)?instagram\.com/", "", s)
    return s.split("/")[0].split("?")[0].lstrip("@")


@app.get("/instagram/dobavit", response_class=HTMLResponse)
def ig_form(req: Request, ot: str = ""):
    return render(req, "ig_add.html", {"f": {"src": clean(ot, 40)}})


@app.post("/instagram/dobavit", response_class=HTMLResponse)
def ig_add(req: Request, csrf: str = Form(""), handle: str = Form(""), name: str = Form(""), email: str = Form(""),
           src: str = Form(""), ok: str = Form("")):
    user, cs = current_user(req)
    f = {"handle": ig_handle(handle), "name": clean(name, 120), "email": norm_email(email), "src": clean(src, 40)}
    if not csrf_ok(req, csrf, cs):
        return render(req, "ig_add.html", {"f": f, "err": "Страница устарела. Обновите ее и отправьте еще раз."}, 400, user, cs)
    miss = ([] if IG_RE.match(f["handle"]) else ["handle"]) + ([] if not f["email"] or EMAIL_RE.match(f["email"]) else ["email"])
    if miss or not ok:
        return render(req, "ig_add.html", {"f": f, "miss": miss, "err": "Проверьте имя аккаунта и отметьте согласие."}, 400, user, cs)
    if not rate_ok("ig-ip:" + ip_of(req), 5, 3600):
        return render(req, "ig_add.html", {"f": f, "err": "Слишком много заявок с этого адреса. Попробуйте через час."}, 429, user, cs)
    have = q("select id, status from ig_requests where lower(handle)=%s and status <> 'removed'", (f["handle"],), one=True)
    if have:
        return render(req, "ig_done.html", {"f": f, "again": True}, 200, user, cs)
    row = q("insert into ig_requests (handle, name, email, source, consent_at) values (%s, %s, %s, %s, now()) returning id",
            (f["handle"], f["name"] or None, f["email"] or None, f["src"] or None), one=True)
    crm("ig_add", {"handle": "@" + f["handle"], "name": f["name"], "email": f["email"], "page": "https://www.instagram.com/" + f["handle"] + "/",
                   "who": "@" + f["handle"], "admin": f"{BASE_URL}/admin#ig{row['id']}"})
    if f["email"]:
        mail.send(f["email"], "Аккаунт добавлен в очередь рейтинга", f"Здравствуйте!\n\nАккаунт @{f['handle']} в очереди. Посчитаем его открытые показатели "
                  f"при ближайшем сборе (обычно в течение суток) и покажем в рейтинге.\n\nУбрать аккаунт можно в любой момент: напишите на {NOTIFY}.\n\n"
                  f"Рейтинг публичности, PANPRO Agency\n{SITE_URL}")
    audit(user["id"] if user else None, "ig_add", {"id": row["id"]})
    return render(req, "ig_done.html", {"f": f}, 200, user, cs)


import routes_rating  # noqa: E402

RATING = routes_rating.register(app, sys.modules[__name__])

for _slug in FORMS:
    app.add_api_route("/" + _slug, form_get(_slug), methods=["GET"], response_class=HTMLResponse)
    app.add_api_route("/" + _slug, form_post(_slug), methods=["POST"], response_class=HTMLResponse)


@app.get("/politika", response_class=HTMLResponse)
def policy(req: Request):
    return render(req, "politika.html")


@app.exception_handler(404)
async def _404(req: Request, exc):
    return render(req, "error.html", {"title": "Страница не найдена", "text": "Проверьте адрес или вернитесь в кабинет."}, 404)


@app.exception_handler(500)
async def _500(req: Request, exc):
    log.exception("ошибка на %s", req.url.path)
    return HTMLResponse("<h1>Ошибка на сервере</h1><p>Мы уже видим ее в журнале. Попробуйте через несколько минут.</p>", status_code=500)
