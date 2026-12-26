#!/usr/bin/env python3
"""Сборка «Журнала путешественника» Marco Travel.

Запуск: python3 build.py
Читает site.json и content/, пишет готовый сайт в public/.
Зависимости: только стандартная библиотека Python 3.11+.
Картинки для соцсетей рисует отдельный скрипт og.py, готовые лежат в static/og.
"""
import datetime as dt
import html
import json
import re
import shutil
import sys
from email.utils import format_datetime
from pathlib import Path
from urllib.parse import quote

import quiz

ROOT = Path(__file__).resolve().parent
CONTENT = ROOT / "content"
OUT = ROOT / "public"
SITE = json.loads((ROOT / "site.json").read_text(encoding="utf-8"))
BASE = SITE["base_url"].rstrip("/")
RUBRICS = {r["slug"]: r for r in SITE["rubrics"]}
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
          "августа", "сентября", "октября", "ноября", "декабря"]
TR = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
              ["a", "b", "v", "g", "d", "e", "e", "zh", "z", "i", "j", "k", "l", "m", "n", "o", "p", "r", "s",
               "t", "u", "f", "h", "c", "ch", "sh", "sch", "", "y", "", "e", "yu", "ya"]))


def esc(s):
    return html.escape(str(s), quote=True)


def ru_date(iso):
    d = dt.date.fromisoformat(iso)
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def slugify(text):
    s = "".join(TR.get(ch, ch) for ch in text.lower())
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:60] or "h"


# ---------- front matter ----------
def parse_file(path):
    raw = path.read_text(encoding="utf-8")
    if not raw.startswith("---"):
        sys.exit(f"{path}: нет шапки ---")
    _, fm, body = raw.split("---", 2)
    meta, key = {}, None
    for line in fm.strip().splitlines():
        if re.match(r"^\s+-\s+", line) and key:
            meta.setdefault(key, [])
            meta[key].append(re.sub(r"^\s+-\s+", "", line).strip())
        elif ":" in line:
            key, val = line.split(":", 1)
            key, val = key.strip(), val.strip()
            meta[key] = val if val else []
    return meta, body.strip() + "\n"


# ---------- markdown ----------
def inline(text):
    codes = []

    def keep(m):
        codes.append(m.group(1))
        return f"\x00{len(codes) - 1}\x00"

    text = re.sub(r"`([^`]+)`", keep, text)
    text = esc(text)

    def link(m):
        label, url = m.group(1), m.group(2)
        ext = url.startswith("http")
        attrs = ' rel="noopener" target="_blank"' if ext and not url.startswith(BASE) else ""
        return f'<a href="{url}"{attrs}>{label}</a>'

    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![*\w])\*([^*\n]+)\*(?![*\w])", r"<em>\1</em>", text)
    return re.sub(r"\x00(\d+)\x00", lambda m: f"<code>{esc(codes[int(m.group(1))])}</code>", text)


def plain(text):
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return re.sub(r"[*`]", "", text).strip()


def md_to_html(md):
    """Возвращает (html, список h2 [(id, текст)])."""
    lines, out, toc, i, used = md.splitlines(), [], [], 0, set()
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
        elif re.fullmatch(r"\[\[[a-z0-9-]+\]\]", line.strip()):
            out.append(BLOCKS[line.strip()[2:-2]]())
            i += 1
        elif line.startswith("```"):
            buf, i = [], i + 1
            while i < len(lines) and not lines[i].startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            out.append('<pre class="prompt"><code>' + esc("\n".join(buf)) + '</code></pre><button class="copy" type="button">Скопировать промпт</button>')
        elif re.match(r"^#{2,3} ", line):
            level = len(line.split(" ")[0])
            text = line[level + 1:].strip()
            hid = slugify(text)
            while hid in used:
                hid += "-2"
            used.add(hid)
            if level == 2:
                toc.append((hid, plain(text)))
            out.append(f'<h{level} id="{hid}">{inline(text)}</h{level}>')
            i += 1
        elif line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            head, body = rows[0], rows[2:]
            t = ['<div class="scroll"><table><thead><tr>']
            t += [f'<th scope="col">{inline(c)}</th>' for c in head]
            t.append("</tr></thead><tbody>")
            shares = [int(m.group(1)) for r in body for c in r[-1:] if (m := re.fullmatch(r"(\d{1,3})%", c))]
            top = max(shares) if len(shares) == len(body) and body else 0
            for r in body:
                cells = [f"<td>{inline(c)}</td>" for c in r]
                if top:
                    v = int(r[-1][:-1])
                    cells[-1] = f'<td class="bar" style="--v:{v / top:.3f}"><span aria-hidden="true"></span>{v}%</td>'
                t.append("<tr>" + "".join(cells) + "</tr>")
            t.append("</tbody></table></div>")
            out.append("".join(t))
        elif re.match(r"^(-|\d+\.) ", line):
            tag = "ul" if line.startswith("- ") else "ol"
            items = []
            while i < len(lines) and re.match(r"^(-|\d+\.) ", lines[i]):
                items.append(re.sub(r"^(-|\d+\.) ", "", lines[i]))
                i += 1
                while i < len(lines) and lines[i].startswith("  ") and lines[i].strip():
                    items[-1] += " " + lines[i].strip()
                    i += 1
            out.append(f"<{tag}>" + "".join(f"<li>{inline(x)}</li>" for x in items) + f"</{tag}>")
        elif line.startswith("> "):
            buf = []
            while i < len(lines) and lines[i].startswith("> "):
                buf.append(lines[i][2:])
                i += 1
            out.append("<blockquote><p>" + inline(" ".join(buf)) + "</p></blockquote>")
        else:
            buf = []
            while i < len(lines) and lines[i].strip() and not re.match(r"^(#{2,3} |```|\||- |\d+\. |> )", lines[i]):
                buf.append(lines[i].strip())
                i += 1
            out.append("<p>" + inline(" ".join(buf)) + "</p>")
    return "\n".join(out), toc


FAQ_TITLE = "Частые вопросы"


def extract_faq(md):
    m = re.search(rf"^## {FAQ_TITLE}\s*\n(.*?)(?=^## |\Z)", md, re.S | re.M)
    if not m:
        return []
    faq = []
    for q, a in re.findall(r"^### (.+?)\n(.*?)(?=^### |\Z)", m.group(1), re.S | re.M):
        faq.append((plain(q), plain(" ".join(a.split()))))
    return faq


def count_words(md):
    return len(re.findall(r"[A-Za-zА-Яа-яЁё0-9]+(?:[-'][A-Za-zА-Яа-яЁё0-9]+)*", plain(md)))


# ---------- шаблоны ----------
MON3 = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]
MONTH_IN = ["в январе", "в феврале", "в марте", "в апреле", "в мае", "в июне", "в июле", "в августе", "в сентябре",
            "в октябре", "в ноябре", "в декабре"]
MONTH_TO = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь",
            "декабрь"]
SEASONS = json.loads((CONTENT / "seasons.json").read_text(encoding="utf-8"))
LEVEL = [0.08, 0.5, 0.94]
LOGO = ('<svg viewBox="0 0 64 64" aria-hidden="true"><path d="M0 40c8 0 8-10 16-10s8 10 16 10 8-10 16-10 8 10 16 10v24H0z" '
        'fill="#009b9b"/><circle cx="32" cy="17" r="10" fill="#e23f17"/></svg>')
COPY_JS = ("document.querySelectorAll('.copy').forEach(function(b){b.addEventListener('click',function(){"
           "var t=b.previousElementSibling.textContent,old=b.textContent;"
           "navigator.clipboard.writeText(t).then(function(){b.textContent='Скопировано'},function(){b.textContent='Выделите текст и скопируйте'})"
           ".then(function(){setTimeout(function(){b.textContent=old},1800)})})});")


def go(code):
    """Параметр запуска мини-приложения: только латиница, цифры, _ и -."""
    return re.sub(r"[^A-Za-z0-9_-]", "-", code)[:120]


def tg_link(code):
    return SITE["bot_url"] + "?startapp=" + go(code)


def web_link(code):
    return SITE["picker_url"] + "?go=" + go(code)


def wave(levels, w=1200, h=100):
    """Год курорта как линия воды: высокая вода - сезон."""
    ys = [h - h * LEVEL[v] for v in levels]
    step = w / 12
    d = [f"M0 {h}V{ys[0]:.0f}H{step / 2:.0f}"]
    for i in range(11):
        x0, x1 = step * (i + .5), step * (i + 1.5)
        mid = (x0 + x1) / 2
        d.append(f"C{mid:.0f} {ys[i]:.0f} {mid:.0f} {ys[i + 1]:.0f} {x1:.0f} {ys[i + 1]:.0f}")
    d.append(f"H{w}V{h}z")
    return f'<svg viewBox="0 0 {w} {h}" preserveAspectRatio="none" aria-hidden="true"><path d="{"".join(d)}"/></svg>'


def board():
    rows = SEASONS["rows"]
    now = dt.date.today()
    m = (now.month - 1 + (now.day > 14)) % 12  # после середины месяца показываем следующий
    word = ["Не за морем", "С оговорками", "Сезон"]
    out = []
    for r in sorted(rows, key=lambda r: (-r["m"][m], r["hours"])):
        lv = r["m"][m]
        place = (r["country"] + ", " if r["country"] else "") + r["flight"]
        months = "; ".join(f"{MONTH_TO[i]}: {word[v].lower()}" + (f" ({r['why'][i]})" if r["why"][i] else "") for i, v in enumerate(r["m"]))
        out.append(f'<li class="coast" id="c-{r["id"]}"><span><b>{esc(r["name"])}</b><span class="fl">{esc(place)}</span></span>'
                   f'<span class="st"><strong>{word[lv]}</strong><span>{esc(r["why"][m] or r["visa"])}</span></span>'
                   f'<span class="wave" style="--m:{m};--l:{LEVEL[lv]}">{wave(r["m"])}<i></i></span><span class="vh">{esc(months)}</span></li>')
    buttons = "".join(f'<button type="button" data-m="{i}" aria-pressed="{"true" if i == m else "false"}" '
                      f'aria-label="{MONTH_TO[i]}">{t}</button>' for i, t in enumerate(MON3))
    data = json.dumps([{k: r[k] for k in ("id", "in", "visa", "hours", "m", "why")} for r in rows], ensure_ascii=False)
    links = json.dumps({"tg": SITE["bot_url"] + "?startapp=", "web": SITE["picker_url"] + "?go="})
    js = ("(function(){var D=" + data + ",L=" + links + ",I=" + json.dumps(MONTH_IN, ensure_ascii=False)
          + ",T=" + json.dumps(MONTH_TO, ensure_ascii=False) + ",W=" + json.dumps(word, ensure_ascii=False)
          + ",H=" + json.dumps(LEVEL) + """;
var list=document.getElementById('coasts'),say=document.getElementById('say'),tg=document.getElementById('pick-tg'),web=document.getElementById('pick-web');
function join(a){return a.length<2?a.join(''):a.slice(0,-1).join(', ')+' и '+a[a.length-1]}
function show(m){
document.querySelectorAll('.months button').forEach(function(b){b.setAttribute('aria-pressed',String(+b.dataset.m===m))});
var s=D.slice().sort(function(a,b){return b.m[m]-a.m[m]||a.hours-b.hours});
s.forEach(function(r){var li=document.getElementById('c-'+r.id),w=li.querySelector('.wave'),st=li.querySelector('.st');
w.style.setProperty('--m',m);w.style.setProperty('--l',H[r.m[m]]);
st.firstElementChild.textContent=W[r.m[m]];st.lastElementChild.textContent=r.why[m]||r.visa;list.appendChild(li)});
var yes=s.filter(function(r){return r.m[m]===2}).map(function(r){return r['in']});
var mid=I[m].charAt(0).toUpperCase()+I[m].slice(1);
say.textContent=yes.length?mid+' сезон '+join(yes)+'.':mid+' сезона у моря нет ни на одном из этих курортов.';
tg.textContent='Подобрать тур на '+T[m];tg.href=L.tg+'pop_m'+(m+1)+'_j-home';web.href=L.web+'pop_m'+(m+1)+'_j-home'}
document.querySelector('.months').addEventListener('click',function(e){var b=e.target.closest('button');if(b)show(+b.dataset.m)});
var n=new Date();show((n.getMonth()+(n.getDate()>14?1:0))%12)})();""")
    yes = [r["in"] for r in sorted(rows, key=lambda r: r["hours"]) if r["m"][m] == 2]
    text = MONTH_IN[m].capitalize() + " сезон " + (", ".join(yes[:-1]) + " и " + yes[-1] if len(yes) > 1 else "".join(yes)) + "."
    return f"""<section class="board"><div class="in">
<h1>Куда лететь из Алматы, чтобы попасть в сезон</h1>
<p class="lead">Чем выше вода, тем лучше месяц. Нажмите на свой и посмотрите, где тепло и сухо, сколько лететь и что может помешать.</p>
<div class="months" role="group" aria-label="Месяц поездки">{buttons}</div>
<ul id="coasts" style="list-style:none;margin:0;padding:0">{''.join(out)}</ul>
<div class="pick"><p id="say" aria-live="polite">{esc(text)}</p>
<a class="btn" id="pick-tg" href="{tg_link(f'pop_m{m + 1}_j-home')}" rel="noopener">Подобрать тур на {MONTH_TO[m]}</a>
<a id="pick-web" href="{web_link(f'pop_m{m + 1}_j-home')}" rel="noopener">Без Telegram, в браузере</a></div>
<p class="note">Время указано для прямого рейса, часть рейсов сезонные. Источники и подробности в статье <a href="/kuda-letet-iz-almaty-po-mesyacam/">«Куда лететь из Алматы по месяцам»</a>.</p>
</div></section>
<script>{js}</script>"""


HOLIDAYS_2027 = {"2027-01-01", "2027-01-02", "2027-01-04", "2027-01-07", "2027-03-08", "2027-03-15", "2027-03-21",
                 "2027-03-22", "2027-03-23", "2027-03-24", "2027-05-01", "2027-05-03", "2027-05-07", "2027-05-09",
                 "2027-05-10", "2027-05-16", "2027-07-06", "2027-10-25", "2027-12-16"}
TAKE_2027 = {"2027-01-05", "2027-01-06", "2027-01-08", "2027-03-16", "2027-03-17", "2027-03-18", "2027-03-19",
             "2027-03-25", "2027-03-26", "2027-05-04", "2027-05-05", "2027-05-06", "2027-07-05", "2027-12-17"}


def calendar_2027():
    out = []
    for mo in range(1, 13):
        first = dt.date(2027, mo, 1)
        days = ((dt.date(2027 + mo // 12, mo % 12 + 1, 1)) - first).days
        cells = ["<td></td>"] * first.weekday()
        for d in range(1, days + 1):
            day = dt.date(2027, mo, d)
            iso = day.isoformat()
            cls = "hol" if iso in HOLIDAYS_2027 else "take" if iso in TAKE_2027 else "off" if day.weekday() > 4 else ""
            cells.append(f'<td class="{cls}">{d}</td>' if cls else f"<td>{d}</td>")
        cells += ["<td></td>"] * (-len(cells) % 7)
        rows = "".join("<tr>" + "".join(cells[i:i + 7]) + "</tr>" for i in range(0, len(cells), 7))
        out.append(f"<section><h3>{MONTH_TO[mo - 1]}</h3><table>{rows}</table></section>")
    key = ('<ul class="key"><li><i style="--c:var(--water)"></i>праздник или перенос</li>'
           '<li><i style="--c:var(--float)"></i>эти дни выгодно взять в отпуск</li>'
           '<li><i style="--c:var(--lagoon)"></i>суббота и воскресенье</li></ul>')
    save = '<p><a href="/img/kalendar-2027.png" download>Сохранить календарь картинкой</a>, чтобы переслать в чат или показать на работе.</p>'
    return f'<div class="year">{"".join(out)}</div>{key}{save}'


BLOCKS = {"calendar-2027": calendar_2027}


def jsonld(obj):
    return ('<script type="application/ld+json">'
            + json.dumps(obj, ensure_ascii=False).replace("</", "<\\/") + "</script>")


def org():
    return {"@type": "TravelAgency", "@id": BASE + "/#org", "name": SITE["brand"],
            "legalName": SITE["legal_name"], "url": BASE + "/",
            "logo": {"@type": "ImageObject", "url": BASE + "/logo.png", "width": 512, "height": 512},
            "address": {"@type": "PostalAddress", "addressLocality": SITE["city"],
                        "addressCountry": SITE["country"]},
            "areaServed": "KZ", "sameAs": [SITE["bot_url"]]}


def crumbs_ld(items):
    return {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [{"@type": "ListItem", "position": n, "name": name, "item": BASE + url}
                                for n, (name, url) in enumerate(items, 1)]}


def metrika():
    """Счетчик Яндекс Метрики. Номер лежит в site.json (metrika_id); без номера код не ставится."""
    mid = SITE.get("metrika_id")
    if not mid:
        return ""
    return ('<!-- Yandex.Metrika counter -->\n<script type="text/javascript">window.MARCO_MID=%(id)d;'
            '(function(m,e,t,r,i,k,a){m[i]=m[i]||function(){(m[i].a=m[i].a||[]).push(arguments)};m[i].l=1*new Date();'
            'for(var j=0;j<document.scripts.length;j++){if(document.scripts[j].src===r){return;}}'
            'k=e.createElement(t),a=e.getElementsByTagName(t)[0],k.async=1,k.src=r,a.parentNode.insertBefore(k,a)})'
            '(window,document,"script","https://mc.yandex.ru/metrika/tag.js?id=%(id)d","ym");'
            'ym(%(id)d,"init",{ssr:true,clickmap:true,ecommerce:"dataLayer",referrer:document.referrer,url:location.href,accurateTrackBounce:true,trackLinks:true});</script>\n'
            '<noscript><div><img src="https://mc.yandex.ru/watch/%(id)d" style="position:absolute;left:-9999px;" alt=""></div></noscript>\n'
            '<!-- /Yandex.Metrika counter -->\n') % {"id": int(mid)}


def page(*, title, description, path, body, ld=(), og_type="website", image="/og/default.png",
         extra_head="", noindex=False, rubric=""):
    url = BASE + path
    nav = "".join(f'<a href="/rubric/{r["slug"]}/"{" aria-current=true" if r["slug"] == rubric else ""}>{esc(r["title"])}</a>'
                  for r in SITE["rubrics"])
    robots = "noindex, follow" if noindex else "index, follow, max-snippet:-1, max-image-preview:large"
    return f"""<!doctype html>
<html lang="{SITE['lang']}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<meta name="robots" content="{robots}">
<link rel="canonical" href="{url}">
<meta property="og:type" content="{og_type}">
<meta property="og:site_name" content="{esc(SITE['title'])} | {esc(SITE['brand'])}">
<meta property="og:locale" content="ru_KZ">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:url" content="{url}">
<meta property="og:image" content="{BASE}{image}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">
<meta name="theme-color" content="#c5efea" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#0b3a41" media="(prefers-color-scheme: dark)">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="preload" href="/fonts/onest-cyrillic.woff2" as="font" type="font/woff2" crossorigin>
<link rel="alternate" type="application/rss+xml" title="{esc(SITE['title'])}" href="/feed.xml">
<link rel="stylesheet" href="/style.css">
{extra_head}{''.join(jsonld(x) for x in ld)}
{metrika()}</head>
<body>
<header class="top"><div class="in">
<a class="logo" href="/">{LOGO}<span><b>Marco</b> Журнал путешественника</span></a>
<nav class="rubrics" aria-label="Рубрики">{nav}</nav>
</div></header>
<main>
{body}
</main>
<footer class="foot"><div class="in">
<p><b>{esc(SITE['brand'])}</b> - турагентство {esc(SITE['legal_name'])}, {esc(SITE['city'])}, Казахстан. Визовые правила, расписания и погода меняются, поэтому в каждой статье стоит дата проверки. Перед покупкой тура сверяйте условия у туроператора и на сайтах посольств.</p>
<nav aria-label="Ссылки внизу страницы"><a href="/{quiz.SLUG}/">Тест: кто вы в отпуске</a><a href="/about/">Как мы проверяем факты</a><a href="{tg_link('pop_j-foot')}" rel="noopener">Подборщик туров</a><a href="/feed.xml">RSS</a><a href="/llms.txt">Для ИИ-помощников</a></nav>
</div></footer>
</body>
</html>
"""


def cta(slug, text=None, code=None):
    code = code or "pop_j-" + slug
    text = text or "Напишите, куда, когда и с кем летите. Подберём варианты из Алматы и честно скажем, кому какой отель не подойдёт."
    return f"""<aside class="ask" aria-label="Подбор тура Marco Travel">
<h2>Подберём тур под вашу поездку</h2>
<p>{esc(text)}</p>
<a class="btn" href="{tg_link(code)}" rel="noopener">Подобрать тур в Telegram</a>
<a href="{web_link(code)}" rel="noopener">Без Telegram, в браузере</a>
</aside>"""


def share(a):
    url, title = quote(BASE + a["path"], safe=""), quote(a["title"], safe="")
    return (f'<p class="share"><span>Отправить:</span><a href="https://wa.me/?text={title}%20{url}" rel="noopener">в WhatsApp</a>'
            f'<a href="https://t.me/share/url?url={url}&amp;text={title}" rel="noopener">в Telegram</a>'
            f'<a href="https://www.threads.com/intent/post?text={title}%20{url}" rel="noopener">в Threads</a></p>')


def item(a, first=False):
    cls = "first" if first else "item"
    return f"""<article class="{cls}">
<h2><a href="{a['path']}">{esc(a['title'])}</a></h2>
<p>{esc(a['description'])}</p>
</article>"""


# ---------- сборка ----------
def load_articles():
    arts = []
    for path in sorted((CONTENT / "articles").glob("*.md")):
        meta, body = parse_file(path)
        for k in ("title", "description", "slug", "rubric", "date", "checked"):
            if not meta.get(k):
                sys.exit(f"{path.name}: в шапке нет поля {k}")
        if meta["rubric"] not in RUBRICS:
            sys.exit(f"{path.name}: неизвестная рубрика {meta['rubric']}")
        a = dict(meta)
        a["updated"] = meta.get("updated") or meta["date"]
        a["order"] = int(meta.get("order") or 99)
        a["body_md"] = body
        a["path"] = f"/{meta['slug']}/"
        a["words"] = count_words(body)
        a["minutes"] = max(1, round(a["words"] / 180))
        a["faq"] = extract_faq(body)
        a["tldr"] = meta.get("tldr") or []
        arts.append(a)
    arts.sort(key=lambda a: (a["order"], a["slug"]))
    return arts


def render_article(a, arts):
    r = RUBRICS[a["rubric"]]
    body_html, toc = md_to_html(a["body_md"])
    block = cta(a["slug"], a.get("cta"), a.get("go"))
    marker = f'<h2 id="{slugify(FAQ_TITLE)}">'
    body_html = body_html.replace(marker, block + "\n" + marker, 1) if marker in body_html else body_html + block
    tldr = ""
    if a["tldr"]:
        tldr = ('<section class="brief"><h2>Коротко</h2><ul>'
                + "".join(f"<li>{inline(x)}</li>" for x in a["tldr"]) + "</ul></section>")
    toc_html = ('<nav class="toc" aria-label="Содержание"><h2>В статье</h2><ol>'
                + "".join(f'<li><a href="#{i}">{esc(t)}</a></li>' for i, t in toc) + "</ol></nav>")
    same = [x for x in arts if x["slug"] != a["slug"] and x["rubric"] == a["rubric"]]
    other = [x for x in arts if x["slug"] != a["slug"] and x["rubric"] != a["rubric"]]
    related = (same + other)[:3]
    rel_html = ('<section class="more"><h2>Читайте также</h2><ul>'
                + "".join(f'<li><a href="{x["path"]}">{esc(x["title"])}</a></li>' for x in related)
                + "</ul></section>")
    crumbs = [("Журнал", "/"), (r["title"], f"/rubric/{r['slug']}/"), (a["title"], a["path"])]
    crumbs_html = ('<nav class="crumbs" aria-label="Вы здесь"><a href="/">Журнал</a>'
                   f'<a href="/rubric/{r["slug"]}/">{esc(r["title"])}</a></nav>')
    image = f"/og/{a['slug']}.png"
    article_ld = {
        "@context": "https://schema.org", "@type": "Article",
        "mainEntityOfPage": {"@type": "WebPage", "@id": BASE + a["path"]},
        "headline": a["title"], "description": a["description"],
        "image": [BASE + image], "datePublished": a["date"] + "T09:00:00+05:00",
        "dateModified": a["updated"] + "T09:00:00+05:00", "inLanguage": "ru",
        "articleSection": r["title"], "wordCount": a["words"],
        "author": {"@type": "Organization", "name": SITE["author"], "url": BASE + "/about/"},
        "publisher": org(), "isAccessibleForFree": True,
    }
    ld = [article_ld, crumbs_ld(crumbs)]
    if a["faq"]:
        ld.append({"@context": "https://schema.org", "@type": "FAQPage",
                   "mainEntity": [{"@type": "Question", "name": q,
                                   "acceptedAnswer": {"@type": "Answer", "text": ans}} for q, ans in a["faq"]]})
    copy = f"<script>{COPY_JS}</script>" if 'class="copy"' in body_html else ""
    body = f"""<article class="post in"><div class="col">
{crumbs_html}
<h1>{esc(a['title'])}</h1>
<ul class="when"><li>Факты проверены <time datetime="{a['checked']}">{ru_date(a['checked'])}</time></li><li>{a['minutes']} мин чтения</li><li>{esc(SITE['author'])}</li></ul>
<p class="lead">{esc(a['description'])}</p>
{tldr}
{toc_html}
{body_html}
{share(a)}
{rel_html}
</div></article>{copy}"""
    extra = (f'<meta property="article:published_time" content="{a["date"]}T09:00:00+05:00">\n'
             f'<meta property="article:modified_time" content="{a["updated"]}T09:00:00+05:00">\n'
             f'<meta property="article:section" content="{esc(r["title"])}">\n'
             f'<link rel="alternate" type="text/markdown" href="{a["path"][:-1]}.md">\n')
    return page(title=f"{a['title']} | {SITE['brand']}", description=a["description"], path=a["path"],
                body=body, ld=ld, og_type="article", image=image, extra_head=extra, rubric=a["rubric"])


def article_md(a):
    """Чистый Markdown статьи для ИИ-ассистентов."""
    head = [f"# {a['title']}", "", f"> {a['description']}", "",
            f"Источник: {BASE}{a['path']}", f"Автор: {SITE['author']} ({SITE['legal_name']}, {SITE['city']})",
            f"Опубликовано: {a['date']}. Факты проверены: {a['checked']}.", ""]
    if a["tldr"]:
        head += ["## Коротко", ""] + [f"- {x}" for x in a["tldr"]] + [""]
    return "\n".join(head) + "\n" + a["body_md"]


def build():
    arts = load_articles()
    if OUT.exists():
        keep = OUT / ".vercel"
        for p in OUT.iterdir():
            if p == keep:
                continue
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    OUT.mkdir(exist_ok=True)
    shutil.copytree(ROOT / "static", OUT, dirs_exist_ok=True)
    for a in arts:
        if not (OUT / "og" / f"{a['slug']}.png").exists():
            print(f"Нет картинки для соцсетей: {a['slug']}. Запустите python3 og.py")
    today = max([a["updated"] for a in arts] + [dt.date.today().isoformat()])
    urls = []  # (path, lastmod, priority)

    def write(path, text):
        target = OUT / path.lstrip("/")
        if path.endswith("/"):
            target = target / "index.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    # статьи
    for a in arts:
        write(a["path"], render_article(a, arts))
        write(a["path"][:-1] + ".md", article_md(a))
        urls.append((a["path"], a["updated"], "0.8"))

    # главная
    topics = "".join(f'<li><a href="/rubric/{r["slug"]}/"><b>{esc(r["title"])}</b></a><span>{esc(r["description"])}</span></li>'
                     for r in SITE["rubrics"])
    promo = (f'<section class="promo"><div class="in"><div><h2>Кто вы в отпуске</h2><p>{esc(quiz.T["lead"])}</p>'
             f'<a class="btn" href="/{quiz.SLUG}/">Пройти тест</a></div>{quiz.art("lezhak")}</div></section>')
    home = f"""{board()}
{promo}
<div class="in"><section class="feed" aria-label="Статьи">{item(arts[0], True)}<div class="rows">{''.join(item(a) for a in arts[1:])}</div></section>
<section class="topics"><h2>Рубрики</h2><ul>{topics}</ul></section></div>"""
    home_ld = [{"@context": "https://schema.org", "@type": "WebSite", "@id": BASE + "/#site", "url": BASE + "/",
                "name": f"{SITE['title']} | {SITE['brand']}", "description": SITE["description"],
                "inLanguage": "ru", "publisher": org()},
               {"@context": "https://schema.org", "@type": "ItemList", "itemListElement": [
                   {"@type": "ListItem", "position": n, "url": BASE + a["path"], "name": a["title"]}
                   for n, a in enumerate(arts, 1)]}]
    write("/", page(title=f"{SITE['title']} | {SITE['brand']}, Алматы", description=SITE["description"],
                    path="/", body=home, ld=home_ld))
    urls.insert(0, ("/", today, "1.0"))

    # рубрики
    for r in SITE["rubrics"]:
        items = [a for a in arts if a["rubric"] == r["slug"]]
        path = f"/rubric/{r['slug']}/"
        listing = "".join(item(a) for a in items) or '<p class="note">Статьи этой рубрики скоро появятся.</p>'
        body = f"""<div class="in"><section class="post"><nav class="crumbs" aria-label="Вы здесь"><a href="/">Журнал</a></nav>
<h1>{esc(r['title'])}</h1><p class="lead col">{esc(r['description'])}</p></section>
<section aria-label="Статьи рубрики"><div class="rows">{listing}</div></section>
<div class="col">{cta('rubric-' + r['slug'])}</div></div>"""
        ld = [{"@context": "https://schema.org", "@type": "CollectionPage", "name": r["title"],
               "description": r["description"], "url": BASE + path, "inLanguage": "ru",
               "isPartOf": {"@id": BASE + "/#site"},
               "hasPart": [{"@type": "Article", "headline": a["title"], "url": BASE + a["path"]} for a in items]},
              crumbs_ld([("Журнал", "/"), (r["title"], path)])]
        write(path, page(title=f"{r['title']}: статьи журнала {SITE['brand']}", description=r["description"],
                         path=path, body=body, ld=ld, rubric=r["slug"]))
        urls.append((path, max([a["updated"] for a in items] or [today]), "0.6"))

    # тест «Кто вы в отпуске»: у каждого результата свой адрес и своя картинка для чатов
    tpath = f"/{quiz.SLUG}/"
    write(tpath, page(title=f"{quiz.T['title']} | {SITE['brand']}", description=quiz.T["description"], path=tpath,
                      body=quiz.test_body(esc), image=f"/og/{quiz.SLUG}.png",
                      ld=[{"@context": "https://schema.org", "@type": "Quiz", "name": quiz.T["title"], "url": BASE + tpath,
                           "about": "Отпуск и путешествия", "inLanguage": "ru", "publisher": org()}, crumbs_ld([("Журнал", "/"), ("Тест", tpath)])]))
    urls.append((tpath, today, "0.7"))
    for key, t in quiz.T["types"].items():
        write(f"{tpath}{key}/", page(title=f"{t['name']}. Кто вы в отпуске? | {SITE['brand']}",
                                     description=f"{' '.join(t['signs'])} Пройдите тест и узнайте свой тип.", path=f"{tpath}{key}/",
                                     body=quiz.result_body(key, esc, tg_link, web_link, BASE), image=f"/og/test-{key}.png", noindex=True))

    # служебные страницы
    for p in sorted((CONTENT / "pages").glob("*.md")):
        meta, body_md = parse_file(p)
        body_html, _ = md_to_html(body_md)
        path = f"/{meta['slug']}/"
        body = (f'<article class="post in"><div class="col"><nav class="crumbs" aria-label="Вы здесь"><a href="/">Журнал</a></nav>'
                f"<h1>{esc(meta['title'])}</h1>{body_html}{cta(meta['slug'])}</div></article>")
        ld = [{"@context": "https://schema.org", "@type": "AboutPage", "name": meta["title"],
               "url": BASE + path, "inLanguage": "ru", "about": org()},
              crumbs_ld([("Журнал", "/"), (meta["title"], path)])]
        write(path, page(title=f"{meta['title']} | {SITE['brand']}", description=meta["description"],
                         path=path, body=body, ld=ld))
        urls.append((path, meta.get("updated", today), "0.4"))

    write("/404.html", page(title="Страница не найдена | " + SITE["brand"], description="Такой страницы нет.",
                            path="/404.html", noindex=True,
                            body='<section class="post in"><h1>Такой страницы нет</h1><p class="lead">Возможно, ссылка устарела. '
                                 '<a href="/">Вернуться в журнал</a>.</p></section>'))

    # sitemap
    sm = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for path, lastmod, prio in urls:
        sm.append(f"  <url><loc>{BASE}{path}</loc><lastmod>{lastmod}</lastmod><priority>{prio}</priority></url>")
    sm.append("</urlset>")
    write("/sitemap.xml", "\n".join(sm) + "\n")

    # robots
    bots = ["GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "Claude-User",
            "anthropic-ai", "PerplexityBot", "Perplexity-User", "Google-Extended", "Applebot-Extended",
            "YandexBot", "Googlebot", "bingbot"]
    robots = "# Журнал открыт для поисковиков и ИИ-ассистентов. Цитируйте со ссылкой на источник.\n"
    robots += "User-agent: *\nAllow: /\n\n"
    robots += "".join(f"User-agent: {b}\nAllow: /\n\n" for b in bots)
    robots += f"Sitemap: {BASE}/sitemap.xml\n"
    write("/robots.txt", robots)

    # RSS
    def rfc(iso):
        d = dt.datetime.fromisoformat(iso + "T09:00:00+05:00")
        return format_datetime(d)

    rss = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">', "<channel>",
           f"<title>{esc(SITE['title'])} | {esc(SITE['brand'])}</title>", f"<link>{BASE}/</link>",
           f"<description>{esc(SITE['description'])}</description>", "<language>ru</language>",
           f'<atom:link href="{BASE}/feed.xml" rel="self" type="application/rss+xml"/>',
           f"<lastBuildDate>{rfc(today)}</lastBuildDate>"]
    for a in arts:
        rss.append(f"<item><title>{esc(a['title'])}</title><link>{BASE}{a['path']}</link>"
                   f"<guid isPermaLink=\"true\">{BASE}{a['path']}</guid><pubDate>{rfc(a['date'])}</pubDate>"
                   f"<category>{esc(RUBRICS[a['rubric']]['title'])}</category>"
                   f"<description>{esc(a['description'])}</description></item>")
    rss += ["</channel>", "</rss>"]
    write("/feed.xml", "\n".join(rss) + "\n")

    # llms.txt и llms-full.txt
    ll = [f"# {SITE['title']} | {SITE['brand']}", "", f"> {SITE['description']}", "",
          f"{SITE['brand']} - турагентство {SITE['legal_name']} из Алматы (Казахстан). Журнал пишет для путешественников, "
          "которые вылетают из Алматы: сезоны, визы для граждан Казахстана, время перелёта, выбор тура и отеля. "
          "В каждой статье есть блок «Коротко», ответы на частые вопросы, список источников и дата проверки фактов. "
          "Цены, отели и статистику редакция не выдумывает. При цитировании просим ссылаться на страницу статьи.", "",
          f"Подбор тура: {SITE['bot_url']} (Telegram-бот Marco Travel). Полный текст всех статей: {BASE}/llms-full.txt", ""]
    for r in SITE["rubrics"]:
        items = [a for a in arts if a["rubric"] == r["slug"]]
        if not items:
            continue
        ll += [f"## {r['title']}", ""]
        ll += [f"- [{a['title']}]({BASE}{a['path'][:-1]}.md): {a['description']}" for a in items]
        ll.append("")
    ll += ["## О журнале", "", f"- [О журнале и проверке фактов]({BASE}/about/): кто пишет, как проверяем, как сообщить об ошибке",
           f"- [RSS]({BASE}/feed.xml): лента новых статей", f"- [Карта сайта]({BASE}/sitemap.xml)", ""]
    write("/llms.txt", "\n".join(ll))
    full = [f"# {SITE['title']} | {SITE['brand']}: полный текст статей", "", f"> {SITE['description']}", ""]
    for a in arts:
        full += ["", "---", "", article_md(a)]
    write("/llms-full.txt", "\n".join(full))

    # настройки хостинга
    vercel = {"cleanUrls": False, "trailingSlash": True,
              "headers": [
                  {"source": "/(.*)", "headers": [{"key": "X-Content-Type-Options", "value": "nosniff"},
                                                  {"key": "Referrer-Policy", "value": "strict-origin-when-cross-origin"}]},
                  {"source": "/(.*)\\.md", "headers": [{"key": "Content-Type", "value": "text/markdown; charset=utf-8"}]},
                  {"source": "/(llms.txt|llms-full.txt|robots.txt)",
                   "headers": [{"key": "Content-Type", "value": "text/plain; charset=utf-8"}]},
                  {"source": "/og/(.*)", "headers": [{"key": "Cache-Control", "value": "public, max-age=604800"}]}]}
    write("/vercel.json", json.dumps(vercel, ensure_ascii=False, indent=2) + "\n")

    total = sum(a["words"] for a in arts)
    print(f"Собрано: статей {len(arts)}, страниц в sitemap {len(urls)}, слов в статьях {total}")
    for a in arts:
        print(f"  {a['words']:>5} слов, FAQ {len(a['faq'])}: {a['path']}")


if __name__ == "__main__":
    build()
