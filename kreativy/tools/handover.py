#!/usr/bin/env python3
"""Передача базы креативов в сервис оценки.

Запуск там, где лежит база (rows.json, папка base с файлами, превью):
    python3 handover.py https://kreativy.panpro.agency КЛЮЧ_АДМИНИСТРАТОРА /home/claude/cr

Порядок: таблица объявлений, превью, картинки, разбор базы (карточки с картинками уже можно оценивать), затем ролики
от мелких к крупным, с разбором после каждых 250. Файлы, которые уже лежат на сервере в том же размере, пропускаются: после обрыва
сценарий можно запускать заново. Нужен только Python 3.
"""
import concurrent.futures as cf
import json
import os
import sys
import time
import urllib.parse
import urllib.request

U, K = sys.argv[1].rstrip("/"), sys.argv[2]
ROOT = sys.argv[3] if len(sys.argv) > 3 else "/home/claude/cr"
VIDEO = (".mp4", ".mov", ".m4v", ".webm")


def call(method, path, data=None):
    req = urllib.request.Request(U + path, data=data, method=method, headers={"X-Admin-Key": K, "User-Agent": "kreativy-handover"})
    with urllib.request.urlopen(req, timeout=900) as r:
        return r.read()


def put(job):
    dst, src = job
    err = None
    for attempt in range(5):
        try:
            with open(src, "rb") as fh:
                call("PUT", "/api/admin/put/" + urllib.parse.quote(dst), fh.read())
            return None
        except Exception as e:  # noqa: BLE001 - повторяем при любом сбое сети
            err = e
            time.sleep(3 * (attempt + 1))
    return f"{dst}: {err}"


def send(title, jobs):
    todo = [(d, s) for d, s in jobs if have.get(d) != os.path.getsize(s)]
    size = sum(os.path.getsize(s) for _, s in todo)
    print(f"{title}: всего {len(jobs)}, осталось передать {len(todo)} ({size / 1e6:.0f} МБ)", flush=True)
    t0, n, errors = time.time(), 0, []
    with cf.ThreadPoolExecutor(4) as ex:
        for res in ex.map(put, todo):
            n += 1
            if res:
                errors.append(res)
            if n % 100 == 0 or n == len(todo):
                print(f"  {n}/{len(todo)}, {time.time() - t0:.0f} с, ошибок {len(errors)}", flush=True)
    for e in errors[:10]:
        print("  ОШИБКА", e, flush=True)
    return len(errors)


def parse():
    call("POST", "/api/admin/import", data=b"")
    st = {}
    for _ in range(300):
        time.sleep(2)
        st = json.loads(call("GET", "/api/admin/status"))
        if not st["import"]["running"]:
            break
    print("разбор базы:", json.dumps(st.get("import", {}).get("last"), ensure_ascii=False), flush=True)
    return st


def thumb(th):
    name = os.path.basename(th)
    for p in (th, os.path.join(ROOT, th), os.path.join(ROOT, "th", name), os.path.join(ROOT, "thumbs", name), os.path.join(ROOT, "base", th)):
        if os.path.isfile(p):
            return p
    return None


rows_file = os.path.join(ROOT, "rows.json")
rows = json.load(open(rows_file, encoding="utf-8"))
have = json.loads(call("GET", "/api/admin/have"))
files, thumbs, missing = {}, {}, []
for r in rows:
    fl = r.get("files") or []
    for f in [fl] if isinstance(fl, str) else fl:
        src = os.path.join(ROOT, "base", f)
        if os.path.isfile(src):
            files["base/" + f.lstrip("/")] = src
        else:
            missing.append(f)
    th = r.get("th")
    if isinstance(th, str) and th and thumb(th):
        thumbs["th/" + os.path.basename(th)] = thumb(th)
print(f"объявлений {len(rows)}, файлов {len(files)}, превью {len(thumbs)}, нет на диске {len(missing)}", flush=True)
with open(rows_file, "rb") as fh:
    call("PUT", "/api/admin/put/rows.json", fh.read())
bad = send("превью", list(thumbs.items()))
bad += send("картинки", [(d, s) for d, s in files.items() if not d.lower().endswith(VIDEO)])
parse()
videos = sorted(((d, s) for d, s in files.items() if d.lower().endswith(VIDEO)), key=lambda j: os.path.getsize(j[1]))
st = {}
for i in range(0, max(1, len(videos)), 250):  # разбор после каждых 250 роликов: карточки появляются по мере загрузки
    bad += send(f"ролики {i + 1}-{min(i + 250, len(videos))} из {len(videos)}", videos[i:i + 250])
    st = parse()
print("ИТОГ:", json.dumps(st.get("creatives"), ensure_ascii=False), f"файлов на сервере {st.get('media_files')}, {st.get('media_gb')} ГБ,",
      f"свободно {st.get('disk_free_gb')} ГБ; не передано {bad}, нет на диске {len(missing)}", flush=True)
