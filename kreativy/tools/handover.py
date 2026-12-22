#!/usr/bin/env python3
"""Передача базы креативов в сервис оценки.

Запуск там, где лежит база (rows.json, папка base с файлами, превью):
    python3 handover.py https://kreativy.panpro.agency КЛЮЧ_АДМИНИСТРАТОРА /home/claude/cr

Загружает файлы объявлений (base/...) и превью (th/...), затем rows.json, и запускает разбор базы на сервере.
Уже загруженные файлы того же размера пропускает, поэтому запуск можно повторять после обрыва.
Нужен только Python 3, сторонних библиотек нет.
"""
import concurrent.futures as cf
import json
import os
import sys
import time
import urllib.parse
import urllib.request

if len(sys.argv) < 3:
    sys.exit(__doc__)
U, K = sys.argv[1].rstrip("/"), sys.argv[2]
ROOT = sys.argv[3] if len(sys.argv) > 3 else "/home/claude/cr"
WORKERS = int(os.environ.get("KR_WORKERS", "4"))


def call(method, path, data=None, timeout=900):
    req = urllib.request.Request(U + path, data=data, method=method, headers={"X-Admin-Key": K, "User-Agent": "kreativy-handover"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def find_thumb(th):
    name = os.path.basename(th)
    for p in (th, os.path.join(ROOT, th), os.path.join(ROOT, "th", name), os.path.join(ROOT, "thumbs", name),
              os.path.join(ROOT, "base", th), os.path.join(ROOT, "base", "th", name)):
        if os.path.isfile(p):
            return p
    return None


rows_file = os.path.join(ROOT, "rows.json")
rows = json.load(open(rows_file, encoding="utf-8"))
have = json.loads(call("GET", "/api/admin/have"))
jobs, missing = {}, []
for r in rows:
    files = r.get("files") or []
    if isinstance(files, str):
        files = [files]
    for f in files:
        src = os.path.join(ROOT, "base", f)
        if os.path.isfile(src):
            jobs["base/" + f.lstrip("/")] = src
        else:
            missing.append(f)
    th = r.get("th")
    if th and isinstance(th, str):
        src = find_thumb(th)
        if src:
            jobs["th/" + os.path.basename(th)] = src
todo = [(dst, src) for dst, src in jobs.items() if have.get(dst) != os.path.getsize(src)]
total = sum(os.path.getsize(s) for _, s in todo)
print(f"объявлений {len(rows)}, файлов к передаче {len(jobs)}, уже на сервере {len(jobs) - len(todo)}, "
      f"осталось {len(todo)} ({total / 1e6:.0f} МБ), нет на диске {len(missing)}", flush=True)


def put(job):
    dst, src = job
    err = None
    for attempt in range(4):
        try:
            with open(src, "rb") as fh:
                call("PUT", "/api/admin/put/" + urllib.parse.quote(dst), fh.read())
            return None
        except Exception as e:  # noqa: BLE001
            err = e
            time.sleep(2 * (attempt + 1))
    return f"{dst}: {err}"


t0, done, sent, errors = time.time(), 0, 0, []
with cf.ThreadPoolExecutor(WORKERS) as ex:
    for job, res in zip(todo, ex.map(put, todo)):
        done += 1
        sent += os.path.getsize(job[1])
        if res:
            errors.append(res)
        if done % 50 == 0 or done == len(todo):
            print(f"  {done}/{len(todo)} файлов, {sent / 1e6:.0f} МБ, {time.time() - t0:.0f} с, ошибок {len(errors)}", flush=True)
for e in errors[:20]:
    print("  ОШИБКА", e)
with open(rows_file, "rb") as fh:
    call("PUT", "/api/admin/put/rows.json", fh.read())
call("POST", "/api/admin/import", data=b"")
st = {}
for _ in range(180):
    st = json.loads(call("GET", "/api/admin/status"))
    if not st["import"]["running"]:
        break
    time.sleep(2)
print("разбор базы:", json.dumps(st.get("import", {}).get("last"), ensure_ascii=False))
print("на сервере:", json.dumps(st.get("creatives"), ensure_ascii=False), f"файлов {st.get('media_files')}, {st.get('media_gb')} ГБ, свободно {st.get('disk_free_gb')} ГБ")
if errors or missing:
    print(f"не передано файлов: {len(errors)}; не найдено на диске: {len(missing)}")
    for f in missing[:10]:
        print("  нет на диске:", f)
