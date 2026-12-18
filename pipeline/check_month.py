#!/usr/bin/env python3
"""Проверка нового расчета перед публикацией: сравнение с прошлым расчетом.
Запуск: check_month.py <прошлый site_data> <новый site_data> <ГГГГ-ММ> [--report]
Код возврата 0: публиковать можно; 3: есть нарушения, публикация останавливается и письмо уходит администратору."""
import json
import sys

prev = json.load(open(sys.argv[1], encoding="utf-8"))
new = json.load(open(sys.argv[2], encoding="utf-8"))
month = sys.argv[3]
report = "--report" in sys.argv
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"]
bad, lines = [], []
pm, nm = prev["meta"], new["meta"]

# 1. Объем данных: не меньше 90 % от прошлого расчета
for key, title in (("articles", "статей"), ("outlets", "изданий")):
    a, b = pm.get(key, 0), nm.get(key, 0)
    lines.append(f"{title}: было {a}, стало {b}")
    if a and b < 0.9 * a:
        bad.append(f"{title} стало меньше 90 % от прошлого расчета: {b} против {a}")

# 2. Период должен заканчиваться в обновляемом месяце
y, m = month.split("-")
if MONTHS[int(m) - 1] not in nm.get("period", "") or y not in nm.get("period", ""):
    bad.append(f"период в расчете «{nm.get('period')}» не заканчивается в {month}")
lines.append(f"период: {nm.get('period')}")

# 3. Отрасли и компании на месте
ps = {s["id"]: s for s in prev["sectors"]}
ns = {s["id"]: s for s in new["sectors"]}
for sid in ps:
    if sid not in ns:
        bad.append(f"пропала отрасль {sid}")
pc = sum(len(s["companies"]) for s in prev["sectors"])
nc = sum(len(s["companies"]) for s in new["sectors"])
lines.append(f"компаний: было {pc}, стало {nc}; людей: было {len(prev['people'])}, стало {len(new['people'])}")
if nc < 0.9 * pc:
    bad.append(f"компаний стало меньше 90 % от прошлого расчета: {nc} против {pc}")
if len(new["people"]) < 0.9 * len(prev["people"]):
    bad.append(f"людей стало меньше 90 % от прошлого расчета: {len(new['people'])} против {len(prev['people'])}")

# 4. Первые места: лидер отрасли не должен обнулиться или потерять больше 70 % публикаций за месяц
for sid, s in ns.items():
    if not s["companies"]:
        bad.append(f"в отрасли {sid} нет компаний")
        continue
    lead = s["companies"][0]
    if lead.get("articles", 0) <= 0 or lead.get("index", 0) <= 0:
        bad.append(f"у лидера отрасли {s['title']} ({lead['name']}) нет публикаций")
    old = {c["id"]: c for c in ps.get(sid, {}).get("companies", [])}
    old_lead = ps.get(sid, {}).get("companies", [None])[0]
    was = f", было: {old_lead['name']}" if old_lead and old_lead["id"] != lead["id"] else ""
    lines.append(f"{s['title']}: 1 место {lead['name']} (индекс {lead['index']}, публикаций {lead['articles']}){was}")
    for c in s["companies"][:5]:
        o = old.get(c["id"])
        if o and o.get("articles", 0) >= 50 and c.get("articles", 0) < 0.3 * o["articles"]:
            bad.append(f"{c['name']}: публикаций {c['articles']} против {o['articles']} в прошлом расчете")

# 5. Полнота последнего месяца: если сбор оборвался, статей и изданий за месяц заметно меньше обычного
if "--corpus" in sys.argv and not report:
    import collections
    import re
    import statistics
    path = sys.argv[sys.argv.index("--corpus") + 1]
    months = nm.get("months", [])
    rx_d = re.compile(r'"date": ?"(\d{4}-\d{2})')
    rx_s = re.compile(r'"site": ?"([^"]+)"')
    cnt, sites = collections.Counter(), collections.defaultdict(set)
    with open(path, encoding="utf-8") as f:
        for line in f:
            d = rx_d.search(line[:3000]) or rx_d.search(line)
            if not d or d.group(1) not in months:
                continue
            cnt[d.group(1)] += 1
            sm = rx_s.search(line[:3000]) or rx_s.search(line)
            if sm:
                sites[d.group(1)].add(sm.group(1))
    if months and len(months) > 1:
        last, before = months[-1], months[:-1]
        med_a = statistics.median(cnt[m] for m in before)
        med_s = statistics.median(len(sites[m]) for m in before)
        lines.append("статей по месяцам: " + ", ".join(f"{m} {cnt[m]}" for m in months))
        lines.append("изданий по месяцам: " + ", ".join(f"{m} {len(sites[m])}" for m in months))
        if cnt[last] < 0.7 * med_a:
            bad.append(f"за {last} собрано {cnt[last]} статей, обычно около {int(med_a)}: сбор мог оборваться")
        if len(sites[last]) < 0.85 * med_s:
            bad.append(f"за {last} статьи есть только у {len(sites[last])} изданий, обычно у {int(med_s)}")

if report:
    print("\n".join(lines))
    sys.exit(0)
print("проверка расчета:", "нарушений нет" if not bad else f"нарушений {len(bad)}")
for line in lines:
    print("  " + line)
for b in bad:
    print("  НАРУШЕНИЕ: " + b)
sys.exit(3 if bad else 0)
