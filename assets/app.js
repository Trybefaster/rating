/* Публичность v3: поиск, меню, фильтр людей. Без библиотек. Страницы читаются и без этого файла. */
(function () {
  'use strict';
  var TYPES = { c: 'компания', p: 'человек', s: 'отрасль' };
  var data = null, loading = null;
  function norm(s) { return String(s || '').toLowerCase().replace(/ё/g, 'е').replace(/[«»"'().,/]/g, ' ').replace(/\s+/g, ' ').trim(); }
  function load() {
    if (data) return Promise.resolve(data);
    if (!loading) {
      loading = fetch('/assets/search.json').then(function (r) { return r.json(); }).then(function (j) {
        j.forEach(function (x) { x.k = norm(x.n + ' ' + (x.a || '')); x.kd = norm(x.d || ''); });
        data = j; return j;
      }).catch(function () { loading = null; return []; });
    }
    return loading;
  }
  function find(q) {
    q = norm(q);
    if (!q || !data) return [];
    var res = [];
    data.forEach(function (x, i) {
      var p = x.k.indexOf(q), sc = -1;
      if (p === 0) sc = 0;
      else if (p > 0 && x.k.charAt(p - 1) === ' ') sc = 1;
      else if (p > 0) sc = 2;
      else if (x.kd.indexOf(q) >= 0 && q.length > 2) sc = 3;
      if (sc >= 0) res.push([sc, x.t === 's' ? 0 : 1, i, x]);
    });
    res.sort(function (a, b) { return a[0] - b[0] || a[1] - b[1] || a[2] - b[2]; });
    return res.slice(0, 8).map(function (r) { return r[3]; });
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
