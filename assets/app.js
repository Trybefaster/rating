/* Публичность v3: поиск, меню, фильтр людей. Без библиотек. Страницы читаются и без этого файла. */
(function () {
  'use strict';
  var TYPES = { c: 'компания', p: 'человек', s: 'отрасль' };
  var data = null, loading = null;
  function norm(s) { return String(s || '').toLowerCase().replace(/ё/g, 'е').replace(/[«»"'().,/\-–]/g, ' ').replace(/\s+/g, ' ').trim(); }
  /* «Звуковой скелет» слова: латиница и кириллица сводятся к одному виду, чтобы «Халык» находил Halyk, «Фридом» - Freedom */
  var CYR = { 'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ж': 'j', 'з': 'z', 'и': 'i', 'й': 'i', 'к': 'k', 'л': 'l', 'м': 'm', 'н': 'n', 'о': 'o', 'п': 'p', 'р': 'r', 'с': 's', 'т': 't', 'у': 'u', 'ф': 'f', 'х': 'h', 'ц': 'ts', 'ч': 'ch', 'ш': 'sh', 'щ': 'sh', 'ъ': '', 'ы': 'i', 'ь': '', 'э': 'e', 'ю': 'yu', 'я': 'ya', 'қ': 'k', 'ғ': 'g', 'ү': 'u', 'ұ': 'u', 'ө': 'o', 'ә': 'a', 'і': 'i', 'ң': 'n', 'һ': 'h' };
  function skel(w) {
    return w.replace(/[а-яәіңғүұқөһ]/g, function (c) { return CYR[c] || ''; })
      .replace(/zh/g, 'j').replace(/kh/g, 'h').replace(/ee|ea/g, 'i').replace(/oo|ou/g, 'u').replace(/ph/g, 'f').replace(/w/g, 'v').replace(/q/g, 'k').replace(/x/g, 'ks')
      .replace(/c(?=[eiy])/g, 's').replace(/c/g, 'k').replace(/ay|ey|ai/g, 'ei').replace(/y/g, 'i').replace(/([a-z])\1+/g, '$1').replace(/[^a-z0-9]/g, '');
  }
  function load() {
    if (data) return Promise.resolve(data);
    if (!loading) {
      loading = fetch('/assets/search.json').then(function (r) { return r.json(); }).then(function (j) {
        j.forEach(function (x) { x.k = norm(x.n + ' ' + (x.a || '')); x.kd = norm(x.d || ''); x.w = x.k.split(' '); x.ws = x.w.map(skel); x.nw = norm(x.n).split(' ').length; });
        data = j; return j;
      }).catch(function () { loading = null; return []; });
    }
    return loading;
  }
  /* Поиск по словам: каждое слово запроса ищем в начале любого слова названия.
     У людей фамилия важнее имени: «Ким» найдет сначала Вячеслава Кима, а не того, у кого имя на «Ким».
     Порядок: точное слово, начало слова, то же слово в другой раскладке («Халык» = Halyk), часть слова, описание;
     при равенстве ближе совпадение по длине, затем место в рейтинге. */
  function find(q) {
    var toks = norm(q).split(' ').filter(Boolean);
    if (!toks.length || !data) return [];
    var res = [];
    data.forEach(function (x, i) {
      var total = 0, cov = 0, wl = 0;
      for (var j = 0; j < toks.length; j++) {
        var t = toks[j], ts = skel(t), best = -1, bl = 0;
        for (var w = 0; w < x.w.length; w++) {
          var word = x.w[w], s = -1;
          if (word === t) s = 0;
          else if (word.indexOf(t) === 0) s = (x.t === 'p' && w === 0 && x.nw > 1) ? 2 : 1;
          else if (t.length > 2 && x.ws[w] && x.ws[w].indexOf(ts) === 0 && ts.length > 2) s = 3;
          else if (t.length > 2 && word.indexOf(t) > 0) s = 4;
          if (s >= 0 && (best < 0 || s < best || (s === best && word.length < bl))) { best = s; bl = word.length; }
        }
        if (best < 0) {
          if (t.length > 2 && x.kd.indexOf(t) >= 0) { best = 6; bl = x.kd.length; } else return;
        }
        total += best; cov += t.length; wl += bl;
      }
      res.push([total, wl ? -(cov / wl) : 0, x.t === 's' ? 0 : 1, i, x]);
    });
    res.sort(function (a, b) { return a[0] - b[0] || a[1] - b[1] || a[2] - b[2] || a[3] - b[3]; });
    return res.slice(0, 8).map(function (r) { return r[4]; });
  }
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  function setup(box) {
    var inp = box.querySelector('input'), list = box.querySelector('[role=listbox]'), btn = box.parentNode.querySelector('[data-search-go]');
    var hits = [], act = -1;
    function close() { list.hidden = true; inp.setAttribute('aria-expanded', 'false'); inp.removeAttribute('aria-activedescendant'); act = -1; }
    function mark() {
      [].forEach.call(list.children, function (li, i) { li.setAttribute('aria-selected', i === act ? 'true' : 'false'); });
      if (act >= 0 && list.children[act]) { inp.setAttribute('aria-activedescendant', list.children[act].id); list.children[act].scrollIntoView({ block: 'nearest' }); }
      else inp.removeAttribute('aria-activedescendant');
    }
    function render() {
      var q = inp.value;
      if (!norm(q)) { hits = []; close(); return; }
      hits = find(q); act = -1;
      list.innerHTML = hits.length ? hits.map(function (x, i) {
        return '<li role="option" id="' + list.id + '-' + i + '" aria-selected="false" data-i="' + i + '"><span class="sn"><b>' + esc(x.n) + '</b><small>' + esc(x.d || '') + '</small></span><span class="st">' + TYPES[x.t] + '</span></li>';
      }).join('') : '<li class="se" role="option" aria-disabled="true">Ничего не нашли. Попробуйте название компании или фамилию.</li>';
      list.hidden = false; inp.setAttribute('aria-expanded', 'true');
    }
    function go(i) { var x = hits[i < 0 ? 0 : i]; if (x) location.href = x.u; }
    inp.addEventListener('focus', function () { load().then(function () { if (inp.value) render(); }); });
    inp.addEventListener('input', function () { load().then(render); });
    inp.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        if (list.hidden) { load().then(render); return; }
        if (!hits.length) return;
        e.preventDefault();
        act = e.key === 'ArrowDown' ? (act + 1) % hits.length : (act <= 0 ? hits.length - 1 : act - 1);
        mark();
      } else if (e.key === 'Enter') {
        e.preventDefault();
        load().then(function () { if (!hits.length) { hits = find(inp.value); } go(act); });
      } else if (e.key === 'Escape') { if (!list.hidden) { e.preventDefault(); close(); } }
    });
    list.addEventListener('mousedown', function (e) { e.preventDefault(); });
    list.addEventListener('click', function (e) { var li = e.target.closest('li[data-i]'); if (li) go(+li.getAttribute('data-i')); });
    inp.addEventListener('blur', function () { setTimeout(close, 120); });
    if (btn) btn.addEventListener('click', function () { load().then(function () { hits = find(inp.value); if (hits.length) go(0); else { inp.focus(); render(); } }); });
  }
  [].forEach.call(document.querySelectorAll('[data-search]'), setup);

  /* форма запроса на удаление: поля из адреса страницы, проверка и письмо на почту агентства */
  var rf = document.querySelector('form[data-removal]');
  if (rf) {
    var qs = {};
    location.search.replace(/^\?/, '').split('&').forEach(function (kv) { if (!kv) return; var i = kv.indexOf('='); try { qs[decodeURIComponent(kv.slice(0, i))] = decodeURIComponent(kv.slice(i + 1).replace(/\+/g, ' ')); } catch (x) {} });
    var F = rf.elements;
    if (qs.n) F.who.value = qs.n;
    if (qs.u) F.page.value = qs.u;
    if (qs.t === 'p') { [].forEach.call(rf.querySelectorAll('input[name=kind]'), function (r) { r.checked = r.value === 'p'; }); }
    rf.addEventListener('submit', function (e) {
      e.preventDefault();
      var bad = null;
      [].forEach.call(rf.querySelectorAll('[required]'), function (el) {
        var ok = el.type === 'checkbox' ? el.checked : el.checkValidity() && String(el.value).trim() !== '';
        if (el.type !== 'checkbox') el.setAttribute('aria-invalid', ok ? 'false' : 'true');
        if (!ok && !bad) bad = el;
      });
      var err = rf.querySelector('[data-err]');
      if (bad) { err.hidden = false; bad.focus(); return; }
      err.hidden = true;
      var kind = rf.querySelector('input[name=kind]:checked').value === 'p' ? 'человека' : 'компании';
      var subj = 'Запрос на удаление из рейтинга публичности: ' + F.who.value.trim();
      var body = ['Здравствуйте! Прошу удалить из рейтинга страницу ' + kind + '.', '',
        'Кого удалить: ' + F.who.value.trim(), 'Страница: ' + (F.page.value.trim() || 'не указана'),
        'Заявитель: ' + F.name.value.trim() + ', ' + F.role.value.trim(), 'Почта: ' + F.mail.value.trim(), 'Телефон: ' + (F.tel.value.trim() || 'не указан'), '',
        'Основание: ' + F.why.value.trim(), '', 'Подтверждаю, что представляю эту компанию или являюсь этим человеком.'].join('\n');
      try { ym(114856140, 'reachGoal', 'removal_request'); } catch (x) {}
      location.href = 'mailto:' + rf.getAttribute('action').replace(/^mailto:/, '') + '?subject=' + encodeURIComponent(subj) + '&body=' + encodeURIComponent(body);
      rf.querySelector('[data-sent]').hidden = false;
    });
  }

  /* выпадающие панели: закрыть по клику мимо и по Escape */
  var dds = document.querySelectorAll('details.dd, details.mnav');
  document.addEventListener('click', function (e) {
    [].forEach.call(dds, function (d) { if (d.open && !d.contains(e.target)) d.open = false; });
  });
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape') return;
    [].forEach.call(dds, function (d) { if (d.open) { d.open = false; var s = d.querySelector('summary'); if (s) s.focus(); } });
  });

  /* якорь внутри свернутого блока: раскрыть */
  function openHash() {
    var id = decodeURIComponent(location.hash.slice(1)); if (!id) return;
    var el = document.getElementById(id); if (!el) return;
    var d = el.closest('details'); if (d && !d.open) { d.open = true; el.scrollIntoView(); }
  }
  window.addEventListener('hashchange', openHash); openHash();

  /* фильтр людей по отрасли */
  var fl = document.querySelector('[data-filter]');
  if (fl) {
    fl.hidden = false;
    fl.addEventListener('click', function (e) {
      var b = e.target.closest('button[data-sec]'); if (!b) return;
      var sec = b.getAttribute('data-sec');
      [].forEach.call(fl.querySelectorAll('button'), function (x) { x.setAttribute('aria-pressed', x === b ? 'true' : 'false'); });
      [].forEach.call(document.querySelectorAll('tr[data-sec]'), function (tr) { tr.hidden = !!sec && (' ' + tr.getAttribute('data-sec') + ' ').indexOf(' ' + sec + ' ') < 0; });
      [].forEach.call(document.querySelectorAll('[data-count]'), function (c) {
        var n = c.closest('section').querySelectorAll('tbody tr:not([hidden])').length; c.textContent = n;
        c.closest('section').hidden = !n;
      });
    });
  }

  /* поделиться */
  [].forEach.call(document.querySelectorAll('[data-share]'), function (b) {
    b.hidden = false;
    b.addEventListener('click', function () {
      var url = location.href.split('#')[0], t = document.title;
      if (navigator.share) { navigator.share({ title: t, url: url }).catch(function () {}); return; }
      var done = function () { var o = b.textContent; b.textContent = 'Ссылка скопирована'; setTimeout(function () { b.textContent = o; }, 1800); };
      if (navigator.clipboard) navigator.clipboard.writeText(url).then(done, function () {});
    });
  });
})();

// логотипы и фото, которые компании загрузили в личном кабинете и модератор одобрил; работает, когда у <html> есть data-lk
(function(){var lk=document.documentElement.getAttribute('data-lk');if(!lk||!window.fetch)return;
var els=document.querySelectorAll('.mono[data-e]');if(!els.length)return;
fetch(lk+'/api/public/media.json',{credentials:'omit'}).then(function(r){return r.ok?r.json():{};}).then(function(m){
els.forEach(function(el){var e=m[el.getAttribute('data-e')];if(!e)return;
var x=el.classList.contains('mono-c')?(e.logo||e.photo):(e.photo||e.logo);
if(!x||!/^https:\/\//.test(x.url||''))return;
var im=new Image();im.alt='';im.decoding='async';
im.onload=function(){el.textContent='';el.appendChild(im);el.classList.add('mono-i');el.title='Источник: '+(x.source||'загружено компанией');
if(el.closest('.ctitle')){var n=document.querySelector('.srcn p');if(n){var s=n.querySelector('.srcn-i');if(!s){s=document.createElement('span');s.className='srcn-i';n.appendChild(s);}
s.textContent=(el.classList.contains('mono-c')?'Логотип':'Фото')+': загружено компанией в личном кабинете';}}};
im.src=x.url;});}).catch(function(){});})();

// карта отрасли: при наведении, фокусе или касании круг подсвечивается и рядом видно, что это за компания
document.querySelectorAll('.bub-w').forEach(function(w){
var p=w.querySelector('.bub-p'),t=w.querySelector('.bub-tt');if(!p||!t)return;var cur=null;
function show(b){if(cur&&cur!==b)cur.classList.remove('on');cur=b;b.classList.add('on');p.classList.add('dim');
t.textContent='';var n=document.createElement('b');n.textContent=b.getAttribute('data-n')||'';var i=document.createElement('span');i.textContent=b.getAttribute('data-i')||'';t.appendChild(n);t.appendChild(i);t.hidden=false;
var wr=w.getBoundingClientRect(),br=b.getBoundingClientRect(),cx=br.left+br.width/2-wr.left,top=br.top-wr.top,bot=br.bottom-wr.top,tw=t.offsetWidth,th=t.offsetHeight;
t.style.left=Math.max(4,Math.min(wr.width-tw-4,cx-tw/2))+'px';t.style.top=(top-th-10<0?bot+10:top-th-10)+'px';}
function hide(){if(cur)cur.classList.remove('on');cur=null;p.classList.remove('dim');t.hidden=true;}
p.querySelectorAll('a.b').forEach(function(b){
b.addEventListener('mouseenter',function(){show(b);});b.addEventListener('mouseleave',hide);
b.addEventListener('focus',function(){show(b);});b.addEventListener('blur',function(){if(cur===b)hide();});
b.addEventListener('pointerdown',function(e){b._t=e.pointerType!=='mouse';b._was=cur===b;});
b.addEventListener('click',function(e){if(b._t&&!b._was){e.preventDefault();show(b);}b._t=false;});});
document.addEventListener('click',function(e){if(cur&&!p.contains(e.target))hide();});
window.addEventListener('scroll',function(){if(cur&&document.activeElement!==cur)hide();},{passive:true});});
