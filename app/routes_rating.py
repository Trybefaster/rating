"""Разделы кабинета, которые работают на данных рейтинга из базы:
публикации своей компании, сравнение с конкурентами, правка профиля, профиль человека, PDF после входа,
подписки, которые выдает администратор. Подключается из main.py: register(app, main_module).
"""
import csv
import io
import os
import re

from fastapi import File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from psycopg.types.json import Jsonb



def site_dir():
    """Папка с готовыми страницами сайта (ветка main), которую раздает Caddy; из нее же берутся PDF-паспорта."""
    return os.environ.get("SITE_DIR", "/srv/site")

PDF_RE = re.compile(r"^([a-z]+)-([a-z0-9-]+)\.pdf$")
IG_RE = re.compile(r"^(?!.*\.\.)(?!\.)[a-z0-9._]{1,30}(?<!\.)$")
SITE_RE = re.compile(r"^https?://[a-z0-9а-яё.-]{3,190}\.[a-zа-яё]{2,24}(?:/[^\s]{0,200})?$", re.I)
PER_PAGE = 100
TONES = {"pos": 1, "neu": 0, "neg": -1}
PROFILE_FIELDS = {
    "c": ("site", "instagram", "about", "press_contact"),
    "p": ("instagram", "about"),
}
FIELD_LABELS = {"site": "Сайт", "instagram": "Instagram", "about": "О компании или о себе", "press_contact": "Контакт для журналистов"}


def register(app, m):
    q, render, redirect = m.q, m.render, m.redirect
    need_user, need_admin, csrf_ok, audit, clean = m.need_user, m.need_admin, m.csrf_ok, m.audit, m.clean
    catalog, mail = m.catalog, m.mail

    # --- общее
    def last_run():
        return q("select * from rating_runs where published_at is not null order by period_end desc, built_at desc limit 1", one=True)

    def has_sub(user):
        if user["is_admin"]:
            return True
        return bool(q("select 1 from subscriptions where user_id=%s and status='active' and (ends_at is null or ends_at > now()) limit 1",
                      (user["id"],), one=True))

    def confirmed(user, e):
        if user["is_admin"]:
            return True
        return bool(q("select 1 from company_links where user_id=%s and entity=%s and status='confirmed'", (user["id"], e), one=True))

    def can_read(user, e):
        """Публикации видит подтвержденный представитель компании, сам человек или подписчик."""
        return confirmed(user, e) or has_sub(user)

    def pubs_where(e, run, month, tone):
        sql = ["m.entity=%s and not m.ru_only and a.published between %s and %s"]
        args = [e, run["period_start"], run["period_end"]]
        if month and re.match(r"^\d{4}-\d{2}$", month):
            sql.append("to_char(a.published, 'YYYY-MM')=%s")
            args.append(month)
        if tone in TONES:
            sql.append("m.tone=%s")
            args.append(TONES[tone])
        return " and ".join(sql), args

    # --- публикации компании или человека
    @app.get("/kabinet/publikatsii", response_class=HTMLResponse)
    def pubs(req: Request, e: str = "", mes: str = "", ton: str = "", p: int = 0):
        user, cs = need_user(req)
        if not user:
            return redirect("/vhod")
        ent = catalog.entity(e)
        run = last_run()
        if not ent or not run:
            return render(req, "error.html", {"title": "Данных пока нет", "text": "Публикации появятся после ближайшего обновления рейтинга."}, 404, user, cs)
        if not can_read(user, e):
            return render(req, "error.html", {"title": "Нужен доступ", "text": "Полный список публикаций открыт подтвержденному представителю компании и подписчикам."}, 403, user, cs)
        where, args = pubs_where(e, run, mes, ton)
        page = max(0, int(p or 0))
        rows = q("select a.url, a.title, a.published, a.outlet, o.tier, m.in_title, m.tone from mentions m "
                 "join articles a on a.id=m.article_id join outlets o on o.id=a.outlet where " + where +
                 " order by a.published desc, a.id desc limit %s offset %s", args + [PER_PAGE + 1, page * PER_PAGE])
        base_where, base_args = pubs_where(e, run, "", "")
        stat = q("select count(*) n, count(*) filter (where m.tone=1) pos, count(*) filter (where m.tone=-1) neg, "
                 "count(*) filter (where m.in_title) heads, count(distinct a.outlet) outlets from mentions m "
                 "join articles a on a.id=m.article_id where " + base_where, base_args, one=True)
        months = q("select to_char(a.published, 'YYYY-MM') ym, count(*) n from mentions m join articles a on a.id=m.article_id where " +
                   base_where + " group by 1 order by 1", base_args)
        return render(req, "pubs.html", {"ent": ent, "rows": rows[:PER_PAGE], "more": len(rows) > PER_PAGE, "page": page, "stat": stat,
                                         "months": months, "mes": mes, "ton": ton, "run": run}, user=user, csrf=cs)

    @app.get("/kabinet/publikatsii.csv")
    def pubs_csv(req: Request, e: str = ""):
        user, cs = need_user(req)
        if not user:
            return redirect("/vhod")
        ent = catalog.entity(e)
        run = last_run()
        if not ent or not run or not can_read(user, e):
            return Response(status_code=403)
        where, args = pubs_where(e, run, "", "")
        rows = q("select a.published, a.outlet, a.title, a.url, m.in_title, m.tone from mentions m join articles a on a.id=m.article_id where " +
                 where + " order by a.published desc, a.id desc", args)
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(["дата", "издание", "заголовок", "ссылка", "в заголовке", "тональность"])
        for r in rows:
            w.writerow([r["published"].strftime("%d.%m.%Y"), r["outlet"], r["title"], r["url"], "да" if r["in_title"] else "нет",
                        {1: "позитив", 0: "нейтрально", -1: "негатив"}[r["tone"]]])
        audit(user["id"], "export_pubs", {"entity": e, "n": len(rows)})
        name = re.sub(r"[^a-z0-9-]+", "-", e.split(":", 1)[1])
        return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f"attachment; filename=publikatsii-{name}.csv"})

    # --- сравнение с выбранными конкурентами
    @app.get("/kabinet/sravnenie", response_class=HTMLResponse)
    def compare(req: Request, e: str = ""):
        user, cs = need_user(req)
        if not user:
            return redirect("/vhod")
        ent = catalog.entity(e)
        run = last_run()
        if not ent or not run or not e.startswith("c:") or not confirmed(user, e):
            return redirect("/kabinet")
        comp = [r["competitor"] for r in q("select competitor from competitors where user_id=%s and entity=%s order by created_at", (user["id"], e))]
        rows = q("select s.*, c.name from scores s join companies c on c.entity=s.entity where s.run_id=%s and s.entity = any(%s) order by s.rank",
                 (run["id"], [e] + comp))
        return render(req, "compare.html", {"ent": ent, "rows": rows, "run": run, "has_comp": bool(comp)}, user=user, csrf=cs)

    # --- правка профиля: уходит на проверку администратору
    def profile_now(e):
        if e.startswith("c:"):
            return q("select site, instagram, about, press_contact from companies where entity=%s", (e,), one=True)
        return q("select instagram, about from people where entity=%s", (e,), one=True)

    @app.post("/kabinet/profil-stranitsy")
    def profile_edit(req: Request, csrf: str = Form(""), e: str = Form(""), site: str = Form(""), instagram: str = Form(""),
                     about: str = Form(""), press_contact: str = Form("")):
        user, cs = need_user(req)
        if not user or not csrf_ok(req, csrf, cs):
            return redirect("/vhod")
        back = ("/kabinet/kompaniya?e=" if e.startswith("c:") else "/kabinet/chelovek?e=") + e
        ent = catalog.entity(e)
        if not ent or not q("select 1 from company_links where user_id=%s and entity=%s and status='confirmed'", (user["id"], e), one=True):
            return redirect("/kabinet")
        raw = {"site": clean(site, 300), "instagram": clean(instagram, 60).lstrip("@").lower(), "about": clean(about, 600),
               "press_contact": clean(press_contact, 200)}
        fields = {k: raw[k] for k in PROFILE_FIELDS[e[0]] if raw.get(k)}
        if fields.get("site") and not SITE_RE.match(fields["site"]):
            return redirect(back + "&err=site")
        if fields.get("instagram") and not IG_RE.match(fields["instagram"]):
            return redirect(back + "&err=ig")
        now = profile_now(e) or {}
        fields = {k: v for k, v in fields.items() if v != (now.get(k) or "")}
        if not fields:
            return redirect(back + "&err=empty")
        if not m.rate_ok("profile:" + str(user["id"]), 10, 3600):
            return redirect(back + "&err=rate")
        row = q("insert into profile_edits (entity, user_id, fields) values (%s, %s, %s) returning id", (e, user["id"], Jsonb(fields)), one=True)
        audit(user["id"], "profile_edit", {"id": row["id"], "entity": e})
        mail.send(m.NOTIFY, f"Кабинет: правка профиля на проверку ({ent['name']})",
                  "\n".join([f"{user['email']} предлагает изменить профиль {ent['name']}:", ""] +
                            [f"{FIELD_LABELS[k]}: {v}" for k, v in fields.items()] + ["", f"Проверить: {m.BASE_URL}/admin#pe{row['id']}"]))
        return redirect(back + "&ok=profil")

    @app.post("/admin/profile/{pid}")
    def admin_profile(req: Request, pid: int, status: str = Form(""), note: str = Form(""), csrf: str = Form("")):
        user, cs = need_admin(req)
        if not user or not csrf_ok(req, csrf, cs) or status not in ("approved", "rejected"):
            return redirect("/admin")
        pe = q("select * from profile_edits where id=%s and status='pending'", (pid,), one=True)
        if not pe:
            return redirect("/admin")
        if status == "approved":
            table = "companies" if pe["entity"].startswith("c:") else "people"
            allowed = PROFILE_FIELDS[pe["entity"][0]]
            sets = {k: v for k, v in (pe["fields"] or {}).items() if k in allowed}
            if sets:
                # имена колонок берутся только из разрешенного списка выше
                q(f"update {table} set " + ", ".join(f"{k}=%s" for k in sets) + ", updated_at=now() where entity=%s", list(sets.values()) + [pe["entity"]])
        q("update profile_edits set status=%s, note=%s, decided_at=now(), decided_by=%s where id=%s", (status, clean(note, 500), user["id"], pid))
        audit(user["id"], "profile_edit_" + status, {"id": pid, "entity": pe["entity"]})
        return redirect("/admin#pe" + str(pid))

    # --- профиль человека: «это я»
    @app.get("/kabinet/chelovek", response_class=HTMLResponse)
    def person_page(req: Request, e: str = ""):
        user, cs = need_user(req)
        if not user:
            return redirect("/vhod?e=" + e if e else "/vhod")
        ent = catalog.entity(e) if e.startswith("p:") else None
        people = [p for p in catalog.get().get("people", [])]
        if not ent:
            return render(req, "person_pick.html", {"people": people}, user=user, csrf=cs)
        link = q("select * from company_links where user_id=%s and entity=%s", (user["id"], e), one=True)
        media = q("select * from media where entity=%s and status in ('approved', 'pending') order by created_at desc", (e,)) if link else []
        edits = q("select * from profile_edits where entity=%s and user_id=%s order by created_at desc limit 5", (e, user["id"])) if link else []
        return render(req, "person.html", {"ent": ent, "link": link, "media": media, "edits": edits, "now": profile_now(e) or {},
                                           "saved": req.query_params.get("ok"), "err": req.query_params.get("err"),
                                           "labels": FIELD_LABELS}, user=user, csrf=cs)

    @app.post("/kabinet/chelovek")
    def person_claim(req: Request, e: str = Form(""), csrf: str = Form(""), proof: str = Form("")):
        user, cs = need_user(req)
        if not user or not csrf_ok(req, csrf, cs):
            return redirect("/vhod")
        ent = catalog.entity(e) if e.startswith("p:") else None
        if not ent:
            return redirect("/kabinet/chelovek")
        match = catalog.domain_match(user["email"], e)
        # человека всегда подтверждает администратор: корпоративная почта говорит о компании, но не о личности
        q("insert into company_links (user_id, entity, status, method) values (%s, %s, 'pending', %s) on conflict (user_id, entity) do nothing",
          (user["id"], e, "domain" if match else "manual"))
        audit(user["id"], "person_claim", {"entity": e})
        m.crm("company_link", {"entity_name": ent["name"], "email": user["email"], "name": user.get("name"), "role": user.get("role"),
                               "phone": user.get("phone"), "page": ent.get("url"), "domain_match": match})
        mail.send(m.NOTIFY, f"Кабинет: подтвердить, что профиль принадлежит заявителю ({ent['name']})",
                  f"{user['email']} ({user.get('name') or 'имя не указано'}) сообщает, что страница {ent['name']} - его.\n"
                  f"Почта на домене компании: {'да' if match else 'нет'}.\nКак подтверждает: {clean(proof, 500) or 'не указано'}\n\nПроверить: {m.BASE_URL}/admin")
        return redirect("/kabinet/chelovek?e=" + e)

    @app.post("/kabinet/chelovek/foto")
    def person_photo(req: Request, csrf: str = Form(""), e: str = Form(""), source: str = Form(""), consent: str = Form(""),
                     file: UploadFile = File(None)):
        user, cs = need_user(req)
        if not user or not csrf_ok(req, csrf, cs):
            return redirect("/vhod")
        ent = catalog.entity(e) if e.startswith("p:") else None
        link = q("select 1 from company_links where user_id=%s and entity=%s and status='confirmed'", (user["id"], e), one=True)
        if not ent or not link:
            return redirect("/kabinet")
        back = "/kabinet/chelovek?e=" + e
        if not consent:
            return redirect(back + "&err=consent")
        if not m.rate_ok("upload:" + str(user["id"]), 20, 3600):
            return redirect(back + "&err=rate")
        data = file.file.read(m.MAX_UPLOAD + 1) if file else b""
        if not data or len(data) > m.MAX_UPLOAD:
            return redirect(back + "&err=size")
        try:
            name = m.save_image(data, "photo")
        except Exception:
            return redirect(back + "&err=format")
        q("insert into media (entity, kind, file, source, consent, uploaded_by) values (%s, 'photo', %s, %s, true, %s)",
          (e, name, clean(source, 300) or f"Предоставлено владельцем профиля ({user['email']})", user["id"]))
        audit(user["id"], "media_upload", {"entity": e, "kind": "photo"})
        mail.send(m.NOTIFY, f"Кабинет: новое фото на проверку ({ent['name']})", f"{user['email']} загрузил свое фото. Проверить: {m.BASE_URL}/admin")
        return redirect(back + "&ok=media")

    # --- PDF-паспорт: по настройке открыт всем или только после входа
    def pdf_gate():
        """PDF-паспорта выдаем после бесплатной регистрации (решение Фёдора 18.12.2026); открыть всем можно в /admin."""
        v = m.setting("pdf_gate")
        if v is None:
            return True
        return bool(v.get("on")) if isinstance(v, dict) else bool(v)

    @app.get("/pdf/{name}")
    def pdf(req: Request, name: str):
        mm = PDF_RE.match(name)
        path = os.path.join(site_dir(), "pdf", name) if mm else ""
        if not mm or not os.path.isfile(path):
            return render(req, "error.html", {"title": "Файл не найден", "text": "Проверьте ссылку или откройте страницу компании в рейтинге."}, 404)
        e = f"c:{mm.group(1)}/{mm.group(2)}"
        user, cs = m.current_user(req)
        if pdf_gate() and not user:
            return redirect("/vhod?e=pdf:" + name[:-4])
        if user:
            first = not q("select 1 from downloads where user_id=%s and file=%s limit 1", (user["id"], name), one=True)
            q("insert into downloads (user_id, entity, file) values (%s, %s, %s)", (user["id"], e, name))
            if first:
                ent = catalog.entity(e)
                m.crm("pdf_download", {"entity_name": ent["name"] if ent else name, "email": user["email"], "name": user.get("name"),
                                       "role": user.get("role"), "phone": user.get("phone"), "page": (ent or {}).get("url")})
        return FileResponse(path, media_type="application/pdf", filename=name,
                            headers={"Cache-Control": "private, no-store" if pdf_gate() else "public, max-age=3600"})

    @app.post("/admin/nastroyka")
    def admin_setting(req: Request, key: str = Form(""), on: str = Form(""), csrf: str = Form("")):
        user, cs = need_admin(req)
        if not user or not csrf_ok(req, csrf, cs) or key not in ("pdf_gate",):
            return redirect("/admin")
        m.setting(key, {"on": on == "1"})
        audit(user["id"], "setting", {"key": key, "on": on == "1"})
        return redirect("/admin#nastroyki")

    # --- подписка: пока выдает администратор (оплата по счету), прием оплаты на сайте подключается позже
    @app.post("/admin/podpiska")
    def admin_sub(req: Request, email: str = Form(""), plan: str = Form("full"), days: int = Form(30), action: str = Form("grant"),
                  csrf: str = Form("")):
        user, cs = need_admin(req)
        if not user or not csrf_ok(req, csrf, cs):
            return redirect("/admin")
        u = q("select * from users where email=%s", (m.norm_email(email),), one=True)
        if not u:
            return redirect("/admin?err=nouser#podpiski")
        if action == "stop":
            q("update subscriptions set status='cancelled' where user_id=%s and status='active'", (u["id"],))
        else:
            days = max(1, min(int(days or 30), 3660))
            q("insert into subscriptions (user_id, plan, ends_at, source) values (%s, %s, now() + make_interval(days => %s), 'admin')",
              (u["id"], clean(plan, 40) or "full", days))
        audit(user["id"], "subscription_" + action, {"user": u["id"], "plan": plan, "days": days})
        return redirect("/admin#podpiski")

    # --- открытые данные для сборки страниц сайта
    @app.get("/api/public/profiles.json")
    def public_profiles():
        comp = q("select entity, site, instagram, about, press_contact from companies "
                 "where coalesce(site, instagram, about, press_contact) is not null and active")
        ppl = q("select entity, instagram, about from people where coalesce(instagram, about) is not null and active")
        return JSONResponse({"companies": comp, "people": ppl}, headers={"Cache-Control": "public, max-age=300", "Access-Control-Allow-Origin": "*"})

    @app.get("/api/public/rating.json")
    def public_rating():
        """Последний опубликованный расчет: места и показатели. Этого достаточно, чтобы собрать страницы сайта."""
        run = last_run()
        if not run:
            return JSONResponse({"run": None}, status_code=404)
        rows = q("select entity, pool, idx, rank, articles, in_title, stories, outlets, months, tone, top_outlets, idx_prev, idx_last, "
                 "rank_prev, rank_last from scores where run_id=%s order by pool, rank nulls last", (run["id"],))
        return JSONResponse({"run": {"id": run["id"], "period_start": str(run["period_start"]), "period_end": str(run["period_end"]),
                                     "months": run["months"], "articles": run["articles_total"], "outlets": run["outlets_total"],
                                     "published_at": run["published_at"].isoformat()}, "scores": rows},
                            headers={"Cache-Control": "public, max-age=300", "Access-Control-Allow-Origin": "*"})

    def admin_extra():
        """Блоки страницы администратора по данным рейтинга."""
        run = last_run()
        return {
            "edits": q("select p.*, u.email from profile_edits p join users u on u.id=p.user_id order by (p.status='pending') desc, p.created_at desc limit 200"),
            "run": run,
            "data": q("select (select count(*) from companies) companies, (select count(*) from people) people, (select count(*) from articles) articles, "
                      "(select count(*) from mentions) mentions, (select count(*) from outlets) outlets, (select count(*) from ig_accounts) ig", one=True),
            "pdf_gate": pdf_gate(),
            "downloads": q("select d.at, d.file, d.entity, u.email from downloads d left join users u on u.id=d.user_id order by d.at desc limit 50"),
            "subs": q("select s.*, u.email from subscriptions s join users u on u.id=s.user_id order by s.created_at desc limit 100"),
            "labels": FIELD_LABELS,
        }

    return dict(admin_extra=admin_extra, last_run=last_run, has_sub=has_sub, confirmed=confirmed)
