"""Тест «Кто вы в отпуске»: страница теста и восемь страниц результата. Тексты в content/test.json."""
import json
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent
T = json.loads((ROOT / "content" / "test.json").read_text(encoding="utf-8"))
SLUG = T["slug"]
I, W, L, S, F, P = "#052f38", "#009b9b", "#c5efea", "#ffe3b0", "#e23f17", "#fff"
BEACH = (f'<path fill="{L}" d="M0 0h240v180H0z"/><path fill="{W}" d="M0 92c20 0 20-7 40-7s20 7 40 7 20-7 40-7 20 7 40 7 20-7 40-7 20 7 40 7v60H0z"/>'
         f'<path fill="{S}" d="M0 134h240v46H0z"/>')
PALM = lambda x, y: (f'<path d="M{x} {y}q-8-40 4-78" stroke="{I}" stroke-width="7" fill="none"/><g fill="#0b7a6d"><path d="M{x + 4} {y - 78}q-34-20-52 8 28-10 52-8z"/>'
                     f'<path d="M{x + 4} {y - 78}q34-20 52 8-28-10-52-8z"/><path d="M{x + 4} {y - 78}q-20-34-46-26 26 6 46 26z"/><path d="M{x + 4} {y - 78}q20-34 46-26-26 6-46 26z"/></g>')
ART = {
    "lezhak": BEACH + f'<circle cx="196" cy="38" r="19" fill="{F}"/><path d="M150 158 138 66" stroke="{I}" stroke-width="5"/><path fill="{P}" d="M84 78a56 46 -7 0 1 111-14z"/><path fill="{F}" d="M110 75a32 44 -7 0 1 29-41 32 44 -7 0 1 30 33z"/>'
              f'<path d="M46 116 74 146H152" stroke="{I}" stroke-width="8" fill="none" stroke-linejoin="round"/><path d="M82 148v18M142 148v18" stroke="{I}" stroke-width="6"/><path d="M52 113 78 141H146" stroke="{F}" stroke-width="7" fill="none"/><path d="M60 122l5-5M92 141v-7M106 141v-7M120 141v-7" stroke="{P}" stroke-width="5"/>',
    "baursak": f'<path fill="{L}" d="M0 0h240v180H0z"/><path fill="{S}" d="M0 146h240v34H0z"/><path fill="{I}" d="M40 92h160v66a8 8 0 0 1-8 8H48a8 8 0 0 1-8-8z"/><path fill="{W}" d="M40 92h160l-14-58H54z"/><path fill="{L}" d="M54 86h132l-10-44H64z"/>'
               f'<g fill="#e7a13d" stroke="{I}" stroke-width="3"><rect x="64" y="70" width="34" height="28" rx="12"/><rect x="92" y="62" width="36" height="30" rx="13"/><rect x="122" y="68" width="34" height="28" rx="12"/><rect x="150" y="74" width="28" height="24" rx="11"/></g><path fill="{F}" d="M100 116h40v18h-40z"/><path d="M58 104v52M182 104v52" stroke="{W}" stroke-width="6"/>',
    "plan": f'<path fill="{L}" d="M0 0h240v180H0z"/><path fill="{W}" d="M0 140h240v40H0z"/><rect x="58" y="22" width="112" height="140" rx="7" fill="{I}"/><rect x="66" y="34" width="96" height="120" fill="{P}"/><rect x="92" y="14" width="44" height="18" rx="5" fill="{F}"/>'
            f'<path d="m76 56 6 7 11-13M76 80l6 7 11-13M76 104l6 7 11-13M76 128l6 7 11-13" stroke="{W}" stroke-width="5" fill="none"/><path d="M102 58h48M102 82h40M102 106h48M102 130h34" stroke="{I}" stroke-width="5"/><g transform="rotate(14 186 118)"><rect x="160" y="84" width="52" height="68" rx="5" fill="{F}"/><circle cx="186" cy="112" r="13" fill="none" stroke="{P}" stroke-width="4"/><path d="M174 138h24" stroke="{P}" stroke-width="4"/></g>',
    "zavtra": BEACH + f'<circle cx="40" cy="36" r="17" fill="{F}"/><path d="M52 60v84M196 60v84" stroke="{I}" stroke-width="8"/><path fill="{F}" d="M52 80q72 74 144 0-10 60-72 60T52 80z"/><path d="M52 80q72 74 144 0" stroke="{I}" stroke-width="4" fill="none"/><circle cx="92" cy="98" r="13" fill="#d99a6c"/><path fill="{I}" d="M78 97q14-24 28-2z"/><path d="M150 40h20l-20 22h20M178 22h14l-14 16h14" stroke="{I}" stroke-width="4" fill="none"/>',
    "laptop": BEACH + PALM(38, 160) + f'<path fill="{P}" d="M84 154h108l14 16H70z"/><rect x="94" y="88" width="88" height="62" rx="5" fill="{I}"/><rect x="101" y="95" width="74" height="48" fill="{L}"/><path d="M112 108h36M112 119h50M112 130h26" stroke="{W}" stroke-width="5"/><circle cx="204" cy="40" r="18" fill="{F}"/><path d="M196 150c0-16 24-16 24 0v14h-24z" fill="{F}"/><path d="M212 136l8-22" stroke="{I}" stroke-width="4"/>',
    "rynok": f'<path fill="{S}" d="M0 0h240v180H0z"/><path fill="{I}" d="M20 40h200v10H20z"/><path fill="{F}" d="M20 50h29v26a14 14 0 0 1-29 0zM77 50h29v26a14 14 0 0 1-29 0zM134 50h29v26a14 14 0 0 1-29 0zM191 50h29v26a14 14 0 0 1-29 0z"/><path fill="{P}" d="M49 50h28v26a14 14 0 0 1-28 0zM106 50h28v26a14 14 0 0 1-28 0zM163 50h28v26a14 14 0 0 1-28 0z"/>'
             f'<path fill="{W}" d="M66 118h108q-4 48-54 48t-54-48z"/><path fill="#ffd27a" d="M74 118q12-20 28-8 10-16 26-4 16-10 24 4 10-2 14 8z"/><path d="M150 112 196 66M160 116l46-44" stroke="{I}" stroke-width="5"/><path d="M100 96q-6-8 0-16M120 92q-6-8 0-16M138 96q-6-8 0-16" stroke="{I}" stroke-width="4" fill="none"/>',
    "starosta": f'<path fill="{L}" d="M0 0h240v180H0z"/><path fill="{S}" d="M0 144h240v36H0z"/><rect x="22" y="50" width="196" height="94" rx="14" fill="{F}"/><path fill="{P}" d="M34 64h38v34H34zM78 64h38v34H78zM122 64h38v34h-38zM166 64h40v34h-40z"/><g fill="{I}"><circle cx="53" cy="86" r="10"/><circle cx="97" cy="86" r="10"/><circle cx="141" cy="86" r="10"/></g>'
                f'<circle cx="186" cy="83" r="10" fill="{I}"/><path d="M194 80l20-26" stroke="{I}" stroke-width="7"/><path fill="{W}" d="M22 112h196v12H22z"/><g fill="{I}"><circle cx="68" cy="146" r="17"/><circle cx="172" cy="146" r="17"/></g><g fill="{P}"><circle cx="68" cy="146" r="7"/><circle cx="172" cy="146" r="7"/></g>',
    "kadr": f'<path fill="{S}" d="M0 0h240v180H0z"/><circle cx="120" cy="96" r="42" fill="{F}"/><path fill="{W}" d="M0 104c20 0 20-7 40-7s20 7 40 7 20-7 40-7 20 7 40 7 20-7 40-7 20 7 40 7v76H0z"/><rect x="66" y="34" width="108" height="76" rx="9" fill="none" stroke="{I}" stroke-width="8"/><path d="M84 54h16M84 54v14M156 54h-16M156 54v14M84 92h16M84 92V78M156 92h-16M156 92V78" stroke="{P}" stroke-width="4" fill="none"/>'
            f'<path d="M120 114v26M120 138l-26 38M120 138l26 38" stroke="{I}" stroke-width="7"/><circle cx="188" cy="28" r="7" fill="{F}"/>',
}


def art(key, cls="art"):
    return f'<svg class="{cls}" viewBox="0 0 240 180" aria-hidden="true">{ART[key]}</svg>'


def share(base, key):
    url, text = quote(f"{base}/{SLUG}/{key}/", safe=""), quote(f"Мой тип в отпуске: {T['types'][key]['name']}. А ваш?", safe="")
    return (f'<p class="share"><span>Показать друзьям:</span><a href="https://wa.me/?text={text}%20{url}" rel="noopener">в WhatsApp</a>'
            f'<a href="https://t.me/share/url?url={url}&amp;text={text}" rel="noopener">в Telegram</a><a href="https://www.threads.com/intent/post?text={text}%20{url}" rel="noopener">в Threads</a>'
            f'<a href="/img/test/{key}.png" download>картинка для сторис</a></p>')


def test_body(esc):
    qs = json.dumps([{"q": q["q"], "a": q["a"]} for q in T["questions"]], ensure_ascii=False)
    js = """(function(){var Q=%s,K=%s,box=document.getElementById('quiz'),i=0,got=[],st=0;
function el(t,c,x){var n=document.createElement(t);if(c)n.className=c;if(x)n.textContent=x;return n}
function end(){var s={},last={};got.forEach(function(a,n){var w=Q[n].a[a][1];for(var k in w){s[k]=(s[k]||0)+w[k];last[k]=n}});
var best=K.filter(function(k){return s[k]}).sort(function(a,b){return s[b]-s[a]||last[b]-last[a]})[0];
try{sessionStorage.setItem('marco_type',best)}catch(e){}
if(window.MARCO_GO)MARCO_GO(best);else location.href='/%s/'+best+'/#moj'}
function show(){box.textContent='';var q=Q[i],bar=box.appendChild(el('div','bar'));bar.setAttribute('role','img');bar.setAttribute('aria-label','Вопрос '+(i+1)+' из '+Q.length);
Q.forEach(function(_,n){bar.appendChild(el('i',n<=i?'on':''))});
var h=box.appendChild(el('h2','',q.q));h.tabIndex=-1;
q.a.forEach(function(a,n){var b=box.appendChild(el('button','',a[0]));b.type='button';b.onclick=function(){if(!st&&window.ym&&window.MARCO_MID){st=1;ym(MARCO_MID,'reachGoal','quiz_start')}got[i]=n;i++;if(i<Q.length)show();else end()}});
if(i){var p=box.appendChild(el('button','undo','Назад'));p.type='button';p.onclick=function(){i--;show()}}
if(i)h.focus({preventScroll:true})}
show()})();""" % (qs, json.dumps(list(T["types"])), SLUG)
    names = "".join(f'<li><a href="/{SLUG}/{k}/">{art(k)}<span>{esc(t["name"])}</span></a></li>' for k, t in T["types"].items())
    return f"""<section class="board"><div class="in col-in"><h1>Кто вы в отпуске</h1><p class="lead">{esc(T['lead'])}</p>
<div id="quiz" class="quiz"><noscript>Для теста нужен JavaScript. Ниже можно посмотреть все восемь типов.</noscript></div></div></section>
<div class="in"><section class="types"><h2>Все восемь типов</h2><ul>{names}</ul></section></div>
<script data-keep>{js}</script>"""


def result_body(key, esc, tg, web, base):
    t = T["types"][key]
    code = f"pop_m{t['month']}_{t['place']}_j-test-{key}"
    signs = "".join(f"<li>{esc(s)}</li>" for s in t["signs"])
    return f"""<section class="board"><div class="in type">
<div class="pic">{art(key, 'art big')}</div>
<div><p class="kick">Тип в отпуске</p><h1>{esc(t['name'])}</h1><ul class="signs">{signs}</ul></div>
</div></section>
<div class="in"><div class="col post">
<h2>Чего нельзя</h2><p>{esc(t['never'])}</p>
<h2>Рецепт</h2><p>{esc(t['rx'])}</p>
<p><a class="btn" href="{tg(code)}" rel="noopener">Открыть этот курорт в подборщике</a> <a class="side" href="{web(code)}" rel="noopener">Без Telegram, в браузере</a></p>
{share(base, key)}
<p><a href="/{SLUG}/">Пройти тест</a>, если это результат друга, а не ваш.</p>
</div></div>
<script data-keep>if(location.hash==='#moj'&&window.ym&&window.MARCO_MID)ym(MARCO_MID,'reachGoal','quiz_done')</script>"""
