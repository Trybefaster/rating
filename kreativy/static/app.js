/* Креативы: оценка. Карточки по одной, ответ уходит в базу сразу; без связи ответы ждут в очереди и досылаются. */
(() => {
  'use strict';

  const $ = (s, r = document) => r.querySelector(s);
  const el = (tag, cls, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  };
  const store = {
    get(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* хранилище недоступно: работаем без него */ } },
  };
  const nf = n => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, '\u00a0');
  const uid = () => (window.crypto && crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36) + Math.random().toString(36).slice(2));
  const plural = (n, one, few, many) => {
    const a = Math.abs(n) % 100, b = a % 10;
    return a > 10 && a < 20 ? many : b === 1 ? one : b >= 2 && b <= 4 ? few : many;
  };
  const ICON = {
    sndOn: '<svg class="on" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 9.5h3.5L12 6v12l-4.5-3.5H4z"/><path d="M15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11"/></svg>',
    sndOff: '<svg class="off" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 9.5h3.5L12 6v12l-4.5-3.5H4z"/><path d="M16 9.5l5 5M21 9.5l-5 5"/></svg>',
    play: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4.5v15l12-7.5z"/></svg>',
  };
  const VERDICT_RU = { like: 'Нравится', dislike: 'Не нравится', skip: 'Пропущено' };

  const S = {
    rater: store.get('kr_rater', ''),
    filters: store.get('kr_filters', { fmt: '', cat: '' }),
    pending: store.get('kr_pending', []),
    queue: [], els: new Map(), state: null,
    done: 0, total: 0, round: 1,
    score: null, sound: false, shownAt: 0, flushing: false, refilling: null, exhausted: false,
  };

  const app = $('#app'), deck = $('#deck'), note = $('#note'), results = $('#results');
  const comment = $('#comment');

  // ---------- сеть ----------
  async function api(path, opts = {}) {
    const o = { method: opts.method || 'GET', headers: {}, credentials: 'same-origin', cache: 'no-store' };
    if (opts.body !== undefined) {
      o.method = opts.method || 'POST';
      o.headers['Content-Type'] = 'application/json';
      o.body = JSON.stringify(opts.body);
    }
    const r = await fetch(path, o);
    if (r.status === 401) { location.reload(); throw Object.assign(new Error('Нужна ссылка с ключом'), { status: 401 }); }
    if (!r.ok) {
      let msg = 'Ошибка ' + r.status;
      try { const j = await r.json(); if (typeof j.detail === 'string') msg = j.detail; } catch (e) { /* ответ не в JSON */ }
      throw Object.assign(new Error(msg), { status: r.status });
    }
    return r.json();
  }
  const qs = o => Object.entries(o).filter(([, v]) => v !== '' && v != null).map(([k, v]) => k + '=' + encodeURIComponent(v)).join('&');

  let toastTimer = 0;
  function toast(text) {
    let t = $('.toast');
    if (!t) { t = el('div', 'toast'); t.setAttribute('role', 'status'); document.body.append(t); }
    t.textContent = text;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.remove(), 3200);
  }

  function setOffline() {
    const o = $('#offline'), n = S.pending.length;
    if (S.offline && n) {
      o.textContent = 'Нет связи с сервером. ' + n + ' ' + plural(n, 'ответ ждёт отправки и уйдёт сам', 'ответа ждут отправки и уйдут сами', 'ответов ждут отправки и уйдут сами') + '.';
      o.hidden = false;
    } else o.hidden = true;
  }

  async function flush() {
    if (S.flushing) return;
    S.flushing = true;
    try {
      while (S.pending.length) {
        const a = S.pending[0];
        try {
          await api('api/answer', { body: a });
        } catch (e) {
          const refused = e.status >= 400 && e.status < 500 && e.status !== 408 && e.status !== 429;
          if (!refused) { S.offline = true; setOffline(); setTimeout(flush, 4000); return; }
          toast('Сервер не принял ответ: ' + e.message);
        }
        S.pending.shift();
        store.set('kr_pending', S.pending);
      }
      S.offline = false;
      setOffline();
    } finally { S.flushing = false; }
  }
  const flushed = async () => { await flush(); return S.pending.length === 0; };

  // ---------- вид ----------
  function setView(v) {
    app.dataset.view = v;
    note.hidden = v !== 'note';
    results.hidden = v !== 'results';
    if (v !== 'deck') for (const c of S.els.values()) { const vid = $('video', c); if (vid) vid.pause(); }
  }

  function progress() {
    $('#progDone').textContent = nf(S.done);
    $('#progTotal').textContent = nf(S.total);
    const f = S.filters, parts = [];
    if (f.fmt) parts.push(f.fmt);
    if (f.cat) parts.push(f.cat);
    if (S.round > 1) parts.push('круг ' + S.round);
    $('#progNote').textContent = parts.length ? ', ' + parts.join(', ') : '';
    $('#progFill').style.width = (S.total ? Math.min(100, S.done / S.total * 100) : 0) + '%';
    $('#undo').disabled = S.done === 0 && !S.pending.length;
  }

  function showNote(title, text, buttons) {
    note.textContent = '';
    note.append(el('h2', '', title), el('p', '', text));
    if (buttons && buttons.length) {
      const row = el('div', 'row');
      for (const b of buttons) {
        const btn = el('button', 'act ' + (b.cls || 'ghost'));
        btn.type = 'button';
        btn.append(el('span', '', b.text));
        btn.addEventListener('click', b.go);
        row.append(btn);
      }
      note.append(row);
    }
    setView('note');
  }

  // ---------- карточка ----------
  function fmtLine(c) {
    const parts = [c.fmt || ''];
    if (c.fmt === 'видео' && c.dur && c.media.length < 2) parts.push(Math.round(c.dur) + ' с');
    if (c.media.length > 1) parts.push(c.media.length + ' ' + plural(c.media.length, 'кадр', 'кадра', 'кадров'));
    return parts.filter(Boolean).join(', ');
  }
  const httpUrl = u => (typeof u === 'string' && /^https?:\/\//i.test(u) ? u : '');
  function dateRu(s) {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s || '');
    return m ? `${m[3]}.${m[2]}.${m[1]}` : (s || '');
  }

  function buildCard(c) {
    const card = el('article', 'card');
    card.dataset.id = c.id;
    card._c = c;
    c._slide = c._slide || 0;

    const media = el('div', 'media');
    const holder = el('div', 'holder');
    holder.style.display = 'contents';
    media.append(holder);
    let dots = null, pill = null;
    if (c.media.length > 1) {
      dots = el('div', 'dots');
      c.media.forEach(() => dots.append(el('i')));
      pill = el('div', 'pill');
      media.append(dots, pill);
    }
    const paused = el('div', 'paused');
    paused.innerHTML = ICON.play;
    media.append(paused);

    card._show = i => {
      if (!c.media.length) {
        holder.textContent = '';
        holder.append(el('div', 'broken', 'У этого объявления нет файла'));
        return;
      }
      i = Math.max(0, Math.min(c.media.length - 1, i));
      c._slide = i;
      const m = c.media[i];
      holder.textContent = '';
      media.classList.remove('isPaused');
      for (const old of media.querySelectorAll('.snd, .pv')) old.remove();
      const broken = () => { holder.textContent = ''; holder.append(el('div', 'broken', 'Файл не открылся')); };
      if (m.t === 'video') {
        const v = el('video');
        v.setAttribute('playsinline', '');
        v.playsInline = true;
        v.muted = true;
        v.loop = true;
        v.preload = 'metadata';
        if (m.poster) v.poster = m.poster;
        v.src = m.poster ? m.src : m.src + '#t=0.1';
        v.addEventListener('error', () => { if (v.isConnected) broken(); });
        v.addEventListener('pause', () => { if (v.isConnected) media.classList.add('isPaused'); });
        v.addEventListener('play', () => { if (v.isConnected) media.classList.remove('isPaused'); });
        holder.append(v);
        const snd = el('button', 'snd');
        snd.type = 'button';
        snd.innerHTML = ICON.sndOn + ICON.sndOff;
        snd.setAttribute('aria-label', 'Звук');
        snd.setAttribute('aria-pressed', String(S.sound));
        snd.addEventListener('click', () => {
          S.sound = !S.sound;
          v.muted = !S.sound;
          snd.setAttribute('aria-pressed', String(S.sound));
          if (v.paused) v.play().catch(() => {});
        });
        media.append(snd);
        if (card.classList.contains('top')) playTop(card);
      } else {
        const img = el('img');
        img.alt = '';
        img.decoding = 'async';
        img.draggable = false;
        img.addEventListener('error', broken);
        img.src = m.src;
        holder.append(img);
        if (m.preview) { const pv = el('div', 'pill pv', 'Уменьшенная копия: файл не скачался'); pv.dataset.pv = '1'; media.append(pv); }
      }
      if (dots) {
        [...dots.children].forEach((d, k) => d.classList.toggle('on', k === i));
        pill.textContent = (i + 1) + ' из ' + c.media.length;
      }
      if (card._offer) card._offer();
    };

    const sLike = el('div', 'stamp like', 'Нравится');
    const sNope = el('div', 'stamp dislike', 'Не нравится');
    media.append(sLike, sNope);

    const cap = el('div', 'cap');
    const advRow = el('div', 'advRow');
    advRow.append(el('div', 'adv', c.adv || 'Рекламодатель не указан'), el('div', 'fmt', fmtLine(c)));
    cap.append(advRow);
    cap.append(c.text ? el('div', 'txt', c.text) : el('div', 'txt empty', 'Без подписи'));
    // низ объявления, как в ленте: заголовок, описание и кнопка; у карусели заголовок свой у каждого кадра
    const offer = el('div', 'offer');
    card._offer = () => {
      const s = (c.slides && c.slides[c._slide]) || c;
      offer.textContent = '';
      if (s.head) offer.append(el('div', 'offerHead', s.head));
      if (s.descr) offer.append(el('div', 'offerDescr', s.descr));
      if (c.cta || c.dom) {
        const line = el('div', 'offerBtn');
        if (c.cta) line.append(el('b', '', c.cta));
        if (c.dom) line.append(el('span', '', c.dom));
        offer.append(line);
      }
      offer.hidden = !offer.childNodes.length;
    };
    card._offer();
    cap.append(offer);
    const more = el('details', 'more');
    more.append(el('summary', '', 'Подробности'));
    const dl = el('dl');
    const row = (k, v) => { if (v !== '' && v != null) { const dd = el('dd'); if (v instanceof Node) dd.append(v); else dd.textContent = v; dl.append(el('dt', '', k), dd); } };
    row('Тема', c.cat);
    row('Запущено', dateRu(c.start));
    row('В показе', c.days != null ? c.days + ' ' + plural(c.days, 'день', 'дня', 'дней') : '');
    row('Объявлений с этим креативом', c.same > 1 ? String(c.same) : '');
    row('Косвенная оценка', c.label);
    const link = (href, text) => { const a = el('a', '', text); a.href = href; a.target = '_blank'; a.rel = 'noopener noreferrer'; return a; };
    if (httpUrl(c.land)) row('Куда ведёт', link(c.land, c.land.replace(/^https?:\/\//i, '').slice(0, 60)));
    if (httpUrl(c.lib)) row('Источник', link(c.lib, 'открыть в библиотеке рекламы Meta'));
    more.append(dl);
    cap.append(more);

    card.append(media, cap);
    card._show(c._slide);
    attachDrag(card);
    return card;
  }

  function playTop(card) {
    const v = $('video', card);
    if (!v) return;
    v.muted = !S.sound;
    const p = v.play();
    if (p && p.catch) {
      p.catch(() => {
        // звук без нажатия браузер может не разрешить: тогда играем без звука
        v.muted = true;
        S.sound = false;
        const snd = $('.snd', card);
        if (snd) snd.setAttribute('aria-pressed', 'false');
        v.play().catch(() => card.querySelector('.media').classList.add('isPaused'));
      });
    }
  }

  function fit() {
    const h = $('#stage').clientHeight;
    deck.style.setProperty('--mh', Math.max(200, h - 124) + 'px');
  }

  function renderDeck() {
    progress();
    if (!S.queue.length) {
      for (const [id, e] of S.els) { e.remove(); S.els.delete(id); }
      if (S.refilling) return;
      if (!S.exhausted) { refill(); return; }
      if (!S.state || !S.state.total) {
        showNote('Креативы ещё не загружены', 'Как только база появится на сервере, карточки откроются здесь. Обновите страницу позже.',
          [{ text: 'Обновить', go: () => location.reload() }]);
      } else if (S.total === 0) {
        showNote('По такому отбору карточек нет', 'Снимите отбор по формату или теме в меню.', [{ text: 'Показать всё', go: () => setFilters({ fmt: '', cat: '' }) }]);
      } else {
        const f = S.filters.fmt || S.filters.cat;
        showNote(f ? 'В этом отборе всё оценено' : 'Все креативы оценены',
          'Ответы сохранены в базе. Можно пройти карточки заново: прошлые ответы останутся.',
          [{ text: 'Итоги', go: openResults }, ...(f ? [{ text: 'Показать всё', go: () => setFilters({ fmt: '', cat: '' }) }] : []),
            { text: 'Начать сначала', cls: 'nope', go: askRestart }]);
      }
      return;
    }
    setView('deck');
    fit();
    const want = S.queue.slice(0, 2);
    const ids = new Set(want.map(c => c.id));
    for (const [id, e] of S.els) if (!ids.has(id)) { e.remove(); S.els.delete(id); }
    want.forEach((c, i) => {
      let e = S.els.get(c.id);
      if (!e) { e = buildCard(c); S.els.set(c.id, e); deck.prepend(e); }
      const wasTop = e.classList.contains('top');
      e.classList.toggle('top', i === 0);
      e.classList.toggle('next', i === 1);
      e.setAttribute('aria-hidden', String(i !== 0));
      if (i === 0 && !wasTop) {
        S.shownAt = performance.now();
        e.scrollTop = 0;
        playTop(e);
      }
      if (i === 1) { const v = $('video', e); if (v) v.pause(); }
    });
    const third = S.queue[2];
    if (third && third.media[0]) { const pre = new Image(); pre.src = third.media[0].poster || (third.media[0].t === 'image' ? third.media[0].src : ''); }
    if (S.queue.length < 4 && !S.exhausted) refill();
  }

  function setScore(n) {
    S.score = S.score === n ? null : n;
    for (const b of $('#score').children) b.setAttribute('aria-pressed', String(Number(b.dataset.s) === S.score));
  }
  function resetInputs(prefill) {
    S.score = null;
    setScore(prefill && prefill.score ? prefill.score : null);
    comment.value = prefill && prefill.comment ? prefill.comment : '';
    openComment(Boolean(comment.value), false);
    growComment();
  }
  function openComment(open, focus) {
    comment.hidden = !open;
    $('#comBtn').setAttribute('aria-expanded', String(open));
    if (open) { growComment(); if (focus) comment.focus(); }
    fit();
  }
  function growComment() {
    comment.style.height = 'auto';
    comment.style.height = Math.min(112, comment.scrollHeight + 2) + 'px';
  }

  // ---------- очередь ----------
  function refill(reset) {
    if (S.refilling && !reset) return S.refilling;
    const token = {};
    S.refillToken = token;
    if (reset) { S.queue = []; S.exhausted = false; for (const [id, e] of S.els) { e.remove(); S.els.delete(id); } }
    const skip = [...S.queue.map(c => c.id), ...S.pending.filter(a => a.rater === S.rater).map(a => a.creative_id)];
    const p = api('api/queue?' + qs({ rater: S.rater, fmt: S.filters.fmt, cat: S.filters.cat, n: 8, skip: skip.join(',') }))
      .then(r => {
        if (S.refillToken !== token) return;
        const known = new Set(S.queue.map(c => c.id));
        const fresh = r.cards.filter(c => !known.has(c.id));
        S.queue.push(...fresh);
        S.exhausted = fresh.length === 0;
        S.total = r.total;
        S.round = r.round;
        S.done = r.done + S.pending.filter(a => a.rater === S.rater && !a._again).length;
      })
      .catch(e => { if (S.refillToken === token) { S.exhausted = false; toast('Не удалось получить карточки: ' + e.message); if (!S.queue.length) showNote('Нет связи с сервером', 'Карточки не загрузились. Проверьте интернет и попробуйте ещё раз.', [{ text: 'Повторить', go: () => refill(true) }]); } })
      .finally(() => { if (S.refillToken === token) { S.refilling = null; if (app.dataset.view !== 'results') { if (S.queue.length || S.exhausted) renderDeck(); } } });
    S.refilling = p;
    return p;
  }

  function commit(verdict) {
    const c = S.queue[0];
    if (!c || app.dataset.view !== 'deck') return;
    const e = S.els.get(c.id);
    const a = {
      rater: S.rater, creative_id: c.id, verdict, score: S.score, comment: comment.value.trim(),
      view_ms: Math.min(3600000, Math.round(performance.now() - S.shownAt)), slide: c._slide || 0, cid: uid(),
    };
    if (c._again) a._again = true;
    S.pending.push(a);
    store.set('kr_pending', S.pending);
    flush();
    if (!c._again) S.done += 1;
    S.queue.shift();
    S.els.delete(c.id);
    if (e) {
      const v = $('video', e);
      if (v) v.pause();
      const st = $('.stamp.' + verdict, e);
      if (st) st.style.opacity = 1;
      e.classList.remove('drag', 'top');
      e.style.transform = '';
      void e.offsetWidth;
      e.classList.add('gone', verdict);
      setTimeout(() => e.remove(), 420);
    }
    resetInputs();
    if (document.activeElement === comment) comment.blur();
    renderDeck();
  }

  async function undo() {
    if (app.dataset.view !== 'deck' && app.dataset.view !== 'note') return;
    $('#undo').disabled = true;
    try {
      if (!(await flushed())) { toast('Нет связи: вернуть карточку пока нельзя'); return; }
      const r = await api('api/undo', { body: { rater: S.rater } });
      if (r.card) {
        S.queue = S.queue.filter(c => c.id !== r.card.id);
        const old = S.els.get(r.card.id);
        if (old) { old.remove(); S.els.delete(r.card.id); }
        S.queue.unshift(r.card);
        S.done = Math.max(0, S.done - 1);
        S.exhausted = false;
        renderDeck();
        resetInputs(r.answer);
      }
    } catch (e) {
      toast(e.status === 404 ? 'В этом круге ещё нет ответов' : 'Не получилось вернуть: ' + e.message);
    } finally { progress(); }
  }

  // ---------- жесты ----------
  function paint(card, dx) {
    const w = card.offsetWidth || 1;
    const rot = Math.max(-15, Math.min(15, dx / w * 24));
    card.style.transform = dx ? `translateX(${dx}px) rotate(${rot}deg)` : '';
    const k = Math.min(1, Math.abs(dx) / (w * 0.26));
    $('.stamp.like', card).style.opacity = dx > 0 ? k : 0;
    $('.stamp.dislike', card).style.opacity = dx < 0 ? k : 0;
  }

  function tap(card, e) {
    const media = e.target.closest('.media');
    if (!media) return;
    const c = card._c, r = media.getBoundingClientRect(), x = (e.clientX - r.left) / r.width;
    if (c.media.length > 1) {
      if (x < 0.3 && c._slide > 0) return card._show(c._slide - 1);
      if (x > 0.7 && c._slide < c.media.length - 1) return card._show(c._slide + 1);
    }
    const v = $('video', media);
    if (v) { if (v.paused) v.play().catch(() => {}); else v.pause(); return; }
    const img = $('img', media);
    if (img) { $('#zoomImg').src = img.currentSrc || img.src; $('#zoom').showModal(); }
  }

  function attachDrag(card) {
    let pid = null, sx = 0, sy = 0, dx = 0, t0 = 0, mode = null, dragged = 0;
    card.addEventListener('pointerdown', e => {
      if (e.button) return;
      if (!card.classList.contains('top')) return;
      if (e.target.closest('a,button,summary,input,textarea')) return;
      if (e.pointerType === 'mouse' && !e.target.closest('.media')) return;
      pid = e.pointerId; sx = e.clientX; sy = e.clientY; dx = 0; t0 = performance.now(); mode = null;
    });
    card.addEventListener('pointermove', e => {
      if (e.pointerId !== pid) return;
      dx = e.clientX - sx;
      const dy = e.clientY - sy;
      if (!mode) {
        if (Math.abs(dx) > 10 && Math.abs(dx) > Math.abs(dy) * 1.15) {
          mode = 'x';
          try { card.setPointerCapture(pid); } catch (err) { /* указатель уже отпущен */ }
          card.classList.add('drag');
        } else if (Math.abs(dy) > 10) mode = 'y';
      }
      if (mode === 'x') { e.preventDefault(); paint(card, dx); }
    });
    const end = e => {
      if (e.pointerId !== pid) return;
      pid = null;
      if (mode === 'x') {
        card.classList.remove('drag');
        const w = card.offsetWidth || 1, speed = Math.abs(dx) / Math.max(1, performance.now() - t0);
        dragged = performance.now();
        if (e.type === 'pointerup' && (Math.abs(dx) > Math.min(120, w * 0.3) || (speed > 0.6 && Math.abs(dx) > 36))) commit(dx > 0 ? 'like' : 'dislike');
        else paint(card, 0);
      }
      mode = null;
    };
    card.addEventListener('pointerup', end);
    card.addEventListener('pointercancel', end);
    // нажатие без сдвига: листание карусели, пауза ролика, увеличение картинки
    card.addEventListener('click', e => {
      if (performance.now() - dragged < 400 || !card.classList.contains('top')) return;
      if (e.target.closest('a,button,summary,input,textarea')) return;
      tap(card, e);
    });
  }

  // ---------- меню, отбор, круги ----------
  function chip(text, count, pressed, go) {
    const b = el('button', 'chip', text);
    b.type = 'button';
    if (count != null) b.append(el('small', '', nf(count)));
    b.setAttribute('aria-pressed', String(pressed));
    b.addEventListener('click', go);
    return b;
  }
  function setFilters(f) {
    S.filters = f;
    store.set('kr_filters', f);
    if ($('#menu').open) fillMenu();
    refill(true);
  }
  function fillMenu() {
    const st = S.state || { fmts: [], cats: [], total: 0 };
    $('#menuWho').textContent = S.rater;
    const fc = $('#fmtChips'), cc = $('#catChips');
    fc.textContent = '';
    cc.textContent = '';
    const FMT = { 'картинка': 'Картинки', 'видео': 'Видео', 'карусель': 'Карусели' };
    if (st.fmts.length > 1) {
      fc.append(chip('Все форматы', st.total, !S.filters.fmt, () => setFilters({ ...S.filters, fmt: '' })));
      for (const f of st.fmts) fc.append(chip(FMT[f.name] || f.name, f.count, S.filters.fmt === f.name, () => setFilters({ ...S.filters, fmt: f.name })));
    }
    if (st.cats.length > 1) {
      cc.append(chip('Все темы', null, !S.filters.cat, () => setFilters({ ...S.filters, cat: '' })));
      for (const c of st.cats) cc.append(chip(c.name.charAt(0).toUpperCase() + c.name.slice(1), c.count, S.filters.cat === c.name, () => setFilters({ ...S.filters, cat: c.name })));
    }
    $('#menu .groupName').hidden = st.fmts.length < 2 && st.cats.length < 2;
    $('#menuFine').textContent = 'Каждая карточка показывается один раз. Все ответы, включая отменённые и прошлых кругов, хранятся в базе на сервере.';
  }
  async function openMenu() {
    fillMenu();
    $('#menu').showModal();
    try { S.state = await api('api/state?' + qs({ rater: S.rater })); fillMenu(); } catch (e) { /* покажем то, что уже есть */ }
  }

  function confirmBox(title, text, yes) {
    return new Promise(res => {
      const d = $('#confirm');
      $('#confirmTitle').textContent = title;
      $('#confirmText').textContent = text;
      $('#confirmYes span').textContent = yes;
      const done = v => { d.close(); $('#confirmYes').onclick = $('#confirmNo').onclick = d.oncancel = null; res(v); };
      $('#confirmYes').onclick = () => done(true);
      $('#confirmNo').onclick = () => done(false);
      d.oncancel = () => done(false);
      d.showModal();
    });
  }
  async function askRestart() {
    if ($('#menu').open) $('#menu').close();
    const ok = await confirmBox('Начать сначала?', 'Все карточки пойдут заново, с первой. Прошлые ответы никуда не денутся: они останутся в базе как предыдущий круг.', 'Начать сначала');
    if (!ok) return;
    try {
      if (!(await flushed())) { toast('Нет связи: сначала должны уйти прошлые ответы'); return; }
      const me = await api('api/restart', { body: { rater: S.rater } });
      S.round = me.round;
      await refill(true);
      toast('Новый круг: ' + me.round);
    } catch (e) { toast('Не получилось: ' + e.message); }
  }

  // ---------- кто оценивает ----------
  function askWho(canCancel) {
    const d = $('#who'), chips = $('#whoChips');
    chips.textContent = '';
    for (const r of (S.state && S.state.raters) || []) {
      chips.append(chip(r.name, r.done_all_rounds, r.name === S.rater, () => pickRater(r.name)));
    }
    $('#whoName').value = '';
    d.oncancel = e => { if (!canCancel) e.preventDefault(); };
    d.showModal();
    if (!chips.children.length) $('#whoName').focus();
  }
  async function pickRater(name) {
    name = (name || '').trim();
    if (!name) { $('#whoName').focus(); return; }
    try {
      const me = await api('api/rater', { body: { name } });
      S.rater = me.name;
      store.set('kr_rater', S.rater);
      if ($('#who').open) $('#who').close();
      if ($('#menu').open) $('#menu').close();
      await start();
    } catch (e) { toast(e.message); }
  }

  // ---------- итоги ----------
  const R = { verdict: '', rounds: 'cur', offset: 0 };
  async function openResults() {
    if ($('#menu').open) $('#menu').close();
    await flushed();
    R.offset = 0;
    setView('results');
    results.textContent = '';
    results.append(el('p', 'fine', 'Загружаю ответы...'));
    await loadResults(true);
  }
  async function loadResults(fresh) {
    let r;
    try {
      r = await api('api/results?' + qs({ rater: S.rater, verdict: R.verdict, rounds: R.rounds, offset: R.offset, limit: 60 }));
    } catch (e) { results.textContent = ''; results.append(el('p', 'fine', 'Не удалось загрузить ответы: ' + e.message)); return; }
    if (fresh) {
      results.textContent = '';
      const head = el('div', 'resHead');
      head.append(el('h2', '', 'Итоги: ' + S.rater));
      const back = el('button', 'act ghost');
      back.type = 'button';
      back.style.height = '40px';
      back.append(el('span', '', 'К карточкам'));
      back.addEventListener('click', () => { S.exhausted = false; renderDeck(); });
      head.append(back);
      const s = r.summary, sum = el('div', 'sum');
      const cell = (n, label) => { const d = el('div'); d.append(el('b', '', n), el('span', '', label)); return d; };
      sum.append(cell(nf(s.like), 'нравится'), cell(nf(s.dislike), 'не нравится'), cell(nf(s.skip), 'пропущено'),
        cell(s.avg_score == null ? 'нет' : String(s.avg_score).replace('.', ','), 'средний балл'));
      const chips = el('div', 'chips');
      const setV = v => { R.verdict = v; R.offset = 0; loadResults(true); };
      chips.append(chip('Все', null, R.verdict === '', () => setV('')), chip('Нравится', null, R.verdict === 'like', () => setV('like')),
        chip('Не нравится', null, R.verdict === 'dislike', () => setV('dislike')), chip('Пропущено', null, R.verdict === 'skip', () => setV('skip')));
      if (r.round > 1) chips.append(chip(R.rounds === 'all' ? 'Все круги' : 'Круг ' + r.round, null, R.rounds === 'all', () => { R.rounds = R.rounds === 'all' ? 'cur' : 'all'; R.offset = 0; loadResults(true); }));
      const list = el('div', 'resList');
      list.id = 'resList';
      results.append(head, sum, chips, list);
      if (!r.items.length) list.append(el('p', 'fine', 'Здесь пока пусто.'));
    }
    const list = $('#resList');
    const moreBtn = $('#resMore');
    if (moreBtn) moreBtn.remove();
    for (const it of r.items) {
      const b = el('button', 'resItem');
      b.type = 'button';
      b.title = 'Открыть карточку и оценить заново';
      let th;
      if (it.thumb) { th = el('img', 'th'); th.alt = ''; th.loading = 'lazy'; th.src = it.thumb; } else th = el('div', 'th none', 'ролик');
      const body = el('div'), meta = el('div', 'resMeta');
      meta.append(el('span', 'mark ' + it.verdict, VERDICT_RU[it.verdict] || it.verdict));
      if (it.score) meta.append(el('span', 'resScore', 'балл ' + it.score));
      meta.append(el('span', 'resWhen', it.at.slice(0, 16)));
      body.append(meta, el('div', 'resAdv', it.card.adv || 'Рекламодатель не указан'));
      if (it.comment) body.append(el('div', 'resCom', it.comment));
      b.append(th, body);
      b.addEventListener('click', () => {
        const c = it.card;
        c._again = true;
        S.queue = S.queue.filter(x => x.id !== c.id);
        const old = S.els.get(c.id);
        if (old) { old.remove(); S.els.delete(c.id); }
        S.queue.unshift(c);
        renderDeck();
        resetInputs({ score: it.score, comment: it.comment });
        toast('Новый ответ заменит прежний');
      });
      list.append(b);
    }
    if (r.more) {
      const m = el('button', 'act ghost');
      m.id = 'resMore';
      m.type = 'button';
      m.style.marginTop = '10px';
      m.append(el('span', '', 'Показать ещё'));
      m.addEventListener('click', () => { R.offset += 60; loadResults(false); });
      results.append(m);
    }
  }

  // ---------- запуск ----------
  async function start() {
    S.state = await api('api/state?' + qs({ rater: S.rater }));
    if (!S.rater) { setView('note'); note.textContent = ''; askWho(false); return; }
    const me = S.state.me || await api('api/rater', { body: { name: S.rater } });
    if (me.name !== S.rater) {  // второе имя того же человека: дальше работаем под основным
      for (const a of S.pending) if (a.rater === S.rater) a.rater = me.name;
      S.rater = me.name;
      store.set('kr_rater', S.rater);
      store.set('kr_pending', S.pending);
    }
    await flush();
    await refill(true);
  }

  function wire() {
    $('#like').addEventListener('click', () => commit('like'));
    $('#nope').addEventListener('click', () => commit('dislike'));
    $('#skip').addEventListener('click', () => commit('skip'));
    $('#undo').addEventListener('click', undo);
    $('#menuBtn').addEventListener('click', openMenu);
    $('#mResults').addEventListener('click', openResults);
    $('#mRestart').addEventListener('click', askRestart);
    $('#mWho').addEventListener('click', () => { $('#menu').close(); askWho(true); });
    $('#mExport').addEventListener('click', () => { flush(); });
    $('#score').addEventListener('click', e => { const b = e.target.closest('button'); if (b) setScore(Number(b.dataset.s)); });
    comment.addEventListener('input', growComment);
    $('#comBtn').addEventListener('click', () => {
      const open = comment.hidden;
      if (!open && comment.value.trim()) { comment.focus(); return; }
      openComment(open, true);
    });
    comment.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); comment.blur(); } });
    $('#whoForm').addEventListener('submit', e => { e.preventDefault(); pickRater($('#whoName').value); });
    $('#zoom').addEventListener('click', () => $('#zoom').close());
    for (const d of document.querySelectorAll('dialog.sheet')) {
      d.addEventListener('click', e => { if (e.target === d && d.id !== 'who' && d.id !== 'confirm') d.close(); });
    }
    document.addEventListener('keydown', e => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (document.querySelector('dialog[open]')) return;
      if (e.target.closest && e.target.closest('input,textarea')) { if (e.key === 'Escape') e.target.blur(); return; }
      if (e.key === 'Backspace' && app.dataset.view === 'note') { e.preventDefault(); undo(); return; }
      if (app.dataset.view !== 'deck') return;
      if (e.key === 'ArrowRight') { e.preventDefault(); commit('like'); }
      else if (e.key === 'ArrowLeft') { e.preventDefault(); commit('dislike'); }
      else if (/^[1-5]$/.test(e.key)) setScore(Number(e.key));
      else if (e.key === 'Backspace') { e.preventDefault(); undo(); }
    });
    window.addEventListener('resize', fit);
    window.addEventListener('online', flush);
    document.addEventListener('visibilitychange', () => {
      const top = S.queue[0] && S.els.get(S.queue[0].id);
      const v = top && $('video', top);
      if (document.hidden) { if (v) v.pause(); } else { flush(); if (v && app.dataset.view === 'deck') playTop(top); }
    });
  }

  async function boot() {
    wire();
    const u = new URLSearchParams(location.search).get('u');
    if (u && u.trim()) { S.rater = u.trim().slice(0, 40); store.set('kr_rater', S.rater); }
    if (location.search) history.replaceState(null, '', location.pathname);
    try { await start(); } catch (e) {
      showNote('Нет связи с сервером', 'Страница не смогла получить данные: ' + e.message, [{ text: 'Повторить', go: () => location.reload() }]);
    }
  }
  boot();
})();
