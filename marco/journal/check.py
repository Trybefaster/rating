#!/usr/bin/env python3
"""Проверка собранного журнала: ссылки, разметка для поисковиков, карта сайта, тексты.

Запуск после build.py: python3 check.py. Код выхода 1, если есть ошибки.
"""
import json
import re
import sys
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "public"
BASE = json.loads((ROOT / "site.json").read_text(encoding="utf-8"))["base_url"]
bad, warn = [], []


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.links, self.h1, self.ld, self.meta, self.title = set(), [], 0, [], {}, ""
        self._ld = self._title = False
        self.stack = []

    VOID = {"meta",  "link", "img", "br", "hr", "input", "source", "path", "circle", "rect"}

    def handle_starttag(self, t, a):
        a = dict(a)
        if a.get("id"):
            if a["id"] in self.ids:
                bad.append(f"повтор id {a['id']}")
            self.ids.add(a["id"])
        for k in ("href", "src"):
            if a.get(k):
                self.links.append(a[k])
        self.h1 += t == "h1"
        if t == "script" and a.get("type") == "application/ld+json":
            self._ld = True
            self.ld.append("")
        if t == "title":
            self._title = True
        if t == "meta" and (a.get("name") or a.get("property")):
            self.meta[a.get("name") or a.get("property")] = a.get("content", "")
        if t not in self.VOID:
            self.stack.append(t)

    def handle_endtag(self, t):
        if t in self.VOID:
            return
        if not self.stack or self.stack[-1] != t:
            bad.append(f"незакрытый тег: ждали {self.stack[-1:]}, пришёл {t}")
            if t in self.stack:
                while self.stack and self.stack.pop() != t:
                    pass
        else:
            self.stack.pop()
        if t == "script":
            self._ld = False
        if t == "title":
            self._title = False

    def handle_data(self, d):
        if self._ld:
            self.ld[-1] += d
        if self._title:
            self.title += d


pages = {}
for f in sorted(OUT.rglob("*.html")):
    n = len(bad)
    p = Page()
    raw = f.read_text(encoding="utf-8")
    p.feed(raw)
    url = "/" + f.relative_to(OUT).as_posix().replace("index.html", "")
    bad[n:] = [f"{url}: {x}" for x in bad[n:]]
    pages[url] = p
    if p.h1 != 1:
        bad.append(f"{url}: заголовков h1 {p.h1}")
    for x in p.ld:
        try:
            json.loads(x)
        except ValueError as e:
            bad.append(f"{url}: JSON-LD не читается: {e}")
    text = re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", raw, flags=re.S)
    for ch, name in (("\u2014", "длинное тире"), ("\u00b7", "точка-разделитель")):
        if ch in text:
            bad.append(f"{url}: {name}")
    if url != "/404.html":
        if not 30 <= len(p.title) <= 110:
            warn.append(f"{url}: длина title {len(p.title)}")
        if not 60 <= len(p.meta.get("description", "")) <= 260:
            warn.append(f"{url}: длина description {len(p.meta.get('description', ''))}")

inner = ext = 0
for url, p in pages.items():
    for link in p.links + [p.meta.get("og:image", "")]:
        link = link.replace(BASE, "") if link.startswith(BASE) else link
        if link.startswith(("http", "mailto:", "tel:", "data:")) or not link:
            ext += link.startswith("http")
            continue
        path, _, frag = link.partition("#")
        path = path or url
        target = OUT / path.lstrip("/")
        if path.endswith("/"):
            target = target / "index.html"
        inner += 1
        if not target.exists():
            bad.append(f"{url}: битая ссылка {link}")
        elif frag and path in pages and frag not in pages[path].ids:
            bad.append(f"{url}: нет якоря {link}")

ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
locs = [e.text for e in ET.parse(OUT / "sitemap.xml").getroot().findall("s:url/s:loc", ns)]
for u in locs:
    if u.replace(BASE, "") not in pages:
        bad.append(f"sitemap: нет страницы {u}")
for u in pages:
    if "noindex" not in pages[u].meta.get("robots", "") and BASE + u not in locs:
        bad.append(f"sitemap: не хватает {u}")
ET.parse(OUT / "feed.xml")
size = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file())
print(f"Страниц {len(pages)}, внутренних ссылок {inner}, внешних {ext}, блоков JSON-LD {sum(len(p.ld) for p in pages.values())}, "
      f"адресов в карте {len(locs)}, вес сайта {size / 1e6:.1f} МБ")
for w in warn:
    print("  внимание:", w)
for b in bad:
    print("  ОШИБКА:", b)
print("Итог:", "есть ошибки" if bad else "ошибок нет")
sys.exit(bool(bad))
