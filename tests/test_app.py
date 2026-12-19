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
os.environ.setdefault("CRM_WORKER", "0")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import catalog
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


def last_rm_code(email):
    for m in reversed(mail.OUTBOX):
        if m["to"] == email and m["subject"].startswith("Код подтверждения"):
            return re.search(r"(\d{5})", m["subject"]).group(1)
    raise AssertionError("кода удаления нет")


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
        for t in ("audit_log", "rate_events", "exclusions", "crm_outbox", "settings", "ig_requests", "request_codes", "requests", "media", "competitors",
                  "company_links", "profile_edits", "downloads", "subscriptions", "sessions", "login_codes", "users",
                  "scores", "rating_runs", "mentions", "articles", "person_roles", "people", "companies", "outlets", "sectors",
                  "ig_posts", "ig_snapshots", "ig_accounts"):
            q(f"delete from {t}")
        catalog.reset()  # расчета в базе нет: справочник берется из data/catalog.json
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


def test_unverified_domain_goes_to_manual_check():
    """Домен из справочника, не прошедший проверку (чужой или общий для группы), связь сам не подтверждает."""
    assert catalog.domain_match("pr@halykbank.kz", "c:banki/halyk")
    assert catalog.domain_match("pr@press.halykbank.kz", "c:banki/halyk")
    assert not catalog.domain_match("pr@beeline.kz", "c:telekom/olx")        # домен другой компании
    assert not catalog.domain_match("pr@jmi.kz", "c:banki/bereke")           # сервис коротких ссылок
    assert not catalog.domain_match("pr@halykbank.kz", "c:telekom/halykmarket")  # общий домен группы
    assert not catalog.domain_match("pr@nothalykbank.kz", "c:banki/halyk")
    with TestClient(app) as c:
        assert login(c, "pr@beeline.kz").status_code == 303
        r = c.get("/kabinet/kompaniya")
        r = c.post("/kabinet/kompaniya", data={"e": "c:telekom/olx", "csrf": csrf_of(r.text)}, follow_redirects=True)
        assert "Доступ на проверке" in r.text
        assert q("select status, method from company_links where entity='c:telekom/olx'", one=True) == {"status": "pending", "method": "manual"}


def test_public_removal_request():
    with TestClient(app) as c:
        r = c.get("/udalenie?e=p:timur-turlov")
        assert r.status_code == 200 and "Тимур Турлов" in r.text
        miss = c.post("/udalenie", data={"csrf": csrf_of(r.text), "e": "p:timur-turlov", "name": "Иван"})
        assert miss.status_code == 400
        r = c.post("/udalenie", data={"csrf": csrf_of(r.text), "e": "p:timur-turlov", "name": "Иван Петров", "role": "PR-директор",
                                      "email": "ivan@freedombank.kz", "why": "Прошу удалить", "ok": "1"}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/udalenie/kod?t="), "сначала код на почту"
        loc = r.headers["location"]
        tok = loc.split("t=", 1)[1]
        row = q("select * from requests where kind='removal' order by id desc limit 1", one=True)
        assert row["status"] == "email_pending" and row["email_confirmed_at"] is None
        assert not any(m["to"] == "fedor@panpro.agency" and m["subject"].startswith("Удаление из рейтинга") for m in mail.OUTBOX)
        page = c.get(loc)
        assert "Код из 5 цифр" in page.text and "ivan@freedombank.kz" in page.text
        code = last_rm_code("ivan@freedombank.kz")
        bad = c.post("/udalenie/kod", data={"t": tok, "code": "00000" if code != "00000" else "11111", "csrf": csrf_of(page.text)})
        assert bad.status_code == 400 and "Осталось попыток" in bad.text
        again = c.post("/udalenie/kod/zanovo", data={"t": tok, "csrf": csrf_of(page.text)}, follow_redirects=False)
        assert again.status_code == 303 and "sent=1" in again.headers["location"]
        code2 = last_rm_code("ivan@freedombank.kz")
        if code2 != code:
            old_try = c.post("/udalenie/kod", data={"t": tok, "code": code, "csrf": csrf_of(page.text)})
            assert old_try.status_code == 400, "старый код после повторной отправки не работает"
        ok = c.post("/udalenie/kod", data={"t": tok, "code": code2, "csrf": csrf_of(page.text)})
        assert ok.status_code == 200 and "отправлена" in ok.text
        row = q("select * from requests where id=%s", (row["id"],), one=True)
        assert row["status"] == "new" and row["email_confirmed_at"] is not None
        assert row["domain_match"] is True and row["entity"] == "p:timur-turlov"
        assert any(m["to"] == "fedor@panpro.agency" and "удаление" in m["subject"].lower() for m in mail.OUTBOX)
        assert q("select count(*) n from crm_outbox where kind='removal'", one=True)["n"] == 1
        assert c.get(loc).status_code == 200 and "отправлена" in c.get(loc).text, "повторный заход показывает итог"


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


def test_admin_removal_decision():
    with TestClient(app) as c:
        assert login(c, "fedor@panpro.agency").status_code == 303
        r = c.get("/admin")
        assert "Убрать из рейтинга" in r.text and "подтверждена кодом" in r.text
        tok = csrf_of(r.text)
        rid = q("select id from requests where kind='removal' and status='new' order by id desc limit 1", one=True)["id"]
        no_note = c.post(f"/admin/removal/{rid}", data={"csrf": tok, "action": "reject"}, follow_redirects=False)
        assert "need_note" in no_note.headers["location"], "отказ без причины не проходит"
        ok = c.post(f"/admin/removal/{rid}", data={"csrf": tok, "action": "remove", "note": "проверено"}, follow_redirects=False)
        assert ok.status_code == 303
        ex = c.get("/api/public/exclusions.json")
        assert "p:timur-turlov" in ex.json()["entities"] and ex.headers["access-control-allow-origin"] == "https://rating.panpro.agency"
        assert q("select status from requests where id=%s", (rid,), one=True)["status"] == "done"
        assert any(m["to"] == "ivan@freedombank.kz" and "одобрена" in m["subject"] for m in mail.OUTBOX)
        assert "убрано из рейтинга" in c.get("/admin").text


def test_ig_add_form():
    with TestClient(app) as c:
        r = c.get("/instagram/dobavit?ot=tryberegular")
        assert r.status_code == 200 and "Добавить свой Instagram" in r.text
        bad = c.post("/instagram/dobavit", data={"csrf": csrf_of(r.text), "handle": "..bad..", "ok": "1"})
        assert bad.status_code == 400
        nocons = c.post("/instagram/dobavit", data={"csrf": csrf_of(r.text), "handle": "good.name"})
        assert nocons.status_code == 400
        ok = c.post("/instagram/dobavit", data={"csrf": csrf_of(r.text), "handle": "https://www.instagram.com/Some.User_1/?hl=ru", "name": "Тест",
                                                "email": "t@example.kz", "src": "tryberegular", "ok": "1"})
        assert ok.status_code == 200 and "@some.user_1 в очереди" in ok.text
        again = c.post("/instagram/dobavit", data={"csrf": csrf_of(r.text), "handle": "@some.user_1", "ok": "1"})
        assert "уже в списке" in again.text
        row = q("select * from ig_requests where handle='some.user_1'", one=True)
        assert row["source"] == "tryberegular" and row["status"] == "new"
        assert q("select count(*) n from crm_outbox where kind='ig_add'", one=True)["n"] == 1
        pub = c.get("/api/public/ig_queue.json").json()
        assert pub["handles"] == [{"h": "some.user_1", "src": "tryberegular"}] and "email" not in str(pub) and "Тест" not in str(pub)
        assert c.get("/admin/ig.json").status_code == 403
        assert login(c, "fedor@panpro.agency").status_code == 303
        lst = c.get("/admin/ig.json").json()
        assert [x["handle"] for x in lst] == ["some.user_1"]


def test_crm_push_with_mock(monkeypatch):
    import httpx
    import json as _j
    import main
    calls = []

    def handler(request):
        body = _j.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, body))
        p = request.url.path
        assert request.headers["authorization"] == "Bearer test-token"
        if p == "/api/v4/leads/pipelines" and request.method == "GET":
            return httpx.Response(200, json={"_embedded": {"pipelines": []}})
        if p == "/api/v4/leads/pipelines":
            b = body[0]
            sts = [{"id": 1000 + i, "name": st["name"], "sort": st["sort"], "type": 0} for i, st in enumerate(b["_embedded"]["statuses"])]
            return httpx.Response(200, json={"_embedded": {"pipelines": [{"id": 77 if "продажи" in b["name"] else 78, "name": b["name"], "_embedded": {"statuses": sts}}]}})
        if p == "/api/v4/leads/custom_fields" and request.method == "GET":
            return httpx.Response(200, json={"_embedded": {"custom_fields": []}})
        if p == "/api/v4/leads/custom_fields":
            return httpx.Response(200, json={"_embedded": {"custom_fields": [{"id": 500 + len(calls), "name": body[0]["name"]}]}})
        if p == "/api/v4/leads/complex":
            return httpx.Response(200, json=[{"id": 9001, "contact_id": 1, "company_id": None, "merged": False}])
        if p.endswith("/notes"):
            return httpx.Response(200, json={"_embedded": {"notes": [{"id": 1}]}})
        return httpx.Response(404, json={"path": p})

    monkeypatch.setenv("AMO_SUBDOMAIN", "panpro.amocrm.ru")
    monkeypatch.setenv("AMO_TOKEN", "test-token")
    with TestClient(app):
        pending = q("select count(*) n from crm_outbox where status='pending'", one=True)["n"]
        assert pending >= 4, "регистрации, компания, изображение, удаление, Instagram"
        sent = main.crm_run_once(httpx.MockTransport(handler))
        assert sent == min(pending, 10)
        assert main.setting("amo")["ready"] is True
        main.crm_run_once(httpx.MockTransport(handler))
        assert sum(1 for m, p, _ in calls if m == "POST" and p == "/api/v4/leads/pipelines") == 2, "воронки создаются один раз"
        lead = next(b for m, p, b in calls if p == "/api/v4/leads/complex")[0]
        assert lead["pipeline_id"] in (77, 78) and lead["status_id"] >= 1000 and lead["_embedded"]["contacts"][0]["name"]
        assert {t["name"] for t in lead["_embedded"]["tags"]} >= {"рейтинг"}
        assert q("select count(*) n from crm_outbox where status='sent'", one=True)["n"] == sent
        notes = [b for m, p, b in calls if p.endswith("/notes")]
        assert notes and notes[0][0]["params"]["text"]


def test_mail_reply_to(monkeypatch):
    """Письмо уходит с адресом для ответа; если Resend отклоняет запрос с этим полем, уходит без него."""
    sent = []

    class R:
        def __init__(self, code):
            self.status_code, self.text = code, "validation_error" if code >= 300 else "{}"

    def ok_post(url, **kw):
        sent.append(kw["json"])
        return R(200)

    monkeypatch.setattr(mail.httpx, "post", ok_post)
    assert mail.send("user@example.kz", "Тема", "Текст", key="re_test_key_0123456789", detail=True) == (True, "")
    assert sent[0]["reply_to"] == mail.REPLY_TO and sent[0]["to"] == ["user@example.kz"] and sent[0]["from"] == mail.FROM

    sent.clear()

    def picky_post(url, **kw):
        sent.append(dict(kw["json"]))
        return R(422 if "reply_to" in kw["json"] else 200)

    monkeypatch.setattr(mail.httpx, "post", picky_post)
    assert mail.send("user@example.kz", "Тема", "Текст", key="re_test_key_0123456789") is True
    assert len(sent) == 2 and "reply_to" in sent[0] and "reply_to" not in sent[1]

    sent.clear()
    monkeypatch.setattr(mail.httpx, "post", lambda url, **kw: (sent.append(1), R(403))[1])
    ok, why = mail.send("user@example.kz", "Тема", "Текст", key="re_test_key_0123456789", detail=True)
    assert ok is False and "403" in why and len(sent) == 1, "отказ по ключу или домену не повторяем"
