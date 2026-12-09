"""Личный кабинет рейтинга публичности (lk.rating.panpro.agency).

Вход по коду на почту, «Моя компания» с подтверждением по корпоративной почте, загрузка логотипа и фото
с согласием, 5 конкурентов, заявки на уточнение данных, удаление и добавление компании, страница администратора.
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
    cleanup()
    yield
    pool.close()


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static")
app.mount("/media/pub", StaticFiles(directory=os.path.join(MEDIA, "pub")), name="media")
T = Jinja2Templates(directory=os.path.join(HERE, "templates"))
T.env.globals.update(SITE=SITE_URL, BASE=BASE_URL)

COOKIE_S, COOKIE_C = "lk_s", "lk_c"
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


def q(sql, args=(), one=False):
    with pool.connection() as c:
        cur = c.execute(sql, args)
        if cur.description is None:
            return None
        return cur.fetchone() if one else cur.fetchall()


def audit(actor, action, details=None):
    q("insert into audit_log (actor, action, details) values (%s, %s, %s)", (actor, action, Jsonb(details or {})))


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
    return {"ok": db, "version": VERSION, "db": db, "mail": mail.configured(), "backup_last": backup,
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


# --- вход по коду на почту
@app.get("/", response_class=HTMLResponse)
def home(req: Request):
    user, csrf = current_user(req)
    if user:
        return redirect("/kabinet")
    return render(req, "home.html", user=user, csrf=csrf)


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
    resp = redirect("/vhod/kod" + ("?e=" + next if next and re.match(r"^[cp]:[a-z0-9/_-]+$", next) else ""))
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
    else:
        q("update users set last_login=now(), is_admin=%s where id=%s", (email in ADMINS, user["id"]))
    tok = secrets.token_urlsafe(32)
    q("insert into sessions (token_hash, user_id, csrf, expires_at) values (%s, %s, %s, now() + make_interval(days => %s))",
      (h("s", tok), user["id"], secrets.token_urlsafe(24), SESSION_DAYS))
    dest = "/kabinet"
    if next and re.match(r"^[cp]:[a-z0-9/_-]+$", next) and catalog.entity(next):
        dest = "/kabinet/kompaniya?e=" + next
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
    return render(req, "company.html", {"ent": ent, "link": link, "media": media, "first": first, "comp": comp, "same": same,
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
    return redirect(back + "&ok=media")


# --- заявки: доступны и без входа
FORMS = {
    "utochnit": ("correction", "Уточнить данные", "Опишите, что исправить: тезка, чужая публикация, неверная должность или ссылка. Исправим в ближайшее обновление."),
    "udalenie": ("removal", "Запросить удаление из рейтинга", "Компания или сам человек может попросить удалить свою страницу. Проверяем, что запрос от компании или от самого человека, и отвечаем в течение 3 рабочих дней."),
    "dobavit": ("add_company", "Добавить компанию в рейтинг", "Найдем публикации о компании за полгода, покажем предварительное место и включим в рейтинг после проверки."),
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
    reqs = q("select r.*, u.email uemail from requests r left join users u on u.id=r.user_id order by (r.status in ('new','in_work')) desc, r.created_at desc limit 300")
    links = q("select l.*, u.email, u.name, u.role from company_links l join users u on u.id=l.user_id order by (l.status='pending') desc, l.created_at desc limit 300")
    media = q("select m.*, u.email from media m left join users u on u.id=m.uploaded_by order by (m.status='pending') desc, m.created_at desc limit 300")
    for r in reqs + links + media:
        r["ent"] = catalog.entity(r.get("entity"))
    stats = q("select (select count(*) from users) users, (select count(*) from requests where status in ('new','in_work')) open_reqs, "
              "(select count(*) from company_links where status='pending') pend_links, (select count(*) from media where status='pending') pend_media", one=True)
    return render(req, "admin.html", {"reqs": reqs, "links": links, "media": media, "stats": stats}, user=user, csrf=cs)


@app.post("/admin/request/{rid}")
def admin_request(req: Request, rid: int, status: str = Form(""), note: str = Form(""), csrf: str = Form("")):
    user, cs = need_admin(req)
    if not user or not csrf_ok(req, csrf, cs) or status not in ("new", "in_work", "done", "rejected"):
        return redirect("/admin")
    q("update requests set status=%s, note=%s, decided_at=now(), decided_by=%s where id=%s", (status, clean(note, 1000), user["id"], rid))
    audit(user["id"], "request_status", {"id": rid, "status": status})
    return redirect("/admin#r" + str(rid))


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
        need = ["name", "role"] + (["why"] if kind == "removal" else ["text"] if kind == "correction" else ["who", "site"])
        if not ent and kind != "add_company":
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
        row = q("insert into requests (kind, entity, email, payload, domain_match, user_id) values (%s, %s, %s, %s, %s, %s) returning id",
                (kind, ent["e"] if ent else None, mail_to, Jsonb(payload), match, user["id"] if user else None), one=True)
        who_name = ent["name"] if ent else f.get("who", "")
        labels = {"who": "Кто", "name": "Заявитель", "role": "Должность", "phone": "Телефон", "text": "Что исправить", "why": "Основание", "site": "Сайт", "sector": "Отрасль"}
        body = "\n".join([f"{title}: {who_name}", "", *[f"{labels.get(k, k)}: {v}" for k, v in payload.items()], f"Почта: {mail_to}",
                          f"Почта на домене компании: {'да' if match else 'нет, нужна проверка'}", "", f"Заявка № {row['id']}: {BASE_URL}/admin"])
        mail.send(NOTIFY, f"{title}: {who_name}", body)
        mail.send(mail_to, f"Заявка получена: {title.lower()}", f"Здравствуйте!\n\nМы получили заявку «{title}» ({who_name}). Номер заявки: {row['id']}.\n"
                  f"Ответим с почты {NOTIFY}.\n\nРейтинг публичности, PANPRO Agency\n{SITE_URL}")
        audit(user["id"] if user else None, "request_" + kind, {"id": row["id"]})
        return render(req, "done.html", {"title": title, "rid": row["id"], "match": match, "kind": kind}, 200, user, cs)
    return handler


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
