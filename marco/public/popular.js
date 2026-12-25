// Подборщик по популярным направлениям: шаги, честный результат и заявка.
// Живых туров пока нет ни у одного оператора, поэтому цены и отели здесь не выдумываются.
// Как подключить живые туры: задать window.MARCO_TOURS_API в config.js (см. searchTours ниже).
(function (root) {
  var P = root.POPULAR || (typeof require !== 'undefined' ? require('./data-popular.js') : null);
  var MAX_WISH = 5, MAX_PLACES = 3;

  function blank() {
    return { month: null, dates: '', nights: '7-9', places: [], adults: 2, kids: [], budget: '', stars: '', meal: '', wish: [], first: false, comment: '', src: '' };
  }
  function place(id) { return P.places.filter(function (p) { return p.id === id; })[0]; }
  function filterById(id) {
    var hit = null;
    P.filters.forEach(function (g) { g.items.forEach(function (f) { if (f.id === id) hit = f; }); });
    return hit;
  }
  function plural(n, one, few, many) {
    var a = n % 10, b = n % 100;
    return a === 1 && b !== 11 ? one : a > 1 && a < 5 && (b < 12 || b > 14) ? few : many;
  }
  function join(list) { return list.length < 2 ? list.join('') : list.slice(0, -1).join(', ') + ' и ' + list[list.length - 1]; }

  // Код из ссылки: pop_m3_phuquoc_kids_j-nauryz или exo_brazil
  function parseGo(code) {
    var out = { view: '', tour: '', set: {} };
    String(code || '').split('_').forEach(function (t) {
      if (t === 'pop' || t === 'exo' || t === 'check') out.view = t;
      else if (/^m(1[0-2]|[1-9])$/.test(t)) out.set.month = Number(t.slice(1)) - 1;
      else if (t === 'kids') out.set.kids = [''];
      else if (t === 'duo') { out.set.adults = 2; out.set.kids = []; }
      else if (t === 'first') out.set.first = true;
      else if (/^j-[a-z0-9-]{1,40}$/i.test(t)) out.set.src = t.slice(2);
      else if (place(t)) out.set.places = (out.set.places || []).concat(t).slice(0, MAX_PLACES);
      else if (/^[a-z]{3,12}$/.test(t)) out.tour = t;
    });
    return out;
  }

  // Лучшие месяцы словами: «с ноября по апрель»
  var FROM = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря'];
  function bestMonths(p) {
    var on = p.m.map(function (v) { return v === 2; }), runs = [], i, start;
    if (on.every(Boolean)) return 'весь год';
    for (i = 0; i < 12; i++) if (on[i] && !on[(i + 11) % 12]) {
      start = i; var end = i;
      while (on[(end + 1) % 12]) end = (end + 1) % 12;
      runs.push(start === end ? P.months[start] : 'с ' + FROM[start] + ' по ' + P.months[end]);
    }
    return join(runs);
  }

  // Ранжирование: сезон важнее всего, потом совпадения с пожеланиями. Возвращает всё, даже неподходящее, с причинами.
  function rank(c) {
    var chosen = c.places || [];
    return P.places.map(function (p) {
      var level = c.month == null ? null : p.m[c.month], score = 0, plus = [], minus = [];
      if (level === 2) { score += 60; plus.push('Сезон: ' + P.monthsIn[c.month] + ' тепло и сухо.'); }
      if (level === 1) { score += 25; minus.push(cap(P.monthsIn[c.month]) + ' с оговоркой: ' + p.why[c.month] + '.'); }
      if (level === 0) { score -= 60; minus.push(cap(P.monthsIn[c.month]) + ' сюда не за морем: ' + p.why[c.month] + '. Лучшее время - ' + bestMonths(p) + '.'); }
      c.wish.forEach(function (w) {
        var n = p.notes[w]; if (!n) return;
        var bad = /глубоко|не подойдёт|редкость|Лететь (больше|почти|7)|большие волны|не получится|почти нет|не берём|строго/.test(n);
        if (w === 'short') { if (p.hours <= 6.05) { score += 14; plus.push('Лететь ' + p.flight + '.'); } else { score -= 10; minus.push(n); } return; }
        if (w === 'transfer' && p.id === 'pattaya') { score -= 14; minus.push(n); return; }
        if (w === 'party' && p.id === 'maldives') { score -= 14; minus.push(n); return; }
        if (w === 'halal' && /спросим|редкость/.test(n)) { score -= 4; minus.push(n); return; }
        if (w === 'calm' && c.month != null && level < 2 && /волн/.test(p.why[c.month] + n)) { score -= 6; minus.push(n); return; }
        score += bad ? 3 : 9; plus.push(n);
      });
      if (c.wish.indexOf('short') < 0 && p.hours <= 6.05) score += c.kids.length ? 8 : 4;
      if (c.first && p.hours <= 6.05) score += 6;
      var cap_ = budgetCap(c.budget);
      var people = c.adults + c.kids.length;
      if (cap_ && cap_ < p.avg * (1 + 0.25 * Math.max(0, people - 2)) * 0.9) {
        score -= 18;
        minus.push('Бюджета может не хватить: средняя заявка на тур сюда из Алматы ' + money(p.avg) + (people > 2 ? ', а вас ' + people : '') + '.');
      }
      score += p.asks / 150;
      if (chosen.indexOf(p.id) >= 0) score += 1000;
      return { id: p.id, place: p, level: level, score: score, plus: plus, minus: minus, chosen: chosen.indexOf(p.id) >= 0 };
    }).sort(function (a, b) { return b.score - a.score || a.place.hours - b.place.hours; });
  }
  function cap(s) { return s.charAt(0).toUpperCase() + s.slice(1); }
  function budgetCap(b) { var hit = P.budgets.filter(function (x) { return x[0] === b; })[0]; return hit ? hit[2] : 0; }
  function money(t) { return t >= 1000 ? (t / 1000).toFixed(2).replace('.', ',').replace(/0$/, '') + ' млн ₸' : t + ' тыс. ₸'; }

  function who(c) {
    var s = c.adults + ' ' + plural(c.adults, 'взрослый', 'взрослых', 'взрослых');
    if (c.kids.length) {
      var ages = c.kids.filter(function (k) { return k !== ''; });
      s += ' и ' + c.kids.length + ' ' + plural(c.kids.length, 'ребёнок', 'ребёнка', 'детей') +
        (ages.length ? ' (' + ages.map(function (a) { return a === '0' ? 'до года' : a; }).join(', ') + (/[1-9]/.test(ages.join('')) ? ' лет' : '') + ')' : '');
    }
    return s;
  }
  function when(c) {
    var s = c.month == null ? 'месяц не выбран' : P.months[c.month];
    if (c.dates) s += ', ' + c.dates;
    return s + ', ' + (c.nights === '15+' ? 'больше 14' : c.nights) + ' ночей';
  }
  // Заявка в том же формате, который принимает Apps Script: tour до 60 знаков, people до 10, comment до 1000.
  function leadFrom(c, results) {
    var names = (c.places.length ? c.places.map(function (id) { return place(id).name; }) : results.slice(0, 3).map(function (r) { return r.place.name; }));
    var tour = 'Подбор: ' + names.join(', ') + (c.month == null ? '' : ', ' + P.months[c.month]);
    var bits = ['Куда: ' + (c.places.length ? names.join(', ') : 'помочь выбрать, показали ' + names.join(', ')),
      'Когда: ' + when(c), 'Кто: ' + who(c) + (c.first ? ', летят впервые' : ''),
      'Бюджет на всех: ' + (c.budget ? P.budgets.filter(function (b) { return b[0] === c.budget; })[0][1] + ' ₸' : 'не назван')];
    if (c.stars || c.meal) bits.push('Отель: ' + [c.stars ? 'от ' + c.stars + ' звёзд' : '', c.meal].filter(Boolean).join(', '));
    if (c.wish.length) bits.push('Важно: ' + c.wish.map(function (w) { return filterById(w).name.toLowerCase(); }).join('; '));
    if (c.comment) bits.push('Комментарий: ' + c.comment);
    if (c.src) bits.push('Откуда: ' + c.src);
    return { tour: tour.slice(0, 60), tour_id: 'popular', people: c.adults + (c.kids.length ? '+' + c.kids.length : ''), comment: bits.join('. ').slice(0, 1000) };
  }

  // Живые туры. Пока window.MARCO_TOURS_API не задан, источника нет и приложение честно об этом говорит.
  // Ожидаемый ответ: {updated:'2026-12-25T10:00:00+05:00', tours:[{hotel, stars, place, date, nights, meal, price, currency, operator, url}]}
  function searchTours(c, api, fetchImpl) {
    if (!api) return Promise.resolve({ source: null, tours: [] });
    var q = ['place=' + encodeURIComponent(c.places.join(',')), 'month=' + (c.month == null ? '' : c.month + 1), 'nights=' + encodeURIComponent(c.nights),
      'adults=' + c.adults, 'kids=' + encodeURIComponent(c.kids.join(',')), 'budget=' + budgetCap(c.budget), 'stars=' + c.stars, 'meal=' + encodeURIComponent(c.meal)].join('&');
    return fetchImpl(api + (api.indexOf('?') < 0 ? '?' : '&') + q).then(function (r) { if (!r.ok) throw new Error('http ' + r.status); return r.json(); })
      .then(function (d) {
        var ok = (d && d.tours || []).filter(function (t) { return t && t.hotel && t.place && t.date && Number(t.price) > 0; });
        // source: null в ответе сервера значит, что ни один туроператор ещё не подключён
        return { source: d && d.source === null ? null : api, updated: d && d.updated || '', tours: ok.slice(0, 10) };
      }).catch(function () { return { source: api, failed: true, tours: [] }; });
  }

  // Заглушка до подключения туроператоров: настоящие предложения агентств для ориентира (data-samples.js).
  // Берём только похожие: показанное направление, не дальше двух месяцев, с детьми к детям, пара к паре. Нет похожих - не показываем ничего.
  function samplesFor(c, shown, all) {
    if (c.month == null) return [];
    var kids = c.kids.length > 0, one = shown.length === 1;
    var gap = function (s) { var d = Math.abs(s.m - c.month); return Math.min(d, 12 - d); };
    var fit = (all || []).filter(function (s) { return shown.indexOf(s.place) >= 0 && s.kids === kids && gap(s) <= 2 && (!c.stars || s.stars >= Number(c.stars)); })
      .sort(function (x, y) { return gap(x) - gap(y); });
    var out = [];
    shown.forEach(function (id) { fit.filter(function (s) { return s.place === id; }).slice(0, one ? 3 : 1).forEach(function (s) { out.push(s); }); });
    return out.slice(0, 3);
  }

  // Год курорта линией воды, как в журнале
  function wavePath(levels) {
    var h = 100, step = 100, y = levels.map(function (v) { return h - h * [0.08, 0.5, 0.94][v]; });
    var d = 'M0 ' + h + 'V' + y[0] + 'H' + step / 2;
    for (var i = 0; i < 11; i++) { var x = step * (i + 1); d += 'C' + x + ' ' + y[i] + ' ' + x + ' ' + y[i + 1] + ' ' + (x + step / 2) + ' ' + y[i + 1]; }
    return d + 'H1200V' + h + 'z';
  }

  root.MarcoPick = { data: P, blank: blank, place: place, filterById: filterById, parseGo: parseGo, bestMonths: bestMonths, rank: rank, who: who, when: when,
    leadFrom: leadFrom, searchTours: searchTours, samplesFor: samplesFor, wavePath: wavePath, money: money, cap: cap, join: join, MAX_WISH: MAX_WISH, MAX_PLACES: MAX_PLACES };
  if (typeof module !== 'undefined') module.exports = root.MarcoPick;
})(typeof window !== 'undefined' ? window : globalThis);
