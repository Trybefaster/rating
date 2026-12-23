"""Проверки сервиса оценки креативов. Запуск: cd kreativy && python -m pytest -q tests"""
import hashlib
import importlib
import json
import os
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ACCESS, ADMIN = "klyuch-dostupa-dlya-proverki", "klyuch-admina-dlya-proverki"
ADM = {"X-Admin-Key": ADMIN}


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    data = tmp_path_factory.mktemp("data")
    os.environ.update(KR_DATA=str(data), KR_ACCESS_SHA256=sha(ACCESS), KR_ADMIN_SHA256=sha(ADMIN), APP_VERSION="test")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    mod = importlib.import_module("app")
    return mod


@pytest.fixture(scope="module")
def anon(srv):
    return TestClient(srv.app, follow_redirects=False)


@pytest.fixture(scope="module")
def cl(srv):
    c = TestClient(srv.app, follow_redirects=False)
    r = c.get("/", params={"k": ACCESS, "u": "Фёдор"})
    assert r.status_code == 303 and r.headers["location"].startswith("./?u=")
    assert "kr_access" in r.cookies or c.cookies.get("kr_access")
    return c


def put(cl, path, data):
    r = cl.put("/api/admin/put/" + path, content=data, headers=ADM)
    assert r.status_code == 200, r.text
    return r.json()


def test_access(anon, cl):
    assert anon.get("/").status_code == 403
    assert anon.get("/", params={"k": "ne-tot"}).status_code == 403
    assert anon.get("/api/state").status_code == 401
    assert anon.get("/api/queue", params={"rater": "x"}).status_code == 401
    assert anon.get("/m/base/a.jpg").status_code == 401
    assert anon.get("/api/export.json").status_code == 401
    assert anon.get("/health").json()["ok"] is True
    assert "Disallow: /" in anon.get("/robots.txt").text
    r = cl.get("/")
    assert r.status_code == 200 and "Креативы" in r.text
    assert r.headers["x-robots-tag"].startswith("noindex")
    assert anon.get("/static/style.css").status_code == 200


def test_admin_guard(anon, cl):
    assert anon.put("/api/admin/put/base/x.jpg", content=b"1").status_code == 403
    assert cl.put("/api/admin/put/base/x.jpg", content=b"1").status_code == 403  # ключ доступа не даёт права загрузки
    assert anon.put("/api/admin/put/base/x.jpg", content=b"1", headers={"X-Admin-Key": "ne-tot"}).status_code == 403
    assert anon.get("/api/admin/have").status_code == 403
    for bad in ("%2e%2e/x.jpg", "base/%2e%2e/%2e%2e/x.jpg", ".skrytyy", "a/.b/c"):
        assert anon.put("/api/admin/put/" + bad, content=b"1", headers=ADM).status_code in (400, 404), bad


def test_upload_and_import(srv, anon, cl):
    img1, img2, img3 = b"\xff\xd8JPEG-ODIN" * 50, b"\xff\xd8JPEG-DVA" * 60, b"\xff\xd8JPEG-TRI" * 70
    put(anon, "base/Агентство Раз/1_0.jpg", img1)
    put(anon, "base/Агентство Два/2_0.jpg", img2)
    put(anon, "base/Агентство Два/3_0.mp4", bytes(range(256)) * 400)
    put(anon, "th/3.jpg", b"\xff\xd8THUMB3")
    put(anon, "base/Агентство Три/4_0.jpg", img3)
    put(anon, "base/Агентство Три/4_1.jpg", img3 + b"x")
    put(anon, "base/Агентство Раз/5_0.jpg", img1)  # тот же файл и та же подпись: дубль
    put(anon, "th/7.jpg", b"\xff\xd8THUMB7")
    put(anon, "th/8.jpg", b"\xff\xd8THUMB8")
    rows = [
        {"id": "1", "adv": "Агентство Раз", "fmt": "картинка", "cat": "выездные туры", "text": "Вьетнам от 350 000 ₸", "cta": "Написать в WhatsApp",
         "dom": "wa.me", "start": "2026-11-01", "days": 51, "uses": 3, "label": "сильное", "files": ["Агентство Раз/1_0.jpg"], "th": "/x/th/1.jpg"},
        {"id": "2", "adv": "Агентство Два", "fmt": "картинка", "cat": "умра и хадж", "text": "Умра в январе", "files": ["Агентство Два/2_0.jpg"]},
        {"id": "3", "adv": "Агентство Два", "fmt": "видео", "cat": "выездные туры", "text": "Ролик про Египет", "dur": 24.5,
         "files": ["Агентство Два/3_0.mp4"], "th": "/home/claude/cr/th/3.jpg"},
        {"id": "4", "adv": "Агентство Три", "fmt": "карусель", "cat": "выездные туры", "text": "Карусель отелей",
         "files": ["Агентство Три/4_0.jpg", "Агентство Три/4_1.jpg"]},
        {"id": "5", "adv": "Агентство Раз", "fmt": "картинка", "cat": "выездные туры", "text": "Вьетнам от 350 000 ₸", "files": ["Агентство Раз/5_0.jpg"]},
        {"id": "6", "adv": "Агентство Шесть", "fmt": "видео", "cat": "выездные туры", "text": "Файл не скачался", "files": ["Агентство Шесть/6_0.mp4"]},
        {"id": "7", "adv": "Агентство Семь", "fmt": "картинка", "cat": "визы и билеты", "text": "Только превью", "files": ["Агентство Семь/7_0.jpg"], "th": "th/7.jpg"},
        {"id": "8", "adv": "Агентство Семь", "fmt": "видео", "cat": "визы и билеты", "text": "Ролик без файла, есть только кадр", "files": ["Агентство Семь/8_0.mp4"], "th": "th/8.jpg"},
    ]
    assert anon.post("/api/admin/import", headers=ADM).status_code == 400  # rows.json ещё нет
    put(anon, "rows.json", json.dumps(rows, ensure_ascii=False).encode())
    assert anon.post("/api/admin/import", headers=ADM).json()["running"] is True
    for _ in range(100):
        st = anon.get("/api/admin/status", headers=ADM).json()
        if not st["import"]["running"]:
            break
        time.sleep(0.05)
    last = st["import"]["last"]
    assert last["ok"], last
    assert (last["rows"], last["shown"], last["duplicates"], last["no_files"], last["preview_only"], last["new"]) == (8, 5, 1, 2, 1, 8)
    have = anon.get("/api/admin/have", headers=ADM).json()
    assert have["base/Агентство Раз/1_0.jpg"] == len(img1) and "rows.json" in have
    assert st["creatives"] == {"rows": 8, "shown": 5, "off_topic": 0, "duplicates": 1, "no_files": 2}
    # повторная загрузка ничего не ломает и порядок показа не меняет
    with srv.db() as con:
        before = [tuple(r) for r in con.execute("SELECT id, ord FROM creatives ORDER BY id")]
    assert srv.run_import()["new"] == 0
    with srv.db() as con:
        assert before == [tuple(r) for r in con.execute("SELECT id, ord FROM creatives ORDER BY id")]


def test_media_ranges(anon, cl):
    url = "/m/base/%D0%90%D0%B3%D0%B5%D0%BD%D1%82%D1%81%D1%82%D0%B2%D0%BE%20%D0%94%D0%B2%D0%B0/3_0.mp4"
    full = cl.get(url)
    assert full.status_code == 200 and len(full.content) == 256 * 400 and full.headers["accept-ranges"] == "bytes"
    assert full.headers["content-type"] == "video/mp4"
    part = cl.get(url, headers={"Range": "bytes=0-9"})
    assert part.status_code == 206 and part.content == bytes(range(10)) and part.headers["content-range"] == f"bytes 0-9/{256 * 400}"
    tail = cl.get(url, headers={"Range": "bytes=-5"})
    assert tail.status_code == 206 and tail.content == bytes(range(251, 256))
    mid = cl.get(url, headers={"Range": "bytes=1000-"})
    assert mid.status_code == 206 and len(mid.content) == 256 * 400 - 1000
    assert cl.get(url, headers={"Range": "bytes=999999999-"}).status_code == 416
    assert cl.get(url, headers={"If-None-Match": full.headers["etag"]}).status_code == 304
    assert cl.head(url).headers["content-length"] == str(256 * 400)
    assert anon.get(url).status_code == 401
    assert cl.get("/m/base/net.jpg").status_code == 404
    assert cl.get("/m/kreativy.db").status_code == 404 and cl.get("/m/%2e%2e/secret").status_code in (400, 404)


def test_flow(srv, cl):
    st = cl.get("/api/state", params={"rater": "Фёдор"}).json()
    assert st["total"] == 5 and st["me"] is None and st["raters"] == []
    assert {f["name"]: f["count"] for f in st["fmts"]} == {"картинка": 3, "видео": 1, "карусель": 1}
    assert cl.get("/api/queue", params={"rater": "Фёдор"}).status_code == 404  # оценщик ещё не создан
    me = cl.post("/api/rater", json={"name": "  Фёдор  "}).json()
    assert me == {"name": "Фёдор", "round": 1, "done": 0, "done_all_rounds": 0}
    assert cl.post("/api/rater", json={"name": "федор"}).json()["name"] == "Фёдор"  # тот же человек без ё и с маленькой буквы
    assert cl.post("/api/rater", json={"name": ""}).status_code == 400

    q = cl.get("/api/queue", params={"rater": "Фёдор"}).json()
    ids = [c["id"] for c in q["cards"]]
    assert sorted(ids) == ["1", "2", "3", "4", "7"] and (q["total"], q["done"]) == (5, 0)
    assert ids == [c["id"] for c in cl.get("/api/queue", params={"rater": "Фёдор"}).json()["cards"]]  # порядок постоянный
    by = {c["id"]: c for c in q["cards"]}
    assert by["3"]["media"][0]["t"] == "video" and by["3"]["media"][0]["poster"] == "m/th/3.jpg"
    assert len(by["4"]["media"]) == 2 and by["7"]["media"][0]["src"] == "m/th/7.jpg" and by["7"]["media"][0]["preview"] is True
    assert by["7"]["fmt"] == "картинка" and by["1"]["media"][0]["preview"] is False
    assert by["1"]["lib"].endswith("?id=1") and by["1"]["cta"] == "Написать в WhatsApp"
    assert [c["id"] for c in cl.get("/api/queue", params={"rater": "Фёдор", "skip": ",".join(ids[:2])}).json()["cards"]] == ids[2:]
    assert [c["id"] for c in cl.get("/api/queue", params={"rater": "Фёдор", "fmt": "видео"}).json()["cards"]] == ["3"]  # ролик без файла не показывается
    qc = cl.get("/api/queue", params={"rater": "Фёдор", "cat": "умра и хадж"}).json()
    assert [c["id"] for c in qc["cards"]] == ["2"] and qc["total"] == 1

    a = {"rater": "Фёдор", "creative_id": ids[0], "verdict": "like", "score": 4, "comment": " Цена в кадре ", "view_ms": 5300, "cid": "c-1"}
    r1 = cl.post("/api/answer", json=a).json()
    assert r1["ok"] and cl.post("/api/answer", json=a).json() == {"ok": True, "id": r1["id"], "repeat": True}
    q = cl.get("/api/queue", params={"rater": "Фёдор"}).json()
    assert [c["id"] for c in q["cards"]] == ids[1:] and q["done"] == 1  # оценённое второй раз не показывается
    for bad in ({"verdict": "super"}, {"verdict": "like", "score": 6}, {"verdict": "like", "score": "abc"}, {"verdict": "like", "creative_id": "net"}):
        assert cl.post("/api/answer", json={"rater": "Фёдор", "creative_id": ids[1], **bad}).status_code in (400, 404)

    u = cl.post("/api/undo", json={"rater": "Фёдор"}).json()
    assert u["card"]["id"] == ids[0] and u["answer"] == {"verdict": "like", "score": 4, "comment": "Цена в кадре"}
    assert cl.get("/api/queue", params={"rater": "Фёдор"}).json()["done"] == 0
    assert cl.post("/api/undo", json={"rater": "Фёдор"}).status_code == 404

    verdicts = ["dislike", "like", "skip", "like", "dislike"]
    for i, (cid, v) in enumerate(zip(ids, verdicts)):
        assert cl.post("/api/answer", json={"rater": "Фёдор", "creative_id": cid, "verdict": v, "score": [None, 5, None, 3, 1][i],
                                            "comment": "слабо" if i == 0 else "", "cid": f"r1-{i}"}).status_code == 200
    q = cl.get("/api/queue", params={"rater": "Фёдор"}).json()
    assert q["cards"] == [] and (q["total"], q["done"]) == (5, 5)
    # повторный ответ на ту же карточку заменяет прежний, прежний остаётся в базе
    cl.post("/api/answer", json={"rater": "Фёдор", "creative_id": ids[0], "verdict": "like", "cid": "r1-change"})
    res = cl.get("/api/results", params={"rater": "Фёдор"}).json()
    assert res["summary"]["like"] == 3 and res["summary"]["dislike"] == 1 and res["summary"]["skip"] == 1
    assert res["summary"]["avg_score"] == 3.0 and res["summary"]["scored"] == 3 and len(res["items"]) == 5
    assert res["items"][0]["card"]["id"] == ids[0] and res["items"][0]["verdict"] == "like"
    assert len(cl.get("/api/results", params={"rater": "Фёдор", "verdict": "dislike"}).json()["items"]) == 1

    # второй оценщик видит все карточки, ответы первого на него не влияют
    cl.post("/api/rater", json={"name": "Наташа"})
    assert len(cl.get("/api/queue", params={"rater": "Наташа"}).json()["cards"]) == 5

    me = cl.post("/api/restart", json={"rater": "Фёдор"}).json()
    assert me["round"] == 2 and me["done"] == 0 and me["done_all_rounds"] == 5
    q = cl.get("/api/queue", params={"rater": "Фёдор"}).json()
    assert [c["id"] for c in q["cards"]] == ids and q["done"] == 0 and q["round"] == 2
    cl.post("/api/answer", json={"rater": "Фёдор", "creative_id": ids[0], "verdict": "dislike", "cid": "r2-0"})
    assert len(cl.get("/api/results", params={"rater": "Фёдор"}).json()["items"]) == 1
    assert len(cl.get("/api/results", params={"rater": "Фёдор", "rounds": "all"}).json()["items"]) == 6

    with srv.db() as con:
        states = [r[0] for r in con.execute("SELECT state FROM answers ORDER BY id")]
    assert states.count(0) == 6 and states.count(1) == 1 and states.count(2) == 1  # ничего не удалено

    ex = cl.get("/api/export.json").json()
    assert len(ex["answers"]) == 6 and ex["answers"][0]["creative"]["text"] and ex["raters"][0]["name"] == "Фёдор"
    assert len(cl.get("/api/export.json", params={"all": 1}).json()["answers"]) == 8
    csv_text = cl.get("/api/export.csv").content.decode("utf-8")
    assert csv_text.startswith("\ufeffanswer_id;") and csv_text.count("\r\n") == 7 and "не нравится" in csv_text


def test_admin_delete_rater(srv, anon, cl):
    cl.post("/api/rater", json={"name": "Проверка"})
    q = cl.get("/api/queue", params={"rater": "Проверка"}).json()
    cl.post("/api/answer", json={"rater": "Проверка", "creative_id": q["cards"][0]["id"], "verdict": "like", "cid": "probe-1"})
    assert cl.delete("/api/admin/rater", params={"name": "Проверка"}).status_code == 403
    r = anon.delete("/api/admin/rater", params={"name": "Проверка"}, headers=ADM).json()
    assert r == {"ok": True, "name": "Проверка", "answers_deleted": 1}
    assert "Проверка" not in [x["name"] for x in cl.get("/api/state").json()["raters"]]
    assert all(a["rater"] != "Проверка" for a in cl.get("/api/export.json", params={"all": 1}).json()["answers"])
    assert anon.delete("/api/admin/rater", params={"name": "Проверка"}, headers=ADM).status_code == 404
    assert anon.head("/health").status_code == 200 and anon.head("/robots.txt").status_code == 200
    r = anon.get("/handover.py")
    assert r.status_code == 200 and "X-Admin-Key" in r.text and ADMIN not in r.text


def _poster(title, price, quality=88, size=(480, 600), seed=1):
    """Картинка объявления: фон с фигурами, заголовок и цена."""
    import io
    import random

    from PIL import Image, ImageDraw
    rnd = random.Random(seed)
    im = Image.new("RGB", size, (30, 110, 170))
    d = ImageDraw.Draw(im)
    for _ in range(9):
        x, y, r = rnd.randint(0, size[0]), rnd.randint(0, size[1]), rnd.randint(30, 120)
        d.ellipse([x - r, y - r, x + r, y + r], fill=tuple(rnd.randint(0, 255) for _ in range(3)))
    d.rectangle([20, 20, 460, 110], fill="white")
    d.text((40, 30), title, fill="black", font_size=56)
    d.rectangle([20, 470, 400, 570], fill=(255, 200, 0))
    d.text((40, 490), price, fill="black", font_size=52)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def test_same_creatives(srv, anon, cl):
    """Один креатив в разных объявлениях показывается один раз, шаблон с другой ценой - отдельно."""
    assert srv._chain("Турагентство HT.KZ Almaty") == srv._chain("Турагентство Ht.kz Астана") != ""
    assert srv._chain("Тур") == "" and srv._chain("Sunny Travel Алматы") == "sunny"
    a90, a60, price = _poster("Vietnam", "350 000", 92), _poster("Vietnam", "350 000", 60), _poster("Vietnam", "899 000", 92)
    other = _poster("Egypt", "289 000", seed=5)
    assert a90 != a60  # файлы разные, картинка одна
    base = [
        ("101", "Турагентство Сеть Алматы", "картинка", "Подпись один", a90, 5), ("102", "Турагентство Сеть Алматы", "картинка", "Подпись один", a60, 9),
        ("103", "Турагентство Сеть Астана", "картинка", "Подпись два", a60, 1), ("104", "Турагентство Сеть Алматы", "картинка", "Подпись один", price, 1),
        ("105", "Третье агентство", "картинка", "Своя подпись", a60, 1), ("106", "Чужое агентство", "картинка", "Подпись один", a90, 1),
        ("107", "Турагентство Сеть Алматы", "картинка", "Египет", other, 1),
    ]
    old = json.loads((srv.MEDIA / "rows.json").read_text(encoding="utf-8"))
    rows = list(old)
    for cid, adv, fmt, text, blob, days in base:
        put(anon, f"base/{adv}/{cid}_0.jpg", blob)
        put(anon, f"th/{cid}.jpg", blob)
        rows.append({"id": cid, "adv": adv, "fmt": fmt, "cat": "проверка повторов", "text": text, "days": days, "files": [f"{adv}/{cid}_0.jpg"], "th": f"th/{cid}.jpg"})
    # ролики: один кадр и одна длительность - повтор; другая длительность - другой ролик
    for cid, dur in (("111", 20), ("112", 20), ("113", 35)):
        put(anon, f"base/Ролики/{cid}_0.mp4", cid.encode() * 1000)
        put(anon, f"th/{cid}.jpg", other)
        rows.append({"id": cid, "adv": "Ролики", "fmt": "видео", "cat": "проверка повторов", "text": "Ролик", "dur": dur, "files": [f"Ролики/{cid}_0.mp4"], "th": f"th/{cid}.jpg"})
    put(anon, "rows.json", json.dumps(rows, ensure_ascii=False).encode())
    srv.run_import()
    with srv.db() as con:
        got = {r["id"]: (r["dup_of"], r["same"]) for r in con.execute("SELECT id, dup_of, same FROM creatives WHERE cat='проверка повторов'")}
    # 101, 102 и 103 - одна картинка одной сети; 106 - та же картинка с той же подписью у другого агентства, тоже повтор
    group = {i for i in ("101", "102", "103", "106")}
    rep = [i for i in group if got[i][0] is None]
    assert rep == ["102"], got  # подпись самая частая, дольше всех в показе
    assert all(got[i] == ("102", 4) for i in group - {"102"}) and got["102"] == (None, 4)
    assert got["104"] == (None, 1) and got["105"] == (None, 1) and got["107"] == (None, 1)
    assert got["113"] == (None, 1) and sorted([got["111"][0] or "", got["112"][0] or ""]) == ["", "111"] or got["111"][0] == "112"

    cl.post("/api/rater", json={"name": "Повторы"})
    q = {"rater": "Повторы", "cat": "проверка повторов", "n": 30}
    first = cl.get("/api/queue", params=q).json()
    ids = {c["id"] for c in first["cards"]}
    assert len(ids) == first["total"] == 6 and "102" in ids and next(c for c in first["cards"] if c["id"] == "102")["same"] == 4
    # ответ на скрытое объявление группы засчитывается всему креативу
    cl.post("/api/answer", json={"rater": "Повторы", "creative_id": "103", "verdict": "like", "cid": "same-1"})
    after = cl.get("/api/queue", params=q).json()
    assert "102" not in {c["id"] for c in after["cards"]} and (after["total"], after["done"]) == (6, 1)
    # при новом разборе показывается уже оценённое объявление, повторно карточка не появляется
    srv.run_import()
    with srv.db() as con:
        assert con.execute("SELECT dup_of FROM creatives WHERE id='103'").fetchone()[0] is None
        assert con.execute("SELECT dup_of FROM creatives WHERE id='102'").fetchone()[0] == "103"
    again = cl.get("/api/queue", params=q).json()
    assert {"101", "102", "103", "106"}.isdisjoint({c["id"] for c in again["cards"]}) and again["done"] == 1
    a = next(a for a in cl.get("/api/export.json").json()["answers"] if a["rater"] == "Повторы")["creative"]
    assert a["same_ads"] == 4 and sorted(a["same_ids"]) == ["101", "102", "106"] and a["other_texts"] == ["Подпись один"]
    assert anon.delete("/api/admin/rater", params={"name": "Повторы"}, headers=ADM).status_code == 200


def test_old_database_gets_new_column(srv, tmp_path, monkeypatch):
    """База первой версии без столбца same дополняется при запуске, данные остаются."""
    import sqlite3
    f = tmp_path / "old.db"
    con = sqlite3.connect(f)
    con.executescript(srv.SCHEMA.replace("  same INTEGER NOT NULL DEFAULT 1,\n", "").replace("  alias_of INTEGER,\n", ""))
    con.execute("INSERT INTO creatives(id, added_at) VALUES('1', 'x')")
    con.commit()
    con.close()
    monkeypatch.setattr(srv, "DB_FILE", f)
    monkeypatch.setattr(srv, "DATA", tmp_path)
    monkeypatch.setattr(srv, "MEDIA", tmp_path / "media")
    srv.init_storage()
    with srv.db() as con:
        assert [tuple(r) for r in con.execute("SELECT id, same FROM creatives")] == [("1", 1)]


def test_off_topic(srv, anon, cl):
    """Посторонние объявления не идут в общую ленту, но открываются своей темой."""
    before = cl.get("/api/state").json()
    put(anon, "cat_fix.json", json.dumps({"adv": {"Агентство Три": "не туризм"}, "id": {"2": "не туризм"}}, ensure_ascii=False).encode())
    stats = srv.run_import()
    assert stats["off_topic"] == 2 and stats["shown"] == before["total"] - 2
    st = cl.get("/api/state").json()
    assert st["total"] == before["total"] - 2 and st["cats"][-1] == {"name": "не туризм", "count": 2}
    cl.post("/api/rater", json={"name": "Темы"})
    ids = {c["id"] for c in cl.get("/api/queue", params={"rater": "Темы", "n": 30}).json()["cards"]}
    assert ids.isdisjoint({"2", "4"}) and len(ids) == st["total"]
    off = cl.get("/api/queue", params={"rater": "Темы", "cat": "не туризм"}).json()
    assert {c["id"] for c in off["cards"]} == {"2", "4"} and off["total"] == 2
    anon.delete("/api/admin/put/cat_fix.json", headers=ADM)
    srv.run_import()
    assert cl.get("/api/state").json()["total"] == before["total"]
    anon.delete("/api/admin/rater", params={"name": "Темы"}, headers=ADM)


def test_alias(srv, anon, cl):
    """Два имени одного человека: общий счёт карточек, ответы не теряются."""
    for n in ("Саша", "Александр"):
        cl.post("/api/rater", json={"name": n})
    ids = [c["id"] for c in cl.get("/api/queue", params={"rater": "Саша"}).json()["cards"]]
    cl.post("/api/answer", json={"rater": "Саша", "creative_id": ids[0], "verdict": "like", "cid": "al-1"})
    cl.post("/api/answer", json={"rater": "Саша", "creative_id": ids[1], "verdict": "like", "cid": "al-2"})
    cl.post("/api/answer", json={"rater": "Александр", "creative_id": ids[1], "verdict": "dislike", "cid": "al-3"})
    assert cl.post("/api/admin/alias", params={"name": "Саша", "to": "Александр"}).status_code == 403
    r = anon.post("/api/admin/alias", params={"name": "Саша", "to": "Александр"}, headers=ADM).json()
    assert r == {"ok": True, "name": "Александр", "moved": 2}
    assert cl.post("/api/rater", json={"name": "саша"}).json() == {"name": "Александр", "round": 1, "done": 2, "done_all_rounds": 2}
    for n in ("Саша", "Александр"):
        q = cl.get("/api/queue", params={"rater": n}).json()
        assert q["done"] == 2 and {ids[0], ids[1]}.isdisjoint({c["id"] for c in q["cards"]})
    names = [x["name"] for x in cl.get("/api/state").json()["raters"]]
    assert "Александр" in names and "Саша" not in names
    assert {a["creative"]["id"]: a["verdict"] for a in cl.get("/api/export.json").json()["answers"] if a["rater"] == "Александр"} == {ids[0]: "like", ids[1]: "dislike"}
    assert anon.delete("/api/admin/rater", params={"name": "Александр"}, headers=ADM).json()["answers_deleted"] == 3
    assert cl.get("/api/queue", params={"rater": "Саша"}).status_code == 404


def test_backup_status(srv, anon, cl):
    """Состояние ночной копии видно снаружи: время снимка, целость и число ответов. Снимок делается теми же командами, что в ops/backup.sh."""
    import sqlite3
    assert anon.get("/api/admin/status", headers=ADM).json()["backup_last"] is None
    cl.post("/api/rater", json={"name": "Копия"})
    first = cl.get("/api/queue", params={"rater": "Копия"}).json()["cards"][0]["id"]
    cl.post("/api/answer", json={"rater": "Копия", "creative_id": first, "verdict": "like", "cid": "bk-1"})
    s, d = sqlite3.connect(srv.DB_FILE), sqlite3.connect(srv.DATA / "backup.db")
    s.backup(d)
    total = s.execute("SELECT COUNT(*) FROM answers").fetchone()[0]
    d.close()
    s.close()
    b = anon.get("/api/admin/status", headers=ADM).json()["backup_last"]
    assert b["ok"] is True and b["answers"] == total >= 1 and b["bytes"] > 0
    (srv.DATA / "backup.db").write_bytes(b"ne baza" * 100)
    assert anon.get("/api/admin/status", headers=ADM).json()["backup_last"]["ok"] is False
    (srv.DATA / "backup.db").unlink()
    anon.delete("/api/admin/rater", params={"name": "Копия"}, headers=ADM)
