// Экраны развилки и подборщика. Логика и данные: popular.js и data-popular.js.
(function () {
  var S = window.MarcoShell, M = window.MarcoPick, D = M.data, el = S.el, app = S.app, V = S.views;
  var KEY = 'marco_pick_1', STEPS = ['when', 'where', 'who', 'wish'];
  var c = M.blank(), contact = { name: S.form.name, phone: '' }, error = '', from = 'fork';
  var now = new Date(), thisMonth = now.getMonth();
  var nextMonth = now.getDate() > 14 ? (thisMonth + 1) % 12 : thisMonth;

  try { var old = JSON.parse(localStorage.getItem(KEY) || 'null'); if (old && old.wish && old.kids) for (var k in c) if (k in old && k !== 'src') c[k] = old[k]; } catch (e) {}
  function save() { try { localStorage.setItem(KEY, JSON.stringify(c)); } catch (e) {} }

  var sid = Math.random().toString(36).slice(2, 10);
  function track(name) {
    if (!window.MARCO_EVENTS) return;
    try { navigator.sendBeacon(window.MARCO_EVENTS, JSON.stringify({ e: name, s: sid, src: c.src, tg: S.inTg ? 1 : 0 })); } catch (e) {}
  }

  // ---------- кирпичики ----------
  function add(parent, node) { parent.appendChild(node); return node; }
  function back(text) {
    if (S.inTg) return;
    var b = add(app, el('button', 'back', '‹ ' + text)); b.type = 'button'; b.onclick = S.goBack;
  }
  function group(title, hint) {
    var g = add(app, el('section', 'pick')), id = 'g' + app.childNodes.length;
    var h = add(g, el('h2', '', title)); h.id = id;
    if (hint) add(g, el('p', 'sub', hint));
    var box = add(g, el('div', 'opts')); box.setAttribute('role', 'group'); box.setAttribute('aria-labelledby', id);
    return box;
  }
  function opt(box, text, on, handler) {
    var b = add(box, el('button', 'opt', text)); b.type = 'button'; b.setAttribute('aria-pressed', String(!!on));
    b.onclick = function () { S.haptic(); handler(b); save(); };
    return b;
  }
  function single(box, list, get, set) {
    var all = list.map(function (x) {
      return opt(box, x[1], get() === x[0], function () { set(x[0]); all.forEach(function (b, i) { b.setAttribute('aria-pressed', String(list[i][0] === get())); }); });
    });
  }
  function steps(name, title, lead) {
    back(name === 'when' ? 'К выбору' : 'Назад');
    var i = STEPS.indexOf(name), bar = add(app, el('div', 'steps')); bar.setAttribute('role', 'img'); bar.setAttribute('aria-label', 'Шаг ' + (i + 1) + ' из ' + STEPS.length);
    STEPS.forEach(function (_, n) { add(bar, el('i', n <= i ? 'on' : '')); });
    add(app, el('h1', '', title));
    if (lead) add(app, el('p', 'lead', lead));
  }
  function svg(cls, html) { var d = el('div', cls); d.setAttribute('aria-hidden', 'true'); d.innerHTML = html; return d; }
  function wave(p) {
    var w = svg('wave', '<svg viewBox="0 0 1200 100" preserveAspectRatio="none"><path d="' + M.wavePath(p.m) + '"/></svg>');
    if (c.month != null) { var f = add(w, el('i')); f.style.left = (c.month + .5) / 12 * 100 + '%'; f.style.bottom = [8, 50, 94][p.m[c.month]] + '%'; }
    return w;
  }
  function state(p) {
    if (c.month == null) return 'Лучшее время: ' + M.bestMonths(p);
    var v = p.m[c.month];
    return v === 2 ? 'Сезон' : (v === 1 ? 'С оговоркой: ' : 'Не за морем: ') + p.why[c.month];
  }
  function flow(prev, main, next) {
    return function (busy) { main(busy); if (next) S.setMain(next[0], next[1]); S.setBack(true); };
  }

  // ---------- развилка ----------
  var SEA = '<svg viewBox="0 0 340 132" preserveAspectRatio="xMidYMid slice"><path fill="#c5efea" d="M0 0h340v132H0z"/><circle cx="262" cy="44" r="21" fill="#e23f17"/><path fill="#5cc9c4" d="M0 72c28 0 28-12 57-12s28 12 57 12 28-12 56-12 29 12 57 12 28-12 57-12 28 12 56 12v60H0z"/><path fill="#009b9b" d="M0 92c28 0 28-13 57-13s28 13 57 13 28-13 56-13 29 13 57 13 28-13 57-13 28 13 56 13v40H0z"/><path fill="#ffe3b0" d="M0 132c30-24 92-26 150 0z"/><path stroke="#052f38" stroke-width="3" d="M66 122 78 62"/><path fill="#fff" d="M38 70a42 34 11 0 1 82 17z"/><path fill="#e23f17" d="M57 74a24 32 11 0 1 21-26 24 32 11 0 1 22 35z"/></svg>';
  var WILD = '<svg viewBox="0 0 340 132" preserveAspectRatio="xMidYMid slice"><path fill="#ffd9a0" d="M0 0h340v132H0z"/><circle cx="96" cy="50" r="24" fill="#e23f17"/><path fill="#2f8f7d" d="M0 104c26-16 44-20 66-18 14-26 28-34 40-34 14 0 22 20 34 36 24-6 44 0 62 8 10-46 22-68 38-68 18 0 26 34 38 66 24-10 44-6 62 4v34H0z"/><path fill="#0b5d52" d="M0 118c40-14 78-14 116-6s74 6 112-2 78-8 112 4v18H0z"/><path stroke="#052f38" stroke-width="1.5" d="M112 54 238 30"/><path fill="#052f38" d="M168 44h14v9h-14z"/><path fill="#063b36" d="M300 132c-8-30 4-52 26-64-6 18-4 26 14 22v42zM0 132V84c18 0 26 10 24 26 12-6 24-2 30 8-10 2-14 8-14 14z"/></svg>';

  V.fork = function () {
    add(app, el('h1', '', 'Какой отпуск ищете?'));
    add(app, el('p', 'lead', 'Marco Travel, вылет из Алматы.'));
    [[SEA, 'Популярные направления', 'Вьетнам, Таиланд, Турция, Египет, ОАЭ, Мальдивы, Хайнань. Подберём по сезону, бюджету и тому, что важно именно вам.', function () { track('pop'); start(); }],
     [WILD, 'Экзотические туры', 'Закрытые группы до 15 человек: Бразилия на карнавал, Япония в сакуру, Танзания, Перу, Антарктида.', function () { track('exo'); S.go('list'); }]
    ].forEach(function (g) {
      var b = add(app, el('button', 'gate')); b.type = 'button';
      add(b, svg('scene', g[0])); add(b, el('span', 'name', g[1])); add(b, el('span', 'sub', g[2]));
      b.onclick = function () { S.haptic(); g[3](); };
    });
    var q = add(app, el('button', 'gate line2')); q.type = 'button';
    add(q, el('span', 'name', 'Вам уже прислали подборку?')); add(q, el('span', 'sub', 'Проверим варианты от любого агентства: ночной вылет, трасса до пляжа, закрытые горки. Бесплатно.'));
    q.onclick = function () { S.haptic(); track('check'); S.go('check'); };
    var best = D.places.filter(function (p) { return p.m[nextMonth] === 2; });
    if (best.length) {
      var box = group(M.cap(D.monthsIn[nextMonth]) + ' сезон');
      best.forEach(function (p) {
        var b = add(box, el('button', 'opt', p.flag + ' ' + p.name)); b.type = 'button';
        b.onclick = function () { S.haptic(); c = M.blank(); c.month = nextMonth; c.places = [p.id]; save(); track('season'); from = 'fork'; S.go('when'); };
      });
    }
    S.setMain(''); S.setBack(false);
  };
  V.fork.back = function () {};
  function start() { from = 'fork'; S.go('when'); }

  // ---------- шаг 1: когда ----------
  var HOLIDAY = {
    0: 'С 1 по 10 января 2027: три дня отпуска дают 10 дней отдыха.', 2: 'С 13 по 24 марта 2027: четыре дня отпуска дают 12 дней отдыха.',
    4: 'С 1 по 10 мая 2027: три дня отпуска дают 10 дней отдыха.', 6: 'С 3 по 11 июля 2027: четыре дня отпуска дают 9 дней отдыха.',
    9: 'С 23 по 31 октября 2027: четыре дня отпуска дают 9 дней отдыха.', 11: 'С 11 по 19 декабря 2027: четыре дня отпуска дают 9 дней отдыха.'
  };
  V.when = flow('fork', function () {
    steps('when', 'Когда летите?');
    var box = group('Месяц'), list = [], i;
    for (i = 0; i < 12; i++) list.push([(nextMonth + i) % 12, D.monthsShort[(nextMonth + i) % 12]]);
    list.push([null, 'пока не знаю']);
    single(box, list, function () { return c.month; }, function (v) { c.month = v; tell(); });
    box.classList.add('months');
    var tip = add(box.parentNode, el('p', 'tip')); tip.setAttribute('aria-live', 'polite');
    function tell() {
      if (c.month == null) { tip.textContent = ''; return; }
      var best = D.places.filter(function (p) { return p.m[c.month] === 2; }).map(function (p) { return p.name; });
      tip.textContent = (best.length ? 'Сезон: ' + best.join(', ') + '. ' : 'Сезона у моря почти нигде нет. ') + (now.getFullYear() <= 2027 && HOLIDAY[c.month] || '');
    }
    tell();
    single(group('Сколько ночей'), D.nights, function () { return c.nights; }, function (v) { c.nights = v; });
    var g = add(app, el('section', 'pick')), l = add(g, el('label', 'line')); add(l, el('span', '', 'Точные даты, если знаете'));
    var inp = add(l, el('input')); inp.type = 'text'; inp.name = 'dates'; inp.maxLength = 60; inp.placeholder = 'например, с 13 по 24 марта'; inp.value = c.dates;
    inp.oninput = function () { c.dates = inp.value.trim(); save(); };
  }, ['Дальше', function () { S.haptic(); track('when'); S.go('where'); }]);
  V.when.back = function () { S.go('fork'); };

  // ---------- шаг 2: куда ----------
  V.where = flow('when', function () {
    steps('where', 'Куда хочется?', 'Отметьте до трёх направлений или доверьтесь нам.');
    var list = add(app, el('div', 'list places')), rows = [];
    function draw() { rows.forEach(function (r) { r.b.setAttribute('aria-pressed', String(r.id ? c.places.indexOf(r.id) >= 0 : !c.places.length)); }); }
    function row(id, flag, name, sub, cls) {
      var b = add(list, el('button', 'row' + (cls ? ' ' + cls : ''))); b.type = 'button';
      add(b, el('span', 'flag', flag)); var t = add(b, el('span', 'body')); add(t, el('span', 'name', name)); add(t, el('span', 'sub', sub)); add(b, el('span', 'tick'));
      b.onclick = function () {
        S.haptic();
        if (!id) c.places = [];
        else if (c.places.indexOf(id) >= 0) c.places.splice(c.places.indexOf(id), 1);
        else { if (c.places.length >= M.MAX_PLACES) c.places.shift(); c.places.push(id); }
        draw(); save();
      };
      rows.push({ id: id, b: b });
    }
    row('', '🧭', 'Помогите выбрать', c.month == null ? 'Сравним все девять по вашим ответам' : 'Покажем, где ' + D.monthsIn[c.month] + ' лучше всего', '');
    D.places.slice().sort(function (a, b) { return c.month == null ? 0 : b.m[c.month] - a.m[c.month] || a.hours - b.hours; }).forEach(function (p) {
      row(p.id, p.flag, p.name, state(p) + (c.month != null && p.m[c.month] === 2 ? ', лететь ' + p.flight : ''), c.month != null && p.m[c.month] === 0 ? 'off' : '');
    });
    draw();
  }, ['Дальше', function () { S.haptic(); track('where'); S.go('who'); }]);
  V.where.back = function () { S.go('when'); };

  // ---------- шаг 3: кто и бюджет ----------
  V.who = flow('where', function () {
    steps('who', 'Кто летит и какой бюджет?');
    var list = add(app, el('div', 'list')), ages;
    function stepper(name, get, set, min, max) {
      var r = add(list, el('div', 'count')), less, val, more; add(r, el('span', 'name', name));
      less = add(r, el('button', '', '−')); val = add(r, el('b')); more = add(r, el('button', '', '+'));
      less.type = more.type = 'button'; less.setAttribute('aria-label', name + ': меньше'); more.setAttribute('aria-label', name + ': больше'); val.setAttribute('aria-live', 'polite');
      function draw() { val.textContent = get(); less.disabled = get() <= min; more.disabled = get() >= max; }
      less.onclick = function () { S.haptic(); set(get() - 1); draw(); save(); }; more.onclick = function () { S.haptic(); set(get() + 1); draw(); save(); };
      draw();
    }
    stepper('Взрослые', function () { return c.adults; }, function (v) { c.adults = v; }, 1, 9);
    stepper('Дети до 18', function () { return c.kids.length; }, function (v) { while (c.kids.length > v) c.kids.pop(); while (c.kids.length < v) c.kids.push(''); drawAges(); }, 0, 6);
    ages = add(list, el('div', 'ages'));
    function drawAges() {
      ages.textContent = ''; ages.hidden = !c.kids.length;
      c.kids.forEach(function (a, i) {
        var l = add(ages, el('label')); add(l, el('span', '', c.kids.length > 1 ? 'Возраст ' + (i + 1) + '-го' : 'Возраст')); var s = add(l, el('select')), n;
        [['', 'не указан'], ['0', 'до года']].concat(Array.from({ length: 17 }, function (_, n) { return [String(n + 1), String(n + 1)]; })).forEach(function (o) { n = add(s, el('option', '', o[1])); n.value = o[0]; });
        s.value = a; s.onchange = function () { c.kids[i] = s.value; save(); };
      });
    }
    drawAges();
    single(group('Бюджет на всех, ₸', 'С перелётом и отелем'), D.budgets, function () { return c.budget; }, function (v) { c.budget = v; });
    single(group('Отель'), D.stars, function () { return c.stars; }, function (v) { c.stars = v; });
    single(group('Питание'), D.meals, function () { return c.meal; }, function (v) { c.meal = v; });
    var f = group('Опыт'); opt(f, 'Летим за границу впервые', c.first, function (b) { c.first = !c.first; b.setAttribute('aria-pressed', String(c.first)); });
  }, ['Дальше', function () { S.haptic(); track('who'); S.go('wish'); }]);
  V.who.back = function () { S.go('where'); };

  // ---------- шаг 4: что важно ----------
  V.wish = flow('who', function () {
    if (c.kids.length) c.wish = c.wish.filter(function (w) { return !M.filterById(w).noKids; });
    else c.wish = c.wish.filter(function (w) { return !D.filters[2].items.some(function (f) { return f.id === w; }); });
    steps('wish', 'Что для вас важнее всего?', 'Выберите до пяти. Этого нет в поисковиках туров, поэтому по каждому пункту мы читаем свежие отзывы об отеле.');
    var left = add(app, el('p', 'tip')); left.setAttribute('aria-live', 'polite');
    function draw() { left.textContent = c.wish.length ? 'Выбрано ' + c.wish.length + ' из ' + M.MAX_WISH : 'Пока ничего не выбрано'; }
    D.filters.forEach(function (g) {
      if (g.kids && !c.kids.length) return;
      var box = group(g.group);
      g.items.forEach(function (f) {
        if (f.noKids && c.kids.length) return;
        opt(box, f.name, c.wish.indexOf(f.id) >= 0, function (b) {
          var i = c.wish.indexOf(f.id);
          if (i >= 0) c.wish.splice(i, 1);
          else if (c.wish.length < M.MAX_WISH) c.wish.push(f.id);
          else { left.textContent = 'Уже пять. Снимите что-то менее важное.'; left.scrollIntoView({ block: 'center', behavior: 'smooth' }); return; }
          b.setAttribute('aria-pressed', String(c.wish.indexOf(f.id) >= 0)); draw();
        });
      });
    });
    draw();
  }, ['Показать направления', function () { S.haptic(); track('wish'); S.go('result'); }]);
  V.wish.back = function () { S.go('who'); };

  // ---------- результат ----------
  function facts(card, rows) {
    var dl = add(card, el('dl'));
    rows.forEach(function (r) { if (r[1]) { add(dl, el('dt', '', r[0])); add(dl, el('dd', '', r[1])); } });
  }
  function card(r) {
    var p = r.place, a = add(app, el('article', 'place'));
    add(a, el('h2', '', p.flag + ' ' + p.name)); add(a, el('p', 'state s' + (r.level == null ? 'x' : r.level), state(p)));
    var w = add(a, wave(p)), ms = add(a, el('div', 'axis')); ms.setAttribute('aria-hidden', 'true');
    D.monthsShort.forEach(function (m, i) { add(ms, el('span', i === c.month ? 'on' : '', m.charAt(0))); });
    if (r.plus.length || p.plus) { var u = add(a, el('ul', 'yes')); r.plus.filter(function (t) { return t.indexOf('Сезон:') !== 0; }).concat(p.plus).slice(0, 4).forEach(function (t) { add(u, el('li', '', t)); }); }
    var bad = r.minus.filter(function (t) { return t.indexOf('с оговоркой:') < 0; }).concat(p.minus).slice(0, 4), n = add(a, el('ul', 'no')); bad.forEach(function (t) { add(n, el('li', '', t)); });
    facts(a, [['В пути', p.flight], ['Виза', p.visa], ['Море', p.sea], ['Ориентир цены', p.price || 'средняя заявка из Алматы за год: ' + M.money(p.avg)]]);
    return w;
  }
  // Пока туроператоры не подключены, на месте живых туров стоит честная заглушка. Появятся туры - она исчезнет сама.
  function stub(d, shown) {
    var box = el('section', 'live soon'), S_ = window.MARCO_SAMPLES || { tours: [] };
    add(box, el('h2', '', 'Туры на ваши даты'));
    add(box, el('p', '', d.failed ? 'Цены сейчас не загрузились. Нажмите «Получить подборку», и менеджер пришлёт варианты на ваши даты.'
      : d.source ? 'Готовых туров на эти даты сейчас нет. Нажмите «Получить подборку»: менеджер проверит соседние дни и пришлёт варианты.'
        : 'Скоро здесь будут туры с ценами прямо от туроператоров, мы их подключаем. А пока цены на ваши даты проверяет менеджер: нажмите «Получить подборку», и он пришлёт 3-5 вариантов.'));
    var list = d.source ? [] : M.samplesFor(c, shown.map(function (r) { return r.place.id; }), S_.tours);
    if (list.length) add(box, el('p', 'was', 'Для ориентира: за сколько похожие туры предлагали агентства Алматы ' + S_.when));
    list.forEach(function (t) {
      var a = add(box, el('article', 'tour old')); add(a, el('b', '', t.hotel + ' ' + t.stars + '★')); add(a, el('span', 'price', t.price.toLocaleString('ru-RU') + ' ₸'));
      add(a, el('span', 'sub', [M.place(t.place).name, t.date, t.meal, t.party].filter(Boolean).join(', ')));
    });
    app.insertBefore(box, app.querySelector('.place'));
  }
  function tours(d, shown) {
    if (!d.tours.length) return stub(d, shown);
    var box = el('section', 'live'); add(box, el('h2', '', 'Туры на ваши даты'));
    d.tours.forEach(function (t) {
      var a = add(box, el('article', 'tour')); add(a, el('b', '', t.hotel + (t.stars ? ' ' + t.stars + '★' : ''))); add(a, el('span', 'price', Number(t.price).toLocaleString('ru-RU') + ' ' + (t.currency || '₸')));
      add(a, el('span', 'sub', [t.date, t.nights ? t.nights + ' ноч.' : '', t.meal, t.operator].filter(Boolean).join(', ')));
    });
    if (d.updated) add(box, el('p', 'hint', 'Цены обновлены ' + new Date(d.updated).toLocaleString('ru-RU', { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' }) + '. Перед оплатой менеджер проверит места.'));
    var at = app.querySelector('.place'); app.insertBefore(box, at);
  }
  // Отели, по которым отзывы уже разобраны (data-hotels.js): сначала то, что человек отметил как важное, потом остальное
  function reviewed(shown) {
    var hs = (window.MARCO_HOTELS || []).filter(function (h) { return shown.some(function (r) { return r.place.id === h.place; }); });
    if (!hs.length) return;
    var s = add(app, el('section', 'check reviewed')); add(s, el('h2', '', 'Здесь отзывы уже разобрали'));
    hs.forEach(function (h) {
      var a = add(s, el('div', 'hotel')); add(a, el('h3', '', h.name + (h.stars ? ' ' + h.stars + '★' : ''))); add(a, el('p', 'sub', h.area));
      var fs = h.features.slice().sort(function (x, y) { return (c.wish.indexOf(y.feature) >= 0) - (c.wish.indexOf(x.feature) >= 0) || y.confidence - x.confidence; }).slice(0, 6);
      var ul = add(a, el('ul')); fs.forEach(function (f) { add(ul, el('li', f.value > 0 ? 'p' : f.value < 0 ? 'm' : 'z', f.note)); });
      var last = fs.map(function (f) { return f.seen_to; }).sort().pop().split('-');
      var sites = []; fs.forEach(function (f) { f.sources.forEach(function (u) { var d = u.split('/')[2].replace('www.', ''); if (sites.indexOf(d) < 0) sites.push(d); }); });
      add(a, el('p', 'src', 'Последний отзыв: ' + D.months[Number(last[1]) - 1].toLowerCase() + ' ' + last[0] + '. Читали на ' + sites.join(' и ') + '.'));
    });
  }
  V.result = flow('wish', function () {
    var res = M.rank(c), top = res.slice(0, c.places.length || 3), rest = res.slice(top.length);
    back('Изменить ответы');
    add(app, el('h1', '', c.places.length ? 'Что важно знать про ваш выбор' : 'Вот что подходит вам'));
    var line = M.cap(M.when(c)) + ', ' + M.who(c); add(app, el('p', 'lead', line + '.'));
    top.forEach(card);
    if (c.places.length && top.every(function (r) { return r.level === 0; })) {
      var alt = rest.filter(function (r) { return r.level === 2; }).slice(0, 2);
      if (alt.length) { add(app, el('h1', 'again', 'А вот где ' + D.monthsIn[c.month] + ' сезон')); alt.forEach(card); rest = rest.filter(function (r) { return alt.indexOf(r) < 0; }); }
    }
    reviewed(top.concat(alt || []));
    var hotel = c.wish.map(M.filterById).filter(Boolean);
    if (hotel.length) {
      var ck = add(app, el('section', 'check')); add(ck, el('h2', '', 'Что проверим по отзывам до того, как предложим отель'));
      var ul = add(ck, el('ul')); hotel.forEach(function (f) { var li = add(ul, el('li')); add(li, el('b', '', f.name)); add(li, document.createTextNode(': ' + f.check)); });
    }
    if (!c.places.length && c.month != null) {
      var why = add(app, el('details', 'rest')); add(why, el('summary', '', 'Почему не остальные'));
      var l2 = add(why, el('ul')); rest.forEach(function (r) { var li = add(l2, el('li')); add(li, el('b', '', r.place.name)); add(li, document.createTextNode(': ' + (r.minus[0] || 'подходит, но другие варианты ближе к вашим ответам.'))); });
    }
    add(app, el('p', 'hint', 'Факты проверены ' + D.checked + '. Цены назвали нам агентства Алматы 21-22 декабря 2026 года, они меняются каждый день. Точные варианты с ценами на ваши даты пришлёт менеджер.'));
    var here = app.querySelector('.place');
    M.searchTours(c, window.MARCO_TOURS_API, window.fetch.bind(window)).then(function (d) { if (here.isConnected) tours(d, top); });
  }, ['Получить подборку', function () { S.haptic(); track('ask'); S.go('contact'); }]);
  V.result.back = function () { S.go('wish'); };

  // ---------- заявка ----------
  V.contact = function (busy) {
    back('К направлениям');
    add(app, el('h1', '', 'Куда прислать подборку?'));
    add(app, el('p', 'lead', 'Менеджер проверит цены и места и пришлёт 3-5 вариантов. У каждого назовёт минусы, а не только плюсы.'));
    var list = add(app, el('div', 'list'));
    function field(label, obj, key, type, attrs) {
      var l = add(list, el('label')); add(l, el('span', '', label)); var i = add(l, el(type === 'textarea' ? 'textarea' : 'input'));
      if (type !== 'textarea') i.type = type; i.name = key; i.placeholder = attrs.p; i.maxLength = attrs.max; if (attrs.a) i.autocomplete = attrs.a; i.value = obj[key];
      i.oninput = function () { obj[key] = i.value; if (obj === c) save(); };
    }
    field('Как к вам обращаться', contact, 'name', 'text', { p: 'Имя', max: 100, a: 'name' });
    field('Телефон с WhatsApp или Telegram', contact, 'phone', 'tel', { p: '+7 700 000 00 00', max: 30, a: 'tel' });
    field('Комментарий', c, 'comment', 'textarea', { p: 'Название отеля, который присмотрели, или любой неудобный вопрос', max: 500 });
    if (error) { var e = add(app, el('p', 'error', error)); e.setAttribute('role', 'alert'); }
    add(app, el('p', 'hint', 'Отправляя заявку, вы разрешаете Marco Travel (ТОО «PANPRO Agency») хранить эти данные и связаться с вами, чтобы подобрать тур.'));
    S.setMain(busy ? 'Отправляем…' : 'Отправить', busy ? null : submit, busy); S.setBack(true);
  };
  V.contact.back = function () { error = ''; S.go('result'); };
  function submit() {
    var name = contact.name.trim(), phone = contact.phone.trim();
    if (!name) { error = 'Напишите, как к вам обращаться.'; return S.render(); }
    if (phone.replace(/\D/g, '').length < 10) { error = 'Проверьте номер телефона: нужен полный номер с кодом.'; return S.render(); }
    if (!S.hasApi) { error = 'Приём заявок пока не подключён. Напишите нам напрямую: +7 702 526 49 30.'; return S.render(); }
    error = ''; S.render(true);
    var lead = M.leadFrom(c, M.rank(c)); lead.name = name; lead.phone = phone;
    S.send(lead).then(function () { S.haptic('ok'); track('lead'); S.go('sent'); })
      .catch(function () { error = 'Не получилось отправить. Проверьте интернет и попробуйте ещё раз.'; S.render(); });
  }

  V.sent = function () {
    add(app, el('h1', 'top', 'Заявка принята'));
    add(app, el('p', 'lead', contact.name.trim() + ', менеджер свяжется с вами по номеру ' + contact.phone.trim() + '.'));
    var s = add(app, el('section', 'check')); add(s, el('h2', '', 'Что будет дальше')); var ol = add(s, el('ol'));
    ['Проверим цены и места у туроператоров на ваши даты.', 'Прочитаем свежие отзывы об отелях по вашему списку важного.', 'Пришлём 3-5 вариантов и скажем, что не понравится в каждом.'].forEach(function (t) { add(ol, el('li', '', t)); });
    S.setMain('Подобрать ещё один', function () { var src = c.src; c = M.blank(); c.src = src; save(); S.go('when'); }); S.setBack(true);
  };
  V.sent.back = function () { S.go('fork'); };

  // ---------- проверка чужой подборки ----------
  var quote = { text: '', worry: '' };
  function inputs(list) {
    return function (label, obj, key, type, attrs) {
      var l = add(list, el('label')); add(l, el('span', '', label)); var i = add(l, el(type === 'textarea' ? 'textarea' : 'input'));
      if (type !== 'textarea') i.type = type; i.name = key; i.placeholder = attrs.p; i.maxLength = attrs.max; if (attrs.a) i.autocomplete = attrs.a; if (attrs.rows) i.rows = attrs.rows; i.value = obj[key];
      i.oninput = function () { obj[key] = i.value; };
    };
  }
  V.check = function (busy) {
    back('К выбору');
    add(app, el('h1', '', 'Проверим вашу подборку'));
    add(app, el('p', 'lead', 'Вставьте сообщение от агентства или просто названия отелей, даты и цены. Напишем, чего в них не видно, даже если покупать вы будете не у нас.'));
    var field = inputs(add(app, el('div', 'list')));
    field('Подборка', quote, 'text', 'textarea', { p: 'Например: Queen Ann Nha Trang 5*, 20-27 января, завтраки, 873 000', max: 700, rows: 5 });
    field('Что вас смущает', quote, 'worry', 'text', { p: 'Необязательно', max: 150 });
    field('Как к вам обращаться', contact, 'name', 'text', { p: 'Имя', max: 100, a: 'name' });
    field('Телефон с WhatsApp или Telegram', contact, 'phone', 'tel', { p: '+7 700 000 00 00', max: 30, a: 'tel' });
    if (error) { var e = add(app, el('p', 'error', error)); e.setAttribute('role', 'alert'); }
    add(app, el('p', 'hint', 'Отправляя заявку, вы разрешаете Marco Travel (ТОО «PANPRO Agency») хранить эти данные и связаться с вами.'));
    S.setMain(busy ? 'Отправляем…' : 'Проверить', busy ? null : sendQuote, busy); S.setBack(true);
  };
  V.check.back = function () { error = ''; S.go('fork'); };
  function sendQuote() {
    var name = contact.name.trim(), phone = contact.phone.trim(), text = quote.text.replace(/\s+/g, ' ').trim();
    if (text.length < 8) { error = 'Вставьте хотя бы один вариант: отель и даты.'; return S.render(); }
    if (!name) { error = 'Напишите, как к вам обращаться.'; return S.render(); }
    if (phone.replace(/\D/g, '').length < 10) { error = 'Проверьте номер телефона: нужен полный номер с кодом.'; return S.render(); }
    if (!S.hasApi) { error = 'Приём заявок пока не подключён. Напишите нам напрямую: +7 702 526 49 30.'; return S.render(); }
    error = ''; S.render(true);
    S.send({ tour: 'Проверка чужой подборки', tour_id: 'check', name: name, phone: phone, people: 'не указано',
      comment: ('Подборка: ' + text + (quote.worry.trim() ? '. Смущает: ' + quote.worry.trim() : '') + (c.src ? '. Откуда: ' + c.src : '')).slice(0, 1000) })
      .then(function () { S.haptic('ok'); track('lead_check'); S.go('checked'); })
      .catch(function () { error = 'Не получилось отправить. Проверьте интернет и попробуйте ещё раз.'; S.render(); });
  }
  V.checked = function () {
    add(app, el('h1', 'top', 'Подборка у нас'));
    add(app, el('p', 'lead', contact.name.trim() + ', напишем вам по номеру ' + contact.phone.trim() + ': что проверили, что не так и что спросить у агентства до оплаты.'));
    S.setMain('Подобрать свои варианты', function () { S.go('when'); }); S.setBack(true);
  };
  V.checked.back = function () { quote.text = quote.worry = ''; S.go('fork'); };

  // ---------- вход: ссылка с кодом или развилка ----------
  if (!S.inTg) document.documentElement.classList.add('web');
  else {
    var paint = function () { document.documentElement.classList.toggle('dark', S.tg.colorScheme === 'dark'); };
    paint(); try { S.tg.onEvent('themeChanged', paint); } catch (e) {}
  }
  var code = (S.tg && S.tg.initDataUnsafe && S.tg.initDataUnsafe.start_param) || new URLSearchParams(location.search).get('go') || '';
  var go = M.parseGo(code);
  if (go.view === 'check') { if (go.set.src) c.src = go.set.src; track('open'); S.go('check'); }
  else if (go.view === 'pop') { c = M.blank(); for (var key in go.set) c[key] = go.set[key]; track('open'); S.go('when'); }
  else { if (go.set.src) c.src = go.set.src; if (go.view === 'exo') { if (go.tour) S.openTour(go.tour); else S.go('list'); } else S.go('fork'); }
})();
