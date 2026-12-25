(function () {
  var tg = (window.Telegram && window.Telegram.WebApp) || null;
  var inTg = !!(tg && tg.initData);
  var API = window.MARCO_API || '';
  var app = document.getElementById('app');
  var mainEl = document.getElementById('main');
  var view = 'fork', tour = null, mainHandler = null, error = '';
  var extra = {};   // экраны развилки и подборщика, их регистрирует popular-ui.js
  var form = { name: '', phone: '', people: '2', when: '', comment: '' };

  if (tg) { try { tg.ready(); tg.expand(); } catch (e) {} }
  if (inTg && tg.initDataUnsafe && tg.initDataUnsafe.user) {
    var u = tg.initDataUnsafe.user;
    form.name = [u.first_name, u.last_name].filter(Boolean).join(' ');
  }

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function haptic(kind) {
    try { if (inTg) tg.HapticFeedback[kind === 'ok' ? 'notificationOccurred' : 'impactOccurred'](kind === 'ok' ? 'success' : 'light'); } catch (e) {}
  }
  function setMain(text, handler, busy) {
    if (inTg) {
      if (mainHandler) tg.MainButton.offClick(mainHandler);
      mainHandler = handler;
      if (!text) { tg.MainButton.hide(); return; }
      tg.MainButton.setText(text); tg.MainButton.onClick(handler); tg.MainButton.show();
      if (busy) tg.MainButton.showProgress(); else tg.MainButton.hideProgress();
    } else {
      mainEl.hidden = !text; mainEl.textContent = text || ''; mainEl.onclick = handler || null; mainEl.disabled = !!busy;
    }
  }
  function setBack(handler) {
    if (!inTg) return;
    tg.BackButton.offClick(goBack);
    if (handler) { tg.BackButton.onClick(goBack); tg.BackButton.show(); } else tg.BackButton.hide();
  }
  function goBack() {
    if (extra[view]) return extra[view].back && extra[view].back();
    go(view === 'form' ? 'tour' : view === 'tour' ? 'list' : 'fork');
  }
  function go(v, t) { view = v; if (t) tour = t; error = ''; render(); window.scrollTo(0, 0); }
  function isOpen(t) { return !!t.price; }

  function renderList() {
    if (!inTg) { var b = el('button', 'back', '‹ К выбору'); b.type = 'button'; b.onclick = goBack; app.appendChild(b); }
    app.appendChild(el('h1', '', 'Экзотические туры'));
    app.appendChild(el('p', 'lead', 'Закрытые группы до 15 человек. В каждой поездке чудо природы, деловая программа и главное событие страны.'));
    app.appendChild(el('h2', '', 'Направления'));
    var list = el('div', 'list');
    TOURS.forEach(function (t) {
      var row = el('button', 'row'); row.type = 'button'; row.dataset.id = t.id;
      row.appendChild(el('span', 'flag', t.flag));
      var body = el('span', 'body');
      var name = el('span', 'name', t.name);
      name.appendChild(el('span', 'chip' + (isOpen(t) ? ' on' : ''), isOpen(t) ? t.badge : 'По запросу'));
      body.appendChild(name);
      body.appendChild(el('span', 'sub', t.line)).style.display = 'block';
      row.appendChild(body);
      row.appendChild(el('span', 'chev', '›'));
      row.onclick = function () { haptic(); go('tour', t); };
      list.appendChild(row);
    });
    app.appendChild(list);
    app.appendChild(el('p', 'hint', 'Программу и даты туров «по запросу» собираем под группу. Оставьте заявку, и мы пришлём детали первыми.'));
    setMain(''); setBack(goBack);
  }

  function renderTour() {
    var t = tour;
    if (!inTg) { var b = el('button', 'back', '‹ Все направления'); b.type = 'button'; b.onclick = goBack; app.appendChild(b); }
    var hero = el('div', 'hero');
    hero.appendChild(el('div', 'flag', t.flag));
    hero.appendChild(el('h1', '', t.name));
    hero.appendChild(el('p', 'lead', t.line));
    app.appendChild(hero);
    var facts = el('div', 'list');
    [['Когда', t.when], ['Стоимость', t.price || 'По запросу'], ['Группа', 'Закрытая, до 15 человек']].forEach(function (p) {
      var kv = el('div', 'kv'); kv.appendChild(el('span', '', p[0])); kv.appendChild(el('span', '', p[1])); facts.appendChild(kv);
    });
    app.appendChild(facts);
    app.appendChild(el('h2', '', 'Что внутри'));
    var blocks = el('div', 'list');
    [['Природа', t.nature], ['Деловая программа', t.business], ['Главное событие', t.event]].forEach(function (p) {
      var bl = el('div', 'block'); bl.appendChild(el('b', '', p[0])); bl.appendChild(el('span', '', p[1])); blocks.appendChild(bl);
    });
    app.appendChild(blocks);
    app.appendChild(el('p', 'hint', t.note || 'Маршрут примерный: программу, даты и стоимость подтверждаем, когда собирается группа.'));
    setMain(isOpen(t) ? 'Оставить заявку' : 'Получить доступ к туру', function () { haptic(); go('form'); });
    setBack(goBack);
  }

  function field(label, key, type, attrs) {
    var l = el('label'); l.appendChild(el('span', '', label));
    var i;
    if (type === 'select') {
      i = el('select');
      attrs.options.forEach(function (o) { var op = el('option', '', o[1]); op.value = o[0]; i.appendChild(op); });
    } else if (type === 'textarea') { i = el('textarea'); }
    else { i = el('input'); i.type = type; }
    if (attrs && attrs.placeholder) i.placeholder = attrs.placeholder;
    if (attrs && attrs.autocomplete) i.autocomplete = attrs.autocomplete;
    if (attrs && attrs.max) i.maxLength = attrs.max;
    i.name = key; i.value = form[key];
    i.oninput = i.onchange = function () { form[key] = i.value; };
    l.appendChild(i);
    return l;
  }

  function renderForm(busy) {
    if (!inTg) { var b = el('button', 'back', '‹ ' + tour.name); b.type = 'button'; b.onclick = goBack; app.appendChild(b); }
    app.appendChild(el('h1', '', isOpen(tour) ? 'Заявка на тур' : 'Доступ к туру'));
    app.appendChild(el('p', 'lead', tour.flag + ' ' + tour.name + ' · ' + tour.when));
    var list = el('div', 'list');
    list.appendChild(field('Как к вам обращаться', 'name', 'text', { placeholder: 'Имя', autocomplete: 'name', max: 100 }));
    list.appendChild(field('Телефон или WhatsApp', 'phone', 'tel', { placeholder: '+7 700 000 00 00', autocomplete: 'tel', max: 30 }));
    list.appendChild(field('Сколько человек', 'people', 'select', { options: [['1', '1'], ['2', '2'], ['3-4', '3–4'], ['5+', '5 и больше']] }));
    list.appendChild(field('Комментарий', 'comment', 'textarea', { placeholder: 'Пожелания по датам, вопросы', max: 1000 }));
    app.appendChild(list);
    if (error) { var e = el('p', 'error', error); e.setAttribute('role', 'alert'); app.appendChild(e); }
    app.appendChild(el('p', 'hint', 'Менеджер Marco Travel свяжется с вами и расскажет программу лично.'));
    setMain(busy ? 'Отправляем…' : 'Отправить', busy ? null : submit, busy);
    setBack(goBack);
  }

  function submit() {
    var name = form.name.trim(), phone = form.phone.trim();
    if (!name) { error = 'Напишите, как к вам обращаться.'; return render(); }
    if (phone.replace(/\D/g, '').length < 10) { error = 'Проверьте номер телефона: нужен полный номер с кодом.'; return render(); }
    if (!API) { error = 'Приём заявок пока не подключён. Напишите нам напрямую: +7 702 526 49 30.'; return render(); }
    error = ''; render(true);
    send({ tour: tour.name, tour_id: tour.id, name: name, phone: phone, people: form.people, comment: form.comment.trim() })
      .then(function () { haptic('ok'); go('done'); })
      .catch(function () { error = 'Не получилось отправить. Проверьте интернет и попробуйте ещё раз.'; render(); });
  }

  function send(lead) {
    var user = (inTg && tg.initDataUnsafe && tg.initDataUnsafe.user) || {};
    var data = {
      tour: lead.tour, tour_id: lead.tour_id, name: lead.name, phone: lead.phone, people: lead.people, comment: lead.comment,
      tg_id: user.id || '', tg_username: user.username || '', init_data: inTg ? tg.initData : ''
    };
    // Копия для нашей базы: дошла ли заявка до таблицы. Если не дошла, сервер повторит сам
    function keep(sent) {
      if (!window.MARCO_COPY) return;
      var body = JSON.stringify(Object.assign({ sent: sent }, data));
      try { if (!(navigator.sendBeacon && navigator.sendBeacon(window.MARCO_COPY, body))) fetch(window.MARCO_COPY, { method: 'POST', body: body, keepalive: true }); } catch (e) { /* копия не важнее заявки */ }
    }
    return fetch(API, {
      method: 'POST', headers: { 'Content-Type': 'text/plain;charset=utf-8' }, body: JSON.stringify(data)
    }).then(function (r) { if (!r.ok) throw new Error('http ' + r.status); return r.json(); })
      .then(function (d) { if (!d || !d.ok) throw new Error('rejected'); keep('да'); return d; })
      .catch(function (e) { keep('нет'); throw e; });
  }

  function renderDone() {
    var d = el('div', 'done');
    d.appendChild(el('div', 'flag', tour.flag));
    d.appendChild(el('h1', '', 'Заявка принята'));
    d.appendChild(el('p', 'lead', tour.name + ': менеджер свяжется с вами по номеру ' + form.phone.trim() + '.'));
    app.appendChild(d);
    setMain('Все направления', function () { go('list'); });
    setBack(null);
  }

  function render(busy) {
    while (app.firstChild) app.removeChild(app.firstChild);
    app.className = 'fade';
    document.body.className = extra[view] ? 'pop' : '';
    if (extra[view]) extra[view](busy);
    else if (view === 'tour') renderTour();
    else if (view === 'form') renderForm(busy);
    else if (view === 'done') renderDone();
    else renderList();
  }
  window.MarcoShell = {
    app: app, el: el, haptic: haptic, setMain: setMain, setBack: function (on) { setBack(on ? goBack : null); }, go: go, goBack: goBack, render: render,
    send: send, form: form, inTg: inTg, tg: tg, hasApi: !!API, views: extra,
    // Ссылка сразу на экзотический тур: ?startapp=exo_brazil
    openTour: function (id) { var t = TOURS.filter(function (x) { return x.id === id; })[0]; if (t) go('tour', t); else go('list'); }
  };
})();
