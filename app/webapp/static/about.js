/* KIUT Anonymous — v7 "About": version, what is new, release history and plans. */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, icon, haptic, api, ui } = K;

  function versionLabel() {
    return 'v' + ((K.state.config && K.state.config.version) || '7.0');
  }

  function paintVersion() {
    const v = versionLabel();
    const a = $('about-version');
    if (a) a.textContent = v;
    const note = $('app-version-note');
    if (note) note.textContent = 'KIUT Anonymous · ' + v;
  }

  function fmtDate(iso) {
    if (!iso) return '';
    const d = new Date(iso + 'T12:00:00');
    return isNaN(d.getTime()) ? '' : d.toLocaleDateString(K.state.lang === 'en' ? 'en-GB' : (K.state.lang === 'ru' ? 'ru-RU' : 'uz-UZ'),
      { day: 'numeric', month: 'long', year: 'numeric' });
  }

  function title(text) {
    const t = el('div', 'section-title');
    t.appendChild(el('span', null, text));
    return t;
  }

  function releaseCard(r, latest) {
    const card = el('div', 'about-release' + (latest ? ' is-latest' : ''));
    const head = el('div', 'about-release__head');
    head.appendChild(el('b', 'about-release__ver', 'v' + r.version));
    if (latest) head.appendChild(el('span', 'about-pill about-pill--new', S('app_about_latest')));
    if (r.date) head.appendChild(el('small', 'about-release__date', fmtDate(r.date)));
    card.appendChild(head);
    const list = el('ul', 'about-list');
    r.items.forEach((item) => {
      const li = el('li');
      li.appendChild(icon('check'));
      li.appendChild(el('span', null, item));
      list.appendChild(li);
    });
    card.appendChild(list);
    return card;
  }

  function open() {
    K.openPage(S('app_about'), async (body, page) => {
      page.el.classList.add('page--about');
      const hero = el('div', 'about-hero');
      const logo = el('div', 'about-hero__logo');
      logo.appendChild(icon('mask'));
      hero.appendChild(logo);
      hero.appendChild(el('b', 'about-hero__name', 'KIUT Anonymous'));
      const ver = el('span', 'about-hero__ver', versionLabel());
      hero.appendChild(ver);
      hero.appendChild(el('p', 'about-hero__text', S('app_about_lead')));
      const stats = el('div', 'about-stats');
      hero.appendChild(stats);
      body.appendChild(hero);
      const rest = el('div');
      rest.appendChild(ui.skeleton(3));
      body.appendChild(rest);

      let data;
      try { data = await api('/api/about'); } catch (err) { rest.textContent = ''; ui.showError(err); return; }
      rest.textContent = '';
      ver.textContent = 'v' + data.version + (data.released ? ' · ' + fmtDate(data.released) : '');
      [[data.stats.users, 'app_about_users'], [data.stats.online, 'app_about_online'], [data.changelog.length, 'app_about_releases']]
        .forEach(([n, key]) => {
          const s = el('div', 'about-stat');
          s.append(el('b', null, Number(n || 0).toLocaleString('ru-RU').replace(/,/g, ' ')), el('small', null, S(key)));
          stats.appendChild(s);
        });

      // What is new (latest release)
      const [latest, ...older] = data.changelog;
      if (latest) {
        rest.appendChild(title(S('app_about_whats_new')));
        rest.appendChild(releaseCard(latest, true));
      }

      // Coming next (plans, honestly labelled)
      rest.appendChild(title(S('app_about_roadmap')));
      rest.appendChild(el('p', 'fine about-note', S('app_about_roadmap_note')));
      const plan = el('div', 'about-roadmap');
      data.roadmap.forEach((r) => {
        const item = el('div', 'about-plan');
        const ic = el('span', 'about-plan__icon');
        ic.appendChild(icon(r.icon || 'sparkle'));
        const txt = el('div', 'about-plan__text');
        const head = el('div', 'about-plan__head');
        head.append(el('b', null, r.title), el('span', 'about-pill about-pill--' + r.status, S('app_about_status_' + r.status)));
        txt.append(head, el('small', null, r.text));
        item.append(ic, txt);
        plan.appendChild(item);
      });
      rest.appendChild(plan);
      rest.appendChild(ui.button(S('app_about_suggest'), 'btn--soft btn--block about-suggest', () => {
        haptic('light');
        if (K.support) K.support.open('suggestion');
      }, 'send'));

      // History
      if (older.length) {
        rest.appendChild(title(S('app_about_history')));
        const hist = el('div', 'about-history');
        older.forEach((r) => hist.appendChild(releaseCard(r, false)));
        rest.appendChild(hist);
      }

      // Links
      rest.appendChild(title(S('app_about_more')));
      const links = el('div', 'list');
      const link = (ic, key, fn) => {
        const b = el('button', 'list__item');
        b.type = 'button';
        const i = el('span', 'list__icon');
        i.appendChild(icon(ic));
        const chev = icon('chevron');
        chev.setAttribute('class', 'list__chev');
        b.append(i, el('span', 'list__label', S(key)), chev);
        b.addEventListener('click', fn);
        links.appendChild(b);
      };
      link('send', 'app_support', () => K.support && K.support.open());
      link('book', 'app_rules', () => K.richSheet('app_rules', 'rules'));
      link('shield', 'app_privacy', () => K.richSheet('app_privacy', 'privacy'));
      rest.appendChild(links);
      rest.appendChild(el('p', 'footer-note', S('app_about_made')));
    });
  }

  K.hooks.main.push(paintVersion);
  K.about = { open };
  document.addEventListener('DOMContentLoaded', () => {
    paintVersion();
    const b = $('open-about');
    if (b) b.addEventListener('click', open);
    const n = $('app-version-note');
    if (n) n.addEventListener('click', open);
  });
})();
