"""Проверка кабинета на настоящей PostgreSQL: вход по коду, компания, загрузка, заявки, администратор.
Запуск: DATABASE_URL=... pytest -q tests"""
import io
import os
import re
import sys

os.environ.setdefault("DEV", "1")
os.environ.setdefault("APP_SECRET", "test-secret")
os.environ.setdefault("CATALOG_REMOTE", "0")
os.environ.setdefault("MEDIA_DIR", "/tmp/lk-test-media")
os.environ.setdefault("STATE_DIR", "/tmp/lk-test-state")
os.environ.setdefault("ADMIN_EMAILS", "fedor@panpro.agency")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import mail
from main import app, q


def csrf_of(html):
    m = re.search(r'name="csrf" value="([^"]+)"', html)
    assert m, "нет поля csrf"
    return m.group(1)


def last_code(email):
    for m in reversed(mail.OUTBOX):
        if m["to"] == email and m["subject"].startswith("Код входа"):
            return re.search(r"(\d{6})", m["subject"]).group(1)
    raise AssertionError("кода нет")


def login(c, email, consent=True):
    r = c.get("/vhod")
    r = c.post("/vhod", data={"email": email, "csrf": csrf_of(r.text)}, follow_redirects=False)
    assert r.status_code == 303, r.text[:300]
    r = c.get("/vhod/kod")
    data = {"code": last_code(email), "csrf": csrf_of(r.text)}
    if consent:
        data["consent"] = "1"
    return c.post("/vhod/kod", data=data, follow_redirects=False)


def png_bytes(color=(11, 107, 76)):
    b = io.BytesIO()
    Image.new("RGB", (600, 400), color).save(b, "PNG")
    return b.getvalue()


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        for t in ("audit_log", "rate_events", "requests", "media", "competitors", "company_links", "sessions", "login_codes", "users"):
            q(f"delete from {t}")
        yield c


def test_home_and_headers(client):
    r = client.get("/")
    assert r.status_code == 200 and "Вход по коду на почту" in r.text
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert client.get("/health").json()["db"] is True


def test_csrf_required(client):
    r = client.post("/vhod", data={"email": "a@b.kz"})
    assert r.status_code == 400


def test_login_flow_and_company(client):
    email = "pr@halykbank.kz"
    r = client.get("/vhod")
    client.post("/vhod", data={"email": email, "csrf": csrf_of(r.text)}, follow_redirects=False)
    r = client.get("/vhod/kod")
    bad = client.post("/vhod/kod", data={"code": "000000" if last_code(email) != "000000" else "111111", "csrf": csrf_of(r.text), "consent": "1"})
    assert bad.status_code == 400 and "Осталось попыток" in bad.text
    nocons = client.post("/vhod/kod", data={"code": last_code(email), "csrf": csrf_of(r.text)})
    assert nocons.status_code == 400 and "согласие" in nocons.text
    ok = client.post("/vhod/kod", data={"code": last_code(email), "csrf": csrf_of(r.text), "consent": "1"}, follow_redirects=False)
    assert ok.status_code == 303 and ok.headers["location"] == "/kabinet"
    r = client.get("/kabinet")
    assert email in r.text
    r = client.get("/kabinet/kompaniya")
    r = client.post("/kabinet/kompaniya", data={"e": "c:banki/halyk", "csrf": csrf_of(r.text)}, follow_redirects=True)
    assert "Логотип компании" in r.text, "почта на домене компании должна открыть доступ сразу"
    tok = csrf_of(r.text)
    up = client.post("/kabinet/media", data={"csrf": tok, "e": "c:banki/halyk", "target": "c:banki/halyk", "consent": "1", "source": "сайт банка"},
                     files={"file": ("logo.png", png_bytes(), "image/png")}, follow_redirects=False)
    assert up.status_code == 303 and "ok=media" in up.headers["location"]
    bad = client.post("/kabinet/media", data={"csrf": tok, "e": "c:banki/halyk", "target": "c:banki/halyk", "consent": "1"},
                      files={"file": ("x.png", b"not an image", "image/png")}, follow_redirects=False)
    assert "err=format" in bad.headers["location"]
    comp = client.post("/kabinet/konkurenty", data={"csrf": tok, "e": "c:banki/halyk", "c": ["c:banki/kaspi", "c:banki/bcc"]}, follow_redirects=False)
    assert comp.status_code == 303
    assert q("select count(*) n from competitors", one=True)["n"] == 2
    assert q("select count(*) n from media where status='pending'", one=True)["n"] == 1


def test_manual_check_for_other_domain():
    with TestClient(app) as c:
        assert login(c, "someone@gmail.com").status_code == 303
        r = c.get("/kabinet/kompaniya")
        r = c.post("/kabinet/kompaniya", data={"e": "c:banki/kaspi", "csrf": csrf_of(r.text)}, follow_redirects=True)
        assert "Доступ на проверке" in r.text
        assert any(m["to"] == "fedor@panpro.agency" and "подтвердить связь" in m["subject"] for m in mail.OUTBOX)
        assert c.get("/admin", follow_redirects=False).status_code == 303


def test_public_removal_request():
    with TestClient(app) as c:
        r = c.get("/udalenie?e=p:timur-turlov")
        assert r.status_code == 200 and "Тимур Турлов" in r.text
        miss = c.post("/udalenie", data={"csrf": csrf_of(r.text), "e": "p:timur-turlov", "name": "Иван"})
        assert miss.status_code == 400
        r = c.post("/udalenie", data={"csrf": csrf_of(r.text), "e": "p:timur-turlov", "name": "Иван Петров", "role": "PR-директор",
                                      "email": "ivan@freedombank.kz", "why": "Прошу удалить", "ok": "1"})
        assert r.status_code == 200 and "отправлена" in r.text
        row = q("select * from requests where kind='removal' order by id desc limit 1", one=True)
        assert row["domain_match"] is True and row["entity"] == "p:timur-turlov"
        assert any(m["to"] == "fedor@panpro.agency" and "удаление" in m["subject"].lower() for m in mail.OUTBOX)


def test_admin_approves_media():
    with TestClient(app) as c:
        assert login(c, "fedor@panpro.agency").status_code == 303
        r = c.get("/admin")
        assert r.status_code == 200 and "Заявки и проверки" in r.text
        mid = q("select id from media where status='pending' limit 1", one=True)["id"]
        assert c.get(f"/admin/media/{mid}/file").headers["content-type"] == "image/webp"
        r = c.post(f"/admin/media/{mid}", data={"csrf": csrf_of(r.text), "status": "approved"}, follow_redirects=False)
        assert r.status_code == 303
        pub = c.get("/api/public/media.json").json()
        assert "c:banki/halyk" in pub and pub["c:banki/halyk"]["logo"]["url"].endswith(".webp")
        fname = pub["c:banki/halyk"]["logo"]["url"].rsplit("/", 1)[1]
        assert c.get("/media/pub/" + fname).status_code == 200
        csv_r = c.get("/admin/export.csv")
        assert csv_r.status_code == 200 and "Удаление" not in csv_r.text[:5] and "removal" in csv_r.text


def test_rate_limit_codes():
    with TestClient(app) as c:
        codes = 0
        for _ in range(7):
            r = c.get("/vhod")
            r = c.post("/vhod", data={"email": "spam@example.kz", "csrf": csrf_of(r.text)}, follow_redirects=False)
            codes += r.status_code == 303
        assert codes == 5 and r.status_code == 429
