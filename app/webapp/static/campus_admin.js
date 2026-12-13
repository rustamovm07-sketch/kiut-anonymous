/* KIUT Anonymous v21 — admin panel sections for the campus modules.
 * admin.js calls K.adminCampus[key](view, perms). Every action is checked again on the server;
 * Student Voice cards never contain the author's account (anonymous cases have no author at all). */
(() => {
  'use strict';

  const K = window.KIUT;
  const { S, el, icon, haptic, toast, api, ui, state } = K;

  function loading(view) { view.textContent = ''; view.appendChild(ui.skeleton(3)); }
  function fail(view, err) { view.textContent = ''; ui.showError(err); }
  function pill(text, cls) { return el('span', 'cp-pill' + (cls ? ' cp-pill--' + cls : ''), text); }
  const VOICE_CLS = { new: 'new', under_review: 'work', needs_info: 'warn', response_provided: 'ok', closed: 'muted', rejected: 'bad' };
  const NEED_TEXT = ['response_provided', 'needs_info', 'rejected'];

  // CSV comes from an authorised GET; Telegram's webview cannot always save files, so also copy it.
  async function downloadCsv(path, name) {
    try {
      const res = await fetch(path, { headers: { Authorization: state.auth }, cache: 'no-store' });
      if (!res.ok) throw Object.assign(new Error('forbidden'), { status: res.status });
      const text = await res.text();
      try {
        const a = el('a');
        a.href = URL.createObjectURL(new Blob([text], { type: 'text/csv;charset=utf-8' }));
        a.download = name;
        document.body.appendChild(a);
        a.click();
        setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
      } catch (_) { /* fall back to the clipboard only */ }
      ui.copyText(text);
    } catch (err) { ui.showError(err); }
  }

  /* ------------------------------------------------------ Student Voice */

  function voiceCase(id, onChange) {
    K.openPage('📣 ' + S('app_admin_voice'), async (body) => {
      body.appendChild(ui.skeleton(2));
      let c;
      try { c = (await api('/api/admin/voice/' + id)).case; } catch (err) { body.textContent = ''; ui.showError(err); return; }
      function paint() {
        body.textContent = '';
        const head = el('div', 'cp-card__head');
        head.append(pill('#' + c.code), pill(S('app_voice_kind_' + c.kind)), pill(S('app_voice_cat_' + c.category), 'soft'),
          pill(S('app_voice_status_' + c.status), VOICE_CLS[c.status]));
        if (c.faculty) head.append(pill(S('fac_' + c.faculty), 'soft'));
        body.appendChild(head);
        body.appendChild(el('b', 'cp-card__title', c.title));
        body.appendChild(el('p', 'cp-card__text', c.text));
        body.appendChild(el('small', 'muted', (c.author ? S('app_voice_named_by', { name: c.author }) : S('app_voice_anon_short')) + ' · ' + ui.timeAgo(c.created)));
        body.appendChild(el('p', 'fine cp-note', S('app_voice_staff_privacy')));
        if (c.timeline && c.timeline.length) {
          body.appendChild(el('div', 'section-title', S('app_voice_history')));
          const tl = el('div', 'cp-timeline');
          c.timeline.forEach((u) => {
            const row = el('div', 'cp-timeline__row cp-timeline__row--' + u.author);
            row.appendChild(el('small', null, (u.author === 'staff' ? S('app_voice_by_staff') : S('app_voice_by_student')) + ' · ' + ui.timeAgo(u.at)));
            if (u.status) row.appendChild(pill(S('app_voice_status_' + u.status), VOICE_CLS[u.status]));
            if (u.text) row.appendChild(el('p', null, u.text));
            tl.appendChild(row);
          });
          body.appendChild(tl);
        }
        if (!c.next || !c.next.length) return;
        body.appendChild(el('div', 'section-title', S('app_voice_change_status')));
        const area = ui.textArea('', 3000, S('app_voice_reply_ph'), 4);
        body.appendChild(area);
        body.appendChild(el('p', 'fine', S('app_voice_reply_hint')));
        const bar = el('div', 'cp-admin-bar');
        c.next.forEach((st) => {
          const b = ui.button(S('app_voice_to_' + st), st === 'rejected' ? 'btn--ghost btn--sm' : 'btn--primary btn--sm', () => {
            const text = area.input.value.trim();
            if (NEED_TEXT.includes(st) && !text) { toast(S('app_err_voice_need_text'), 'error'); area.input.focus(); return; }
            ui.busy(b, async () => {
              c = (await api('/api/admin/voice/' + c.id + '/status', { status: st, text })).case;
              haptic('success');
              toast(S('app_saved'), 'success');
              if (onChange) onChange();
              paint();
            });
          });
          bar.appendChild(b);
        });
        body.appendChild(bar);
      }
      paint();
    });
  }

  function voice(view) {
    let status = 'open';
    const top = el('div');
    const box = el('div', 'cp-list');
    view.append(top, box);
    top.appendChild(el('p', 'fine cp-note', S('app_voice_staff_privacy')));
    top.appendChild(ui.chips(['open', 'new', 'under_review', 'needs_info', 'response_provided', 'closed', 'rejected']
      .map((s) => [s, s === 'open' ? S('app_voice_open') : S('app_voice_status_' + s)]), status, (v) => { status = v; load(0, true); }));
    async function load(offset, first) {
      if (first) { box.textContent = ''; box.appendChild(ui.skeleton(3)); }
      try {
        const res = await api('/api/admin/voice?status=' + status + '&offset=' + offset);
        if (first) box.textContent = '';
        if (first && !res.items.length) box.appendChild(ui.empty('inbox', S('app_voice_inbox_empty')));
        res.items.forEach((c) => {
          const b = el('button', 'cp-card');
          b.type = 'button';
          const head = el('div', 'cp-card__head');
          head.append(pill('#' + c.code), pill(S('app_voice_cat_' + c.category), 'soft'), pill(S('app_voice_status_' + c.status), VOICE_CLS[c.status]));
          b.append(head, el('b', 'cp-card__title', c.title), el('p', 'cp-card__text cp-clamp', c.text),
            el('small', 'muted', (c.anonymous ? S('app_voice_anon_short') : S('app_voice_named_short')) + ' · ' + ui.timeAgo(c.created)));
          b.addEventListener('click', () => voiceCase(c.id, () => load(0, true)));
          box.appendChild(b);
        });
        if (res.next != null) {
          const more = ui.button(S('app_load_more'), 'btn--ghost btn--block', () => { more.remove(); load(res.next, false); });
          box.appendChild(more);
        }
      } catch (err) { if (first) fail(box, err); else ui.showError(err); }
    }
    load(0, true);
  }

  function bars(title, data, prefix) {
    const wrap = el('div');
    wrap.appendChild(el('div', 'section-title', title));
    const entries = Object.entries(data || {});
    if (!entries.length) { wrap.appendChild(el('p', 'muted cp-empty', '—')); return wrap; }
    const max = Math.max(1, ...entries.map((e) => e[1]));
    const list = el('div', 'cp-bars');
    entries.forEach(([k, n]) => {
      const row = el('div', 'cp-bar');
      const bar = el('i');
      bar.style.width = Math.round((n / max) * 100) + '%';
      const track = el('div');
      track.appendChild(bar);
      row.append(el('span', null, prefix(k)), track, el('em', null, String(n)));
      list.appendChild(row);
    });
    wrap.appendChild(list);
    return wrap;
  }

  function vstats(view) {
    let days = 90;
    const top = el('div');
    const box = el('div');
    view.append(top, box);
    top.appendChild(ui.segmented([['30', S('app_days_n', { n: 30 })], ['90', S('app_days_n', { n: 90 })], ['365', S('app_days_n', { n: 365 })]],
      String(days), (v) => { days = Number(v); load(); }));
    async function load() {
      loading(box);
      try {
        const s = await api('/api/admin/voice/stats?days=' + days);
        box.textContent = '';
        const grid = el('div', 'cp-stat-grid');
        [[s.total, S('app_voice_stat_total')], [s.answered, S('app_voice_stat_answered')],
          [s.median_response_hours == null ? '—' : s.median_response_hours + S('app_hours_short'), S('app_voice_stat_median')]]
          .forEach(([v, label]) => { const c = el('div', 'cp-stat'); c.append(el('b', null, String(v)), el('small', null, label)); grid.appendChild(c); });
        box.appendChild(grid);
        box.appendChild(bars(S('app_voice_status'), s.by_status, (k) => S('app_voice_status_' + k)));
        box.appendChild(bars(S('app_voice_category'), s.by_category, (k) => S('app_voice_cat_' + k)));
        box.appendChild(bars(S('app_voice_kind'), s.by_kind, (k) => S('app_voice_kind_' + k)));
        box.appendChild(bars(S('app_voice_faculty'), s.by_faculty, (k) => (k === 'other' ? S('app_voice_fac_other') : (k === 'none' ? S('app_voice_faculty_none') : S('fac_' + k)))));
        box.appendChild(el('p', 'fine cp-note', S('app_voice_stats_note', { n: s.min_group })));
        box.appendChild(ui.button(S('app_voice_export'), 'btn--soft btn--block', () => downloadCsv('/api/admin/voice/export.csv?days=' + days, 'student-voice.csv'), 'list'));
      } catch (err) { fail(box, err); }
    }
    load();
  }

  /* ------------------------------------------------------------- events */

  function toLocalInput(iso) {
    if (!iso) return '';
    // the form works in Tashkent time (UTC+5), like the server
    return new Date(Date.parse(iso) + 5 * 3600 * 1000).toISOString().slice(0, 16);
  }

  function events(view) {
    let status = 'pending';
    const top = el('div', 'cp-admin-bar');
    const box = el('div', 'cp-list');
    view.append(top, box);
    top.appendChild(ui.button(S('app_event_new_official'), 'btn--primary btn--sm', () => {
      if (!K.campus) return;
      K.campus.eventForm(S('app_event_new_official'), true, async (p) => { const r = await api('/api/admin/events', p); load(); return r; }, { official: true });
    }, 'plus'));
    view.insertBefore(ui.chips(['pending', 'published', 'rejected', 'cancelled'].map((s) => [s, S('app_event_status_' + s)]), status, (v) => { status = v; load(); }), box);
    async function setStatus(e, st, btn) {
      await ui.busy(btn, async () => {
        await api('/api/admin/events/' + e.id + '/status', { status: st });
        haptic('success');
        toast(S('app_saved'), 'success');
        load();
      });
    }
    async function load() {
      loading(box);
      try {
        const res = await api('/api/admin/events?status=' + status);
        box.textContent = '';
        if (!res.items.length) { box.appendChild(ui.empty('calendar', S('app_events_empty'))); return; }
        res.items.forEach((e) => {
          const card = el('div', 'cp-card');
          const head = el('div', 'cp-card__head');
          head.append(pill(e.official ? S('app_event_official') : S('app_event_community'), e.official ? 'ok' : 'soft'),
            pill(S('app_event_cat_' + e.category), 'soft'), pill(S('app_event_status_' + e.status), e.status === 'published' ? 'ok' : 'warn'));
          card.appendChild(head);
          card.appendChild(el('b', 'cp-card__title', e.title));
          const d = new Date(e.starts_at);
          card.appendChild(el('small', 'muted', K.fmtShortDate(e.starts_at) + ' ' + String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0') +
            (e.venue ? ' · ' + e.venue : '') + (e.organizer ? ' · ' + e.organizer : '') + ' · ' + S('app_event_going', { n: e.going })));
          if (e.description) card.appendChild(el('p', 'cp-card__text cp-clamp', e.description));
          const bar = el('div', 'cp-admin-bar');
          if (e.status === 'pending') {
            const ok = ui.button(S('app_event_publish'), 'btn--primary btn--sm', () => setStatus(e, 'published', ok), 'check');
            const no = ui.button(S('app_event_reject'), 'btn--ghost btn--sm', () => setStatus(e, 'rejected', no));
            bar.append(ok, no);
          }
          if (e.status === 'published') {
            const cancel = ui.button(S('app_event_cancel_event'), 'btn--ghost btn--sm', () => {
              K.confirmSheet(S('app_event_cancel_event'), S('app_event_cancel_confirm'), S('app_event_cancel_event'), true, () => setStatus(e, 'cancelled', cancel));
            });
            bar.append(cancel, ui.button(S('app_event_attendance'), 'btn--soft btn--sm', () => downloadCsv('/api/admin/events/' + e.id + '/attendance.csv', 'event-' + e.id + '.csv'), 'list'));
          }
          if (e.status === 'rejected' || e.status === 'cancelled') {
            const again = ui.button(S('app_event_publish'), 'btn--soft btn--sm', () => setStatus(e, 'published', again));
            bar.append(again);
          }
          bar.append(ui.button(S('app_edit'), 'btn--soft btn--sm', () => {
            if (!K.campus) return;
            K.campus.eventForm(S('app_edit'), true, async (p) => { const r = await api('/api/admin/events/' + e.id, p); load(); return r; },
              Object.assign({}, e, { starts_local: toLocalInput(e.starts_at), ends_local: toLocalInput(e.ends_at) }));
          }, 'edit'));
          card.appendChild(bar);
          box.appendChild(card);
        });
      } catch (err) { fail(box, err); }
    }
    load();
  }

  /* --------------------------------------------- market + study moderation */

  function modCard(x, title, text, meta, onAction) {
    const card = el('div', 'cp-card');
    const head = el('div', 'cp-card__head');
    head.append(pill(S('app_campus_reports_n', { n: x.reports || 0 }), x.reports ? 'bad' : 'soft'),
      pill(x.status === 'hidden' ? S('app_campus_hidden') : S('app_campus_visible'), x.status === 'hidden' ? 'warn' : 'ok'));
    card.appendChild(head);
    card.appendChild(el('b', 'cp-card__title', title));
    if (text) card.appendChild(el('p', 'cp-card__text cp-clamp', text));
    if (meta) card.appendChild(el('small', 'muted', meta));
    const bar = el('div', 'cp-admin-bar');
    const hidden = x.status === 'hidden';
    const b = ui.button(hidden ? S('app_campus_restore') : S('app_campus_hide'), hidden ? 'btn--soft btn--sm' : 'btn--primary btn--sm',
      () => ui.busy(b, async () => { await onAction(hidden ? 'restore' : 'hide'); haptic('success'); }), hidden ? 'eye' : 'eye-off');
    bar.appendChild(b);
    card.appendChild(bar);
    return card;
  }

  function market(view) {
    async function load() {
      loading(view);
      try {
        const res = await api('/api/admin/market');
        view.textContent = '';
        view.appendChild(el('p', 'fine cp-note', S('app_campus_mod_note')));
        if (!res.items.length) { view.appendChild(ui.empty('gift', S('app_campus_mod_empty'))); return; }
        const box = el('div', 'cp-list');
        res.items.forEach((x) => box.appendChild(modCard(x, x.title, x.description,
          S('app_market_cat_' + x.category) + ' · ' + (x.seller.nickname || S('app_anonymous')) + ' · ' + ui.timeAgo(x.created),
          async (action) => { await api('/api/admin/market/' + x.id, { action }); load(); })));
        view.appendChild(box);
      } catch (err) { fail(view, err); }
    }
    load();
  }

  function study(view) {
    async function load() {
      loading(view);
      try {
        const res = await api('/api/admin/study');
        view.textContent = '';
        view.appendChild(el('p', 'fine cp-note', S('app_campus_mod_note')));
        if (!res.resources.length && !res.groups.length) { view.appendChild(ui.empty('book', S('app_campus_mod_empty'))); return; }
        const box = el('div', 'cp-list');
        res.resources.forEach((r) => box.appendChild(modCard(r, r.title, r.kind === 'link' ? r.url : r.body,
          (r.kind === 'link' ? '🔗 ' + (r.domain || '') : '📝') + ' · ' + (r.author || S('app_anonymous')),
          async (action) => { await api('/api/admin/study/resource/' + r.id, { action }); load(); })));
        res.groups.forEach((g) => box.appendChild(modCard(g, '👥 ' + g.name, g.description, S('app_study_members', { n: g.members }),
          async (action) => { await api('/api/admin/study/group/' + g.id, { action }); load(); })));
        view.appendChild(box);
      } catch (err) { fail(view, err); }
    }
    load();
  }

  /* --------------------------------------------------------------- news */

  function news(view) {
    let lang = state.lang && ['uz', 'ru', 'en'].includes(state.lang) ? state.lang : 'uz';
    const top = el('div');
    const box = el('div', 'cp-list');
    view.append(top, box);
    top.appendChild(el('p', 'fine cp-note', S('app_news_admin_note')));
    const bar = el('div', 'cp-admin-bar');
    const refresh = ui.button(S('app_news_refresh'), 'btn--primary btn--sm', () => ui.busy(refresh, async () => {
      const res = (await api('/api/admin/news/refresh', {})).result || {};
      // one source being down is normal; report a failure only when nothing could be reached
      const values = Object.values(res);
      const failed = !values.length || values.every((n) => n < 0);
      toast(failed ? S('app_news_refresh_failed') : S('app_news_refreshed'), failed ? 'error' : 'success');
      load();
    }), 'refresh');
    bar.appendChild(refresh);
    top.append(bar, ui.segmented([['uz', 'UZ'], ['ru', 'RU'], ['en', 'EN']], lang, (v) => { lang = v; load(); }));
    async function load() {
      loading(box);
      try {
        const res = await api('/api/admin/news?lang=' + lang);
        box.textContent = '';
        if (!res.items.length) { box.appendChild(ui.empty('globe', S('app_news_empty'), S('app_news_empty_sub'))); return; }
        res.items.forEach((n) => {
          const card = el('div', 'cp-card');
          const head = el('div', 'cp-card__head');
          head.append(pill(n.hidden ? S('app_campus_hidden') : S('app_campus_visible'), n.hidden ? 'warn' : 'ok'));
          if (n.published) head.append(pill(K.fmtShortDate(n.published), 'soft'));
          card.append(head, el('b', 'cp-card__title', n.title));
          const row = el('div', 'cp-admin-bar');
          row.appendChild(ui.button(S('app_news_open'), 'btn--soft btn--sm', () => ui.openLink(n.url), 'link'));
          const t = ui.button(n.hidden ? S('app_campus_restore') : S('app_campus_hide'), 'btn--ghost btn--sm', () => ui.busy(t, async () => {
            await api('/api/admin/news/' + n.id, { hidden: !n.hidden });
            load();
          }), n.hidden ? 'eye' : 'eye-off');
          row.appendChild(t);
          card.appendChild(row);
          box.appendChild(card);
        });
      } catch (err) { fail(box, err); }
    }
    load();
  }

  K.adminCampus = { voice, vstats, events, market, study, news };
  void icon;
})();
