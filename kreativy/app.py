"""Креативы: внутренний сервис оценки рекламных креативов.

Карточка с картинкой или роликом и подписью, ответ «нравится» / «не нравится», балл 1-5 и комментарий по желанию.
Каждому оценщику карточка показывается один раз за круг; круг можно начать заново, прошлые ответы остаются в базе.

База SQLite и файлы креативов лежат в томе /data, в репозитории их нет. Ключи доступа в репозитории не хранятся:
в настройках службы записаны только их отпечатки SHA-256.
"""
import csv
import hashlib
import hmac
import io
import json
import mimetypes
import os
import random
import re
import secrets
import shutil
import sqlite3
import threading
import time
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from email.utils import formatdate
from pathlib import Path
from urllib.parse import quote, urlencode

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response, StreamingResponse
from PIL import Image, ImageChops, ImageFilter, ImageStat

import adtext

DATA = Path(os.environ.get("KR_DATA", "/data"))
MEDIA = DATA / "media"
DB_FILE = DATA / "kreativy.db"
STATIC = Path(__file__).parent / "static"
ACCESS_HASH = os.environ.get("KR_ACCESS_SHA256", "").strip().lower()
ADMIN_HASH = os.environ.get("KR_ADMIN_SHA256", "").strip().lower()
VERSION = os.environ.get("APP_VERSION", "dev") or "dev"
COOKIE = "kr_access"
MAX_UPLOAD = 400 * 1024 * 1024
ALMATY = timezone(timedelta(hours=5))
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
FORMATS = ("картинка", "видео", "карусель")
VERDICTS = ("like", "dislike", "skip")
OFF_CAT = "не туризм"  # посторонние объявления (спа, магазины, розыгрыши): в общую ленту не попадают, открываются отдельной темой

mimetypes.add_type("video/mp4", ".mp4")
mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("font/woff2", ".woff2")

app = FastAPI(title="Креативы", docs_url=None, redoc_url=None, openapi_url=None)


# ---------- хранилище ----------

SCHEMA = """
CREATE TABLE IF NOT EXISTS creatives(
  id TEXT PRIMARY KEY,
  adv TEXT NOT NULL DEFAULT '',
  fmt TEXT NOT NULL DEFAULT '',
  cat TEXT NOT NULL DEFAULT '',
  text TEXT NOT NULL DEFAULT '',
  head TEXT NOT NULL DEFAULT '',
  descr TEXT NOT NULL DEFAULT '',
  slides TEXT NOT NULL DEFAULT '[]',
  cta TEXT NOT NULL DEFAULT '',
  land TEXT NOT NULL DEFAULT '',
  dom TEXT NOT NULL DEFAULT '',
  start TEXT NOT NULL DEFAULT '',
  days INTEGER,
  uses INTEGER,
  label TEXT NOT NULL DEFAULT '',
  dur REAL,
  media TEXT NOT NULL DEFAULT '[]',
  hash TEXT NOT NULL DEFAULT '',
  dup_of TEXT,
  same INTEGER NOT NULL DEFAULT 1,
  ord REAL,
  active INTEGER NOT NULL DEFAULT 1,
  raw TEXT NOT NULL DEFAULT '{}',
  added_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS creatives_ord ON creatives(ord);
CREATE TABLE IF NOT EXISTS raters(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  key TEXT NOT NULL UNIQUE,
  round INTEGER NOT NULL DEFAULT 1,
  alias_of INTEGER,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS answers(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  rater_id INTEGER NOT NULL REFERENCES raters(id),
  round INTEGER NOT NULL,
  creative_id TEXT NOT NULL,
  verdict TEXT NOT NULL CHECK(verdict IN ('like','dislike','skip')),
  score INTEGER CHECK(score IS NULL OR score BETWEEN 1 AND 5),
  comment TEXT NOT NULL DEFAULT '',
  view_ms INTEGER,
  slide INTEGER,
  state INTEGER NOT NULL DEFAULT 0,
  cid TEXT,
  created_at TEXT NOT NULL,
  ua TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS answers_live ON answers(rater_id, round, creative_id) WHERE state = 0;
CREATE UNIQUE INDEX IF NOT EXISTS answers_cid ON answers(cid) WHERE cid IS NOT NULL;
CREATE INDEX IF NOT EXISTS answers_rater ON answers(rater_id, round, state, id);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
# creatives.dup_of: объявление с тем же креативом, которое показывается вместо этого; creatives.same: сколько объявлений с этим креативом.
# answers.state: 0 - действующий ответ, 1 - заменён более поздним ответом, 2 - отменён кнопкой «Вернуть».
# Строки из answers не удаляются никогда: в базе остаётся вся история.


# столбцы, которых не было в первой версии базы: добавляются при запуске
NEW_COLUMNS = {"same": "INTEGER NOT NULL DEFAULT 1", "head": "TEXT NOT NULL DEFAULT ''", "descr": "TEXT NOT NULL DEFAULT ''",
               "slides": "TEXT NOT NULL DEFAULT '[]'"}


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def to_almaty(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).astimezone(ALMATY).strftime("%d.%m.%Y %H:%M:%S")
    except ValueError:
        return iso


@contextmanager
def db():
    con = sqlite3.connect(DB_FILE, timeout=15, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA busy_timeout=15000")
    try:
        yield con
    finally:
        con.close()


@contextmanager
def tx(con):
    con.execute("BEGIN IMMEDIATE")
    try:
        yield
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise


def init_storage() -> bytes:
    MEDIA.mkdir(parents=True, exist_ok=True)
    with db() as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(SCHEMA)
        cols = {r["name"] for r in con.execute("PRAGMA table_info(creatives)")}
        for name, kind in NEW_COLUMNS.items():
            if name not in cols:
                con.execute(f"ALTER TABLE creatives ADD COLUMN {name} {kind}")
        if "alias_of" not in {r["name"] for r in con.execute("PRAGMA table_info(raters)")}:
            con.execute("ALTER TABLE raters ADD COLUMN alias_of INTEGER")
    for part in MEDIA.rglob("*.part-*"):  # недогруженные файлы, оставшиеся после перезапуска
        part.unlink(missing_ok=True)
    p = DATA / "secret"
    if not p.exists():
        tmp = DATA / "secret.tmp"
        tmp.write_bytes(secrets.token_bytes(32))
        os.chmod(tmp, 0o600)
        tmp.replace(p)
    return p.read_bytes()


SECRET = init_storage()
COOKIE_VALUE = hmac.new(SECRET, b"access:" + ACCESS_HASH.encode(), hashlib.sha256).hexdigest()


# ---------- доступ ----------

_fails: dict[str, list[float]] = {}
_fails_lock = threading.Lock()


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _too_many_fails(ip: str, add: bool = False) -> bool:
    now = time.time()
    with _fails_lock:
        lst = [t for t in _fails.get(ip, []) if now - t < 600]
        if add:
            lst.append(now)
        _fails[ip] = lst
        if len(_fails) > 5000:
            _fails.clear()
        return len(lst) > 20


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "?"


def has_access(request: Request) -> bool:
    c = request.cookies.get(COOKIE, "")
    return bool(ACCESS_HASH) and bool(c) and hmac.compare_digest(c, COOKIE_VALUE)


def is_admin(request: Request) -> bool:
    k = request.headers.get("x-admin-key", "")
    if not k or not ADMIN_HASH:
        return False
    ip = client_ip(request)
    if _too_many_fails(ip):
        raise HTTPException(429, "Слишком много попыток, подождите 10 минут")
    ok = hmac.compare_digest(_sha(k), ADMIN_HASH)
    if not ok:
        _too_many_fails(ip, add=True)
    return ok


def need_access(request: Request) -> None:
    if not (has_access(request) or is_admin(request)):
        raise HTTPException(401, "Нужна ссылка с ключом")


def need_admin(request: Request) -> None:
    if not is_admin(request):
        raise HTTPException(403, "Нужен ключ администратора")


SECURITY_HEADERS = {
    "X-Robots-Tag": "noindex, nofollow, noarchive",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
    "style-src 'self' 'unsafe-inline'; script-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
}


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    for k, v in SECURITY_HEADERS.items():
        resp.headers.setdefault(k, v)
    return resp


# ---------- файлы ----------

def safe_rel(path: str) -> str:
    """Относительный путь внутри папки с файлами: без выхода наверх, без скрытых имён."""
    path = unicodedata.normalize("NFC", path.replace("\\", "/"))
    parts = [p for p in path.split("/") if p != ""]
    if not parts or len(parts) > 8:
        raise HTTPException(400, "Неверный путь")
    for p in parts:
        if p in (".", "..") or p.startswith(".") or len(p.encode("utf-8")) > 200 or any(ord(ch) < 32 for ch in p):
            raise HTTPException(400, "Неверный путь")
    return "/".join(parts)


def file_response(request: Request, path: Path, cache: str = "private, max-age=604800") -> Response:
    """Отдаёт файл с поддержкой докачки по частям (Range): без неё ролики не играют на iPhone."""
    try:
        st = path.stat()
    except OSError:
        raise HTTPException(404, "Нет такого файла")
    size = st.st_size
    ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    etag = f'"{st.st_mtime_ns:x}-{size:x}"'
    headers = {
        "Accept-Ranges": "bytes",
        "ETag": etag,
        "Cache-Control": cache,
        "Last-Modified": formatdate(st.st_mtime, usegmt=True),
    }
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    start, end, status = 0, size - 1, 200
    rng = request.headers.get("range")
    if rng and size > 0:
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", rng.strip())
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            if start >= size or start > end:
                return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
            end = min(end, size - 1)
            status = 206
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    length = max(0, end - start + 1)
    headers["Content-Length"] = str(length)
    if request.method == "HEAD":
        return Response(status_code=status, headers=headers, media_type=ctype)

    def body():
        left = length
        with open(path, "rb") as fh:
            fh.seek(start)
            while left > 0:
                chunk = fh.read(min(262144, left))
                if not chunk:
                    break
                left -= len(chunk)
                yield chunk

    return StreamingResponse(body(), status_code=status, headers=headers, media_type=ctype)


# ---------- страницы ----------

DENIED_HTML = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex, nofollow">
<title>Креативы</title><link rel="stylesheet" href="static/style.css?v=__V__"></head>
<body><main class="solo"><h1>Нужна ссылка с ключом</h1>
<p>Это внутренний сервис. Он открывается по личной ссылке: попросите её у того, кто дал вам этот адрес.</p>
__NOTE__</main></body></html>"""


def render_static_html(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8").replace("__V__", VERSION)


@app.api_route("/", methods=["GET", "HEAD"])
def index(request: Request):
    k = request.query_params.get("k", "")
    if k:
        ip = client_ip(request)
        if _too_many_fails(ip):
            return HTMLResponse(DENIED_HTML.replace("__V__", VERSION).replace("__NOTE__", "<p>Слишком много попыток. Подождите 10 минут.</p>"), status_code=429)
        if ACCESS_HASH and hmac.compare_digest(_sha(k), ACCESS_HASH):
            rest = {key: v for key, v in request.query_params.items() if key != "k"}
            resp = RedirectResponse("./" + ("?" + urlencode(rest) if rest else ""), status_code=303)
            resp.set_cookie(COOKIE, COOKIE_VALUE, max_age=365 * 24 * 3600, httponly=True, samesite="lax",
                            secure=request.url.scheme == "https", path="/")
            return resp
        _too_many_fails(ip, add=True)
        return HTMLResponse(DENIED_HTML.replace("__V__", VERSION).replace("__NOTE__", "<p>Ключ в ссылке не подошёл.</p>"), status_code=403)
    if not has_access(request):
        return HTMLResponse(DENIED_HTML.replace("__V__", VERSION).replace("__NOTE__", ""), status_code=403)
    return HTMLResponse(render_static_html("index.html"), headers={"Cache-Control": "no-store"})


@app.api_route("/static/{path:path}", methods=["GET", "HEAD"])
def static_file(request: Request, path: str):
    rel = safe_rel(path)
    f = (STATIC / rel).resolve()
    if STATIC.resolve() not in f.parents or not f.is_file():
        raise HTTPException(404, "Нет такого файла")
    return file_response(request, f, cache="public, max-age=31536000, immutable" if request.query_params.get("v") or rel.startswith("fonts/") else "public, max-age=300")


@app.api_route("/favicon.ico", methods=["GET", "HEAD"])
def favicon(request: Request):
    return file_response(request, STATIC / "icon.svg", cache="public, max-age=86400")


@app.api_route("/handover.py", methods=["GET", "HEAD"])
def handover_script(request: Request):
    """Сценарий передачи базы креативов (tools/handover.py). Секретов в нём нет: ключ передаётся при запуске."""
    f = Path(__file__).parent / "tools" / "handover.py"
    if not f.is_file():
        raise HTTPException(404, "Нет такого файла")
    return PlainTextResponse(f.read_text(encoding="utf-8"), headers={"Cache-Control": "no-store"})


@app.api_route("/robots.txt", methods=["GET", "HEAD"])
def robots():
    return PlainTextResponse("User-agent: *\nDisallow: /\n")


@app.api_route("/health", methods=["GET", "HEAD"])
def health():
    with db() as con:
        n = con.execute("SELECT COUNT(*) FROM creatives WHERE active=1 AND dup_of IS NULL AND cat<>?", (OFF_CAT,)).fetchone()[0]
        a = con.execute("SELECT COUNT(*) FROM answers WHERE state=0").fetchone()[0]
    return {"ok": True, "version": VERSION, "creatives": n, "answers": a, "time": now_utc()}


@app.api_route("/m/{path:path}", methods=["GET", "HEAD"])
def media(request: Request, path: str):
    need_access(request)
    rel = safe_rel(path)
    f = (MEDIA / rel).resolve()
    if MEDIA.resolve() not in f.parents or not f.is_file():
        raise HTTPException(404, "Нет такого файла")
    return file_response(request, f)


# ---------- оценщики ----------

def clean_name(name) -> str:
    name = unicodedata.normalize("NFC", str(name or ""))
    name = re.sub(r"\s+", " ", "".join(ch for ch in name if ch.isprintable())).strip()
    if not 1 <= len(name) <= 40:
        raise HTTPException(400, "Имя: от 1 до 40 знаков")
    return name


def name_key(name: str) -> str:
    return name.casefold().replace("ё", "е")


def get_rater(con, name, create: bool = False):
    name = clean_name(name)
    row = con.execute("SELECT * FROM raters WHERE key=?", (name_key(name),)).fetchone()
    if row is None and create:
        con.execute("INSERT OR IGNORE INTO raters(name, key, created_at) VALUES(?,?,?)", (name, name_key(name), now_utc()))
        row = con.execute("SELECT * FROM raters WHERE key=?", (name_key(name),)).fetchone()
    if row is None:
        raise HTTPException(404, "Нет такого оценщика")
    if row["alias_of"]:  # второе имя того же человека
        row = con.execute("SELECT * FROM raters WHERE id=?", (row["alias_of"],)).fetchone()
    return row


def rater_info(con, r) -> dict:
    done = con.execute("SELECT COUNT(*) FROM answers WHERE rater_id=? AND round=? AND state=0", (r["id"], r["round"])).fetchone()[0]
    total = con.execute("SELECT COUNT(*) FROM answers WHERE rater_id=? AND state=0", (r["id"],)).fetchone()[0]
    return {"name": r["name"], "round": r["round"], "done": done, "done_all_rounds": total}


# ---------- карточки ----------

def card(row) -> dict:
    out = []
    for m in json.loads(row["media"] or "[]"):
        out.append({"t": m.get("t", "image"), "src": "m/" + quote(m["src"]),
                    "poster": ("m/" + quote(m["poster"])) if m.get("poster") else None, "preview": bool(m.get("preview"))})
    cid = row["id"]
    return {
        "id": cid, "adv": row["adv"], "fmt": row["fmt"], "cat": row["cat"], "text": row["text"], "head": row["head"],
        "descr": row["descr"], "slides": json.loads(row["slides"] or "[]"), "cta": row["cta"],
        "dom": row["dom"], "land": row["land"], "start": row["start"], "days": row["days"], "uses": row["uses"],
        "label": row["label"], "dur": row["dur"], "same": row["same"], "media": out,
        "lib": f"https://www.facebook.com/ads/library/?id={cid}" if cid.isdigit() else "",
    }


def filter_sql(fmt: str, cat: str):
    where, args = ["c.active=1", "c.dup_of IS NULL"], []
    if fmt:
        if fmt not in FORMATS:
            raise HTTPException(400, "Неизвестный формат")
        where.append("c.fmt=?")
        args.append(fmt)
    where.append("c.cat=?" if cat else "c.cat<>?")
    args.append(cat[:80] or OFF_CAT)
    return " AND ".join(where), args


@app.get("/api/state")
def api_state(request: Request, rater: str = ""):
    need_access(request)
    with db() as con:
        shown = "FROM creatives c WHERE c.active=1 AND c.dup_of IS NULL"
        total = con.execute(f"SELECT COUNT(*) {shown} AND cat<>?", (OFF_CAT,)).fetchone()[0]
        fmts = [{"name": r[0], "count": r[1]} for r in con.execute(
            f"SELECT fmt, COUNT(*) {shown} AND cat<>? AND fmt<>'' GROUP BY fmt ORDER BY COUNT(*) DESC", (OFF_CAT,))]
        cats = [{"name": r[0], "count": r[1]} for r in con.execute(
            f"SELECT cat, COUNT(*) {shown} AND cat<>'' GROUP BY cat ORDER BY cat=?, COUNT(*) DESC", (OFF_CAT,))]
        raters = [rater_info(con, r) for r in con.execute("SELECT * FROM raters WHERE alias_of IS NULL ORDER BY id")]
        me = None
        if rater.strip():
            try:
                me = rater_info(con, get_rater(con, rater))
            except HTTPException:
                me = None
    return {"version": VERSION, "total": total, "fmts": fmts, "cats": cats, "raters": raters, "me": me}


@app.post("/api/rater")
async def api_rater(request: Request):
    need_access(request)
    body = await request.json()
    with db() as con:
        with tx(con):
            r = get_rater(con, body.get("name"), create=True)
        return rater_info(con, r)


@app.get("/api/queue")
def api_queue(request: Request, rater: str, fmt: str = "", cat: str = "", n: int = 8, skip: str = ""):
    need_access(request)
    n = max(1, min(30, n))
    skip_ids = [s for s in skip.split(",") if s][:200]
    with db() as con:
        r = get_rater(con, rater)
        where, args = filter_sql(fmt, cat)
        total = con.execute(f"SELECT COUNT(*) FROM creatives c WHERE {where}", args).fetchone()[0]
        # креатив считается оценённым, если есть ответ на него или на любое объявление с тем же креативом
        seen = ("SELECT COALESCE(x.dup_of, x.id) FROM answers a JOIN creatives x ON x.id=a.creative_id "
                "WHERE a.rater_id=? AND a.round=? AND a.state=0")
        sa = [r["id"], r["round"]]
        done = con.execute(f"SELECT COUNT(*) FROM creatives c WHERE {where} AND c.id IN ({seen})", [*args, *sa]).fetchone()[0]
        q, qa = f"SELECT c.* FROM creatives c WHERE {where} AND c.id NOT IN ({seen})", [*args, *sa]
        if skip_ids:
            q += f" AND c.id NOT IN ({','.join('?' * len(skip_ids))})"
            qa += skip_ids
        rows = con.execute(q + " ORDER BY c.ord, c.id LIMIT ?", [*qa, n]).fetchall()
        return {"cards": [card(x) for x in rows], "total": total, "done": done, "round": r["round"]}


def clean_answer(body: dict) -> dict:
    verdict = body.get("verdict")
    if verdict not in VERDICTS:
        raise HTTPException(400, "Ответ: like, dislike или skip")
    score = body.get("score")
    if score in ("", None):
        score = None
    else:
        try:
            score = int(score)
        except (TypeError, ValueError):
            raise HTTPException(400, "Балл: от 1 до 5")
        if not 1 <= score <= 5:
            raise HTTPException(400, "Балл: от 1 до 5")
    comment = unicodedata.normalize("NFC", str(body.get("comment") or "")).strip()[:4000]

    def num(v, hi):
        try:
            return max(0, min(hi, int(v)))
        except (TypeError, ValueError):
            return None

    cid = str(body.get("cid") or "")[:64] or None
    return {"verdict": verdict, "score": score, "comment": comment, "view_ms": num(body.get("view_ms"), 3_600_000),
            "slide": num(body.get("slide"), 50), "cid": cid}


@app.post("/api/answer")
async def api_answer(request: Request):
    need_access(request)
    body = await request.json()
    a = clean_answer(body)
    creative_id = str(body.get("creative_id") or "")
    ua = request.headers.get("user-agent", "")[:300]
    with db() as con:
        with tx(con):
            r = get_rater(con, body.get("rater"), create=True)
            if a["cid"]:
                dup = con.execute("SELECT id FROM answers WHERE cid=?", (a["cid"],)).fetchone()
                if dup:
                    return {"ok": True, "id": dup["id"], "repeat": True}
            if not con.execute("SELECT 1 FROM creatives WHERE id=?", (creative_id,)).fetchone():
                raise HTTPException(404, "Нет такого креатива")
            con.execute("UPDATE answers SET state=1 WHERE rater_id=? AND round=? AND creative_id=? AND state=0",
                        (r["id"], r["round"], creative_id))
            cur = con.execute(
                "INSERT INTO answers(rater_id, round, creative_id, verdict, score, comment, view_ms, slide, state, cid, created_at, ua) "
                "VALUES(?,?,?,?,?,?,?,?,0,?,?,?)",
                (r["id"], r["round"], creative_id, a["verdict"], a["score"], a["comment"], a["view_ms"], a["slide"], a["cid"], now_utc(), ua))
            return {"ok": True, "id": cur.lastrowid}


@app.post("/api/undo")
async def api_undo(request: Request):
    """Возвращает последнюю оценённую карточку: ответ помечается отменённым и остаётся в базе."""
    need_access(request)
    body = await request.json()
    with db() as con:
        with tx(con):
            r = get_rater(con, body.get("rater"))
            a = con.execute("SELECT * FROM answers WHERE rater_id=? AND round=? AND state=0 ORDER BY id DESC LIMIT 1",
                            (r["id"], r["round"])).fetchone()
            if a is None:
                raise HTTPException(404, "В этом круге ещё нет ответов")
            con.execute("UPDATE answers SET state=2 WHERE id=?", (a["id"],))
            c = con.execute("SELECT * FROM creatives WHERE id=?", (a["creative_id"],)).fetchone()
        return {"card": card(c) if c else None,
                "answer": {"verdict": a["verdict"], "score": a["score"], "comment": a["comment"]}}


@app.post("/api/restart")
async def api_restart(request: Request):
    """Новый круг: карточки пойдут заново, ответы прошлых кругов остаются в базе."""
    need_access(request)
    body = await request.json()
    with db() as con:
        with tx(con):
            r = get_rater(con, body.get("rater"))
            con.execute("UPDATE raters SET round=round+1 WHERE id=?", (r["id"],))
            r = get_rater(con, r["name"])
        return rater_info(con, r)


@app.get("/api/results")
def api_results(request: Request, rater: str, verdict: str = "", rounds: str = "cur", offset: int = 0, limit: int = 60):
    need_access(request)
    limit = max(1, min(200, limit))
    offset = max(0, offset)
    with db() as con:
        r = get_rater(con, rater)
        where, args = ["a.rater_id=?", "a.state=0"], [r["id"]]
        if rounds != "all":
            where.append("a.round=?")
            args.append(r["round"])
        w = " AND ".join(where)
        summary = {v: 0 for v in VERDICTS}
        for row in con.execute(f"SELECT a.verdict, COUNT(*) FROM answers a WHERE {w} GROUP BY a.verdict", args):
            summary[row[0]] = row[1]
        sc = con.execute(f"SELECT AVG(a.score), COUNT(a.score), SUM(a.comment<>'') FROM answers a WHERE {w}", args).fetchone()
        if verdict:
            if verdict not in VERDICTS:
                raise HTTPException(400, "Неизвестный ответ")
            w += " AND a.verdict=?"
            args.append(verdict)
        rows = con.execute(
            f"SELECT a.id AS aid, a.verdict, a.score, a.comment, a.round, a.created_at, c.* FROM answers a "
            f"JOIN creatives c ON c.id=a.creative_id WHERE {w} ORDER BY a.id DESC LIMIT ? OFFSET ?", [*args, limit + 1, offset]).fetchall()
        items = []
        for x in rows[:limit]:
            c = card(x)
            first = c["media"][0] if c["media"] else None
            thumb = (first["poster"] or (first["src"] if first["t"] == "image" else None)) if first else None
            items.append({"verdict": x["verdict"], "score": x["score"], "comment": x["comment"], "round": x["round"],
                          "at": to_almaty(x["created_at"]), "thumb": thumb, "card": c})
        return {"summary": {**summary, "avg_score": round(sc[0], 2) if sc[0] is not None else None, "scored": sc[1], "commented": sc[2] or 0},
                "items": items, "more": len(rows) > limit, "round": r["round"]}


EXPORT_COLS = ["answer_id", "время (Алматы)", "оценщик", "круг", "состояние", "ответ", "балл", "комментарий", "просмотр, с",
               "id креатива", "рекламодатель", "формат", "тема", "подпись", "заголовок", "кнопка", "домен", "ссылка", "запуск", "дней в показе",
               "копий", "объявлений с этим креативом", "оценка по косвенным признакам", "библиотека Meta", "файлы"]
STATE_RU = {0: "действует", 1: "заменён", 2: "отменён"}
VERDICT_RU = {"like": "нравится", "dislike": "не нравится", "skip": "пропущено"}


def export_rows(con, include_all: bool):
    q = ("SELECT a.*, r.name AS rater, c.adv, c.fmt, c.cat, c.text, c.head, c.descr, c.cta, c.dom, c.land, c.start, c.days, c.uses, c.label, c.media, "
         "c.same, COALESCE(c.dup_of, c.id) AS gid FROM answers a JOIN raters r ON r.id=a.rater_id LEFT JOIN creatives c ON c.id=a.creative_id")
    if not include_all:
        q += " WHERE a.state=0"
    return con.execute(q + " ORDER BY a.id").fetchall()


def same_ads(con) -> dict[str, list]:
    """Объявления с одним и тем же креативом: номер и подпись каждого."""
    out: dict[str, list] = {}
    for x in con.execute("SELECT COALESCE(dup_of, id) AS gid, id, adv, text FROM creatives WHERE active=1 AND same>1 ORDER BY id"):
        out.setdefault(x["gid"], []).append({"id": x["id"], "adv": x["adv"], "text": x["text"]})
    return out


@app.get("/api/export.csv")
def api_export_csv(request: Request, all: int = 0):
    need_access(request)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    w.writerow(EXPORT_COLS)
    with db() as con:
        for x in export_rows(con, bool(all)):
            files = ", ".join(m["src"] for m in json.loads(x["media"] or "[]"))
            cid = x["creative_id"]
            w.writerow([x["id"], to_almaty(x["created_at"]), x["rater"], x["round"], STATE_RU.get(x["state"], x["state"]),
                        VERDICT_RU.get(x["verdict"], x["verdict"]), x["score"] if x["score"] is not None else "", x["comment"],
                        round(x["view_ms"] / 1000, 1) if x["view_ms"] is not None else "", cid, x["adv"] or "", x["fmt"] or "",
                        x["cat"] or "", x["text"] or "", x["head"] or "", x["cta"] or "", x["dom"] or "", x["land"] or "", x["start"] or "",
                        x["days"] if x["days"] is not None else "", x["uses"] if x["uses"] is not None else "", x["same"] or "", x["label"] or "",
                        f"https://www.facebook.com/ads/library/?id={cid}" if cid.isdigit() else "", files])
    name = "kreativy-otvety-" + datetime.now(ALMATY).strftime("%Y-%m-%d") + ".csv"
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@app.get("/api/export.json")
def api_export_json(request: Request, all: int = 0):
    """Все ответы вместе с данными креативов: из этого файла ответы читает ИИ."""
    need_access(request)
    out = []
    with db() as con:
        same = same_ads(con)
        for x in export_rows(con, bool(all)):
            twins = [t for t in same.get(x["gid"], []) if t["id"] != x["creative_id"]]
            out.append({
                "answer_id": x["id"], "at_utc": x["created_at"], "at_almaty": to_almaty(x["created_at"]), "rater": x["rater"],
                "round": x["round"], "state": STATE_RU.get(x["state"], x["state"]), "verdict": x["verdict"], "score": x["score"],
                "comment": x["comment"], "view_ms": x["view_ms"], "slide": x["slide"],
                "creative": {"id": x["creative_id"], "adv": x["adv"], "fmt": x["fmt"], "cat": x["cat"], "text": x["text"], "head": x["head"],
                             "descr": x["descr"], "cta": x["cta"],
                             "dom": x["dom"], "land": x["land"], "start": x["start"], "days": x["days"], "uses": x["uses"],
                             "label": x["label"], "same_ads": 1 + len(twins), "same_ids": [t["id"] for t in twins],
                             "other_texts": sorted({t["text"] for t in twins if t["text"] and t["text"] != x["text"]}),
                             "media": ["m/" + quote(m["src"]) for m in json.loads(x["media"] or "[]")]},
            })
        raters = [rater_info(con, r) for r in con.execute("SELECT * FROM raters WHERE alias_of IS NULL ORDER BY id")]
    return JSONResponse({"exported_at": now_utc(), "raters": raters, "answers": out}, headers={"Cache-Control": "no-store"})


# ---------- загрузка базы (ключ администратора) ----------

_import = {"running": False, "last": None}
_import_lock = threading.Lock()


@app.put("/api/admin/put/{path:path}")
async def admin_put(request: Request, path: str):
    need_admin(request)
    rel = safe_rel(path)
    dst = MEDIA / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".part-" + secrets.token_hex(4))
    size = 0
    try:
        with open(tmp, "wb") as fh:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_UPLOAD:
                    raise HTTPException(413, "Файл больше 400 МБ")
                fh.write(chunk)
        want = request.headers.get("content-length")
        if want is not None and want.isdigit() and int(want) != size:
            raise HTTPException(400, "Файл пришёл не целиком")
        tmp.replace(dst)
    finally:
        if tmp.exists():
            tmp.unlink()
    return {"ok": True, "path": rel, "size": size}


@app.delete("/api/admin/put/{path:path}")
def admin_delete(request: Request, path: str):
    need_admin(request)
    f = MEDIA / safe_rel(path)
    if f.is_file():
        f.unlink()
        return {"ok": True}
    raise HTTPException(404, "Нет такого файла")


@app.get("/api/admin/have")
def admin_have(request: Request):
    need_admin(request)
    out = {}
    for root, _dirs, files in os.walk(MEDIA):
        for name in files:
            if ".part-" in name:
                continue
            p = Path(root) / name
            out[p.relative_to(MEDIA).as_posix()] = p.stat().st_size
    return out


@app.api_route("/api/admin/get/{path:path}", methods=["GET", "HEAD"])
def admin_get(request: Request, path: str):
    need_admin(request)
    f = MEDIA / safe_rel(path)
    if not f.is_file():
        raise HTTPException(404, "Нет такого файла")
    return file_response(request, f, cache="no-store")


def _count_backup(path: Path) -> dict:
    """Открывает снимок базы только для чтения и считает в нём ответы: так видно, что копия целая."""
    try:
        con = sqlite3.connect(f"file:{quote(str(path))}?mode=ro&immutable=1", uri=True)
        try:
            return {"ok": con.execute("PRAGMA quick_check").fetchone()[0] == "ok", "answers": con.execute("SELECT COUNT(*) FROM answers").fetchone()[0]}
        finally:
            con.close()
    except sqlite3.Error as e:
        return {"ok": False, "error": str(e)[:200]}


@app.get("/api/admin/status")
def admin_status(request: Request):
    need_admin(request)
    du = shutil.disk_usage(DATA)
    n_files, n_bytes = 0, 0
    for root, _dirs, files in os.walk(MEDIA):
        for name in files:
            n_files += 1
            n_bytes += (Path(root) / name).stat().st_size
    with db() as con:
        c = con.execute("SELECT COUNT(*), SUM(active=1 AND dup_of IS NULL AND cat<>?), SUM(dup_of IS NOT NULL), SUM(active=0), "
                        "SUM(active=1 AND dup_of IS NULL AND cat=?) FROM creatives", (OFF_CAT, OFF_CAT)).fetchone()
        a = con.execute("SELECT COUNT(*), SUM(state=0) FROM answers").fetchone()
        raters = [rater_info(con, r) for r in con.execute("SELECT * FROM raters WHERE alias_of IS NULL ORDER BY id")]
    # ночную копию делает ops/backup.sh: сначала согласованный снимок /data/backup.db, затем сжатый файл в /var/backups/rating
    snap = DATA / "backup.db"
    backup = {"at": to_almaty(datetime.fromtimestamp(snap.stat().st_mtime, timezone.utc).isoformat()), "bytes": snap.stat().st_size,
              **_count_backup(snap)} if snap.is_file() else None
    return {"version": VERSION, "backup_last": backup, "disk_free_gb": round(du.free / 1e9, 2), "disk_total_gb": round(du.total / 1e9, 2),
            "media_files": n_files, "media_gb": round(n_bytes / 1e9, 3),
            "creatives": {"rows": c[0], "shown": c[1] or 0, "off_topic": c[4] or 0, "duplicates": c[2] or 0, "no_files": c[3] or 0},
            "answers": {"rows": a[0], "live": a[1] or 0}, "raters": raters, "import": _import}


@app.post("/api/admin/alias")
def admin_alias(request: Request, name: str, to: str):
    """Объединяет два имени одного человека: ответы переходят к основному имени, дальше оба имени ведут один счёт карточек."""
    need_admin(request)
    with db() as con:
        with tx(con):
            a, b = get_rater(con, name), get_rater(con, to)
            if a["id"] == b["id"]:
                return {"ok": True, "name": b["name"], "moved": 0}
            con.execute("UPDATE answers SET state=1 WHERE rater_id=? AND state=0 AND EXISTS (SELECT 1 FROM answers x WHERE x.rater_id=? AND x.state=0 "
                        "AND x.round=answers.round AND x.creative_id=answers.creative_id)", (a["id"], b["id"]))
            moved = con.execute("UPDATE answers SET rater_id=? WHERE rater_id=?", (b["id"], a["id"])).rowcount
            con.execute("UPDATE raters SET alias_of=? WHERE id=? OR alias_of=?", (b["id"], a["id"], a["id"]))
            if a["round"] > b["round"]:
                con.execute("UPDATE raters SET round=? WHERE id=?", (a["round"], b["id"]))
    return {"ok": True, "name": b["name"], "moved": moved}


@app.delete("/api/admin/rater")
def admin_delete_rater(request: Request, name: str):
    """Удаляет оценщика вместе с его ответами. Только для пробных записей: созданных при проверке или по ошибке."""
    need_admin(request)
    with db() as con:
        with tx(con):
            r = get_rater(con, name)
            n = con.execute("DELETE FROM answers WHERE rater_id=?", (r["id"],)).rowcount
            con.execute("DELETE FROM raters WHERE id=? OR alias_of=?", (r["id"], r["id"]))
    return {"ok": True, "name": r["name"], "answers_deleted": n}


def _quick_hash(p: Path) -> str:
    h = hashlib.sha1()
    size = p.stat().st_size
    h.update(str(size).encode())
    with open(p, "rb") as fh:
        h.update(fh.read(262144))
        if size > 524288:
            fh.seek(size - 65536)
            h.update(fh.read(65536))
    return h.hexdigest()


def _kind(name: str) -> str:
    ext = os.path.splitext(name)[1].lower()
    return "video" if ext in VIDEO_EXT else "image" if ext in IMAGE_EXT else ""


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        return ", ".join(_text(x) for x in v if x not in (None, ""))
    return unicodedata.normalize("NFC", str(v)).strip()


def _int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# ---------- одинаковые креативы ----------
# Один и тот же креатив рекламодатель запускает десятками объявлений, а сеть - ещё и от имени каждого города. Показываем его один раз.
# Порог проверен на базе от 22.12.2026: у повторов местное отличие картинок не больше 11 из 255, у одного шаблона с другим городом,
# ценой или языком - от 20. Такие шаблоны остаются отдельными карточками.
SAME_LIMIT = 14
CITY_WORDS = frozenset("алматы almaty астана astana шымкент shymkent казахстан kazakhstan kz караганда karaganda актобе aktobe тараз taraz "
                       "атырау atyrau актау aktau уральск костанай павлодар семей усть каменогорск кокшетау".split())
COMMON_WORDS = frozenset("турагентство туристическое агентство турфирма тур туры travel agency tour tours компания тоо premium".split())


def _norm(t: str) -> str:
    return re.sub(r"[\W_]+", " ", t.lower()).strip()


def _chain(adv: str) -> str:
    """Название сети без города: «Турагентство HT.KZ Almaty» и «Турагентство Ht.kz Астана» дают одно и то же."""
    return " ".join([w for w in _norm(adv).split() if w not in CITY_WORDS and w not in COMMON_WORDS][:2])


def _look(path: Path):
    """Вид картинки: 256 перепадов яркости, пропорции, разброс яркости и уменьшенная копия для точного сравнения."""
    try:
        with Image.open(path) as im:
            g = im.convert("L")
    except Exception:  # noqa: BLE001 - файл не картинка или повреждён: сравнить нечего
        return None
    px = g.resize((17, 16), Image.LANCZOS).tobytes()
    bits = 0
    for y in range(16):
        for x in range(16):
            bits = bits << 1 | (px[y * 17 + x] > px[y * 17 + x + 1])
    return bits, g.width / g.height, ImageStat.Stat(g).stddev[0], g.resize((160, 160), Image.LANCZOS)


def _same_picture(a, b) -> bool:
    return ImageChops.difference(a, b).filter(ImageFilter.BoxBlur(3)).getextrema()[1] <= SAME_LIMIT


def group_same(items: list[dict]) -> list[list[dict]]:
    """Собирает объявления с одним и тем же креативом в группы."""
    items = [it for it in items if it["media"]]
    par = list(range(len(items)))

    def root(x: int) -> int:
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x

    first: dict[tuple, int] = {}
    looks: dict[str, list] = {}
    for i, it in enumerate(items):
        it["_text"], it["_chain"] = _norm(it["text"])[:300], _chain(it["adv"])
        j = first.setdefault((it["hash"], it["_text"]), i)  # тот же файл и та же подпись
        par[root(i)] = root(j)
        src = it["poster"] or (it["media"][0]["src"] if it["media"][0]["t"] == "image" else None)
        look = _look(MEDIA / src) if src else None
        if look and look[2] >= 12:  # почти одноцветный кадр ничего не говорит о ролике
            looks.setdefault(it["fmt"], []).append((i, it, look))
    for fmt, lst in looks.items():
        lst.sort(key=lambda t: t[2][1])
        for k, (i, a, la) in enumerate(lst):
            for j, b, lb in lst[k + 1:]:
                if lb[1] - la[1] > 0.03:
                    break
                if (la[0] ^ lb[0]).bit_count() > 40:
                    continue
                same_text = a["_text"] == b["_text"]
                if not same_text and a["adv"] != b["adv"] and (not a["_chain"] or a["_chain"] != b["_chain"]):
                    continue
                if fmt == "видео" and (a["dur"] is None or b["dur"] is None or abs(a["dur"] - b["dur"]) > 1):
                    continue
                if fmt == "карусель" and not (same_text and len(a["media"]) == len(b["media"])):
                    continue
                if root(i) != root(j) and _same_picture(la[3], lb[3]):
                    par[root(i)] = root(j)
    groups: dict[int, list] = {}
    for i, it in enumerate(items):
        groups.setdefault(root(i), []).append(it)
    return list(groups.values())


def run_import() -> dict:
    """Читает rows.json (как его собрал сборщик базы) и файлы из папок base и th, обновляет таблицу creatives.
    Ответы не трогает. Порядок показа у уже известных креативов не меняется."""
    src = MEDIA / "rows.json"
    rows = json.loads(src.read_text(encoding="utf-8"))
    if isinstance(rows, dict):
        rows = rows.get("rows") or rows.get("ads") or list(rows.values())
    # поправки к темам: {"adv": {рекламодатель: тема}, "id": {номер объявления: тема}}
    fix_file = MEDIA / "cat_fix.json"
    fix = json.loads(fix_file.read_text(encoding="utf-8")) if fix_file.is_file() else {}
    fix_adv, fix_id = fix.get("adv") or {}, fix.get("id") or {}
    have_th = {p.name: p for p in (MEDIA / "th").glob("*")} if (MEDIA / "th").is_dir() else {}
    stats = {"rows": len(rows), "shown": 0, "off_topic": 0, "no_files": 0, "duplicates": 0, "preview_only": 0, "new": 0}
    items = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        cid = _text(r.get("id") or r.get("ad_id") or r.get("ad_archive_id"))
        if not cid:
            continue
        files = r.get("files") or []
        if isinstance(files, str):
            files = [files]
        th_name = os.path.basename(_text(r.get("th")))
        poster = ("th/" + th_name) if th_name and th_name in have_th else None
        media = []
        for f in files:
            f = unicodedata.normalize("NFC", _text(f)).lstrip("/")
            kind = _kind(f)
            if kind and (MEDIA / "base" / f).is_file():
                media.append({"t": kind, "src": "base/" + f, "poster": poster if kind == "video" else None})
        fmt = _text(r.get("fmt"))
        if fmt not in FORMATS:
            kinds = {m["t"] for m in media}
            fmt = "видео" if "video" in kinds else "карусель" if len(media) > 1 else "картинка"
        preview_only = False
        if fmt == "видео" and not any(m["t"] == "video" for m in media):
            media = []  # ролик ещё не загружен или не скачался: по одному кадру ролик не оценивают, карточку не показываем
        elif not media and poster:
            media = [{"t": "image", "src": poster, "poster": None, "preview": True}]  # картинка не скачалась: показываем уменьшенную копию
            preview_only = True
        adv = _text(r.get("adv"))
        ad = adtext.parse(_text(r.get("text")), _text(r.get("cta")), adv)
        items.append({
            "id": cid, "adv": adv, "fmt": fmt, "cat": fix_id.get(cid) or fix_adv.get(adv) or _text(r.get("cat")), "text": ad["text"], "head": ad["head"], "descr": ad["descr"],
            "slides": json.dumps(ad["slides"], ensure_ascii=False) if len(ad["slides"]) == len(media) else "[]",
            "cta": ad["cta"], "land": _text(r.get("land")), "dom": _text(r.get("dom")), "start": _text(r.get("start")),
            "days": _int(r.get("days")), "uses": _int(r.get("uses")), "label": _text(r.get("label")), "dur": _float(r.get("dur")),
            "media": media, "poster": poster, "preview_only": preview_only, "dup_of": None, "same": 1, "hash": "",
            "raw": json.dumps({k: v for k, v in r.items() if k != "th64"}, ensure_ascii=False)[:20000],
        })
    for it in items:
        if it["media"]:
            it["hash"] = _quick_hash(MEDIA / it["media"][0]["src"])
    groups = [g for g in group_same(items) if len(g) > 1]
    with db() as con:
        with tx(con):
            known = {r["id"]: r["ord"] for r in con.execute("SELECT id, ord FROM creatives")}
            # какое объявление группы показывать: уже оценённое, затем уже показываемое, с самой частой подписью, самое долгое в показе
            rated = {r[0]: r[1] for r in con.execute("SELECT creative_id, COUNT(*) FROM answers WHERE state=0 GROUP BY creative_id")}
            shown = {r[0] for r in con.execute("SELECT id FROM creatives WHERE active=1 AND dup_of IS NULL")}
            for g in groups:
                texts: dict[str, int] = {}
                for it in g:
                    texts[it["_text"]] = texts.get(it["_text"], 0) + 1
                g.sort(key=lambda it: (-rated.get(it["id"], 0), it["preview_only"], it["id"] not in shown, -texts[it["_text"]],
                                       -(it["days"] or 0), it["id"]))
                g[0]["same"] = len(g)
                for it in g[1:]:
                    it["dup_of"], it["same"] = g[0]["id"], len(g)
            base = max([o for o in known.values() if o is not None], default=0.0)
            base = (int(base) + 1) if known else 0
            # новые креативы: по кругу между рекламодателями, внутри рекламодателя случайно
            rnd = random.Random(20261222)
            by_adv: dict[str, list] = {}
            for it in items:
                if it["id"] not in known:
                    by_adv.setdefault(it["adv"], []).append(it)
            new_ord = {}
            for adv in sorted(by_adv):
                lst = by_adv[adv]
                rnd.shuffle(lst)
                for i, it in enumerate(lst):
                    new_ord[it["id"]] = base + i + rnd.random()
            for it in items:
                active = 1 if it["media"] else 0
                if not active:
                    stats["no_files"] += 1
                elif it["dup_of"]:
                    stats["duplicates"] += 1
                else:
                    stats["off_topic" if it["cat"] == OFF_CAT else "shown"] += 1
                    stats["preview_only"] += 1 if it["preview_only"] else 0
                vals = (it["adv"], it["fmt"], it["cat"], it["text"], it["head"], it["descr"], it["slides"], it["cta"], it["land"], it["dom"], it["start"], it["days"], it["uses"],
                        it["label"], it["dur"], json.dumps(it["media"], ensure_ascii=False), it["hash"], it["dup_of"], it["same"], active, it["raw"])
                if it["id"] in known:
                    con.execute("UPDATE creatives SET adv=?, fmt=?, cat=?, text=?, head=?, descr=?, slides=?, cta=?, land=?, dom=?, start=?, days=?, uses=?, label=?, "
                                "dur=?, media=?, hash=?, dup_of=?, same=?, active=?, raw=? WHERE id=?", (*vals, it["id"]))
                else:
                    stats["new"] += 1
                    con.execute("INSERT INTO creatives(adv, fmt, cat, text, head, descr, slides, cta, land, dom, start, days, uses, label, dur, media, hash, dup_of, "
                                "same, active, raw, id, ord, added_at) VALUES(" + ",".join("?" * 24) + ")",
                                (*vals, it["id"], new_ord[it["id"]], now_utc()))
            con.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('import_last', ?)", (json.dumps({"at": now_utc(), **stats}, ensure_ascii=False),))
    return stats


def _import_job():
    t0 = time.time()
    try:
        stats = run_import()
        _import["last"] = {"ok": True, "at": now_utc(), "seconds": round(time.time() - t0, 1), **stats}
    except Exception as e:  # noqa: BLE001 - итог ошибки нужен в ответе администратору
        _import["last"] = {"ok": False, "at": now_utc(), "error": f"{type(e).__name__}: {e}"[:500]}
    finally:
        _import["running"] = False


@app.post("/api/admin/import")
def admin_import(request: Request):
    need_admin(request)
    if not (MEDIA / "rows.json").is_file():
        raise HTTPException(400, "Сначала загрузите rows.json")
    with _import_lock:
        if _import["running"]:
            return {"ok": True, "running": True}
        _import["running"] = True
    threading.Thread(target=_import_job, daemon=True).start()
    return {"ok": True, "running": True}
