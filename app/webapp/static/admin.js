/* KIUT Anonymous — admin panel (visible to moderators and admins; every action is checked on the server). */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, icon, haptic, toast, api, ui } = K;

  const SECTIONS = [
    ['stats', 'chart', 'stats'], ['queue', 'inbox', 'moderate'], ['reports', 'flag', 'reports'],
    ['support', 'send', 'support'], ['users', 'users', 'users'], ['growth', 'flame', 'growth'],
    ['payments', 'star', 'payments'], ['announce', 'bell', 'announce'],
    ['ads', 'megaphone', 'ads'], ['broadcast', 'send', 'broadcast'], ['logs', 'list', 'logs'],
    // v17: every running chat (write to anyone), disk / cache cleanup
    ['allchats', 'chat', 'chats'], ['maintenance', 'gear', 'cleanup'],
    // v21 campus (campus_admin.js): Student Voice, its statistics, events, market, study hub, KIUT news
    ['voice', 'megaphone', 'voice'], ['vstats', 'chart', 'voice_stats'], ['events', 'calendar', 'events'],
    ['market', 'gift', 'market'], ['study', 'book', 'study'], ['news', 'globe', 'news'],
    // v23 bonus quests (quests.js): channel / Instagram / story tasks with rewards, screenshots, daily reminder
    ['quests', 'star', 'quests'],
    // v24 (mafia.js): the Mafia game (host it, group rewards, past games) and "gift to everyone"
    ['mafia', 'users', 'mafia'], ['giftall', 'gift', 'gift_all'],
    // v24 audit: system health, protection counters, blocked addresses, recent errors
    ['security', 'shield', 'security'],
  ];
  let perms = [];
  let navEl = null;

  // Red badges on "Moderation" and "Reports" with the amount of waiting work.
  async function refreshCounts() {
    if (!navEl || !perms.includes('stats')) return;
    try {
      const c = await api('/api/admin/counts');
      [['queue', c.pending], ['reports', c.reports], ['support', c.support], ['voice', c.voice], ['events', c.events], ['quests', c.quests || 0]].forEach(([key, n]) => {
        const item = navEl.querySelector('[data-key="' + key + '"]');
        if (!item) return;
        let badge = item.querySelector('.count-badge');
        if (!badge) { badge = el('span', 'count-badge'); item.appendChild(badge); }
        badge.textContent = n > 99 ? '99+' : String(n);
        badge.hidden = !n;
      });
      if (K.home) K.home.loadAdminBadge();
    } catch (_) { /* badges are a hint only */ }
  }

  function openAdmin() {
    K.openPage(S('app_admin_panel'), async (body, page) => {
      page.el.classList.add('page--admin');
      body.appendChild(ui.skeleton(2));
      try {
        const me = await api('/api/admin/me');
        perms = me.permissions;
        body.textContent = '';
        const role = el('div', 'role-chip');
        role.appendChild(icon('shield'));
        role.appendChild(el('span', null, S('app_role_' + me.role)));
        page.actions.appendChild(role);
        const allowed = SECTIONS.filter((s) => perms.includes(s[2]));
        const nav = el('div', 'admin-nav');
        const view = el('div', 'admin-view');
        allowed.forEach(([key, ic]) => {
          const b = el('button', 'admin-nav__item');
          b.type = 'button';
          b.dataset.key = key;
          b.append(icon(ic), el('span', null, S('app_admin_' + key)));
          b.addEventListener('click', () => { haptic('select'); show(key); });
          nav.appendChild(b);
        });
        body.append(nav, view);
        navEl = nav;
        refreshCounts();
        const show = (key) => {
          nav.querySelectorAll('.admin-nav__item').forEach((x) => {
            x.classList.toggle('is-active', x.dataset.key === key);
            // Scroll only the nav strip (scrollIntoView would also shift the page sideways).
            if (x.dataset.key === key) nav.scrollTo({ left: x.offsetLeft - (nav.clientWidth - x.offsetWidth) / 2, behavior: 'smooth' });
          });
          view.textContent = '';
          const own = ({ stats, queue, reports, support, users, growth, payments, announce, ads, broadcast, logs, allchats: allChats, maintenance, security })[key];
          const campusView = K.adminCampus && K.adminCampus[key];
          (own || campusView)(view, perms);
        };
        if (allowed.length) show(allowed[0][0]);
      } catch (err) { body.textContent = ''; ui.showError(err); }
    });
  }

  function loading(view) { view.textContent = ''; view.appendChild(ui.skeleton(3)); }
  function fail(view, err) { view.textContent = ''; ui.showError(err); }
  function num(n) { return Number(n || 0).toLocaleString('ru-RU').replace(/,/g, ' '); }

  /* ------------------------------------------------------------ stats */

  /* Trend charts: small multiples, one single-series bar chart per metric (different scales,
   * so never a shared or dual axis). Title names the series; a readout line acts as the tooltip;
   * a table view lists every value. */
  const TREND_METRICS = [['users', 'app_trend_users'], ['posts', 'app_trend_posts'], ['chats', 'app_trend_chats'], ['reports', 'app_trend_reports']];
  const SVG_NS = 'http://www.w3.org/2000/svg';

  function dayLabel(isoDay) {
    const d = new Date(isoDay + 'T00:00:00');
    return d.toLocaleDateString(K.state.lang === 'en' ? 'en-GB' : 'ru-RU', { day: '2-digit', month: '2-digit' });
  }

  function barPath(x, y, w, h, r) {
    // Bar anchored on the baseline, rounded only at its data end (the top).
    r = Math.min(r, w / 2, h);
    return 'M' + x + ',' + (y + h) + 'V' + (y + r) + 'Q' + x + ',' + y + ' ' + (x + r) + ',' + y +
      'H' + (x + w - r) + 'Q' + (x + w) + ',' + y + ' ' + (x + w) + ',' + (y + r) + 'V' + (y + h) + 'Z';
  }

  function sparkCard(titleKey, values, days) {
    const card = el('div', 'chart-card');
    const total = values.reduce((a, b) => a + b, 0);
    card.appendChild(el('span', 'chart-card__title', S(titleKey)));
    card.appendChild(el('b', 'chart-card__value', num(total)));
    const read = el('span', 'chart-card__read');
    const resetRead = () => {
      read.textContent = '';
      read.append(S('app_trend_today') + ': ');
      read.appendChild(el('b', null, num(values[values.length - 1])));
    };
    resetRead();
    card.appendChild(read);

    const W = 140; const H = 58; const gap = 2;
    const bw = (W - gap * (values.length - 1)) / values.length;
    const max = Math.max(1, ...values);
    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('class', 'spark');
    svg.setAttribute('viewBox', '0 0 ' + W + ' ' + H);
    svg.setAttribute('preserveAspectRatio', 'none');
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', S(titleKey) + ': ' + values.join(', '));
    const bars = values.map((v, i) => {
      const h = v ? Math.max(3, (v / max) * (H - 4)) : 0;
      const x = i * (bw + gap);
      const bar = document.createElementNS(SVG_NS, 'path');
      bar.setAttribute('class', 'bar');
      if (h) bar.setAttribute('d', barPath(x, H - h, bw, h, 2));
      svg.appendChild(bar);
      return bar;
    });
    const base = document.createElementNS(SVG_NS, 'line');
    base.setAttribute('class', 'base');
    base.setAttribute('x1', '0'); base.setAttribute('x2', String(W));
    base.setAttribute('y1', String(H - 0.5)); base.setAttribute('y2', String(H - 0.5));
    svg.appendChild(base);
    // Full-height hit targets, wider than the marks.
    values.forEach((v, i) => {
      const hit = document.createElementNS(SVG_NS, 'rect');
      hit.setAttribute('class', 'hit');
      hit.setAttribute('x', String(i * (bw + gap) - gap / 2));
      hit.setAttribute('y', '0');
      hit.setAttribute('width', String(bw + gap));
      hit.setAttribute('height', String(H));
      const on = () => {
        svg.classList.add('is-hover');
        bars.forEach((b, j) => b.classList.toggle('is-on', j === i));
        read.textContent = '';
        read.append(dayLabel(days[i]) + ': ');
        read.appendChild(el('b', null, num(v)));
      };
      hit.addEventListener('pointerenter', on);
      hit.addEventListener('pointerdown', on);
      svg.appendChild(hit);
    });
    svg.addEventListener('pointerleave', () => { svg.classList.remove('is-hover'); resetRead(); });
    card.appendChild(svg);
    return card;
  }

  function trendTable(t) {
    const details = el('details', 'chart-table');
    details.appendChild(el('summary', null, S('app_trend_table')));
    const table = el('table');
    const head = el('tr');
    head.appendChild(el('th', null, ''));
    TREND_METRICS.forEach(([, key]) => head.appendChild(el('th', null, S(key))));
    table.appendChild(head);
    t.days.slice().reverse().forEach((day, ri) => {
      const i = t.days.length - 1 - ri;
      const tr = el('tr');
      tr.appendChild(el('td', null, dayLabel(day)));
      TREND_METRICS.forEach(([m]) => tr.appendChild(el('td', null, num(t.series[m][i]))));
      table.appendChild(tr);
    });
    details.appendChild(table);
    return details;
  }

  async function stats(view) {
    loading(view);
    try {
      const [s, t] = await Promise.all([api('/api/admin/stats'), api('/api/admin/trends')]);
      view.textContent = '';
      const tt = el('div', 'section-title');
      tt.appendChild(el('span', null, S('app_admin_trends')));
      tt.style.marginTop = '4px';
      view.appendChild(tt);
      const charts = el('div', 'chart-grid');
      TREND_METRICS.forEach(([m, key]) => charts.appendChild(sparkCard(key, t.series[m], t.days)));
      view.appendChild(charts);
      view.appendChild(trendTable(t));
      const kt = el('div', 'section-title');
      kt.appendChild(el('span', null, S('app_admin_now')));
      view.appendChild(kt);
      const grid = el('div', 'kpis');
      [
        ['app_kpi_users', s.total_users, 'users'], ['app_kpi_new', s.new_today, 'sparkle'],
        ['app_kpi_active', s.active_today, 'bolt'], ['app_kpi_active7', s.active_7d, 'chart'],
        ['app_kpi_online', s.online, 'globe'], ['app_kpi_chats', s.active_chats, 'chat'],
        ['app_kpi_queue', s.in_queue, 'clock'], ['app_kpi_premium', s.premium, 'crown'],
        ['app_kpi_pending', s.pending_content, 'inbox'], ['app_kpi_reports', s.open_reports, 'flag'],
        ['app_kpi_banned', s.banned, 'block'], ['app_kpi_posts', s.posts, 'feather'],
        ['app_kpi_polls', s.polls, 'poll'], ['app_kpi_planner', s.planner_users, 'calendar'],
      ].forEach(([key, value, ic]) => {
        const k = el('div', 'kpi');
        const i = el('span', 'kpi__icon');
        i.appendChild(icon(ic));
        k.append(i, el('b', null, num(value)), el('small', null, S(key)));
        grid.appendChild(k);
      });
      view.appendChild(grid);
      const rev = el('div', 'card');
      rev.appendChild(el('b', null, S('app_kpi_revenue')));
      const lines = Object.keys(s.revenue_total || {});
      if (!lines.length) rev.appendChild(el('p', 'muted', S('app_kpi_no_revenue')));
      lines.forEach((cur) => {
        const month = (s.revenue_30d || {})[cur] || 0;
        const total = s.revenue_total[cur];
        const fmt = (v) => (cur === 'UZS' ? num(v / 100) + ' UZS' : num(v) + ' ' + (cur === 'XTR' ? 'Stars' : cur));
        rev.appendChild(el('p', 'muted', S('app_kpi_revenue_line', { month: fmt(month), total: fmt(total) })));
      });
      view.appendChild(rev);
    } catch (err) { fail(view, err); }
  }

  /* ------------------------------------------------------------ queue */

  async function queue(view) {
    loading(view);
    try {
      const data = await api('/api/admin/queue');
      view.textContent = '';
      if (!data.posts.length && !data.polls.length) { view.appendChild(ui.empty('check', S('app_admin_queue_empty'))); return; }
      data.posts.forEach((p) => view.appendChild(queueCard('post', p, p.text, S('kind_' + p.kind) + (p.section ? ' · ' + S('sec_' + p.section) : ''))));
      data.polls.forEach((p) => view.appendChild(queueCard('poll', p, p.question + '\n\n' + p.options.map((o) => '• ' + o.text).join('\n'), S('kind_poll'))));
    } catch (err) { fail(view, err); }
  }

  function queueCard(target, item, text, label) {
    const card = el('div', 'mod-card');
    const head = el('div', 'mod-card__head');
    head.appendChild(el('span', 'kind-badge', label));
    head.appendChild(el('small', 'muted', '#' + item.id + ' · ' + S('app_admin_author') + ' #' + (item.author || '-') + ' · ' + ui.timeAgo(item.created)));
    card.appendChild(head);
    card.appendChild(el('div', 'mod-card__text', text));
    const row = el('div', 'row');
    const ok = ui.button(S('app_approve'), 'btn--primary', () => decide(true, ''), 'check');
    const no = ui.button(S('app_reject'), 'btn--danger', () => rejectSheet((reason) => decide(false, reason)), 'close');
    row.append(ok, no);
    card.appendChild(row);
    async function decide(approve, reason) {
      await ui.busy(approve ? ok : no, async () => {
        await api('/api/admin/queue/' + target + '/' + item.id, { approve, reason });
        haptic(approve ? 'success' : 'warning');
        const host = card.parentNode;
        card.classList.add('is-removed');
        // When the last item is handled, show the "queue is empty" state.
        setTimeout(() => { card.remove(); if (host && !host.querySelector('.mod-card')) queue(host); }, 300);
        refreshCounts();
      });
    }
    return card;
  }

  // The author sees the reason in "My posts", so offer clear one-tap presets.
  const REJECT_PRESETS = ['app_reject_rules', 'app_reject_personal', 'app_reject_offensive', 'app_reject_spam', 'app_reject_offtopic'];

  function rejectSheet(onReason) {
    K.openSheet(S('app_reject_title'), (body) => {
      body.appendChild(el('p', 'sheet-sub', S('app_reject_sub')));
      REJECT_PRESETS.forEach((key) => {
        body.appendChild(K.actionButton('close', S(key), () => { K.closeSheet(); onReason(S(key)); }));
      });
      const custom = ui.textInput('', 255, S('app_reject_custom'));
      body.appendChild(custom);
      body.appendChild(ui.button(S('app_reject'), 'btn--danger btn--block', () => {
        K.closeSheet();
        onReason(custom.value.trim());
      }));
    });
  }

  /* ---------------------------------------------------------- reports */

  async function reports(view) {
    loading(view);
    try {
      const data = await api('/api/admin/reports');
      view.textContent = '';
      if (!data.items.length) { view.appendChild(ui.empty('shield', S('app_admin_reports_empty'))); return; }
      data.items.forEach((r) => view.appendChild(reportCard(r)));
    } catch (err) { fail(view, err); }
  }

  function reportCard(r) {
    const card = el('div', 'mod-card');
    const head = el('div', 'mod-card__head');
    head.appendChild(el('span', 'kind-badge kind-badge--danger', S('reason_' + r.reason)));
    head.appendChild(el('small', 'muted', '#' + r.id + ' · ' + S('app_target_' + r.target_type) + ' · ' + ui.timeAgo(r.created)));
    card.appendChild(head);
    const meta = el('div', 'mod-card__meta');
    meta.appendChild(el('span', null, S('app_admin_against') + ' #' + (r.reported_id || '-') + ' (' + S('app_admin_reports_n', { n: r.reports_against_user }) + ')'));
    meta.appendChild(el('span', null, S('app_admin_from') + ' #' + (r.reporter_id || '-')));
    if (r.target_status) meta.appendChild(el('span', null, S('app_admin_status') + ': ' + r.target_status));
    card.appendChild(meta);
    if (r.preview) card.appendChild(el('div', 'mod-card__text', r.preview));
    const actions = el('div', 'mod-actions');
    const add = (action, label, cls) => {
      const b = ui.button(label, cls, () => ui.busy(b, async () => {
        await api('/api/admin/reports/' + r.id, { action });
        haptic('success');
        card.classList.add('is-removed');
        setTimeout(() => card.remove(), 300);
        refreshCounts();
      }));
      actions.appendChild(b);
    };
    add('dismiss', S('app_dismiss'), 'btn--soft btn--sm');
    if (r.target_type !== 'chat_partner') add('remove', S('app_remove_content'), 'btn--soft btn--sm');
    add('1d', S('app_ban_1d'), 'btn--danger btn--sm');
    add('7d', S('app_ban_7d'), 'btn--danger btn--sm');
    if (perms.includes('ban_perm')) add('perm', S('app_ban_perm'), 'btn--danger btn--sm');
    card.appendChild(actions);
    if (r.reported_id) {
      const open = el('button', 'link-btn', S('app_admin_open_user'));
      open.type = 'button';
      open.addEventListener('click', () => openUser(r.reported_id));
      card.appendChild(open);
    }
    return card;
  }

  /* ------------------------------------------------------------ users */

  /* ---------------------------------------------------------- support (v7) */

  const SUPPORT_TABS = ['open', 'answered', 'closed', 'all'];
  let supportTab = 'open';

  function support(view) {
    const tabs = el('div', 'adm-filters');
    const list = el('div', 'adm-users');
    const more = ui.button(S('app_admin_load_more'), 'btn--ghost btn--block adm-users__more', () => load(false));
    more.hidden = true;
    view.append(tabs, list, more);
    let next = 0;
    let token = 0;
    SUPPORT_TABS.forEach((key) => {
      const c = el('button', 'chip' + (key === supportTab ? ' is-active' : ''), S('app_support_tab_' + key));
      c.type = 'button';
      c.dataset.key = key;
      c.addEventListener('click', () => {
        if (supportTab === key) return;
        supportTab = key;
        haptic('select');
        tabs.querySelectorAll('.chip').forEach((x) => x.classList.toggle('is-active', x.dataset.key === key));
        load(true);
      });
      tabs.appendChild(c);
    });

    async function load(reset) {
      const mine = ++token;
      if (reset) { next = 0; list.textContent = ''; list.appendChild(ui.skeleton(3)); more.hidden = true; }
      const url = '/api/admin/support?status=' + supportTab + '&offset=' + next;
      try {
        const data = await (reset ? api(url) : ui.busy(more, () => api(url)));
        if (mine !== token || !data) return;
        if (reset) list.textContent = '';
        if (reset && !data.items.length) list.appendChild(ui.empty('send', S('app_support_admin_empty')));
        data.items.forEach((t) => list.appendChild(ticketRow(t, () => load(true))));
        next = data.next;
        more.hidden = next == null;
      } catch (err) { if (mine === token) fail(list, err); }
    }
    load(true);
  }

  function ticketRow(t, reload) {
    const card = el('div', 'sup-ticket adm-ticket');
    const u = t.user || {};
    const who = el('button', 'adm-ticket__who');
    who.type = 'button';
    who.appendChild(avatarOf(u, 'sm'));
    const names = el('span');
    const nick = u.profile && u.profile.nickname;
    names.appendChild(el('b', null, nick || tgName(u) || (u.username ? '@' + u.username : S('app_anonymous'))));
    const sub = [];
    if (nick && tgName(u)) sub.push(tgName(u));
    if (u.username) sub.push('@' + u.username);
    sub.push('ID ' + u.telegram_id);
    names.appendChild(el('small', null, sub.join(' · ')));
    who.appendChild(names);
    who.addEventListener('click', () => openUser(u.id));
    card.appendChild(who);
    const head = el('div', 'sup-ticket__head');
    const left = el('span', 'adm-flags');
    left.style.marginTop = '0';
    left.append(el('span', 'sup-kind', S('app_support_kind_' + t.kind)));
    if (u.banned) left.appendChild(el('span', 'adm-flag adm-flag--danger', S('app_admin_banned')));
    head.append(left, el('span', 'sup-status sup-status--' + t.status, S('app_support_status_' + t.status)));
    card.appendChild(head);
    card.appendChild(el('p', 'sup-ticket__text', t.text));
    card.appendChild(el('small', 'sup-ticket__time', '#' + t.id + ' · ' + S('app_support_via_' + (t.source || 'app')) + ' · ' + ui.timeAgo(t.created)));
    if (t.answer) {
      const ans = el('div', 'sup-answer');
      const w = el('b', 'sup-answer__who');
      w.append(icon('shield'), el('span', null, S('app_support_team')));
      ans.append(w, el('p', null, t.answer));
      if (t.answered) ans.appendChild(el('small', null, ui.timeAgo(t.answered)));
      card.appendChild(ans);
    }
    const actions = el('div', 'adm-ticket__actions');
    if (t.status !== 'closed') {
      actions.appendChild(ui.button(S(t.answer ? 'app_support_answer_again' : 'app_support_answer'), 'btn--primary btn--sm', () => answerSheet(t, reload), 'send'));
      const close = ui.button(S('app_support_close'), 'btn--ghost btn--sm', () => ui.busy(close, async () => {
        await api('/api/admin/support/' + t.id + '/close', {});
        haptic('success'); toast(S('app_done'), 'success'); reload(); refreshCounts();
      }), 'check');
      actions.appendChild(close);
    } else {
      const reopen = ui.button(S('app_support_reopen'), 'btn--ghost btn--sm', () => ui.busy(reopen, async () => {
        await api('/api/admin/support/' + t.id + '/reopen', {});
        haptic('success'); reload(); refreshCounts();
      }));
      actions.appendChild(reopen);
    }
    card.appendChild(actions);
    return card;
  }

  function answerSheet(t, reload) {
    K.openSheet(S('app_support_answer'), (body) => {
      body.appendChild(el('p', 'muted', S('app_support_answer_hint')));
      const quote = el('div', 'sup-ticket');
      quote.appendChild(el('p', 'sup-ticket__text', t.text.length > 400 ? t.text.slice(0, 399) + '…' : t.text));
      body.appendChild(quote);
      const text = ui.textArea('', 2000, S('app_support_answer_ph'), 5);
      text.style.marginTop = '12px';
      body.appendChild(text);
      const send = ui.button(S('app_support_answer_send'), 'btn--primary btn--block', () => {
        const value = text.input.value.trim();
        if (!value) { toast(S('app_err_empty'), 'error'); return; }
        ui.busy(send, async () => {
          await api('/api/admin/support/' + t.id + '/answer', { text: value });
          K.closeSheet();
          haptic('success');
          toast(S('app_support_answer_sent'), 'success');
          reload();
          refreshCounts();
        });
      }, 'send');
      body.appendChild(send);
    });
  }

  const USER_FILTERS = ['all', 'online', 'new', 'premium', 'photo', 'profile', 'banned', 'staff'];
  let userFilter = 'all';

  // Everyone who joined the bot: open profile + (for admins) the public Telegram account.
  function users(view) {
    const head = el('div', 'adm-users__head');
    const total = el('b', 'adm-users__total', '…');
    const online = el('span', 'adm-users__online');
    head.append(total, online);
    const search = el('form', 'search');
    search.appendChild(icon('search'));
    const input = ui.textInput('', 64, S('app_admin_search_ph'));
    input.type = 'search';
    search.appendChild(input);
    const filters = el('div', 'adm-filters');
    const list = el('div', 'adm-users');
    const more = ui.button(S('app_admin_load_more'), 'btn--ghost btn--block adm-users__more', () => load(false));
    more.hidden = true;
    view.append(head, search, filters, list, more);
    if (perms.includes('design')) {
      // v10: everyone back to "minimal" at once (Premium people may pick their design again)
      const reset = ui.button(S('app_admin_design_reset_all'), 'btn--ghost btn--block', () => {
        K.confirmSheet(S('app_admin_design_reset_all'), S('app_admin_design_reset_confirm'), S('app_admin_design_reset_go'), false,
          () => ui.busy(reset, async () => {
            const r = await api('/api/admin/designs/reset', {});
            haptic('success');
            toast(S('app_admin_design_reset_done', { n: r.changed }), 'success');
          }));
      }, 'sparkle');
      view.appendChild(reset);
    }
    let next = 0;
    let token = 0;

    USER_FILTERS.forEach((key) => {
      const c = el('button', 'chip' + (key === userFilter ? ' is-active' : ''), S('app_admin_f_' + key));
      c.type = 'button';
      c.dataset.key = key;
      c.addEventListener('click', () => {
        if (userFilter === key) return;
        userFilter = key;
        haptic('select');
        filters.querySelectorAll('.chip').forEach((x) => x.classList.toggle('is-active', x.dataset.key === key));
        load(true);
      });
      filters.appendChild(c);
    });

    async function load(reset) {
      const mine = ++token;
      if (reset) { next = 0; list.textContent = ''; list.appendChild(ui.skeleton(4)); more.hidden = true; }
      const qs = '?q=' + encodeURIComponent(input.value.trim()) + '&filter=' + userFilter + '&offset=' + next;
      try {
        const data = await (reset ? api('/api/admin/users' + qs) : ui.busy(more, () => api('/api/admin/users' + qs)));
        if (mine !== token || !data) return;
        if (reset) list.textContent = '';
        total.textContent = S('app_admin_total_users', { n: num(data.total) });
        online.textContent = '';
        online.append(el('i', 'adm-dot'), S('app_admin_online_now', { n: num(data.online) }));
        if (reset && !data.items.length) list.appendChild(ui.empty('search', S('app_admin_no_users')));
        data.items.forEach((u) => list.appendChild(userRow(u)));
        next = data.next;
        more.hidden = next == null;
      } catch (err) { if (mine === token) fail(list, err); }
    }
    search.addEventListener('submit', (e) => { e.preventDefault(); input.blur(); load(true); });
    let typing = null;
    input.addEventListener('input', () => { clearTimeout(typing); typing = setTimeout(() => load(true), 450); });
    load(true);
  }

  function tgName(u) {
    return u.telegram && u.telegram.full_name ? u.telegram.full_name : null;
  }

  function avatarOf(u, size) {
    const p = u.profile || {};
    const card = { avatar: p.avatar || 'mask', color: p.color || 'violet', photo: p.photo || null,
      premium: u.premium, presence: u.presence && u.presence !== 'offline' ? u.presence : null };
    return K.social ? K.social.avatar(card, size) : el('span', 'p-avatar p-avatar--' + size);
  }

  function userFlags(u) {
    const flags = el('div', 'adm-flags');
    const add = (text, cls) => flags.appendChild(el('span', 'adm-flag' + (cls ? ' adm-flag--' + cls : ''), text));
    if (u.role !== 'user') add(S('app_role_' + u.role), 'staff');
    if (u.premium) add('Premium', 'gold');
    if (u.banned) add(S('app_admin_banned'), 'danger');
    if (u.bot_blocked) add(S('app_admin_flag_blocked'), 'muted');
    if (Date.now() - new Date(u.created).getTime() < 7 * 864e5) add(S('app_admin_f_new'), 'new');
    if (!u.registered) add(S('app_admin_flag_unregistered'), 'muted');
    return flags;
  }

  function userRow(u) {
    const row = el('button', 'adm-user');
    row.type = 'button';
    row.appendChild(avatarOf(u, 'md'));
    const text = el('div', 'adm-user__text');
    const nick = u.profile && u.profile.nickname;
    const title = nick || tgName(u) || (u.username ? '@' + u.username : S('app_anonymous'));
    text.appendChild(el('b', 'adm-user__name', title));
    const ids = [];
    if (nick && tgName(u)) ids.push(tgName(u));
    if (u.username && title !== '@' + u.username) ids.push('@' + u.username);
    ids.push('ID ' + u.telegram_id);
    text.appendChild(el('small', 'adm-user__ids', ids.join(' · ')));
    const meta = el('small', 'adm-user__meta',
      (u.presence && u.presence !== 'offline' ? S('app_presence_' + u.presence) : ui.timeAgo(u.last_active)) +
      ' · ' + S('app_chats_n', { n: u.chats || 0 }));
    text.appendChild(meta);
    text.appendChild(userFlags(u));
    row.appendChild(text);
    row.appendChild(el('span', 'adm-user__num', '#' + u.id));
    if (u.banned) row.classList.add('is-banned');
    row.addEventListener('click', () => openUser(u.id));
    return row;
  }

  function kvCard(title, rows) {
    const wrap = document.createDocumentFragment();
    const t = el('div', 'section-title');
    t.appendChild(el('span', null, title));
    const card = el('div', 'card adm-kv');
    rows.filter(Boolean).forEach(([k, v, action]) => {
      const r = el('div', 'kv');
      const val = el('b', null, v == null || v === '' ? '—' : String(v));
      r.append(el('span', null, k), val);
      if (action) {
        const btn = el('button', 'kv__btn');
        btn.type = 'button';
        btn.setAttribute('aria-label', action.label);
        btn.appendChild(icon(action.icon));
        btn.addEventListener('click', action.run);
        r.appendChild(btn);
        r.classList.add('kv--action');
      }
      card.appendChild(r);
    });
    wrap.append(t, card);
    return wrap;
  }

  function userHero(u) {
    const hero = el('div', 'adm-hero');
    hero.appendChild(avatarOf(u, 'xl'));
    const nick = u.profile && u.profile.nickname;
    const name = el('b', 'adm-hero__name', nick || tgName(u) || S('app_anonymous'));
    hero.appendChild(name);
    const sub = [];
    if (tgName(u) && nick) sub.push(tgName(u));
    if (u.username) sub.push('@' + u.username);
    if (sub.length) hero.appendChild(el('span', 'adm-hero__sub', sub.join(' · ')));
    const pres = el('span', 'adm-hero__presence' + (u.presence && u.presence !== 'offline' ? ' is-on' : ''));
    pres.append(el('i', 'adm-dot'), u.presence && u.presence !== 'offline' ? S('app_presence_' + u.presence)
      : S('app_admin_last_seen', { t: ui.timeAgo(u.last_active) }));
    hero.appendChild(pres);
    hero.appendChild(userFlags(u));
    const quick = el('div', 'adm-hero__actions');
    const idBtn = el('button', 'chip');
    idBtn.type = 'button';
    idBtn.append(icon('copy'), el('span', null, 'ID ' + u.telegram_id));
    idBtn.addEventListener('click', () => ui.copyText(String(u.telegram_id)));
    quick.appendChild(idBtn);
    if (u.username) {
      const open = el('button', 'chip');
      open.type = 'button';
      open.append(icon('send'), el('span', null, S('app_admin_open_tg')));
      open.addEventListener('click', () => ui.openLink('https://t.me/' + encodeURIComponent(u.username)));
      quick.appendChild(open);
    }
    hero.appendChild(quick);
    return hero;
  }

  function profileRows(p) {
    if (!p) return [[S('app_admin_profile_section'), S('app_admin_no_profile')]];
    const yes = (v) => (v ? S('app_yes') : S('app_no'));
    const votes = (p.rating_up || 0) + (p.rating_down || 0);
    return [
      [S('app_nickname'), p.nickname],
      [S('app_admin_gender'), p.gender ? S('app_gender_' + p.gender) : null],
      [S('app_course'), p.course],
      [S('app_faculty'), p.faculty ? S('fac_' + p.faculty) : null],
      [S('app_bio'), p.bio],
      p.status ? [S('app_admin_status'), p.status] : null,
      [S('app_interests'), (p.interests || []).map((c) => S('int_' + c)).join(', ')],
      [S('app_admin_photo'), p.photo ? S('app_yes') : S('app_no')],
      [S('app_admin_rating'), votes ? '👍 ' + p.rating_up + ' · 👎 ' + p.rating_down : null],
      [S('app_profile_views'), p.views],
      [S('app_admin_completeness'), (p.completeness || 0) + '%'],
      [S('app_admin_visible_online'), yes(p.visible_online)],
      [S('app_admin_open_chats'), yes(p.open_chats)],
      p.incognito ? [S('app_admin_incognito'), S('app_yes')] : null,
    ];
  }

  function openUser(id) {
    K.openPage('#' + id, async (body, page) => {
      page.el.classList.add('page--admin');
      body.appendChild(ui.skeleton(2));
      let u;
      try { u = (await api('/api/admin/users/' + id)).user; } catch (err) { body.textContent = ''; ui.showError(err); return; }
      const paint = () => {
        body.textContent = '';
        body.appendChild(userHero(u));
        const tg = u.telegram;
        const copy = (value) => ({ icon: 'copy', label: S('app_copied'), run: () => ui.copyText(String(value)) });
        body.appendChild(kvCard(S('app_admin_tg_section'), [
          ['Telegram ID', u.telegram_id, copy(u.telegram_id)],
          ['Username', u.username ? '@' + u.username : null, u.username ? copy('@' + u.username) : null],
          tg ? [S('app_admin_tg_name'), tg.full_name] : [S('app_admin_tg_name'), S('app_admin_identity_hidden')],
          tg ? [S('app_admin_tg_lang'), tg.language ? tg.language.toUpperCase() : null] : null,
          tg ? [S('app_admin_tg_premium'), tg.premium == null ? null : (tg.premium ? S('app_yes') : S('app_no'))] : null,
          [S('app_admin_bot_blocked'), u.bot_blocked ? S('app_yes') : S('app_no')],
        ]));
        body.appendChild(kvCard(S('app_admin_profile_section'), profileRows(u.profile)));
        body.appendChild(kvCard(S('app_admin_activity_section'), [
          [S('app_language'), (u.language || '-').toUpperCase()], [S('app_admin_role'), S('app_role_' + u.role)],
          [S('app_profile_joined'), K.fmtShortDate(u.created)], [S('app_admin_last_active'), K.fmtShortDate(u.last_active)],
          [S('app_profile_chats'), u.chats], [S('app_profile_messages'), u.messages], [S('app_points'), u.points],
          [S('app_admin_referrals'), u.referrals], [S('app_admin_posts'), u.posts], [S('app_admin_reports_against'), u.reports_against],
          ['Premium', u.premium ? ((u.tier && K.tierIcon ? K.tierIcon(u.tier) + ' ' + S('app_tier_' + u.tier) + ' · ' : '') + (u.premium_until ? K.fmtShortDate(u.premium_until) : '∞')) : '-'],
          u.design ? [S('app_admin_design'), S('app_design_' + u.design.design) + (u.design.design_locked ? ' 🔒' : '')] : null,
          u.active_chats != null ? [S('app_admin_active_chats'), u.active_chats] : null,
          [S('app_admin_ban'), u.banned ? (u.ban_until ? K.fmtShortDate(u.ban_until) : S('app_admin_forever')) + ' — ' + (u.ban_reason || '') : '-'],
        ]));
        if ((u.recent_posts || []).length) {
          const t = el('div', 'section-title');
          t.appendChild(el('span', null, S('app_admin_recent_posts')));
          body.appendChild(t);
          const list = el('div', 'mini-list');
          u.recent_posts.forEach((p) => {
            const item = el('div', 'mini-item');
            const head = el('div', 'mini-item__head');
            head.append(el('span', 'kind-badge', S('kind_' + p.kind)), el('span', null, S('app_status_' + p.status) + ' · ' + ui.timeAgo(p.created)));
            item.append(head, el('div', 'mini-item__text', p.text));
            list.appendChild(item);
          });
          body.appendChild(list);
        }
        if ((u.recent_reports || []).length) {
          const t = el('div', 'section-title');
          t.appendChild(el('span', null, S('app_admin_recent_reports')));
          body.appendChild(t);
          const list = el('div', 'mini-list');
          u.recent_reports.forEach((r) => {
            const item = el('div', 'mini-item');
            const head = el('div', 'mini-item__head');
            head.append(el('span', 'kind-badge kind-badge--danger', S('reason_' + r.reason)),
              el('span', null, S('app_target_' + r.target_type) + ' · ' + ui.timeAgo(r.created)));
            item.appendChild(head);
            list.appendChild(item);
          });
          body.appendChild(list);
        }
        const actions = el('div', 'stack-actions');
        const update = (res) => {
          // Action replies carry the account fields only: keep the profile / Telegram data we have.
          const fresh = Object.assign({}, res.user);
          ['profile', 'telegram', 'presence'].forEach((k) => { if (fresh[k] == null) delete fresh[k]; });
          u = Object.assign(u, fresh);
          haptic('success'); toast(S('app_done'), 'success'); paint();
        };
        if (perms.includes('ban')) {
          if (u.banned) {
            const unban = ui.button(S('app_admin_unban'), 'btn--soft btn--block', () => ui.busy(unban, async () => update(await api('/api/admin/users/' + id + '/unban', {}))), 'check');
            actions.appendChild(unban);
          } else if (!u.role_locked) {
            actions.appendChild(ui.button(S('app_admin_ban'), 'btn--danger btn--block', () => banSheet(id, update), 'block'));
          }
        }
        if (perms.includes('chats')) {
          // v10: the person's chats (who with, stored messages, live view, admin note, end)
          actions.appendChild(ui.button(S('app_admin_chats', { n: u.active_chats || 0 }), 'btn--primary btn--block', () => openUserChats(id), 'chat'));
          // v17: write to the person from the normal chat tab (they see "🛡 KIUT Administration")
          if (!u.banned && u.id !== (K.state.user && K.state.user.id)) {
            const sc = ui.button(S('app_admin_staff_chat'), 'btn--soft btn--block', () => staffChat(id, sc), 'send');
            actions.appendChild(sc);
          }
        }
        if (perms.includes('message') && !u.bot_blocked) {
          actions.appendChild(ui.button(S('app_admin_message'), 'btn--primary btn--block', () => messageSheet(id), 'send'));
        }
        if (perms.includes('design')) {
          // v10: one tap puts the person's app on the light "minimal" design (it switches at once).
          const locked = !!(u.design && u.design.design_locked);
          const lock = ui.button(S(locked ? 'app_admin_design_unlock' : 'app_admin_design_lock'),
            locked ? 'btn--ghost btn--block' : 'btn--soft btn--block', () => ui.busy(lock, async () => {
              const res = await api('/api/admin/users/' + id + '/design', { locked: !locked });
              u.design = res.design;
              haptic('success');
              toast(S(locked ? 'app_admin_design_unlocked' : 'app_admin_design_locked'), 'success');
              paint();
            }), locked ? 'lock' : 'sparkle');
          actions.appendChild(lock);
        }
        if (perms.includes('points')) {
          actions.appendChild(ui.button(S('app_admin_points'), 'btn--soft btn--block', () => pointsSheet(id, update), 'gift'));
        }
        if (perms.includes('premium')) {
          actions.appendChild(ui.button(S('app_admin_premium_give'), 'btn--soft btn--block', () => {
            // v17: any tier (Plus ... VIP+) for any number of days
            let tier = u.tier && u.tier !== 'free' ? u.tier : 'premium';
            K.openSheet(S('app_admin_premium_give'), (sb) => {
              sb.appendChild(el('span', 'field__label', S('app_admin_tier')));
              const tiers = (K.state.config && K.state.config.tiers) || ['plus', 'pro', 'premium', 'premium_plus', 'vip', 'vip_plus'];
              sb.appendChild(ui.chips(tiers.filter((t) => t !== 'free').map((t) => [t, (K.tierIcon ? K.tierIcon(t) + ' ' : '') + S('app_tier_' + t)]), tier, (t) => { tier = t; }));
              sb.appendChild(el('span', 'field__label', S('app_admin_tier_days')));
              [7, 30, 90, 365, 3650].forEach((days) => {
                sb.appendChild(K.actionButton('crown', days >= 3650 ? S('app_admin_tier_forever') : S('app_days', { n: days }), async () => {
                  K.closeSheet();
                  try { update(await api('/api/admin/users/' + id + '/premium', { days, tier })); } catch (err) { ui.showError(err); }
                }));
              });
              const custom = ui.textInput('', 4, S('app_admin_tier_custom'), 'number');
              const go = ui.button(S('app_admin_tier_give'), 'btn--primary btn--block', async () => {
                const days = parseInt(custom.value, 10);
                if (!Number.isFinite(days) || days < 1 || days > 3650) { toast(S('app_admin_tier_custom'), 'error'); return; }
                K.closeSheet();
                try { update(await api('/api/admin/users/' + id + '/premium', { days, tier })); } catch (err) { ui.showError(err); }
              }, 'check');
              sb.append(ui.field(null, custom), go);
            });
          }, 'crown'));
          if (u.premium) {
            actions.appendChild(ui.button(S('app_admin_premium_revoke'), 'btn--ghost btn--block', async () => {
              try { update(await api('/api/admin/users/' + id + '/premium', { days: 0 })); } catch (err) { ui.showError(err); }
            }));
          }
        }
        if (perms.includes('roles') && !u.role_locked) {
          actions.appendChild(el('span', 'field__label', S('app_admin_role')));
          // v21: organizer (events only), university (Student Voice), uni_viewer (Voice statistics only)
          actions.appendChild(ui.chips(['user', 'moderator', 'admin', 'organizer', 'university', 'uni_viewer'].map((r) => [r, S('app_role_' + r)]), u.role, async (role) => {
            try { update(await api('/api/admin/users/' + id + '/role', { role })); } catch (err) { ui.showError(err); }
          }));
        }
        body.appendChild(actions);
      };
      paint();
    });
  }

  /* ---------------------------------------------- v10 chats of a person */

  function personLine(p) {
    if (!p) return S('app_admin_deleted_user');
    const name = p.name || (p.username ? '@' + p.username : '#' + p.id);
    return name + (p.username && p.name ? ' (@' + p.username + ')' : '') + ' · ID ' + p.telegram_id;
  }

  function openUserChats(id) {
    K.openPage(S('app_admin_chats_title'), async (body, page) => {
      page.el.classList.add('page--admin');
      body.appendChild(ui.skeleton(2));
      let data;
      try { data = await api('/api/admin/users/' + id + '/chats'); } catch (err) { body.textContent = ''; ui.showError(err); return; }
      body.textContent = '';
      body.appendChild(el('p', 'muted page-sub', S('app_admin_chats_lead')));
      const groups = data.groups || [];
      if (groups.length) {
        body.appendChild(el('div', 'section-title', S('app_groups') + ' · ' + groups.length));
        const glist = el('div', 'adm-users');
        groups.forEach((g) => {
          const row = el('button', 'adm-user');
          row.type = 'button';
          const text = el('div', 'adm-user__text');
          text.appendChild(el('b', 'adm-user__name', (g.emoji || '👥') + ' ' + g.title));
          text.appendChild(el('small', 'adm-user__ids', g.members.map(personLine).join(', ')));
          row.append(text, el('span', 'adm-user__num', 'G' + g.id));
          row.addEventListener('click', () => { haptic('select'); openGroupLog(g.id); });
          glist.appendChild(row);
        });
        body.appendChild(glist);
        if (data.items.length) body.appendChild(el('div', 'section-title', S('app_admin_chats_title')));
      }
      if (!data.items.length) { if (!groups.length) body.appendChild(ui.empty('chat', S('app_admin_no_chats'))); return; }
      const list = el('div', 'adm-users');
      data.items.forEach((c) => {
        const row = el('button', 'adm-user');
        row.type = 'button';
        const text = el('div', 'adm-user__text');
        text.appendChild(el('b', 'adm-user__name', personLine(c.partner)));
        text.appendChild(el('small', 'adm-user__ids', S('app_admin_chat_meta', { n: c.messages, t: ui.timeAgo(c.started) })));
        const pres = c.partner_presence && c.partner_presence !== 'offline' ? S('app_presence_' + c.partner_presence) : S('app_admin_offline');
        text.appendChild(el('small', 'adm-user__meta', pres));
        row.append(text, el('span', 'adm-user__num', '#' + c.match_id));
        row.addEventListener('click', () => { haptic('select'); openChatLog(c.match_id); });
        list.appendChild(row);
      });
      body.appendChild(list);
    });
  }

  // Live view handlers of the open chat logs: match_id -> fn(ws message)
  const watchers = new Map();
  K.hooks.ws.push((msg) => {
    if (msg.type && msg.type.startsWith('admin_watch') && watchers.has(msg.match_id)) watchers.get(msg.match_id)(msg);
  });

  function openChatLog(matchId) {
    K.openPage(S('app_admin_chat_title', { id: matchId }), async (body, page) => {
      page.el.classList.add('page--admin');
      body.appendChild(ui.skeleton(3));
      let data;
      try { data = await api('/api/admin/chats/' + matchId); } catch (err) { body.textContent = ''; ui.showError(err); return; }
      if (page.el.classList.contains('is-leaving')) return;  // closed while loading: do not start watching
      body.textContent = '';
      const [a, b] = data.members;
      const side = {};
      if (a) side[a.id] = 'a';
      if (b) side[b.id] = 'b';
      const open = (p) => (p ? { icon: 'user', label: '#' + p.id, run: () => openUser(p.id) } : null);
      body.appendChild(kvCard(S('app_admin_chat_members'), [
        ['A', personLine(a), open(a)],
        ['B', personLine(b), open(b)],
        [S('app_admin_chat_started'), K.fmtShortDate(data.started)],
        [S('app_profile_messages'), data.messages],
      ]));
      const live = el('div', 'adm-live');
      const log = el('div', 'adm-log');
      const typing = el('small', 'adm-log__typing');
      typing.hidden = true;
      let typingTimer = null;

      const add = (m) => {
        const who = m.sender_id == null ? 'admin' : (side[m.sender_id] || 'a');
        const row = el('div', 'adm-msg adm-msg--' + who);
        const head = el('small', 'adm-msg__head',
          (who === 'admin' ? '🛡 ' + S('app_admin_note_label') : who.toUpperCase()) + ' · ' + K.fmtTime(m.ts));
        row.appendChild(head);
        if (m.kind === 'image' && m.image) {
          const img = el('img', 'adm-msg__img');
          img.src = m.image;
          img.alt = '';
          img.loading = 'lazy';
          img.addEventListener('click', () => K.openViewer && K.openViewer(m.image));
          row.appendChild(img);
        } else if (m.kind === 'voice' && m.audio) {
          const audio = el('audio');
          audio.controls = true;
          audio.preload = 'none';
          audio.src = m.audio;
          row.appendChild(audio);
        }
        if (m.text) row.appendChild(el('div', 'adm-msg__text', m.text));
        if (m.once) row.appendChild(el('small', 'adm-msg__tag', S('app_admin_once')));
        log.appendChild(row);
      };
      data.items.forEach(add);
      const empty = data.items.length ? null : el('p', 'muted', S('app_admin_chat_empty'));
      if (empty) log.appendChild(empty);
      body.append(live, log, typing);

      if (data.status !== 'active') {
        live.textContent = S('app_admin_chat_ended');
        return;
      }
      const setLive = (on) => {
        live.textContent = '';
        live.classList.toggle('is-on', on);
        live.append(el('i', 'adm-dot'), el('span', null, S(on ? 'app_admin_live_on' : 'app_admin_chat_ended')));
      };
      // Live view: new messages of this chat arrive over the WebSocket while the page is open.
      watchers.set(matchId, (msg) => {
        if (msg.type === 'admin_watch') {
          if (empty && empty.parentNode) empty.remove();
          typing.hidden = true;
          add(msg.message);
          page.body.scrollTop = page.body.scrollHeight;
        } else if (msg.type === 'admin_watch_typing') {
          typing.textContent = (side[msg.sender_id] || 'a').toUpperCase() + ' ' + S('app_status_typing') + '…';
          typing.hidden = false;
          clearTimeout(typingTimer);
          typingTimer = setTimeout(() => { typing.hidden = true; }, 3500);
        } else if (msg.type === 'admin_watch_end') {
          setLive(false);
          watchers.delete(matchId);
        }
      });
      page.onClose = () => {
        clearTimeout(typingTimer);
        if (watchers.delete(matchId)) api('/api/admin/chats/' + matchId + '/watch', { on: false }).catch(() => {});
      };
      try { await api('/api/admin/chats/' + matchId + '/watch', { on: true }); setLive(true); }
      catch (err) { watchers.delete(matchId); ui.showError(err); }

      // Write into the chat as the administration (both people see the 🛡 label).
      const form = el('form', 'adm-note');
      const input = ui.textInput('', 500, S('app_admin_note_ph'));
      const go = ui.button(S('app_admin_note_send'), 'btn--primary', null, 'send');
      go.type = 'submit';
      form.append(input, go);
      form.addEventListener('submit', (e) => {
        e.preventDefault();
        const text = input.value.trim();
        if (!text) return;
        ui.busy(go, async () => {
          await api('/api/admin/chats/' + matchId + '/note', { text });
          input.value = '';
          haptic('success');
        });
      });
      body.appendChild(form);
      body.appendChild(el('small', 'fine', S('app_admin_note_hint')));
      const end = ui.button(S('app_admin_chat_end'), 'btn--danger btn--block', () => {
        K.confirmSheet(S('app_admin_chat_end'), S('app_admin_chat_end_confirm'), S('app_admin_chat_end'), true, () => ui.busy(end, async () => {
          await api('/api/admin/chats/' + matchId + '/end', {});
          haptic('success');
          toast(S('app_done'), 'success');
          K.closePage(page);
        }));
      }, 'stop');
      body.appendChild(end);
    });
  }

  // v10.5: a group of friends: members with their Telegram identity and what the server still keeps.
  function openGroupLog(groupId) {
    K.openPage(S('app_admin_group_title', { id: groupId }), async (body, page) => {
      page.el.classList.add('page--admin');
      body.appendChild(ui.skeleton(3));
      let data;
      try { data = await api('/api/admin/groups/' + groupId); } catch (err) { body.textContent = ''; ui.showError(err); return; }
      body.textContent = '';
      const letter = {};
      data.members.forEach((p, i) => { letter[p.id] = String.fromCharCode(65 + i); });
      body.appendChild(kvCard((data.emoji || '👥') + ' ' + data.title, [
        ...data.members.map((p) => [letter[p.id] + (p.id === data.owner_id ? ' 👑' : ''), personLine(p),
          { icon: 'user', label: '#' + p.id, run: () => openUser(p.id) }]),
        [S('app_admin_chat_started'), K.fmtShortDate(data.created)],
        [S('app_profile_messages'), data.items.length],
      ]));
      const log = el('div', 'adm-log');
      data.items.forEach((m) => {
        if (m.dir === 'system') {
          const ev = m.event || {};
          if (['created', 'added', 'left', 'removed', 'renamed'].includes(ev.e)) {
            log.appendChild(el('small', 'adm-log__typing', S('app_group_sys_' + ev.e, { name: ev.name || '🎭', by: ev.by || '🎭' }) + ' · ' + K.fmtTime(m.ts)));
          }
          return;
        }
        const row = el('div', 'adm-msg adm-msg--a');
        row.appendChild(el('small', 'adm-msg__head', (letter[m.sender_id] || '?') + ' · ' + K.fmtTime(m.ts)));
        if (m.kind === 'image' && m.image) {
          const img = el('img', 'adm-msg__img');
          img.src = m.image;
          img.alt = '';
          img.loading = 'lazy';
          img.addEventListener('click', () => K.openViewer && K.openViewer(m.image));
          row.appendChild(img);
        } else if (m.kind === 'voice' && m.audio) {
          const audio = el('audio');
          audio.controls = true;
          audio.preload = 'none';
          audio.src = m.audio;
          row.appendChild(audio);
        }
        if (m.text) row.appendChild(el('div', 'adm-msg__text', m.text));
        log.appendChild(row);
      });
      if (!data.items.length) log.appendChild(el('p', 'muted', S('app_admin_chat_empty')));
      body.appendChild(log);
      const close = ui.button(S('app_admin_group_close'), 'btn--danger btn--block', () => {
        K.confirmSheet(S('app_admin_group_close'), S('app_admin_group_close_confirm'), S('app_admin_group_close'), true, () => ui.busy(close, async () => {
          await api('/api/admin/groups/' + groupId + '/close', {});
          haptic('success');
          toast(S('app_done'), 'success');
          K.closePage(page);
        }));
      }, 'stop');
      body.appendChild(close);
    });
  }

  function messageSheet(id) {
    K.openSheet(S('app_admin_message'), (body) => {
      body.appendChild(el('p', 'muted', S('app_admin_message_hint')));
      const text = ui.textArea('', 1000, S('app_admin_message_ph'), 4);
      body.appendChild(text);
      const send = ui.button(S('app_admin_bc_send'), 'btn--primary btn--block', () => {
        const value = text.input.value.trim();
        if (!value) { toast(S('app_err_empty'), 'error'); return; }
        ui.busy(send, async () => {
          await api('/api/admin/users/' + id + '/message', { text: value });
          K.closeSheet();
          haptic('success');
          toast(S('app_admin_message_sent'), 'success');
        });
      }, 'send');
      body.appendChild(send);
    });
  }

  function pointsSheet(id, done) {
    K.openSheet(S('app_admin_points'), (body) => {
      body.appendChild(el('p', 'muted', S('app_admin_points_hint')));
      const grid = el('div', 'chips');
      [50, 100, 500, -50, -100, -500].forEach((delta) => {
        const c = el('button', 'chip' + (delta < 0 ? ' chip--danger' : ''), (delta > 0 ? '+' : '') + delta);
        c.type = 'button';
        c.addEventListener('click', async () => {
          K.closeSheet();
          try { done(await api('/api/admin/users/' + id + '/points', { delta })); } catch (err) { ui.showError(err); }
        });
        grid.appendChild(c);
      });
      body.appendChild(grid);
      const custom = ui.textInput('', 7, S('app_admin_points_custom'), 'number');
      const apply = ui.button(S('app_save'), 'btn--soft btn--block', async () => {
        const delta = parseInt(custom.value, 10);
        if (!delta) { toast(S('app_err_invalid'), 'error'); return; }
        K.closeSheet();
        try { done(await api('/api/admin/users/' + id + '/points', { delta })); } catch (err) { ui.showError(err); }
      }, 'check');
      body.append(ui.field(S('app_admin_points_custom'), custom), apply);
    });
  }

  function banSheet(id, done) {
    K.openSheet(S('app_admin_ban'), (body) => {
      const reason = ui.textInput('', 255, S('app_admin_ban_reason'));
      body.appendChild(reason);
      const options = [['1d', S('app_ban_1d')], ['7d', S('app_ban_7d')]];
      if (perms.includes('ban_perm')) options.push(['30d', S('app_ban_30d')], ['perm', S('app_ban_perm')]);
      options.forEach(([duration, label]) => {
        body.appendChild(K.actionButton('block', label, async () => {
          K.closeSheet();
          try { done(await api('/api/admin/users/' + id + '/ban', { duration, reason: reason.value.trim() })); }
          catch (err) { ui.showError(err); }
        }, 'action--danger'));
      });
    });
  }

  /* --------------------------------------------------------- payments */

  function money(amount, currency) {
    return currency === 'XTR' ? num(amount) + ' Stars' : num(Math.round(amount / 100)) + ' ' + currency;
  }

  async function payments(view) {
    loading(view);
    try {
      const data = await api('/api/admin/payments');
      view.textContent = '';
      const kpis = el('div', 'kpis');
      const kpi = (value, label) => {
        const k = el('div', 'kpi');
        k.append(el('b', null, value), el('small', null, label));
        return k;
      };
      const sum = (obj) => Object.keys(obj).map((c) => money(obj[c], c)).join(' · ') || '0';
      kpis.append(kpi(num(data.count_30d), S('app_admin_pay_count_30d')), kpi(sum(data.revenue_30d), S('app_admin_pay_30d')),
        kpi(sum(data.revenue_total), S('app_admin_pay_total')));
      view.appendChild(kpis);
      if (!data.items.length) { view.appendChild(ui.empty('star', S('app_admin_pay_empty'))); return; }
      const t = el('div', 'section-title');
      t.appendChild(el('span', null, S('app_admin_pay_recent')));
      view.appendChild(t);
      data.items.forEach((p) => {
        const r = el('button', 'kv kv--card kv--tap');
        r.type = 'button';
        r.append(el('span', null, '#' + p.id + ' · ' + p.provider + ' · ' + p.product + ' · ' + K.fmtShortDate(p.created)),
          el('b', null, money(p.amount, p.currency)));
        if (p.user_id) r.addEventListener('click', () => openUser(p.user_id));
        view.appendChild(r);
      });
    } catch (err) { fail(view, err); }
  }

  /* ------------------------------------------------------- growth (v8) */

  async function growth(view) {
    loading(view);
    try {
      const d = await api('/api/admin/growth');
      view.textContent = '';
      const kpis = el('div', 'kpis');
      const kpi = (value, label) => {
        const k = el('div', 'kpi');
        k.append(el('b', null, value), el('small', null, label));
        return k;
      };
      if (d.ask) {
        // v24.1 anonymous questions: how the personal links spread
        kpis.append(
          kpi('📩 ' + num(d.ask.links), S('app_admin_ask_links')),
          kpi(num(d.ask.questions) + ' · +' + num(d.ask.questions_24h), S('app_admin_ask_questions')),
          kpi('👥 ' + num(d.ask.joined), S('app_admin_ask_joined')),
        );
      }
      kpis.append(
        kpi(num(d.referrals.qualified) + ' / ' + num(d.referrals.invited), S('app_admin_growth_invites')),
        kpi(num(d.referrals.gifts), S('app_admin_growth_gifts', { days: d.referrals.gift_days })),
        kpi('🔥 ' + num(d.streaks.live), S('app_admin_growth_streaks', { n: d.streaks.longest })),
        kpi(num(d.groups.active), S('app_admin_growth_groups')),
        kpi(num(d.inline.polls), S('app_admin_growth_polls', { n: d.inline.votes })),
      );
      view.appendChild(kpis);

      // ---- public channel
      const ch = d.channel;
      view.appendChild(kvCard(S('app_admin_channel'), [
        [S('app_admin_channel_status'), ch.enabled ? (ch.channel || '') : S('app_admin_channel_off')],
        ch.enabled ? [S('app_admin_channel_every'), S('app_admin_channel_every_v', { h: ch.interval_hours, from: ch.hours[0], to: ch.hours[1] })] : null,
        ch.enabled ? [S('app_admin_channel_last'), ch.last_posted ? K.fmtShortDate(ch.last_posted) + ' ' + clock(ch.last_posted) : '—'] : null,
        [S('app_admin_channel_posted'), num(ch.posted)],
        [S('app_admin_channel_min'), String(ch.min_score)],
      ]));
      if (!ch.enabled) view.appendChild(el('small', 'fine', S('app_admin_channel_setup')));
      const t = el('div', 'section-title');
      t.appendChild(el('span', null, S('app_admin_channel_next')));
      view.appendChild(t);
      if (!ch.candidates.length) view.appendChild(ui.empty('flame', S('app_admin_channel_none')));
      ch.candidates.forEach((p) => view.appendChild(channelRow(p, ch.enabled, () => growth(view))));
      if (ch.recent.length) {
        const r = el('div', 'section-title');
        r.appendChild(el('span', null, S('app_admin_channel_recent')));
        view.appendChild(r);
        ch.recent.forEach((p) => {
          const row = el('div', 'kv kv--card');
          row.append(el('span', null, (p.status === 'posted' ? '📣 ' : '⏭ ') + p.text.slice(0, 80)),
            el('b', null, K.fmtShortDate(p.at)));
          view.appendChild(row);
        });
      }

      // ---- groups
      const g = el('div', 'section-title');
      g.appendChild(el('span', null, S('app_admin_groups', { n: d.groups.active })));
      view.appendChild(g);
      if (!d.groups.items.length) view.appendChild(el('p', 'muted page-sub', S('app_admin_groups_none')));
      d.groups.items.forEach((x) => {
        const row = el('div', 'kv kv--card' + (x.active ? '' : ' is-muted'));
        row.append(el('span', null, (x.active ? '👥 ' : '🚪 ') + (x.title || '—') + ' · ' + x.language.toUpperCase() + (x.anon ? '' : ' · ' + S('app_admin_groups_anon_off'))),
          el('b', null, S('app_admin_groups_msgs', { n: x.messages })));
        view.appendChild(row);
      });
      view.appendChild(el('small', 'fine', S('app_admin_growth_hint')));
    } catch (err) { fail(view, err); }
  }

  function clock(iso) {
    const d = new Date(iso);
    return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
  }

  function channelRow(p, enabled, refresh) {
    const card = el('div', 'card adm-channel');
    card.appendChild(el('small', 'muted', S('kind_' + p.kind) + ' · ❤️ ' + p.likes + ' · 💬 ' + p.comments + ' · ⭐ ' + p.score));
    card.appendChild(el('p', 'adm-channel__text', p.text));
    const actions = el('div', 'adm-channel__actions');
    const post = ui.button(S('app_admin_channel_post'), 'btn--primary btn--sm', () => ui.busy(post, async () => {
      await api('/api/admin/growth/channel/' + p.id + '/post', {});
      toast(S('app_admin_channel_posted_ok'), 'success');
      refresh();
    }), 'send');
    post.disabled = !enabled;
    const skip = ui.button(S('app_admin_channel_skip'), 'btn--ghost btn--sm', () => ui.busy(skip, async () => {
      await api('/api/admin/growth/channel/' + p.id + '/skip', {});
      refresh();
    }));
    actions.append(post, skip);
    card.appendChild(actions);
    return card;
  }

  /* ----------------------------------------------------- announcement */

  async function announce(view) {
    loading(view);
    try {
      const { announcement: a } = await api('/api/admin/announcement');
      view.textContent = '';
      view.appendChild(el('p', 'muted page-sub', S('app_admin_announce_hint')));
      let active = a.active;
      const toggle = ui.toggleRow(S('app_admin_announce_show'), S('app_admin_announce_show_sub'), active, (v) => { active = v; });
      const box = el('div', 'list');
      box.appendChild(toggle);
      view.appendChild(box);
      const areas = {};
      ['uz', 'ru', 'en'].forEach((lang) => {
        areas[lang] = ui.textArea(a.texts[lang] || '', 300, S('app_admin_bc_text', { language: lang.toUpperCase() }), 3);
        view.appendChild(ui.field(lang.toUpperCase(), areas[lang]));
      });
      const save = ui.button(S('app_save'), 'btn--primary btn--block', () => ui.busy(save, async () => {
        const texts = {};
        Object.keys(areas).forEach((l) => { texts[l] = areas[l].input.value.trim(); });
        await api('/api/admin/announcement', { active, texts });
        haptic('success');
        toast(S('app_done'), 'success');
        if (K.home) K.home.refresh(true);
      }), 'check');
      view.appendChild(save);
    } catch (err) { fail(view, err); }
  }

  /* -------------------------------------------------------------- ads */

  async function ads(view) {
    loading(view);
    try {
      const data = await api('/api/admin/ads');
      view.textContent = '';
      view.appendChild(ui.button(S('app_admin_ad_new'), 'btn--primary btn--block', () => adForm(() => ads(view)), 'plus'));
      if (!data.items.length) view.appendChild(ui.empty('megaphone', S('app_admin_no_ads')));
      data.items.forEach((a) => {
        const card = el('div', 'mod-card');
        const head = el('div', 'mod-card__head');
        head.appendChild(el('span', 'kind-badge' + (a.active ? ' kind-badge--ok' : ''), a.active ? S('app_admin_ad_active') : S('app_admin_ad_off')));
        head.appendChild(el('small', 'muted', S('app_admin_ad_stats', { views: a.impressions, clicks: a.clicks })));
        card.appendChild(head);
        card.appendChild(el('b', null, a.title));
        card.appendChild(el('div', 'mod-card__text', a.text + (a.url ? '\n' + a.url : '')));
        const row = el('div', 'row');
        row.appendChild(ui.button(a.active ? S('app_admin_ad_pause') : S('app_admin_ad_start'), 'btn--soft btn--sm', async () => {
          try { await api('/api/admin/ads/' + a.id, { active: !a.active }); ads(view); } catch (err) { ui.showError(err); }
        }));
        row.appendChild(ui.button(S('app_delete'), 'btn--danger btn--sm', () => K.confirmSheet(S('app_delete'), a.title, S('app_delete'), true, async () => {
          try { await api('/api/admin/ads/' + a.id, { delete: true }); ads(view); } catch (err) { ui.showError(err); }
        })));
        card.appendChild(row);
        view.appendChild(card);
      });
    } catch (err) { fail(view, err); }
  }

  function adForm(done) {
    K.openPage(S('app_admin_ad_new'), (body, page) => {
      body.appendChild(el('p', 'muted page-sub', S('app_admin_ad_hint')));
      const title = ui.textInput('', 80, S('app_admin_ad_title'));
      const text = ui.textArea('', 300, S('app_admin_ad_text'), 4);
      const url = ui.textInput('', 255, 'https://...', 'url');
      body.append(ui.field(S('app_admin_ad_title'), title), ui.field(S('app_admin_ad_text'), text), ui.field(S('app_admin_ad_url'), url));
      const save = ui.button(S('app_save'), 'btn--primary btn--block', () => ui.busy(save, async () => {
        await api('/api/admin/ads', { title: title.value.trim(), text: text.input.value.trim(), url: url.value.trim() || null, active: true });
        haptic('success');
        page.close();
        done();
      }), 'check');
      body.appendChild(save);
    });
  }

  /* -------------------------------------------------------- broadcast */

  async function broadcast(view) {
    loading(view);
    try {
      const data = await api('/api/admin/broadcasts');
      view.textContent = '';
      let segment = 'all';
      view.appendChild(el('span', 'field__label', S('app_admin_segment')));
      view.appendChild(ui.chips(Object.keys(data.segments).map((s) => [s, S('seg_' + s) + ' · ' + data.segments[s]]), segment, (v) => { segment = v; }));
      const areas = {};
      ['uz', 'ru', 'en'].forEach((lang) => {
        areas[lang] = ui.textArea('', 3500, S('app_admin_bc_text', { language: lang.toUpperCase() }), 4);
        view.appendChild(ui.field(lang.toUpperCase(), areas[lang]));
      });
      view.appendChild(el('small', 'fine', S('app_admin_bc_hint')));
      // v24: an "Open" button under the message (which part of the app it opens)
      let button = '';
      view.appendChild(el('span', 'field__label', S('app_admin_bc_button')));
      view.appendChild(ui.chips(['', 'app', 'mafia', 'quests', 'premium', 'planner', 'events'].map((b) => [b, S('app_admin_bc_btn_' + (b || 'none'))]),
        button, (v) => { button = v; }));
      const collect = () => {
        const texts = {};
        Object.keys(areas).forEach((l) => { const v = areas[l].input.value.trim(); if (v) texts[l] = v; });
        if (!Object.keys(texts).length) { toast(S('app_err_too_short'), 'error'); return null; }
        return texts;
      };
      // v24: try it on yourself first - the message comes exactly as people will get it
      const test = ui.button(S('app_admin_bc_test'), 'btn--soft btn--block', () => {
        const texts = collect();
        if (!texts) return;
        ui.busy(test, async () => {
          const r = await api('/api/admin/broadcasts/test', { segment, texts, button });
          toast(S(r.ok ? 'app_admin_bc_test_ok' : 'app_admin_bc_test_fail'), r.ok ? 'success' : 'error');
        });
      }, 'eye');
      view.appendChild(test);
      const send = ui.button(S('app_admin_bc_send'), 'btn--primary btn--block', () => {
        const texts = collect();
        if (!texts) return;
        K.confirmSheet(S('app_admin_bc_send'), S('app_admin_bc_confirm', { n: data.segments[segment] }), S('app_admin_bc_send'), false, () => ui.busy(send, async () => {
          await api('/api/admin/broadcasts', { segment, texts, button });
          haptic('success');
          toast(S('app_admin_bc_started'), 'success');
          broadcast(view);
        }));
      }, 'send');
      view.appendChild(send);
      if (data.items.length) {
        const t = el('div', 'section-title');
        t.appendChild(el('span', null, S('app_admin_bc_history')));
        view.appendChild(t);
        data.items.forEach((b) => {
          const r = el('div', 'kv kv--card');
          r.append(el('span', null, '#' + b.id + ' · ' + S('seg_' + b.segment) + ' · ' + K.fmtShortDate(b.created)),
            el('b', null, S('app_admin_bc_status_' + b.status) + ' ' + b.sent + '/' + b.total + (b.failed ? ' (−' + b.failed + ')' : '')));
          view.appendChild(r);
        });
      }
    } catch (err) { fail(view, err); }
  }

  /* ------------------------------------------------------------- logs */

  // v24: search (action, details, admin / user id) and "load more"
  async function logs(view, query) {
    loading(view);
    query = typeof query === 'string' ? query : '';  // sections are called as (view, perms)
    view.textContent = '';
    const search = ui.textInput(query, 64, S('app_admin_logs_search'));
    search.type = 'search';
    let timer = null;
    search.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => paint(search.value.trim(), null, true), 400); });
    const list = el('div', 'logs');
    view.append(search, list);

    async function paint(q, before, fresh) {
      if (fresh) { list.textContent = ''; list.appendChild(ui.skeleton(2)); }
      try {
        const data = await api('/api/admin/logs?q=' + encodeURIComponent(q || '') + (before ? '&before=' + before : ''));
        if (fresh) list.textContent = '';
        const old = list.querySelector('.logs__more');
        if (old) old.remove();
        if (fresh && !data.items.length) { list.appendChild(ui.empty('list', S('app_admin_no_logs'))); return; }
        data.items.forEach((l) => {
          const r = el('div', 'log');
          r.appendChild(el('b', null, l.action));
          r.appendChild(el('span', null, (l.admin ? 'admin ' + l.admin : 'system') + (l.target ? ' → #' + l.target : '') + (l.details ? ' · ' + l.details : '')));
          r.appendChild(el('small', null, K.fmtShortDate(l.created) + ' ' + K.fmtTime(new Date(l.created).getTime())));
          list.appendChild(r);
        });
        if (data.next) {
          const more = ui.button(S('app_load_more'), 'btn--ghost btn--block logs__more', () => paint(q, data.next, false));
          list.appendChild(more);
        }
      } catch (err) { if (fresh) list.textContent = ''; ui.showError(err); }
    }
    paint(query, null, true);
  }

  /* ------------------------------------------------- v24 security / system health */

  function duration(sec) {
    sec = Math.max(0, sec | 0);
    const d = Math.floor(sec / 86400);
    const h = Math.floor((sec % 86400) / 3600);
    const m = Math.floor((sec % 3600) / 60);
    return (d ? d + S('app_sec_d') + ' ' : '') + h + S('app_sec_h') + ' ' + m + S('app_sec_m');
  }

  async function security(view) {
    loading(view);
    let d;
    try { d = await api('/api/admin/system'); } catch (err) { fail(view, err); return; }
    view.textContent = '';
    const ok = (good) => (good ? '✅ ' : '⚠️ ');
    view.appendChild(kvCard('🖥 ' + S('app_sec_system'), [
      [S('app_sec_version'), d.version + ' · Python ' + d.python],
      [S('app_sec_uptime'), duration(d.uptime_seconds)],
      [S('app_sec_memory'), (d.memory_mb != null ? d.memory_mb + ' MB' : '—') + (d.memory_available_mb != null ? ' · ' + S('app_sec_free') + ' ' + num(d.memory_available_mb) + ' MB' : '')],
      [S('app_sec_disk'), ok(d.disk.used_percent < 85) + d.disk.used_percent + '% · ' + S('app_sec_free') + ' ' + bytes(d.disk.free)],
      [S('app_admin_storage_db'), bytes(d.database_bytes)],
      [S('app_sec_online'), num(d.online) + ' · ' + S('app_sec_sockets', { n: d.sockets })],
      [S('app_sec_mafia'), num(d.mafia_rooms)],
    ]));
    const b = d.backups || {};
    view.appendChild(kvCard('💾 ' + S('app_sec_backups'), b.available ? [
      [S('app_sec_backups_last'), ok(b.ok) + (b.last ? K.fmtShortDate(b.last) + ' ' + K.fmtTime(new Date(b.last).getTime()) + ' · ' + S('app_sec_hours_ago', { n: b.last_age_hours }) : '—')],
      [S('app_sec_backups_count'), num(b.count) + ' · ' + bytes(b.bytes)],
    ] : [[S('app_sec_backups'), S('app_sec_backups_na')]]));
    const s = d.settings || {};
    view.appendChild(kvCard('⚙️ ' + S('app_sec_settings'), [
      [S('app_sec_dev_mode'), ok(!s.dev_mode) + S(s.dev_mode ? 'app_sec_on' : 'app_sec_off')],
      [S('app_sec_block_links'), ok(s.block_links) + S(s.block_links ? 'app_sec_on' : 'app_sec_off')],
      [S('app_sec_premod'), S(s.premoderation ? 'app_sec_on' : 'app_sec_off')],
    ]));
    const g = d.guard;
    if (g) {
      view.appendChild(kvCard('🛡 ' + S('app_sec_guard'), [
        [S('app_sec_requests'), num(g.requests_1h)],
        [S('app_sec_auth_fail'), num(g.auth_fail_1h)],
        [S('app_sec_flood'), ok(!g.flood_1h) + num(g.flood_1h)],
        [S('app_sec_refused'), num(g.refused_1h)],
        [S('app_sec_too_big'), num(g.too_big_1h)],
      ]));
      view.appendChild(el('p', 'fine', S('app_sec_limits', { n: num(g.limits.per_minute), f: g.limits.auth_fail, m: g.limits.block_minutes, mb: g.limits.max_body_mb })));
      view.appendChild(el('div', 'section-title', '🚫 ' + S('app_sec_blocked') + ' · ' + g.blocked.length));
      if (!g.blocked.length) view.appendChild(el('p', 'muted page-sub', S('app_sec_blocked_none')));
      g.blocked.forEach((x) => {
        const row = el('div', 'card adm-kv');
        const r = el('div', 'kv');
        r.append(el('span', null, x.ip + ' · ' + S('app_sec_reason_' + x.reason) + ' · ' + S('app_sec_left', { n: Math.ceil(x.left / 60) })));
        const un = ui.button(S('app_sec_unblock'), 'btn--soft btn--sm', () => ui.busy(un, async () => {
          await api('/api/admin/system/unblock', { ip: x.ip });
          toast(S('app_saved'), 'success');
          security(view);
        }));
        r.appendChild(un);
        row.appendChild(r);
        view.appendChild(row);
      });
    }
    view.appendChild(el('div', 'section-title', (d.errors_24h ? '⚠️ ' : '✅ ') + S('app_sec_errors', { n: d.errors_24h })));
    if (!d.errors.length) view.appendChild(el('p', 'muted page-sub', S('app_sec_errors_none')));
    const list = el('div', 'logs');
    d.errors.forEach((e) => {
      const r = el('div', 'log');
      r.appendChild(el('b', null, e.logger));
      r.appendChild(el('span', null, e.text));
      r.appendChild(el('small', null, K.fmtTime(e.ts * 1000)));
      list.appendChild(r);
    });
    view.appendChild(list);
    view.appendChild(el('p', 'fine', S('app_sec_note')));
    view.appendChild(ui.button(S('app_sec_refresh'), 'btn--ghost btn--block', () => security(view), 'refresh'));
  }

  /* ------------------------------------------------ v17 staff chats */

  // Open (or reuse) a chat with anyone. It opens in the normal chat tab; the person sees the administration.
  async function staffChat(id, btn) {
    await ui.busy(btn, async () => {
      await api('/api/admin/users/' + id + '/chat', {});
      haptic('success');
      toast(S('app_admin_staff_chat_opened'), 'success');
      K.closeAllPages();
      K.setTab('chat');
    });
  }

  function allChatRow(c) {
    const row = el('button', 'adm-user adm-chat');
    row.type = 'button';
    const text = el('div', 'adm-user__text');
    const dot = (p) => (p && p.presence && p.presence !== 'offline' ? '🟢 ' : '⚪ ');
    text.appendChild(el('b', 'adm-user__name', dot(c.a) + personLine(c.a)));
    text.appendChild(el('b', 'adm-user__name', dot(c.b) + personLine(c.b)));
    text.appendChild(el('small', 'adm-user__ids', (c.origin === 'staff' ? '🛡 ' : '') +
      S('app_admin_chat_last', { n: c.messages, t: ui.timeAgo(c.last_message || c.started) })));
    row.append(text, el('span', 'adm-user__num', '#' + c.match_id));
    row.addEventListener('click', () => {
      haptic('select');
      K.openSheet(S('app_admin_chat_title', { id: c.match_id }), (body) => {
        body.appendChild(K.actionButton('eye', S('app_admin_view_chat'), () => { K.closeSheet(); openChatLog(c.match_id); }));
        [c.a, c.b].filter(Boolean).forEach((p) => {
          const name = p.name || (p.username ? '@' + p.username : '#' + p.id);
          body.appendChild(K.actionButton('send', S('app_admin_write_to', { name }), () => { K.closeSheet(); staffChat(p.id); }));
          body.appendChild(K.actionButton('user', S('app_admin_open_user', { name }), () => { K.closeSheet(); openUser(p.id); }));
        });
      });
    });
    return row;
  }

  function allChats(view) {
    const search = ui.textInput('', 64, S('app_admin_chats_search'), 'search');
    const info = el('small', 'muted adm-count');
    const list = el('div', 'adm-users');
    const more = ui.button(S('app_admin_more'), 'btn--ghost btn--block', () => load(false));
    more.hidden = true;
    view.append(ui.field(null, search), info, list, more);
    let next = 0;
    let timer = null;
    let seq = 0;
    async function load(reset) {
      if (reset) { next = 0; list.textContent = ''; list.appendChild(ui.skeleton(2)); }
      const mine = ++seq;
      try {
        const d = await api('/api/admin/chats?q=' + encodeURIComponent(search.value.trim()) + '&offset=' + (next || 0));
        if (mine !== seq) return;
        if (reset) list.textContent = '';
        info.textContent = S('app_admin_all_chats_n', { n: d.total });
        if (!d.items.length && reset) list.appendChild(ui.empty('chat', S('app_admin_no_chats')));
        d.items.forEach((c) => list.appendChild(allChatRow(c)));
        next = d.next;
        more.hidden = d.next == null;
      } catch (err) { if (reset) list.textContent = ''; ui.showError(err); }
    }
    search.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => load(true), 350); });
    load(true);
  }

  function openAllChats() {
    K.openPage('🛡 ' + S('app_admin_all_chats'), (body, page) => {
      page.el.classList.add('page--admin');
      body.appendChild(el('p', 'muted page-sub', S('app_admin_all_chats_lead')));
      const view = el('div', 'admin-view');
      body.appendChild(view);
      allChats(view);
    });
  }

  /* ------------------------------------------------- v17 maintenance */

  function bytes(n) {
    n = n || 0;
    if (n < 1024) return n + ' B';
    if (n < 1048576) return (n / 1024).toFixed(1) + ' KB';
    if (n < 1073741824) return (n / 1048576).toFixed(1) + ' MB';
    return (n / 1073741824).toFixed(2) + ' GB';
  }

  const CLEAN_DAYS = { orphans: 0, chat_images: 30, chat_voice: 30, stories: 1, logs: 7 };

  async function maintenance(view) {
    loading(view);
    let d;
    try { d = await api('/api/admin/maintenance'); } catch (err) { fail(view, err); return; }
    view.textContent = '';
    const folders = d.folders || {};
    const media = Object.values(folders).reduce((n, f) => n + (f.bytes || 0), 0);
    const ch = d.chat || {};
    view.appendChild(kvCard('💾 ' + S('app_admin_storage'), [
      [S('app_admin_storage_media'), bytes(media)],
      ...Object.entries(folders).map(([k, f]) => ['· ' + k, bytes(f.bytes) + ' / ' + f.files]),
      [S('app_admin_storage_db'), bytes(d.database && d.database.bytes)],
      [S('app_admin_storage_logs'), bytes(d.logs && d.logs.bytes) + ' / ' + ((d.logs && d.logs.files) || 0)],
      [S('app_admin_storage_chat'), '📷 ' + (ch.images || 0) + ' · 🎤 ' + (ch.voice || 0)],
      [S('app_admin_storage_groups'), '📷 ' + (ch.group_images || 0) + ' · 🎤 ' + (ch.group_voice || 0)],
    ]));
    const cache = d.cache || {};
    view.appendChild(kvCard('🧠 ' + S('app_admin_cache'), Object.entries(cache).map(([k, v]) => [k, num(v)])));
    const clear = ui.button(S('app_admin_cache_clear'), 'btn--soft btn--block', () => {
      K.confirmSheet(S('app_admin_cache_clear'), S('app_admin_cache_clear_sub'), S('app_admin_cache_clear'), false, () => ui.busy(clear, async () => {
        await api('/api/admin/maintenance/cache', {});
        haptic('success');
        toast(S('app_admin_cache_cleared'), 'success');
        maintenance(view);
      }));
    }, 'refresh');
    view.appendChild(clear);
    view.appendChild(el('div', 'section-title', '🧹 ' + S('app_admin_clean')));
    view.appendChild(el('p', 'muted page-sub', S('app_admin_clean_lead')));
    (d.kinds || Object.keys(CLEAN_DAYS)).forEach((kind) => {
      const card = el('div', 'card clean-card');
      card.appendChild(el('b', null, S('app_admin_clean_' + kind)));
      card.appendChild(el('small', 'muted', S('app_admin_clean_' + kind + '_sub')));
      const row = el('div', 'clean-card__row');
      let days = CLEAN_DAYS[kind] != null ? CLEAN_DAYS[kind] : 30;
      if (kind !== 'orphans') {
        const opts = kind === 'stories' ? [0, 1, 7] : (kind === 'logs' ? [0, 7, 30] : [7, 30, 90, 180]);
        row.appendChild(ui.chips(opts.map((n) => [String(n), n ? S('app_admin_older_days', { n }) : S('app_admin_clean_all')]), String(days), (v) => { days = +v; }));
      }
      const go = ui.button(S('app_admin_clean_run'), 'btn--danger btn--sm', () => {
        K.confirmSheet(S('app_admin_clean_' + kind), S('app_admin_clean_confirm'), S('app_admin_clean_run'), true, () => ui.busy(go, async () => {
          const r = await api('/api/admin/maintenance/clean', { kind, days });
          haptic('success');
          toast(S('app_admin_cleaned', { files: num(r.files), size: bytes(r.bytes) }), 'success');
          maintenance(view);
        }));
      }, 'trash');
      row.appendChild(go);
      card.appendChild(row);
      view.appendChild(card);
    });
  }

  K.adminTools = { openChatLog, openUser, openAllChats, staffChat, openAdmin };

  document.addEventListener('DOMContentLoaded', () => { $('open-admin').addEventListener('click', openAdmin); });
})();
