#!/usr/bin/env python3
"""Проверка собранного сайта перед публикацией: счетчики на каждой странице, обязательные файлы, число страниц и PDF.
Запуск: check_site.py <папка сайта>. Код возврата 0: можно публиковать."""
import glob
import os
import sys

root = sys.argv[1]
GTM, METRIKA = "GTM-TXGK3XXZ", "114856140"
pages = glob.glob(os.path.join(root, "**", "index.html"), recursive=True)
bad = []
for p in pages:
    html = open(p, encoding="utf-8").read()
    if GTM not in html or METRIKA not in html:
        bad.append("нет счетчика: " + os.path.relpath(p, root))
for need in ("index.html", "404.html", "robots.txt", "sitemap.xml", "metodika/index.html", "soglashenie/index.html", "assets/search.json", "assets/catalog.json"):
    if not os.path.isfile(os.path.join(root, need)):
        bad.append("нет файла: " + need)
pdfs = glob.glob(os.path.join(root, "pdf", "*.pdf"))
if len(pages) < 200:
    bad.append(f"страниц всего {len(pages)}")
if len(pdfs) < 100:
    bad.append(f"PDF-паспортов всего {len(pdfs)}")
if "/soglashenie/" not in open(os.path.join(root, "index.html"), encoding="utf-8").read():
    bad.append("на главной нет ссылки на пользовательское соглашение")
print(f"проверка сайта: страниц {len(pages)}, PDF {len(pdfs)}, нарушений {len(bad)}")
for b in bad[:20]:
    print("  НАРУШЕНИЕ: " + b)
sys.exit(3 if bad else 0)
