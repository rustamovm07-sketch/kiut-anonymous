/* KIUT Anonymous v9 — frequently asked questions and the KIUT programme picker
   (ISE, BMA, BAN, IER, UZB ... grouped by faculty, searchable). */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, icon, haptic, ui, state } = K;

  const has = (key) => state.strings && state.strings[key] != null;

  /* ------------------------------------------------------------- FAQ */

  // category -> question numbers (app_faq_q_N / app_faq_a_N in the locale files)
  const FAQ = [
    ['start', [1, 2, 3]],
    ['chat', [4, 5, 6, 7, 8, 9]],
    ['photos', [10, 11, 12]],
    ['posts', [13, 14]],
    ['profile', [15, 16]],
    ['premium', [17, 18, 19]],
    ['safety', [20, 21, 22]],
    ['groups', [23, 24]],
  ];

  function faqVars() {
    const c = state.config || {};
    const free = c.history_hours || 24;
    const premium = c.history_hours_premium || 120;
    return {
      free_chats: c.free_chats || 5, premium_chats: c.premium_chats || 20, searches: c.free_hourly_searches || 4,
      history_free: free, history_premium_days: Math.round(premium / 24),
      stories_free: c.free_stories || 3, stories_premium: c.premium_stories || 15,
      post_limit: c.post_limit || 5, post_limit_premium: c.post_limit_premium || 15,
    };
  }

  function norm(text) { return String(text || '').toLowerCase().replace(/[ʻʼ'`‘’]/g, ''); }

  function faqItem(n, vars) {
    const item = el('div', 'faq-item');
    const q = el('button', 'faq-item__q');
    q.type = 'button';
    q.append(el('span', null, S('app_faq_q_' + n)), icon('chevron'));
    const a = el('div', 'faq-item__a');
    a.appendChild(el('p', null, S('app_faq_a_' + n, vars)));
    q.addEventListener('click', () => {
      const open = item.classList.toggle('is-open');
      q.setAttribute('aria-expanded', open ? 'true' : 'false');
      haptic('light');
    });
    q.setAttribute('aria-expanded', 'false');
    item.append(q, a);
    item.dataset.search = norm(S('app_faq_q_' + n) + ' ' + S('app_faq_a_' + n, vars));
    return item;
  }

  function openFaq(category) {
    K.openPage(S('app_faq'), (body, page) => {
      page.el.classList.add('page--faq');
      const vars = faqVars();
      const hero = el('div', 'faq-hero');
      const art = el('div', 'faq-hero__icon');
      art.appendChild(icon('question'));
      const txt = el('div');
      txt.append(el('b', null, S('app_faq_title')), el('small', null, S('app_faq_lead')));
      hero.append(art, txt);
      body.appendChild(hero);

      const search = ui.textInput('', 60, S('app_faq_search'));
      search.classList.add('faq-search');
      body.appendChild(search);

      let current = category || 'all';
      const cats = [['all', S('app_all')]].concat(FAQ.map(([key]) => [key, S('app_faq_cat_' + key)]));
      body.appendChild(ui.chips(cats, current, (v) => { current = v; paint(); }));

      const list = el('div', 'faq-list');
      body.appendChild(list);
      const empty = el('p', 'muted faq-empty', S('app_faq_empty'));
      body.appendChild(empty);

      const more = el('div', 'faq-more');
      more.append(el('b', null, S('app_faq_more')), el('small', null, S('app_faq_more_sub')));
      more.appendChild(ui.button(S('app_support'), 'btn--primary btn--block', () => {
        if (K.support) K.support.open();
      }, 'send'));
      body.appendChild(more);

      function paint() {
        const query = norm((search.value || '').trim());
        list.textContent = '';
        let shown = 0;
        FAQ.forEach(([key, numbers]) => {
          if (current !== 'all' && current !== key && !query) return;
          const items = numbers.map((n) => faqItem(n, vars)).filter((it) => !query || it.dataset.search.includes(query));
          if (!items.length) return;
          const head = el('div', 'section-title');
          head.appendChild(el('span', null, S('app_faq_cat_' + key)));
          list.appendChild(head);
          const group = el('div', 'faq-group');
          items.forEach((it) => group.appendChild(it));
          list.appendChild(group);
          shown += items.length;
          if (query && items.length === 1) items[0].classList.add('is-open');
        });
        empty.hidden = shown > 0;
      }
      search.addEventListener('input', paint);
      paint();
    });
  }

  /* ------------------------------------------------ programme picker */

  // "ISE" (the short code students use) and the full name in the reader's language.
  function facCode(code) { return code ? S('fac_' + code) : ''; }
  function facName(code) { return code && has('fac_name_' + code) ? S('fac_name_' + code) : facCode(code); }
  function facLabel(code) {
    if (!code) return '';
    return has('fac_name_' + code) ? facCode(code) + ' · ' + facName(code) : facCode(code);
  }

  function groupsFrom(opts) {
    const groups = (opts && opts.faculty_groups) || [];
    if (groups.length) return groups;
    const items = ((opts && opts.faculties) || []).filter((f) => f !== 'other');
    return items.length ? [{ key: '', items }] : [];
  }

  /* Opens the searchable list. `opts`: { groups, value, noneLabel, onPick } */
  function pickFaculty(opts) {
    K.openPage(S('app_faculty_pick'), (body, page) => {
      page.el.classList.add('page--faculty');
      const search = ui.textInput('', 40, S('app_faculty_search'));
      search.classList.add('faq-search');
      body.appendChild(search);
      const list = el('div', 'fac-list');
      body.appendChild(list);
      const empty = el('p', 'muted faq-empty', S('app_faculty_none_found'));
      body.appendChild(empty);

      function row(code, label, sub) {
        const b = el('button', 'fac-row' + (code === (opts.value || '') ? ' is-selected' : ''));
        b.type = 'button';
        if (code && code !== 'other') b.appendChild(el('span', 'fac-row__code', facCode(code)));
        const t = el('span', 'fac-row__text');
        t.appendChild(el('b', null, label));
        if (sub) t.appendChild(el('small', null, sub));
        b.appendChild(t);
        if (code === (opts.value || '')) b.appendChild(icon('check'));
        b.addEventListener('click', () => {
          haptic('light');
          K.closePage();
          opts.onPick(code || null);
        });
        return b;
      }

      function paint() {
        const q = norm((search.value || '').trim());
        list.textContent = '';
        let shown = 0;
        if (!q && opts.noneLabel) { list.appendChild(row('', opts.noneLabel)); }
        opts.groups.forEach((g) => {
          const items = g.items.filter((code) => !q || norm(facCode(code) + ' ' + facName(code) + ' ' + (g.key ? S('fac_group_' + g.key) : '')).includes(q));
          if (!items.length) return;
          if (g.key) {
            const head = el('div', 'section-title');
            head.appendChild(el('span', null, S('fac_group_' + g.key)));
            list.appendChild(head);
          }
          const box = el('div', 'fac-group');
          items.forEach((code) => box.appendChild(row(code, facName(code))));
          list.appendChild(box);
          shown += items.length;
        });
        if (!q || norm(S('fac_other')).includes(q)) { list.appendChild(row('other', S('fac_other'), S('app_faculty_other_hint'))); shown += 1; }
        empty.hidden = shown > 0;
      }
      search.addEventListener('input', paint);
      paint();
    });
  }

  /* A form field: shows the chosen programme, opens the picker. */
  function facultyField(value, onChange, opts) {
    opts = opts || {};
    const groups = groupsFrom(opts.options);
    const field = el('button', 'fac-field');
    field.type = 'button';
    function paint(v) {
      field.textContent = '';
      const t = el('span', 'fac-field__text');
      if (v) {
        if (v !== 'other' && has('fac_name_' + v)) t.appendChild(el('span', 'fac-row__code', facCode(v)));
        t.appendChild(el('b', null, v === 'other' ? S('fac_other') : facName(v)));
      } else t.appendChild(el('b', 'is-placeholder', opts.noneLabel || S('app_not_set')));
      field.append(t, icon('chevron'));
    }
    paint(value);
    field.addEventListener('click', () => pickFaculty({
      groups, value, noneLabel: opts.noneLabel || S('app_not_set'),
      onPick: (v) => { value = v; paint(v); onChange(v); },
    }));
    return field;
  }

  /* Inside a sheet (filters) a page would open behind it: the phone's own list instead,
     grouped by faculty (<optgroup>). */
  function facultySelect(value, onChange, opts) {
    opts = opts || {};
    const wrap = el('label', 'fac-select');
    const select = el('select');
    const add = (parent, code, label) => {
      const o = el('option', null, label);
      o.value = code;
      if (code === (value || '')) o.selected = true;
      parent.appendChild(o);
    };
    add(select, '', opts.noneLabel || S('app_any'));
    groupsFrom(opts.options).forEach((g) => {
      const parent = g.key ? el('optgroup') : select;
      if (g.key) { parent.label = S('fac_group_' + g.key); select.appendChild(parent); }
      g.items.forEach((code) => add(parent, code, has('fac_name_' + code) ? facCode(code) + ' — ' + facName(code) : facCode(code)));
    });
    add(select, 'other', S('fac_other'));
    select.addEventListener('change', () => onChange(select.value || null));
    wrap.append(select, icon('chevron'));
    return wrap;
  }

  K.faq = { open: openFaq };
  K.facultyField = facultyField;
  K.facultySelect = facultySelect;
  K.facultyLabel = facLabel;

  document.addEventListener('DOMContentLoaded', () => {
    const b = $('open-faq');
    if (b) b.addEventListener('click', () => openFaq());
  });
})();
