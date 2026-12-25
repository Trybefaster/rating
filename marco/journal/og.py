#!/usr/bin/env python3
"""Картинки журнала: превью для соцсетей (static/og), логотип и календарь 2027 (static/img).

Запуск: python3 og.py [slug ...]   Нужен Chrome и пакет playwright.
Готовые картинки хранятся в static/, поэтому на сервере Chrome не нужен.
"""
import base64
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

import build as b

ST = b.ROOT / "static"
FONT = "".join(
    f"@font-face{{font-family:Onest;font-weight:100 900;src:url(data:font/woff2;base64,{base64.b64encode((ST / 'fonts' / f'onest-{n}.woff2').read_bytes()).decode()}) format('woff2');unicode-range:{r}}}"
    for n, r in (("cyrillic", "U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116"), ("latin", "U+0000-00FF,U+2000-206F,U+2212"),
                 ("latin-ext", "U+0100-02BA,U+20AD-20C0")))
BASE = FONT + "*{box-sizing:border-box;margin:0}body{font-family:Onest;color:#052f38;background:#c5efea;-webkit-font-smoothing:antialiased}"
WAVE = b.wave([2, 2, 2, 2, 1, 0, 0, 0, 1, 1, 2, 2])


def og(title, label):
    size = 74 if len(title) < 52 else 64 if len(title) < 74 else 56
    return f"""<style>{BASE}body{{width:1200px;height:630px;position:relative;overflow:hidden;padding:56px 70px}}
.t{{font-size:27px;font-weight:500}}.t b{{font-weight:800}}h1{{font-size:{size}px;line-height:1.08;letter-spacing:-.028em;font-weight:800;margin-top:34px;max-width:1040px;text-wrap:balance}}
.w{{position:absolute;left:0;right:0;bottom:0;height:170px}}.w svg{{width:100%;height:100%;fill:#009b9b;display:block}}
.w i{{position:absolute;width:52px;height:52px;border-radius:50%;background:#e23f17;right:46px;top:-18px;box-shadow:0 0 0 10px #c5efea}}
.d{{position:absolute;left:70px;bottom:34px;color:#fff;font-size:28px;font-weight:700}}</style>
<p class="t"><b>Marco</b> Журнал путешественника. {b.esc(label)}</p><h1>{b.esc(title)}</h1><div class="w">{WAVE}<i></i></div><p class="d">journal.panpro.agency</p>"""


def quiz_card(key, story=False):
    t = b.quiz.T["types"][key]
    signs = "".join(f"<li>{b.esc(x)}</li>" for x in t["signs"])
    if story:
        return f"""<style>{BASE}body{{width:1080px;height:1920px;padding:190px 90px 0;position:relative}}svg.big{{width:840px;height:630px;border-radius:26px;display:block}}
p{{font-size:40px;font-weight:500;margin-bottom:10px}}h1{{font-size:104px;line-height:1.02;letter-spacing:-.035em;font-weight:800;margin:0 0 44px}}ul{{padding-left:1em;margin-top:44px;font-size:45px;line-height:1.35}}li{{margin:.25em 0}}
.f{{position:absolute;left:90px;right:90px;bottom:260px;font-size:38px;display:flex;justify-content:space-between}}.f b{{font-weight:800}}</style>
<p>Мой тип в отпуске</p><h1>{b.esc(t['name'])}</h1>{b.quiz.art(key, 'big')}<ul>{signs}</ul><p class="f"><b>А ваш?</b><span>journal.panpro.agency</span></p>"""
    return f"""<style>{BASE}body{{width:1200px;height:630px;padding:58px 64px;display:grid;grid-template-columns:1fr 470px;gap:44px;align-items:center}}svg.big{{width:470px;height:352px;border-radius:18px;display:block}}
p{{font-size:28px;font-weight:500}}h1{{font-size:68px;line-height:1.03;letter-spacing:-.03em;font-weight:800;margin:8px 0 22px}}ul{{padding-left:1em;font-size:27px;line-height:1.35}}li{{margin:.25em 0}}</style>
<div><p>Кто вы в отпуске?</p><h1>{b.esc(t['name'])}</h1><ul>{signs}</ul></div>{b.quiz.art(key, 'big')}"""


def calendar():
    best = [("13-24 марта", "4 дня", "12"), ("20-28 марта", "2 дня", "9"), ("1-10 мая", "3 дня", "10")]
    rows = "".join(f"<tr><td>{a}</td><td>{x}</td><td>{y} дней</td></tr>" for a, x, y in best)
    html = b.calendar_2027().split('<ul class="key">')[0]
    return f"""<style>{BASE}body{{width:1080px;height:1350px;padding:54px 56px;background:#fff;position:relative}}
h1{{font-size:62px;line-height:1.05;letter-spacing:-.03em;font-weight:800}}.s{{font-size:27px;line-height:1.35;margin:14px 0 30px}}
.year{{display:grid;grid-template-columns:repeat(4,1fr);gap:18px 30px}}h3{{font-size:23px;font-weight:700;margin-bottom:5px;text-transform:capitalize}}
.year table{{width:100%;border-collapse:collapse;table-layout:fixed;font-size:18px;line-height:1}}.year td{{height:31px;text-align:center;border-bottom:3px solid #fff;background-clip:padding-box}}
.off{{background:#c5efea;font-weight:600}}.hol{{background:#009b9b;color:#fff;font-weight:800}}.take{{background:#d83a14;color:#fff;font-weight:800}}
.k{{display:flex;gap:34px;font-size:21px;margin:22px 0 24px;padding:0;list-style:none}}.k i{{display:inline-block;width:20px;height:20px;border-radius:4px;margin-right:10px;vertical-align:-3px}}
.best{{width:100%;border-collapse:collapse;font-size:28px}}.best td,.best th{{text-align:left;padding:10px 0;border-top:2px solid #c5efea}}.best th{{font-size:21px;font-weight:500;border:0}}.best td:last-child{{font-weight:800}}
.f{{position:absolute;left:56px;right:56px;bottom:44px;display:flex;justify-content:space-between;font-size:23px}}.f b{{font-weight:800}}</style>
<h1>2027 год: берём 4 дня,<br>отдыхаем 12</h1><p class="s">Календарь праздников Казахстана. День Конституции теперь 15 марта, поэтому главный отпускной месяц года - март.</p>
{html}<ul class="k"><li><i style="background:#009b9b"></i>праздник</li><li><i style="background:#d83a14"></i>взять отпуск</li><li><i style="background:#c5efea"></i>выходной</li></ul>
<table class="best"><tr><th>Когда отдыхаете</th><th>Взять отпуск</th><th>Получится</th></tr>{rows}</table>
<p class="f"><span><b>Marco Travel</b>, Алматы</span><span>journal.panpro.agency</span></p>"""


def main():
    only = set(sys.argv[1:])
    (ST / "og").mkdir(exist_ok=True)
    (ST / "img").mkdir(exist_ok=True)
    arts = b.load_articles()
    with sync_playwright() as p:
        br = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])

        def shot(html, path, w, h, scale=1):
            pg = br.new_page(viewport={"width": w, "height": h}, device_scale_factor=scale)
            pg.set_content(html)
            pg.evaluate("document.fonts.ready")
            pg.screenshot(path=str(path))
            pg.close()

        jobs = [("default", "Куда лететь из Алматы, чтобы попасть в сезон", "Сезоны, визы, отели, туры")]
        jobs += [(a["slug"], a["title"], b.RUBRICS[a["rubric"]]["title"]) for a in arts]
        for slug, title, label in jobs:
            if not only or slug in only:
                shot(og(title, label), ST / "og" / f"{slug}.png", 1200, 630)
        if not only or "test" in only:
            (ST / "img" / "test").mkdir(exist_ok=True)
            shot(og("Кто вы в отпуске? Семь вопросов, минута", "Тест"), ST / "og" / f"{b.quiz.SLUG}.png", 1200, 630)
            for key in b.quiz.T["types"]:
                shot(quiz_card(key), ST / "og" / f"test-{key}.png", 1200, 630)
                shot(quiz_card(key, True), ST / "img" / "test" / f"{key}.png", 1080, 1920)
        if not only or "calendar" in only:
            shot(calendar(), ST / "img" / "kalendar-2027.png", 1080, 1350)
        icon = (ST / "favicon.svg").read_text(encoding="utf-8").replace("<svg ", '<svg style="display:block;width:512px;height:512px" ')
        shot(f"<style>body{{margin:0}}</style>{icon}", ST / "logo.png", 512, 512)
        br.close()
    print(f"Готово: картинок {len(list((ST / 'og').glob('*.png')))}, календарь и логотип")


if __name__ == "__main__":
    main()
