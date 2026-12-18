"""Загрузка данных рейтинга в базу из набора файлов, который готовит конвейер (pipeline/export_bundle.py).

Набор - папка с тремя файлами:
  entities.json  отрасли, компании, люди с должностями, издания
  hits.jsonl     по строке на статью: издание, ссылка, заголовок, дата и упоминания
  run.json       окно расчета и показатели каждой компании и человека
  ig.json        (необязательно) аккаунты Instagram, снимки показателей и посты

Запуск: DATABASE_URL=... python rating_import.py <папка> [--no-publish]
Повторный запуск безопасен: записи обновляются, поля профиля, которые заполнил владелец, не затираются.
"""
import io
import json
import os
import sys
from datetime import date, datetime, timezone

import psycopg
from psycopg.types.json import Jsonb

MIGRATIONS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "migrations")


def _read(d, name, default=None):
    p = os.path.join(d, name)
    if not os.path.exists(p):
        return default
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def _d(s):
    return date.fromisoformat(s[:10])


def import_entities(cur, ent):
    for i, s in enumerate(ent["sectors"]):
        cur.execute(
            "insert into sectors (id, title, pos) values (%s, %s, %s) "
            "on conflict (id) do update set title = excluded.title, pos = excluded.pos",
            (s["id"], s["title"], s.get("pos", i)),
        )
    for o in ent["outlets"]:
        cur.execute(
            "insert into outlets (id, title, tier, weight) values (%s, %s, %s, %s) "
            "on conflict (id) do update set tier = excluded.tier, weight = excluded.weight, "
            "title = coalesce(outlets.title, excluded.title)",
            (o["id"], o.get("title"), o["tier"], o["weight"]),
        )
    for c in ent["companies"]:
        # site и instagram из конвейера не затирают то, что уже проверено и записано в базе
        cur.execute(
            "insert into companies (entity, sector, slug, name, full_name, patterns, excludes, need_kz_context, domains, site, instagram) "
            "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
            "on conflict (entity) do update set sector = excluded.sector, slug = excluded.slug, name = excluded.name, "
            "full_name = excluded.full_name, patterns = excluded.patterns, excludes = excluded.excludes, "
            "need_kz_context = excluded.need_kz_context, "
            "domains = case when jsonb_array_length(excluded.domains) > 0 then excluded.domains else companies.domains end, "
            "site = coalesce(companies.site, excluded.site), instagram = coalesce(companies.instagram, excluded.instagram), "
            "updated_at = now()",
            (c["entity"], c["sector"], c["slug"], c["name"], c.get("full_name"), Jsonb(c.get("patterns", [])),
             Jsonb(c.get("excludes", [])), bool(c.get("need_kz_context")), Jsonb(c.get("domains", [])),
             c.get("site"), c.get("instagram")),
        )
    known = {r[0] for r in cur.execute("select entity from companies").fetchall()}
    for p in ent["people"]:
        cur.execute(
            "insert into people (entity, slug, name, kind, patterns, excludes, instagram, source) "
            "values (%s, %s, %s, %s, %s, %s, %s, %s) "
            "on conflict (entity) do update set slug = excluded.slug, name = excluded.name, kind = excluded.kind, "
            "patterns = excluded.patterns, excludes = excluded.excludes, "
            "instagram = coalesce(people.instagram, excluded.instagram), source = excluded.source, updated_at = now()",
            (p["entity"], p["slug"], p["name"], p["kind"], Jsonb(p.get("patterns", [])), Jsonb(p.get("excludes", [])),
             p.get("instagram"), p.get("source")),
        )
        # должности из конвейера заменяем целиком; должности, которые внес владелец профиля, не трогаем
        cur.execute("delete from person_roles where person = %s and coalesce(source, '') <> 'owner'", (p["entity"],))
        for r in p.get("roles", []):
            if r["company"] not in known:
                continue
            cur.execute(
                "insert into person_roles (person, company, role, is_first, source, source_url, checked_at) "
                "values (%s, %s, %s, %s, %s, %s, %s) on conflict (person, company, role) do nothing",
                (p["entity"], r["company"], r["role"], bool(r.get("is_first")), r.get("source"), r.get("source_url"),
                 _d(r["checked_at"]) if r.get("checked_at") else None),
            )
    return dict(sectors=len(ent["sectors"]), outlets=len(ent["outlets"]), companies=len(ent["companies"]), people=len(ent["people"]))


def import_hits(cur, path, period_start, period_end):
    """Статьи и упоминания за окно расчета заменяются целиком: то, чего нет в новом наборе, из окна уходит."""
    cur.execute("create temp table _a (outlet text, url text, title text, published date, lang text) on commit drop")
    cur.execute("create temp table _m (url text, entity text, in_title boolean, tone smallint, ru_only boolean) on commit drop")
    na = nm = 0
    outlets = set()
    with open(path, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    with cur.copy("copy _a (outlet, url, title, published, lang) from stdin") as cp:
        for r in rows:
            cp.write_row((r["outlet"], r["url"], r["title"][:1000], _d(r["date"]), r.get("lang") or None))
            outlets.add(r["outlet"])
            na += 1
    with cur.copy("copy _m (url, entity, in_title, tone, ru_only) from stdin") as cp:
        for r in rows:
            for m in r["mentions"]:
                cp.write_row((r["url"], m["entity"], bool(m.get("in_title")), int(m.get("tone", 0)), bool(m.get("ru_only"))))
                nm += 1
    # издание могло появиться только что: заводим со средним весом
    for o in outlets:
        cur.execute("insert into outlets (id) values (%s) on conflict (id) do nothing", (o,))
    cur.execute(
        "insert into articles (outlet, url, title, published, lang) select distinct on (url) outlet, url, title, published, lang from _a "
        "on conflict (url) do update set title = excluded.title, published = excluded.published, outlet = excluded.outlet, lang = excluded.lang"
    )
    cur.execute(
        "delete from mentions m using articles a where a.id = m.article_id and a.published between %s and %s",
        (period_start, period_end),
    )
    cur.execute(
        "insert into mentions (article_id, entity, in_title, tone, ru_only) "
        "select a.id, m.entity, bool_or(m.in_title), max(m.tone), bool_and(m.ru_only) from _m m join articles a on a.url = m.url "
        "group by a.id, m.entity on conflict (article_id, entity) do update set in_title = excluded.in_title, tone = excluded.tone, ru_only = excluded.ru_only"
    )
    cur.execute(
        "delete from articles a where a.published between %s and %s and not exists (select 1 from mentions m where m.article_id = a.id)",
        (period_start, period_end),
    )
    return dict(articles=na, mentions=nm)


def import_run(cur, run, publish):
    ps, pe = _d(run["period_start"]), _d(run["period_end"])
    rid = cur.execute(
        "insert into rating_runs (period_start, period_end, months, articles_total, outlets_total, note, published_at) "
        "values (%s, %s, %s, %s, %s, %s, %s) returning id",
        (ps, pe, Jsonb(run["months"]), run["articles_total"], run["outlets_total"], run.get("note"),
         datetime.now(timezone.utc) if publish else None),
    ).fetchone()[0]
    with cur.copy(
        "copy scores (run_id, entity, pool, idx, rank, articles, in_title, stories, wstories, outlets, months, tone, top_outlets, "
        "idx_prev, idx_last, rank_prev, rank_last, ru_excluded, extra) from stdin"
    ) as cp:
        for s in run["scores"]:
            cp.write_row((rid, s["entity"], s["pool"], s["idx"], s.get("rank"), s.get("articles", 0), s.get("in_title", 0),
                          s.get("stories", 0), s.get("wstories", 0), s.get("outlets", 0), Jsonb(s.get("months", [])),
                          Jsonb(s.get("tone", {})), Jsonb(s.get("top_outlets", [])), s.get("idx_prev"), s.get("idx_last"),
                          s.get("rank_prev"), s.get("rank_last"), s.get("ru_excluded", 0), Jsonb(s.get("extra", {}))))
    return rid, len(run["scores"])


def import_ig(cur, ig):
    n = dict(accounts=0, snapshots=0, posts=0)
    for a in ig.get("accounts", []):
        cur.execute(
            "insert into ig_accounts (handle, entity, kind, name, verified, note) values (%s, %s, %s, %s, %s, %s) "
            "on conflict (handle) do update set entity = excluded.entity, kind = excluded.kind, "
            "name = coalesce(excluded.name, ig_accounts.name), verified = coalesce(excluded.verified, ig_accounts.verified), "
            "note = coalesce(excluded.note, ig_accounts.note)",
            (a["handle"].lower(), a.get("entity"), a["kind"], a.get("name"), a.get("verified"), a.get("note")),
        )
        n["accounts"] += 1
    for s in ig.get("snapshots", []):
        cur.execute(
            "insert into ig_snapshots (handle, taken, followers, posts_year, metrics, idx, rank) values (%s, %s, %s, %s, %s, %s, %s) "
            "on conflict (handle, taken) do update set followers = excluded.followers, posts_year = excluded.posts_year, "
            "metrics = excluded.metrics, idx = excluded.idx, rank = excluded.rank",
            (s["handle"].lower(), _d(s["taken"]), s.get("followers"), s.get("posts_year"), Jsonb(s.get("metrics", {})), s.get("idx"), s.get("rank")),
        )
        n["snapshots"] += 1
    posts = ig.get("posts", [])
    if posts:
        cur.execute("create temp table _p (like ig_posts including defaults) on commit drop")
        with cur.copy("copy _p (handle, code, taken_at, kind, likes, comments, views, coauthored, caption, extra) from stdin") as cp:
            for p in posts:
                cp.write_row((p["handle"].lower(), p["code"], p.get("taken_at"), p.get("kind"), p.get("likes"), p.get("comments"),
                              p.get("views"), p.get("coauthored"), p.get("caption"), Jsonb(p.get("extra", {}))))
        cur.execute(
            "insert into ig_posts select distinct on (handle, code) * from _p where handle in (select handle from ig_accounts) "
            "on conflict (handle, code) do update set likes = excluded.likes, comments = excluded.comments, views = excluded.views, "
            "caption = excluded.caption, kind = excluded.kind, taken_at = excluded.taken_at, coauthored = excluded.coauthored, extra = excluded.extra"
        )
        n["posts"] = len(posts)
    return n


def migrate(conn):
    """Те же миграции, что применяет приложение при старте: нужно, когда загрузка идет раньше первого запуска."""
    conn.execute("create table if not exists schema_migrations (name text primary key, at timestamptz default now())")
    done = {r[0] for r in conn.execute("select name from schema_migrations").fetchall()}
    for name in sorted(os.listdir(MIGRATIONS)):
        if name.endswith(".sql") and name not in done:
            with conn.transaction():
                conn.execute(open(os.path.join(MIGRATIONS, name), encoding="utf-8").read())
                conn.execute("insert into schema_migrations (name) values (%s)", (name,))


def load_bundle(conn, d, publish=True):
    ent = _read(d, "entities.json")
    run = _read(d, "run.json")
    ig = _read(d, "ig.json")
    out = {}
    with conn.transaction():
        cur = conn.cursor()
        if ent:
            out["entities"] = import_entities(cur, ent)
        if run:
            hp = os.path.join(d, "hits.jsonl")
            if os.path.exists(hp):
                out["hits"] = import_hits(cur, hp, _d(run["period_start"]), _d(run["period_end"]))
            rid, n = import_run(cur, run, publish)
            out["run"] = dict(id=rid, scores=n)
        if ig:
            out["ig"] = import_ig(cur, ig)
    return out


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    url = os.environ.get("DATABASE_URL", "postgresql://lk:lk@localhost:5432/lk")
    with psycopg.connect(url, autocommit=True) as conn:
        migrate(conn)
        res = load_bundle(conn, argv[1], publish="--no-publish" not in argv)
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
