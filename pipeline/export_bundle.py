"""Готовит набор файлов для загрузки в базу (app/rating_import.py) из результатов расчета:
site_data_v2.json (показатели), hits_*.json (статьи с упоминаниями), справочники правил, catalog.json (домены компаний).

Запуск из папки расчета (там же лежат count_all.py, count3.py, rules_fix.py и справочники entities_*.py):
  python export_bundle.py --site-data site_data_v2.json --hits hits_all.json --catalog ../../data/catalog.json --out bundle
"""
import argparse
import calendar
import json
import os
import sys

sys.path.insert(0, ".")


IG_METRICS = ("following", "posts_total", "own_year", "collab_year", "posts_90d", "ppw", "ppm_own", "active_months", "med_likes", "med_comments", "med_inter",
              "er", "reach", "reels_year", "med_reel_views", "trend", "last_post", "private", "partial", "followers_prev", "rank_sector", "n_sector", "hidden")


def export_ig(ig_dir, out_dir, known_c, known_p):
    """Instagram -> ig.json: аккаунты людей и брендов, снимок показателей на дату сбора, посты за год с подписями.
    Источник - файлы еженедельного сбора (ig_site3.json, ig_brands.json, posts_db.json). Личные сообщения и закрытые данные сюда не попадают."""
    import datetime

    def load(*names):
        for n in names:
            f = os.path.join(ig_dir, n)
            if os.path.isfile(f):
                return json.load(open(f, encoding="utf-8"))
        return None

    people, brands, pdb = load("ig_site3.json", "ig_site.json"), load("ig_brands.json"), load("posts_db.json")
    if not people and not brands:
        return None
    accounts, snaps, handles = [], [], set()

    def add(h, entity, kind, r, taken, ranked):
        h = (h or "").strip().lstrip("@").lower()
        if not h or h in handles:
            return
        handles.add(h)
        accounts.append(dict(handle=h, entity=entity, kind=kind, name=r.get("name"), verified=r.get("verified"), note=r.get("status") or r.get("note")))
        snaps.append(dict(handle=h, taken=taken, followers=r.get("followers"), posts_year=r.get("posts_year"),
                          idx=r.get("score") if ranked else None, rank=r.get("rank") if ranked else None,
                          metrics={k: r[k] for k in IG_METRICS if r.get(k) is not None}))

    if people:
        taken = people["meta"]["as_of"]
        for grp, ranked in ((people.get("people", {}), True), (people.get("other", {}), False)):
            for code, r in grp.items():
                e = "p:" + code
                add(r.get("handle") or r.get("h"), e if e in known_p else None, "person", r, taken, ranked)
    if brands:
        taken = brands["meta"]["as_of"]
        for grp, ranked in ((brands.get("brands", {}), True), (brands.get("other", {}), False)):
            for cid, r in grp.items():
                e = f"c:{r.get('sector')}/{r.get('cid') or cid}"
                add(r.get("h"), e if e in known_c else None, "brand", r, taken, ranked)
    posts = []
    for sc, v in ((pdb or {}).get("posts") or {}).items():
        h = (v.get("h") or "").lower()
        if h not in handles:
            continue
        ts = v.get("pt") or v.get("ts")
        when = datetime.datetime.fromtimestamp(ts / 1000, datetime.timezone.utc).isoformat() if ts else None
        ov = [x.replace(",", "").replace("\u202f", "").strip() for x in str(v.get("ov") or "").split("\n")]
        comments = int(ov[1]) if len(ov) > 1 and ov[1].isdigit() else None
        likes = v.get("likes") if isinstance(v.get("likes"), int) else None
        posts.append(dict(handle=h, code=v.get("sc") or sc, taken_at=when, kind="reel" if v.get("type") == "reel" else "post", likes=likes, comments=comments,
                          views=None, coauthored=bool(v.get("co")), caption=(v.get("cap") or "")[:6000],
                          extra={k: v[k] for k in ("pinned", "own", "likesHidden", "owner") if v.get(k) is not None}))
    json.dump(dict(accounts=accounts, snapshots=snaps, posts=posts), open(os.path.join(out_dir, "ig.json"), "w", encoding="utf-8"), ensure_ascii=False)
    return dict(accounts=len(accounts), snapshots=len(snaps), posts=len(posts), linked=sum(1 for a in accounts if a["entity"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site-data", required=True)
    ap.add_argument("--hits", required=True)
    ap.add_argument("--catalog", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--note", default="")
    ap.add_argument("--official", default="official_roles.json", help="должности с официальных сайтов компаний: источник и дата проверки")
    ap.add_argument("--ig-dir", default="", help="папка еженедельного сбора Instagram (ig_site3.json, ig_brands.json, posts_db.json)")
    a = ap.parse_args()

    import count_all as CA
    import count3 as C3
    import rules_fix as RF

    sd = json.load(open(a.site_data, encoding="utf-8"))
    hits = json.load(open(a.hits, encoding="utf-8"))
    cat = json.load(open(a.catalog, encoding="utf-8")) if a.catalog and os.path.exists(a.catalog) else {"companies": [], "people": []}
    cat_c = {c["e"]: c for c in cat.get("companies", [])}
    os.makedirs(a.out, exist_ok=True)

    def ent(e):  # "c/banki/kaspi" -> "c:banki/kaspi", "p/slug" -> "p:slug"
        return e[0] + ":" + e[2:]

    rules = {}
    for (eid, pats, meta), (items, excl) in zip(CA.ENTS, C3.RULES):
        rules[ent(eid)] = dict(
            patterns=[dict(rx=rx.pattern, ci=bool(rx.flags & 2)) for rx, _ in items],
            excludes=[x.pattern for x in excl],
        )

    meta = sd["meta"]
    tiers = meta.get("tiers", {})
    A, C = set(tiers.get("A", [])), set(tiers.get("C", []))
    outlets = [dict(id=o, tier="A" if o in A else ("C" if o in C else "B"), weight=1.0 if o in A else (0.3 if o in C else 0.6))
               for o in sorted({h[0] for h in hits} | {x[0] for x in meta.get("outlet_list", [])} | A | C)]

    sectors, companies, scores = [], [], []
    first_of = {}
    for pos, s in enumerate(sd["sectors"]):
        sectors.append(dict(id=s["id"], title=s["title"], pos=pos))
    # в справочнике правил есть и компании без публикаций за период: их тоже держим в базе
    on_site = {f'c:{s["id"]}/{c["id"]}': (s, c) for s in sd["sectors"] for c in s["companies"]}
    for eid, pats, m in CA.ENTS:
        if m["type"] != "company":
            continue
        e = ent(eid)
        cc = cat_c.get(e, {})
        companies.append(dict(entity=e, sector=m["sector"], slug=m["cid"], name=cc.get("name") or m["name"], full_name=m["name"],
                              patterns=rules[e]["patterns"], excludes=rules[e]["excludes"], need_kz_context=eid in CA.RUF,
                              domains=cc.get("domains", []), site=None, instagram=None))
        if e in on_site:
            s, c = on_site[e]
            if c.get("first"):
                first_of[e] = "p:" + c["first"]
            scores.append(dict(entity=e, pool=s["id"], idx=c["index"], rank=c["rank"], articles=c["articles"], in_title=c["in_title"],
                               stories=c["stories"], wstories=c["wstories"], outlets=c["outlets"], months=c["months"], tone=c["tone"],
                               top_outlets=c["top_outlets"], idx_prev=c.get("idx_oct"), idx_last=c.get("idx_nov"),
                               rank_prev=c.get("rank_oct"), rank_last=c.get("rank_nov"), ru_excluded=c.get("ru_excluded", 0),
                               extra=dict(move=c.get("move"), heads=c.get("heads", []), tg=c.get("tg"), gap=c.get("gap"),
                                          owners=c.get("owners", []), team=c.get("team", []))))
    known_c = {c["entity"] for c in companies}

    # должности, проверенные по страницам руководства на сайтах компаний: (человек, компания) -> запись
    official = {}
    if a.official and os.path.isfile(a.official):
        for r in json.load(open(a.official, encoding="utf-8")):
            official[("p:" + r["id"], r["company"])] = r
    OFFICIAL_SRC = "страница руководства на сайте компании"

    people = []
    KIND = {"first": "first", "owner": "owner", "top": "top", "board": "board"}
    for pid, p in sd["people"].items():
        e = "p:" + pid
        roles = []
        for r in p.get("roles", []):
            ce = "c:" + r["company"]
            if ce in known_c:
                o = official.get((e, ce))
                if o:
                    roles.append(dict(company=ce, role=r["role"], is_first=first_of.get(ce) == e, source=OFFICIAL_SRC,
                                      source_url=o["url"], checked_at=o["checked"]))
                else:
                    roles.append(dict(company=ce, role=r["role"], is_first=first_of.get(ce) == e, source=p.get("source")))
        people.append(dict(entity=e, slug=pid, name=p["name"], kind=KIND.get(p.get("kind"), "top"),
                           patterns=rules.get(e, {}).get("patterns", []), excludes=rules.get(e, {}).get("excludes", []),
                           source=p.get("source"), roles=roles))
        pool = "first" if p.get("kind") == "first" else ("owner" if p.get("kind") == "owner" else "team")
        scores.append(dict(entity=e, pool=pool, idx=p.get("index", 0), rank=None, articles=p["articles"], in_title=p["in_title"],
                           stories=p["stories"], wstories=p["wstories"], outlets=p["outlets"], months=p["months"], tone=p["tone"],
                           top_outlets=p["top_outlets"], ru_excluded=p.get("ru_excluded", 0),
                           extra=dict(heads=p.get("heads", []), pool_text=p.get("pool"), tg=p.get("tg"))))
    # руководители с официальных сайтов, у которых за период нет публикаций: в базе они есть (с должностью и источником), в рейтинге нет
    have = {p["entity"]: p for p in people}
    extra = {}
    for (e, ce), o in official.items():
        if ce not in known_c:
            continue
        if e in have:   # человек уже в рейтинге с другой компанией: добавляем вторую должность с источником
            if not any(r["company"] == ce for r in have[e]["roles"]):
                have[e]["roles"].append(dict(company=ce, role=o["role"], is_first=False, source=OFFICIAL_SRC, source_url=o["url"], checked_at=o["checked"]))
            continue
        x = extra.setdefault(e, dict(entity=e, slug=o["id"], name=o["name"], kind=KIND.get(o["kind"], "top"),
                                     patterns=[dict(rx=rx, ci=False) for rx in o.get("patterns", [])], excludes=[],
                                     source=OFFICIAL_SRC + ", " + o["checked"], roles=[]))
        x["roles"].append(dict(company=ce, role=o["role"], is_first=False, source=OFFICIAL_SRC, source_url=o["url"], checked_at=o["checked"]))
    people.extend(extra.values())

    # место человека внутри его группы (первые лица, владельцы, команда)
    for pool in ("first", "owner", "team"):
        grp = sorted([s for s in scores if s["pool"] == pool and s["entity"].startswith("p:")], key=lambda s: (-s["idx"], -s["stories"]))
        for i, s in enumerate(grp, 1):
            s["rank"] = i

    json.dump(dict(sectors=sectors, companies=companies, people=people, outlets=outlets),
              open(os.path.join(a.out, "entities.json"), "w", encoding="utf-8"), ensure_ascii=False)

    months = meta["months"]
    y1, m1 = map(int, months[-1].split("-"))
    ps = months[0] + "-01"
    pe = f"{y1}-{m1:02d}-{calendar.monthrange(y1, m1)[1]:02d}"
    n = 0
    with open(os.path.join(a.out, "hits.jsonl"), "w", encoding="utf-8") as f:
        for site, url, title, date, ft, fx, tone, ru_only in hits:
            if not (ps <= date <= pe):
                continue
            ms = [dict(entity=ent(e), in_title=e in ft, tone=tone.get(e, 0), ru_only=e in ru_only) for e in ft + fx]
            f.write(json.dumps(dict(outlet=site, url=url, title=title, date=date, mentions=ms), ensure_ascii=False) + "\n")
            n += 1
    json.dump(dict(period_start=ps, period_end=pe, months=months, articles_total=meta["articles"], outlets_total=meta["outlets"],
                   note=a.note or f"расчет от {meta.get('updated', '')}", scores=scores),
              open(os.path.join(a.out, "run.json"), "w", encoding="utf-8"), ensure_ascii=False)
    ig = export_ig(a.ig_dir, a.out, known_c, {p["entity"] for p in people}) if a.ig_dir else None
    print(json.dumps(dict(sectors=len(sectors), companies=len(companies), people=len(people), outlets=len(outlets),
                          articles=n, scores=len(scores), period=[ps, pe], instagram=ig), ensure_ascii=False))


if __name__ == "__main__":
    main()
