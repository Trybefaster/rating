"""Проверка разделов на данных рейтинга на настоящей PostgreSQL: загрузка набора в базу, справочник из базы,
публикации и сравнение, правка профиля, профиль человека, PDF после входа, подписка, открытые данные.
Запуск: DATABASE_URL=... pytest -q tests"""
import io
import json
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

import psycopg
import pytest
from fastapi.testclient import TestClient
from PIL import Image

import catalog
import mail
import rating_import
from main import DB_URL, app, q

ADMIN = "fedor@panpro.agency"
TABLES = ("audit_log", "rate_events", "exclusions", "crm_outbox", "settings", "ig_requests", "request_codes", "requests", "media",
          "competitors", "company_links", "profile_edits", "downloads", "subscriptions", "sessions", "login_codes", "users",
          "scores", "rating_runs", "mentions", "articles", "person_roles", "people", "companies", "outlets", "sectors",
          "ig_posts", "ig_snapshots", "ig_accounts")


def bundle(tmp, drop_url=None):
    """Маленький набор: три банка, первое лицо, два издания, пять статей."""
    os.makedirs(tmp, exist_ok=True)
    ent = {
        "sectors": [{"id": "banki", "title": "Банки и финтех", "pos": 0}],
        "outlets": [{"id": "a.kz", "tier": "A", "weight": 1.0}, {"id": "b.kz", "tier": "B", "weight": 0.6}],
        "companies": [
            {"entity": "c:banki/halyk", "sector": "banki", "slug": "halyk", "name": "Halyk Bank", "full_name": "Halyk Bank (Народный банк)",
             "patterns": [{"rx": r"\bHalyk\b", "ci": False}], "excludes": [], "domains": ["halykbank.kz"]},
            {"entity": "c:banki/kaspi", "sector": "banki", "slug": "kaspi", "name": "Kaspi.kz", "patterns": [], "domains": ["kaspi.kz"]},
            {"entity": "c:banki/bcc", "sector": "banki", "slug": "bcc", "name": "Банк ЦентрКредит", "patterns": [], "domains": ["bcc.kz"]},
        ],
        "people": [{"entity": "p:proverka-testova", "slug": "proverka-testova", "name": "Проверка Тестова", "kind": "first", "patterns": [],
                    "source": "тест", "roles": [{"company": "c:banki/halyk", "role": "Председатель правления", "is_first": True, "source": "тест"}]}],
    }
    hits = [
        {"outlet": "a.kz", "url": "https://a.kz/1", "title": "Halyk открыл отделение", "date": "2026-11-20",
         "mentions": [{"entity": "c:banki/halyk", "in_title": True, "tone": 1}, {"entity": "p:proverka-testova", "in_title": False, "tone": 1}]},
        {"outlet": "b.kz", "url": "https://b.kz/2", "title": "Банки снизили ставки", "date": "2026-10-05",
         "mentions": [{"entity": "c:banki/halyk", "in_title": False, "tone": 0}, {"entity": "c:banki/kaspi", "in_title": False, "tone": 0}]},
        {"outlet": "a.kz", "url": "https://a.kz/3", "title": "Суд оштрафовал банк", "date": "2026-09-01",
         "mentions": [{"entity": "c:banki/halyk", "in_title": False, "tone": -1}]},
        {"outlet": "a.kz", "url": "https://a.kz/4", "title": "Новость из России", "date": "2026-08-01",
         "mentions": [{"entity": "c:banki/halyk", "in_title": False, "tone": 0, "ru_only": True}]},
        {"outlet": "b.kz", "url": "https://b.kz/5", "title": "Kaspi запустил сервис", "date": "2026-07-11",
         "mentions": [{"entity": "c:banki/kaspi", "in_title": True, "tone": 1}]},
    ]
    if drop_url:
        hits = [h for h in hits if h["url"] != drop_url]
    def score(e, pool, idx, rank, n):
        return {"entity": e, "pool": pool, "idx": idx, "rank": rank, "articles": n, "in_title": 1, "stories": n, "wstories": float(n),
                "outlets": 2, "months": [0, 1, 0, 1, 1, 1], "tone": {"pos": 34, "neg": 33, "neu": 33}, "top_outlets": [["a.kz", 2]]}
    run = {"period_start": "2026-06-01", "period_end": "2026-11-30", "months": ["2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11"],
           "articles_total": 1000, "outlets_total": 2, "note": "тест",
           "scores": [score("c:banki/halyk", "banki", 96, 1, 3), score("c:banki/kaspi", "banki", 60, 2, 2), score("c:banki/bcc", "banki", 20, 3, 0),
                      score("p:proverka-testova", "first", 80, 1, 1)]}
    json.dump(ent, open(os.path.join(tmp, "entities.json"), "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(run, open(os.path.join(tmp, "run.json"), "w", encoding="utf-8"), ensure_ascii=False)
    with open(os.path.join(tmp, "hits.jsonl"), "w", encoding="utf-8") as f:
        for h in hits:
            f.write(json.dumps(h, ensure_ascii=False) + "\n")
    return tmp


def load(tmp, **kw):
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        res = rating_import.load_bundle(conn, bundle(tmp, **kw))
    catalog.reset()
    return res


def csrf_of(html):
    m = re.search(r'name="csrf" value="([^"]+)"', html)
    assert m, "нет поля csrf"
    return m.group(1)


def last_code(email):
    for m in reversed(mail.OUTBOX):
        if m["to"] == email and m["subject"].startswith("Код входа"):
            return re.search(r"(\d{6})", m["subject"]).group(1)
    raise AssertionError("кода нет")


def login(c, email, nxt=""):
    c.cookies.clear()
    q("delete from rate_events")  # в проверках входим чаще, чем разрешает ограничение частоты
    r = c.get("/vhod" + ("?e=" + nxt if nxt else ""))
    r = c.post("/vhod", data={"email": email, "csrf": csrf_of(r.text), "next": nxt}, follow_redirects=False)
    assert r.status_code == 303, r.text[:300]
    r = c.get(r.headers["location"])
    m = re.search(r'name="next" value="([^"]*)"', r.text)
    return c.post("/vhod/kod", data={"code": last_code(email), "csrf": csrf_of(r.text), "consent": "1", "next": m.group(1) if m else ""},
                  follow_redirects=False)


def png_bytes():
    b = io.BytesIO()
    Image.new("RGB", (600, 600), (11, 107, 76)).save(b, "PNG")
    return b.getvalue()


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    site = tmp_path_factory.mktemp("site")
    os.makedirs(site / "pdf")
    (site / "pdf" / "banki-halyk.pdf").write_bytes(b"%PDF-1.4 test")
    os.environ["SITE_DIR"] = str(site)
    with TestClient(app) as c:
        for t in TABLES:
            q(f"delete from {t}")
        load(str(tmp_path_factory.mktemp("bundle")))
        yield c
        for t in TABLES:
            q(f"delete from {t}")
        catalog.reset()


def test_import_counts_and_catalog_from_db(client, tmp_path):
    assert q("select count(*) n from companies", one=True)["n"] == 3
    assert q("select count(*) n from articles", one=True)["n"] == 5
    assert q("select count(*) n from mentions", one=True)["n"] == 7
    ent = catalog.entity("c:banki/halyk")
    assert ent["rank"] == 1 and ent["index"] == 96 and ent["n"] == 3 and ent["first"] == "p:proverka-testova"
    assert ent["url"].endswith("/banki/halyk/") and ent["domains"] == ["halykbank.kz"]
    assert catalog.entity("p:proverka-testova")["company"] == "c:banki/halyk"
    assert catalog.domain_match("pr@halykbank.kz", "p:proverka-testova")


def test_import_again_replaces_window_and_keeps_owner_fields(client, tmp_path):
    q("update companies set site='https://halykbank.kz', about='текст владельца' where entity='c:banki/halyk'")
    res = load(str(tmp_path / "b2"), drop_url="https://a.kz/3")
    assert res["hits"]["articles"] == 4
    assert q("select count(*) n from articles", one=True)["n"] == 4, "статья, которой нет в новом наборе, уходит из окна"
    assert q("select count(*) n from mentions where entity='c:banki/halyk'", one=True)["n"] == 3
    c = q("select site, about from companies where entity='c:banki/halyk'", one=True)
    assert c["site"] == "https://halykbank.kz" and c["about"] == "текст владельца"
    assert q("select count(*) n from rating_runs", one=True)["n"] == 2
    load(str(tmp_path / "b3"))
    assert q("select count(*) n from articles", one=True)["n"] == 5
    assert q("select count(*) n from person_roles", one=True)["n"] == 1


def test_publications_need_confirmed_company(client):
    assert login(client, "someone@gmail.com").status_code == 303
    r = client.get("/kabinet/publikatsii?e=c:banki/halyk")
    assert r.status_code == 403 and "Нужен доступ" in r.text
    assert client.get("/kabinet/publikatsii.csv?e=c:banki/halyk").status_code == 403

    login(client, "pr@halykbank.kz")
    r = client.get("/kabinet/kompaniya")
    r = client.post("/kabinet/kompaniya", data={"e": "c:banki/halyk", "csrf": csrf_of(r.text)}, follow_redirects=True)
    assert "Все публикации о компании" in r.text and "Данные компании на странице рейтинга" in r.text
    r = client.get("/kabinet/publikatsii?e=c:banki/halyk")
    assert r.status_code == 200
    assert "Halyk открыл отделение" in r.text and "Суд оштрафовал банк" in r.text
    assert "Новость из России" not in r.text, "российская новость без казахстанского контекста в список не идет"
    assert "3 публикаций в 2 изданиях" in r.text
    neg = client.get("/kabinet/publikatsii?e=c:banki/halyk&ton=neg")
    assert "Суд оштрафовал банк" in neg.text and "Halyk открыл отделение" not in neg.text
    oct_ = client.get("/kabinet/publikatsii?e=c:banki/halyk&mes=2026-10")
    assert "Банки снизили ставки" in oct_.text and "Суд оштрафовал банк" not in oct_.text
    csvr = client.get("/kabinet/publikatsii.csv?e=c:banki/halyk")
    assert csvr.status_code == 200 and csvr.text.count("\n") == 4 and "https://a.kz/1" in csvr.text
    # чужая компания без подписки закрыта
    assert client.get("/kabinet/publikatsii?e=c:banki/kaspi").status_code == 403


def test_compare_with_competitors(client):
    r = client.get("/kabinet/kompaniya?e=c:banki/halyk")
    tok = csrf_of(r.text)
    client.post("/kabinet/konkurenty", data={"csrf": tok, "e": "c:banki/halyk", "c": ["c:banki/kaspi"]}, follow_redirects=False)
    r = client.get("/kabinet/sravnenie?e=c:banki/halyk")
    assert r.status_code == 200 and "Kaspi.kz" in r.text and "(вы)" in r.text and "Банк ЦентрКредит" not in r.text


def test_profile_edit_goes_through_admin(client):
    r = client.get("/kabinet/kompaniya?e=c:banki/halyk")
    tok = csrf_of(r.text)
    bad = client.post("/kabinet/profil-stranitsy", data={"csrf": tok, "e": "c:banki/halyk", "site": "halyk"}, follow_redirects=False)
    assert "err=site" in bad.headers["location"]
    ok = client.post("/kabinet/profil-stranitsy", data={"csrf": tok, "e": "c:banki/halyk", "instagram": "@Halykbank", "about": "Крупнейший банк страны.",
                                                         "press_contact": "press@halykbank.kz"}, follow_redirects=False)
    assert "ok=profil" in ok.headers["location"]
    pe = q("select * from profile_edits order by id desc limit 1", one=True)
    assert pe["status"] == "pending" and pe["fields"]["instagram"] == "halykbank"
    assert q("select instagram from companies where entity='c:banki/halyk'", one=True)["instagram"] is None, "до проверки на сайт не попадает"
    assert any(m["to"] == ADMIN and "правка профиля" in m["subject"] for m in mail.OUTBOX)
    # обычный пользователь одобрить не может
    client.post(f"/admin/profile/{pe['id']}", data={"csrf": tok, "status": "approved"}, follow_redirects=False)
    assert q("select status from profile_edits where id=%s", (pe["id"],), one=True)["status"] == "pending"

    login(client, ADMIN)
    r = client.get("/admin")
    assert r.status_code == 200 and "Правки профилей" in r.text and "PDF-паспорта" in r.text and "Последний расчет" in r.text
    client.post(f"/admin/profile/{pe['id']}", data={"csrf": csrf_of(r.text), "status": "approved"}, follow_redirects=False)
    c = q("select instagram, about, press_contact from companies where entity='c:banki/halyk'", one=True)
    assert c["instagram"] == "halykbank" and c["about"] == "Крупнейший банк страны." and c["press_contact"] == "press@halykbank.kz"
    pub = client.get("/api/public/profiles.json").json()
    assert any(x["entity"] == "c:banki/halyk" and x["instagram"] == "halykbank" for x in pub["companies"])


def test_person_claims_own_profile_and_uploads_photo(client):
    login(client, "testova@halykbank.kz")
    r = client.get("/kabinet/chelovek")
    assert "Проверка Тестова" in r.text
    r = client.post("/kabinet/chelovek", data={"csrf": csrf_of(r.text), "e": "p:proverka-testova", "proof": "рабочая почта"}, follow_redirects=True)
    assert "Доступ на проверке" in r.text, "человека всегда подтверждает администратор, даже с корпоративной почтой"
    link = q("select * from company_links where entity='p:proverka-testova'", one=True)
    assert link["status"] == "pending" and link["method"] == "domain"
    up = client.post("/kabinet/chelovek/foto", data={"csrf": csrf_of(r.text), "e": "p:proverka-testova", "consent": "1"},
                     files={"file": ("me.png", png_bytes(), "image/png")}, follow_redirects=False)
    assert up.headers["location"] == "/kabinet", "до подтверждения загрузка закрыта"

    login(client, ADMIN)
    r = client.get("/admin")
    client.post(f"/admin/link/{link['id']}", data={"csrf": csrf_of(r.text), "status": "confirmed"}, follow_redirects=False)

    login(client, "testova@halykbank.kz")
    r = client.get("/kabinet/chelovek?e=p:proverka-testova")
    assert "Ваше фото" in r.text and "Все публикации обо мне" in r.text
    tok = csrf_of(r.text)
    nocons = client.post("/kabinet/chelovek/foto", data={"csrf": tok, "e": "p:proverka-testova"},
                         files={"file": ("me.png", png_bytes(), "image/png")}, follow_redirects=False)
    assert "err=consent" in nocons.headers["location"]
    up = client.post("/kabinet/chelovek/foto", data={"csrf": tok, "e": "p:proverka-testova", "consent": "1", "source": "личный архив"},
                     files={"file": ("me.png", png_bytes(), "image/png")}, follow_redirects=False)
    assert "ok=media" in up.headers["location"]
    mrow = q("select * from media where entity='p:proverka-testova'", one=True)
    assert mrow["kind"] == "photo" and mrow["status"] == "pending" and mrow["consent"] is True
    r = client.get("/kabinet/publikatsii?e=p:proverka-testova")
    assert r.status_code == 200 and "Halyk открыл отделение" in r.text
    ed = client.post("/kabinet/profil-stranitsy", data={"csrf": tok, "e": "p:proverka-testova", "about": "Банкир.", "site": "https://x.kz"},
                     follow_redirects=False)
    assert "ok=profil" in ed.headers["location"]
    assert "site" not in q("select fields from profile_edits where entity='p:proverka-testova'", one=True)["fields"], "у человека поля «сайт» нет"


def test_pdf_after_login_by_default_and_admin_can_open(client):
    client.cookies.clear()
    r = client.get("/pdf/banki-halyk.pdf", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/vhod?e=pdf:banki-halyk", "без входа PDF не выдается"
    assert client.get("/pdf/../main.py").status_code == 404
    before = q("select count(*) n from crm_outbox where kind='pdf_download'", one=True)["n"]
    done = login(client, "buyer@company.kz", nxt="pdf:banki-halyk")
    assert done.headers["location"] == "/pdf/banki-halyk.pdf", "после входа человек возвращается к файлу"
    r = client.get("/pdf/banki-halyk.pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF") and r.headers["content-type"] == "application/pdf"
    assert "no-store" in r.headers["cache-control"]
    assert client.get("/pdf/banki-nope.pdf").status_code == 404
    client.get("/pdf/banki-halyk.pdf")
    d = q("select count(*) n from downloads where file='banki-halyk.pdf' and entity='c:banki/halyk'", one=True)["n"]
    assert d == 2
    assert q("select count(*) n from crm_outbox where kind='pdf_download'", one=True)["n"] == before + 1, "в amoCRM уходит только первое скачивание"
    reg = q("select payload from crm_outbox where kind='registration' order by id desc limit 1", one=True)["payload"]
    assert reg["entity_name"] == "Halyk Bank" and reg["source"] == "PDF-паспорт"

    login(client, ADMIN)
    r = client.get("/admin")
    assert "только после входа" in r.text
    client.post("/admin/nastroyka", data={"csrf": csrf_of(r.text), "key": "pdf_gate", "on": "0"}, follow_redirects=False)
    client.cookies.clear()
    r = client.get("/pdf/banki-halyk.pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF"), "администратор открыл PDF всем"
    login(client, ADMIN)
    r = client.get("/admin")
    client.post("/admin/nastroyka", data={"csrf": csrf_of(r.text), "key": "pdf_gate", "on": "1"}, follow_redirects=False)


def test_subscription_opens_any_company(client):
    login(client, "buyer@company.kz")
    assert client.get("/kabinet/publikatsii?e=c:banki/kaspi").status_code == 403
    login(client, ADMIN)
    r = client.get("/admin")
    tok = csrf_of(r.text)
    miss = client.post("/admin/podpiska", data={"csrf": tok, "email": "nobody@x.kz", "days": "30"}, follow_redirects=False)
    assert "err=nouser" in miss.headers["location"]
    client.post("/admin/podpiska", data={"csrf": tok, "email": "buyer@company.kz", "days": "30"}, follow_redirects=False)
    login(client, "buyer@company.kz")
    r = client.get("/kabinet/publikatsii?e=c:banki/kaspi")
    assert r.status_code == 200 and "Kaspi запустил сервис" in r.text
    login(client, ADMIN)
    r = client.get("/admin")
    client.post("/admin/podpiska", data={"csrf": csrf_of(r.text), "email": "buyer@company.kz", "action": "stop"}, follow_redirects=False)
    login(client, "buyer@company.kz")
    assert client.get("/kabinet/publikatsii?e=c:banki/kaspi").status_code == 403


def test_add_person_request_and_public_rating(client):
    client.cookies.clear()
    r = client.get("/dobavit-cheloveka")
    assert r.status_code == 200 and "Добавить человека в рейтинг" in r.text
    tok = csrf_of(r.text)
    bad = client.post("/dobavit-cheloveka", data={"csrf": tok, "who": "Иван Иванов", "name": "Анна", "role": "PR", "email": "anna@corp.kz", "ok": "1"})
    assert bad.status_code == 400, "без компании и должности человека заявка не принимается"
    ok = client.post("/dobavit-cheloveka", data={"csrf": tok, "who": "Иван Иванов", "name": "Анна", "role": "PR", "email": "anna@corp.kz",
                                                 "text": "Корпорация, финансовый директор", "ok": "1"})
    assert ok.status_code == 200
    row = q("select * from requests where kind='add_person'", one=True)
    assert row["payload"]["who"] == "Иван Иванов" and row["status"] == "new"
    assert any(m["to"] == ADMIN and "Добавить человека" in m["subject"] for m in mail.OUTBOX)
    data = client.get("/api/public/rating.json").json()
    assert data["run"]["articles"] == 1000 and any(s["entity"] == "c:banki/halyk" and s["rank"] == 1 for s in data["scores"])


def test_first_setup_page_saves_mail_key_and_closes_after_admin_login(client, monkeypatch):
    import main
    q("delete from settings where key in ('setup_done', 'secret:resend')")
    tok = "t" * 40
    monkeypatch.setattr(main, "SETUP_TOKEN", tok)
    client.cookies.clear()
    assert client.get("/pervaya-nastroyka/wrong").status_code == 404
    r = client.get("/pervaya-nastroyka/" + tok)
    assert r.status_code == 200 and "Ключ Resend" in r.text
    assert client.post("/pervaya-nastroyka/" + tok, data={"key": "not a key"}).status_code == 400

    sent = []

    class Resp:
        def __init__(self, code, text=""):
            self.status_code, self.text = code, text

    def fake_post(url, **kw):
        sent.append(kw)
        return Resp(403, "domain is not verified") if kw["headers"]["Authorization"].endswith("bad_key_0123456789") else Resp(200)

    monkeypatch.setattr(mail.httpx, "post", fake_post)
    bad = client.post("/pervaya-nastroyka/" + tok, data={"key": "re_bad_key_0123456789"})
    assert bad.status_code == 400 and "domain is not verified" in bad.text
    assert q("select 1 from settings where key='secret:resend'", one=True) is None, "при ошибке Resend ключ не сохраняется"
    ok = client.post("/pervaya-nastroyka/" + tok, data={"key": "re_good_key_0123456789"})
    assert ok.status_code == 200 and "Ключ сохранен" in ok.text and "re_good" not in ok.text
    assert mail.configured() and sent[-1]["json"]["to"] == [ADMIN]
    assert client.get("/health").json()["mail"] is True

    # письма теперь уходят через Resend: код входа берем из перехваченного запроса
    client.cookies.clear()
    q("delete from rate_events")
    r = client.get("/vhod")
    client.post("/vhod", data={"email": ADMIN, "csrf": csrf_of(r.text)}, follow_redirects=False)
    code = re.search(r"(\d{6})", sent[-1]["json"]["subject"]).group(1)
    r = client.get("/vhod/kod")
    done = client.post("/vhod/kod", data={"code": code, "csrf": csrf_of(r.text), "consent": "1"}, follow_redirects=False)
    assert done.status_code == 303
    assert client.get("/pervaya-nastroyka/" + tok).status_code == 404, "после первого входа администратора страница закрыта"
    r = client.get("/admin")
    assert "Ключи: почта и amoCRM" in r.text and "re_good" not in r.text
    amo_bad = client.post("/admin/klyuchi", data={"csrf": csrf_of(r.text), "what": "amo", "subdomain": "panpro.amocrm.ru", "token": "short"}, follow_redirects=False)
    assert "err=amo" in amo_bad.headers["location"]
    amo_ok = client.post("/admin/klyuchi", data={"csrf": csrf_of(r.text), "what": "amo", "subdomain": "https://panpro.amocrm.ru/", "token": "x" * 300}, follow_redirects=False)
    assert "ok=amo" in amo_ok.headers["location"]
    import amo
    assert amo.enabled() and amo.base_url() == "https://panpro.amocrm.ru"
    q("delete from settings where key in ('secret:resend', 'secret:amo', 'amo')")
