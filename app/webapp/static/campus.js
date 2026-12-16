/* KIUT Anonymous v21 — the Campus tab: KIUT news, Student Voice, events, student market, study hub.
 * Every action is checked on the server; this file only draws the screens. */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, icon, haptic, toast, api, ui, state } = K;
  const campus = { data: null, loadedAt: 0 };
  const STALE_MS = 60 * 1000;

  /* ------------------------------------------------------------ helpers */

  const opts = () => (campus.data && campus.data.options) || {};
  const facLabel = (code) => (code ? S('fac_' + code) : '');

  function when(iso) {
    const d = new Date(iso);
    const dd = String(d.getDate()).padStart(2, '0') + '.' + String(d.getMonth() + 1).padStart(2, '0');
    return dd + ' · ' + String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
  }

  function money(n) { return n == null ? '' : Number(n).toLocaleString('ru-RU').replace(/,/g, ' ') + ' ' + S('app_market_sum'); }

  function pill(text, cls) { return el('span', 'cp-pill' + (cls ? ' cp-pill--' + cls : ''), text); }

  function sectionTitle(text, action) {
    const t = el('div', 'section-title section-title--row');
    t.appendChild(el('span', null, text));
    if (action) t.appendChild(action);
    return t;
  }

  function linkBtn(text, onClick) {
    const b = el('button', 'link-btn', text);
    b.type = 'button';
    b.addEventListener('click', () => { haptic('light'); onClick(); });
    return b;
  }

  function moreButton(onClick) {
    return ui.button(S('app_load_more'), 'btn--ghost btn--block cp-more', onClick);
  }

  function chipsFrom(list, prefix, value, onChange, withAll) {
    const items = (withAll ? [['', S('app_all')]] : []).concat((list || []).map((k) => [k, S(prefix + k)]));
    return ui.chips(items, value, onChange);
  }

  // A page with a list that loads in pages: load(offset) -> {items, next}; card(item) -> node.
  function pagedList(box, load, card, emptyNode) {
    let next = 0;
    let busy = false;
    box.textContent = '';
    box.appendChild(ui.skeleton(3));
    const more = moreButton(() => go(false));
    async function go(first) {
      if (busy || next == null) return;
      busy = true;
      more.disabled = true;
      try {
        const res = await load(next);
        if (first) box.textContent = '';
        res.items.forEach((x) => box.appendChild(card(x)));
        next = res.next;
        if (first && !res.items.length && emptyNode) box.appendChild(emptyNode());
        more.remove();
        if (next != null) box.appendChild(more);
      } catch (err) { if (first) box.textContent = ''; ui.showError(err); }
      finally { busy = false; more.disabled = false; }
    }
    go(true);
    return { reload: () => { next = 0; box.textContent = ''; box.appendChild(ui.skeleton(2)); go(true); } };
  }

  function reportConfirm(onYes) {
    K.confirmSheet(S('app_campus_report_title'), S('app_campus_report_text'), S('app_menu_report'), true, onYes);
  }

  /* --------------------------------------------------------------- news */

  function newsCard(n, wide) {
    const b = el('button', 'cp-news' + (wide ? ' cp-news--wide' : ''));
    b.type = 'button';
    if (n.image) {
      const img = el('img', 'cp-news__img');
      img.src = n.image;
      img.alt = '';
      img.loading = 'lazy';
      img.referrerPolicy = 'no-referrer';
      img.addEventListener('error', () => img.remove());
      b.appendChild(img);
    }
    const t = el('span', 'cp-news__text');
    t.appendChild(el('b', null, n.title));
    if (wide && n.excerpt) t.appendChild(el('span', 'cp-news__excerpt', n.excerpt));
    t.appendChild(el('small', null, (n.published ? K.fmtShortDate(n.published) + ' · ' : '') + n.source));
    b.appendChild(t);
    b.addEventListener('click', () => { haptic('light'); ui.openLink(n.url); });
    return b;
  }

  function openNews() {
    K.openPage('📰 ' + S('app_news_title'), (body) => {
      body.appendChild(el('p', 'fine cp-note', S('app_news_source_note')));
      const list = el('div', 'cp-list');
      body.appendChild(list);
      pagedList(list, (offset) => api('/api/news?offset=' + offset), (n) => newsCard(n, true),
        () => ui.empty('globe', S('app_news_empty'), S('app_news_empty_sub')));
    });
  }

  /* ------------------------------------------------------ Student Voice */

  const VOICE_STATUS_CLS = { new: 'new', under_review: 'work', needs_info: 'warn', response_provided: 'ok', closed: 'muted', rejected: 'bad' };

  function voiceTimeline(c) {
    const box = el('div', 'cp-timeline');
    (c.timeline || []).forEach((u) => {
      const row = el('div', 'cp-timeline__row cp-timeline__row--' + u.author);
      const head = el('small', null, (u.author === 'staff' ? S('app_voice_by_staff') : S('app_voice_by_you')) + ' · ' + ui.timeAgo(u.at));
      row.appendChild(head);
      if (u.status) row.appendChild(pill(S('app_voice_status_' + u.status), VOICE_STATUS_CLS[u.status]));
      if (u.text) row.appendChild(el('p', null, u.text));
      box.appendChild(row);
    });
    return box;
  }

  function voiceCard(c, onChange) {
    const card = el('div', 'cp-card');
    const head = el('div', 'cp-card__head');
    head.append(pill(S('app_voice_kind_' + c.kind)), pill(S('app_voice_cat_' + c.category), 'soft'),
      pill(S('app_voice_status_' + c.status), VOICE_STATUS_CLS[c.status]));
    card.appendChild(head);
    card.appendChild(el('b', 'cp-card__title', c.title));
    card.appendChild(el('p', 'cp-card__text', c.text));
    card.appendChild(el('small', 'muted', '#' + c.code + ' · ' + (c.anonymous ? S('app_voice_anon_short') : S('app_voice_named_short')) + ' · ' + ui.timeAgo(c.created)));
    if (c.response) {
      const ans = el('div', 'sup-answer');
      const who = el('b', 'sup-answer__who');
      who.append(icon('shield'), el('span', null, S('app_voice_response')));
      ans.append(who, el('p', null, c.response));
      card.appendChild(ans);
    }
    const toggle = linkBtn(S('app_voice_history'), () => { tl.hidden = !tl.hidden; });
    const tl = voiceTimeline(c);
    tl.hidden = true;
    card.append(toggle, tl);
    if (c.status === 'needs_info') {
      const area = ui.textArea('', 3000, S('app_voice_info_ph'), 3);
      const send = ui.button(S('app_voice_info_send'), 'btn--primary btn--block', () => ui.busy(send, async () => {
        const res = await api('/api/voice/' + c.id + '/info', { text: area.input.value.trim() });
        toast(S('app_voice_info_sent'), 'success');
        onChange(res.case);
      }), 'send');
      card.append(el('p', 'cp-warn', S('app_voice_needs_info_hint')), area, send);
    }
    return card;
  }

  function openVoice() {
    const form = { kind: 'suggestion', category: 'study', anonymous: true, faculty: null };
    K.openPage('📣 ' + S('app_voice_title'), async (body) => {
      const hero = el('div', 'sup-hero');
      const art = el('div', 'sup-hero__icon');
      art.appendChild(icon('megaphone'));
      const txt = el('div', 'sup-hero__text');
      txt.append(el('b', null, S('app_voice_hero')), el('small', null, S('app_voice_lead')));
      hero.append(art, txt);
      body.appendChild(hero);
      body.appendChild(el('p', 'fine cp-note', S('app_voice_independent')));

      body.appendChild(sectionTitle(S('app_voice_kind')));
      body.appendChild(chipsFrom(opts().voice_kinds || ['suggestion', 'complaint', 'issue'], 'app_voice_kind_', form.kind, (v) => { form.kind = v; }));
      body.appendChild(sectionTitle(S('app_voice_category')));
      body.appendChild(chipsFrom(opts().voice_categories, 'app_voice_cat_', form.category, (v) => { form.category = v; }));
      body.appendChild(sectionTitle(S('app_voice_faculty')));
      if (K.facultySelect) body.appendChild(K.facultySelect('', (v) => { form.faculty = v; }, { options: opts(), noneLabel: S('app_voice_faculty_none') }));

      const title = ui.textInput('', 120, S('app_voice_title_ph'));
      body.appendChild(ui.field(S('app_voice_subject'), title));
      const area = ui.textArea('', 3000, S('app_voice_text_ph'), 6);
      body.appendChild(area);

      const privacy = el('p', 'fine cp-privacy');
      const paintPrivacy = () => { privacy.textContent = S(form.anonymous ? 'app_voice_privacy_anon' : 'app_voice_privacy_named'); };
      body.appendChild(ui.toggleRow(S('app_voice_anonymous'), S('app_voice_anonymous_sub'), true, (on) => { form.anonymous = on; paintPrivacy(); }));
      paintPrivacy();
      body.appendChild(privacy);

      const send = ui.button(S('app_voice_send'), 'btn--primary btn--block', () => {
        const t = title.value.trim();
        const x = area.input.value.trim();
        if (t.length < 5) { toast(S('app_err_voice_title_short'), 'error'); title.focus(); return; }
        if (x.length < 20) { toast(S('app_err_voice_text_short'), 'error'); area.input.focus(); return; }
        ui.busy(send, async () => {
          const res = await api('/api/voice', Object.assign({ title: t, text: x }, form));
          title.value = '';
          area.input.value = '';
          area.input.dispatchEvent(new Event('input'));
          haptic('success');
          toast(S('app_voice_sent', { code: res.case.code }), 'success');
          mine.unshift(res.case);
          paint();
        });
      }, 'send');
      body.appendChild(send);

      body.appendChild(sectionTitle(S('app_voice_mine')));
      const list = el('div', 'cp-list');
      body.appendChild(list);
      let mine = [];
      function paint() {
        list.textContent = '';
        if (!mine.length) { list.appendChild(el('p', 'muted cp-empty', S('app_voice_none'))); return; }
        mine.forEach((c, i) => list.appendChild(voiceCard(c, (fresh) => { mine[i] = fresh; paint(); })));
      }
      list.appendChild(ui.skeleton(2));
      try { mine = (await api('/api/voice')).items; paint(); } catch (err) { list.textContent = ''; ui.showError(err); }
    });
  }

  /* -------------------------------------------------------------- events */

  function eventCard(e, onChange) {
    const card = el('div', 'cp-card cp-event' + (e.official ? ' is-official' : ''));
    const date = el('div', 'cp-event__date');
    const d = new Date(e.starts_at);
    date.append(el('b', null, String(d.getDate())), el('small', null, d.toLocaleDateString(state.lang === 'en' ? 'en-GB' : (state.lang === 'ru' ? 'ru-RU' : 'uz-UZ'), { month: 'short' })));
    const main = el('div', 'cp-event__main');
    const head = el('div', 'cp-card__head');
    head.appendChild(pill(e.official ? S('app_event_official') : S('app_event_community'), e.official ? 'ok' : 'soft'));
    head.appendChild(pill(S('app_event_cat_' + e.category), 'soft'));
    if (e.status && e.status !== 'published') head.appendChild(pill(S('app_event_status_' + e.status), 'warn'));
    main.appendChild(head);
    main.appendChild(el('b', 'cp-card__title', e.title));
    const meta = [when(e.starts_at)];
    if (e.venue) meta.push(e.venue);
    if (e.organizer) meta.push(e.organizer);
    main.appendChild(el('small', 'muted', meta.join(' · ')));
    if (e.description) main.appendChild(el('p', 'cp-card__text', e.description));
    const foot = el('div', 'cp-event__foot');
    foot.appendChild(el('small', null, e.capacity ? S('app_event_going_cap', { n: e.going, cap: e.capacity }) : S('app_event_going', { n: e.going })));
    if (e.status === 'published' && onChange) {
      const btn = e.mine
        ? ui.button(S('app_event_cancel'), 'btn--ghost btn--sm', () => ui.busy(btn, async () => { onChange((await api('/api/events/' + e.id + '/cancel', {})).event); toast(S('app_event_cancelled')); }))
        : ui.button(e.full ? S('app_event_full') : S('app_event_register'), 'btn--primary btn--sm', () => ui.busy(btn, async () => {
          onChange((await api('/api/events/' + e.id + '/register', {})).event);
          haptic('success');
          toast(S('app_event_registered'), 'success');
        }));
      if (e.full && !e.mine) btn.disabled = true;
      foot.appendChild(btn);
    }
    main.appendChild(foot);
    card.append(date, main);
    return card;
  }

  function eventForm(title, staff, onSaved, initial) {
    const v = Object.assign({ category: 'other', official: false }, initial || {});
    K.openPage(title, (body) => {
      if (!staff) body.appendChild(el('p', 'fine cp-note', S('app_event_propose_note')));
      const name = ui.textInput(v.title || '', 120, S('app_event_name_ph'));
      body.appendChild(ui.field(S('app_event_name'), name));
      body.appendChild(sectionTitle(S('app_event_category')));
      body.appendChild(chipsFrom(opts().event_categories || ['academic', 'career', 'sport', 'culture', 'club', 'volunteer', 'other'], 'app_event_cat_', v.category, (x) => { v.category = x; }));
      const start = ui.textInput(v.starts_local || '', 20, '', 'datetime-local');
      body.appendChild(ui.field(S('app_event_starts'), start, S('app_event_tz_hint')));
      const end = ui.textInput(v.ends_local || '', 20, '', 'datetime-local');
      body.appendChild(ui.field(S('app_event_ends'), end));
      const venue = ui.textInput(v.venue || '', 120, S('app_event_venue_ph'));
      body.appendChild(ui.field(S('app_event_venue'), venue));
      const org = ui.textInput(v.organizer || '', 80, S('app_event_org_ph'));
      body.appendChild(ui.field(S('app_event_org'), org));
      const cap = ui.textInput(v.capacity || '', 6, S('app_event_capacity_ph'), 'number');
      body.appendChild(ui.field(S('app_event_capacity'), cap));
      const desc = ui.textArea(v.description || '', 2000, S('app_event_desc_ph'), 5);
      body.appendChild(desc);
      if (staff) body.appendChild(ui.toggleRow(S('app_event_official'), S('app_event_official_sub'), !!v.official, (on) => { v.official = on; }));
      const save = ui.button(staff ? S('app_save') : S('app_event_propose_send'), 'btn--primary btn--block', () => {
        if (name.value.trim().length < 4) { toast(S('app_err_event_title_short'), 'error'); name.focus(); return; }
        if (!start.value) { toast(S('app_err_event_bad_time'), 'error'); start.focus(); return; }
        ui.busy(save, async () => {
          const payload = {
            title: name.value.trim(), category: v.category, starts_at: start.value, ends_at: end.value || null,
            venue: venue.value.trim(), organizer: org.value.trim(), description: desc.input.value.trim(),
            capacity: parseInt(cap.value, 10) || null, official: !!v.official,
          };
          const res = await onSaved(payload);
          haptic('success');
          toast(staff ? S('app_saved') : S('app_event_proposed'), 'success');
          K.closePage();
          return res;
        });
      }, 'check');
      body.appendChild(save);
    });
  }

  function openEvents() {
    let scope = 'all';
    K.openPage('📅 ' + S('app_events_title'), (body, page) => {
      const add = el('button', 'icon-btn icon-btn--soft');
      add.type = 'button';
      add.setAttribute('aria-label', S('app_event_propose'));
      add.appendChild(icon('plus'));
      add.addEventListener('click', () => eventForm(S('app_event_propose'), false, (p) => api('/api/events', p)));
      page.actions.appendChild(add);
      body.appendChild(ui.segmented([['all', S('app_all')], ['official', S('app_event_official_short')], ['community', S('app_event_community_short')], ['mine', S('app_event_mine')]],
        scope, (v) => { scope = v; list.reload(); }));
      const box = el('div', 'cp-list');
      body.appendChild(box);
      const list = pagedList(box, (offset) => api('/api/events?scope=' + scope + '&offset=' + offset),
        function card(e) {
          const node = eventCard(e, (fresh) => { node.replaceWith(card(fresh)); });
          return node;
        },
        () => ui.empty('calendar', S('app_events_empty'), S('app_events_empty_sub')));
      body.appendChild(el('p', 'fine cp-note', S('app_events_official_note')));
    });
  }

  /* -------------------------------------------------------------- market */

  const isLF = (x) => x.category === 'lost' || x.category === 'found';
  const statusText = (x) => S(isLF(x) && x.status === 'closed' ? 'app_lf_resolved' : 'app_market_status_' + x.status);

  // "Lost on 12.12 · Library" (both optional)
  function lfMeta(x) {
    const parts = [];
    if (x.happened_on) parts.push(x.happened_on.slice(8, 10) + '.' + x.happened_on.slice(5, 7));
    if (x.place) parts.push(x.place);
    return parts.join(' · ');
  }

  function photoBox(src, cls) {
    const img = el('img', cls);
    img.src = src;
    img.alt = '';
    img.loading = 'lazy';
    img.addEventListener('click', (e) => { e.stopPropagation(); if (K.openViewer) K.openViewer(src); });
    return img;
  }

  function listingSheet(x, onChange) {
    K.openSheet(x.title, (body) => {
      const head = el('div', 'cp-card__head');
      head.append(pill(S('app_market_cat_' + x.category), isLF(x) ? (x.category === 'lost' ? 'warn' : 'ok') : 'soft'));
      if (x.price != null) head.append(pill(money(x.price), 'ok'));
      if (x.status !== 'active') head.append(pill(statusText(x), 'warn'));
      body.appendChild(head);
      if (x.photo) body.appendChild(photoBox(x.photo, 'cp-photo'));
      if (isLF(x) && lfMeta(x)) body.appendChild(el('p', 'cp-lf-meta', '📍 ' + lfMeta(x)));
      if (x.description) body.appendChild(el('p', 'sheet-sub cp-pre', x.description));
      body.appendChild(el('small', 'muted', S('app_market_by', { name: x.seller.nickname || S('app_anonymous') }) + ' · ' + ui.timeAgo(x.created)));
      if (isLF(x) && x.status === 'active') {
        // possible matches of the other kind (lost <-> found), found by shared words
        const sim = el('div', 'cp-similar');
        body.appendChild(sim);
        api('/api/market/' + x.id + '/similar').then((r) => {
          if (!r.items.length) return;
          sim.appendChild(el('b', 'cp-similar__title', S(x.category === 'lost' ? 'app_lf_similar_found' : 'app_lf_similar_lost', { n: r.items.length })));
          r.items.forEach((s) => {
            const b = el('button', 'cp-similar__item');
            b.type = 'button';
            if (s.photo) b.appendChild(photoBox(s.photo, 'cp-similar__img'));
            const t = el('span', null);
            t.append(el('b', null, s.title), el('small', 'muted', [lfMeta(s), ui.timeAgo(s.created)].filter(Boolean).join(' · ')));
            b.appendChild(t);
            b.addEventListener('click', () => { K.closeSheet(); setTimeout(() => listingSheet(s, onChange), 250); });
            sim.appendChild(b);
          });
        }).catch(() => {});
      }
      if (x.mine) {
        if (x.status === 'active') body.appendChild(K.actionButton('check', S(isLF(x) ? 'app_lf_close_' + x.category : 'app_market_close'), () => act('close')));
        else if (x.status !== 'hidden') body.appendChild(K.actionButton('refresh', S('app_market_renew'), () => act('renew')));
        if (x.status !== 'hidden') body.appendChild(K.actionButton('edit', S('app_edit'), () => { K.closeSheet(); listingForm(x, onChange); }));
        body.appendChild(K.actionButton('trash', S('app_delete'), () => {
          K.confirmSheet(S('app_delete'), S('app_market_delete_confirm'), S('app_delete'), true, () => act('delete'));
        }, 'action--danger'));
      } else {
        body.appendChild(el('p', 'fine cp-note', S(isLF(x) ? 'app_lf_contact_note_' + x.category : 'app_market_contact_note')));
        body.appendChild(K.actionButton('chat', S(isLF(x) ? 'app_lf_contact_' + x.category : 'app_market_contact'), () => {
          K.closeSheet();
          if (K.social && K.social.openPerson) K.social.openPerson({ id: x.seller.id, nickname: x.seller.nickname, avatar: x.seller.avatar });
        }));
        body.appendChild(K.actionButton('flag', S('app_menu_report'), () => {
          K.closeSheet();
          reportConfirm(async () => {
            try { await api('/api/market/' + x.id + '/report', {}); toast(S('app_reported'), 'success'); } catch (err) { ui.showError(err); }
          });
        }));
      }
    });
    async function act(action) {
      K.closeSheet();
      try { await api('/api/market/' + x.id + '/' + action, {}); haptic('success'); onChange(); } catch (err) { ui.showError(err); }
    }
  }

  function listingCard(x, onChange) {
    const b = el('button', 'cp-card cp-listing');
    b.type = 'button';
    if (x.photo) b.classList.add('has-photo');
    const head = el('div', 'cp-card__head');
    head.append(pill(S('app_market_cat_' + x.category), isLF(x) ? (x.category === 'lost' ? 'warn' : 'ok') : 'soft'));
    if (x.status !== 'active') head.append(pill(statusText(x), 'muted'));
    const main = el('div', 'cp-listing__main');
    main.appendChild(head);
    main.appendChild(el('b', 'cp-card__title', x.title));
    if (isLF(x) && lfMeta(x)) main.appendChild(el('small', 'cp-lf-meta', '📍 ' + lfMeta(x)));
    if (x.description) main.appendChild(el('p', 'cp-card__text cp-clamp', x.description));
    if (x.photo) {
      const row = el('div', 'cp-listing__row');
      const img = el('img', 'cp-listing__img');
      img.src = x.photo;
      img.alt = '';
      img.loading = 'lazy';
      row.append(main, img);
      b.appendChild(row);
    } else b.appendChild(main);
    const foot = el('div', 'cp-listing__foot');
    foot.append(isLF(x) ? el('span') : el('b', 'cp-price', x.price != null ? money(x.price) : S('app_market_no_price')),
      el('small', 'muted', (x.seller.nickname || S('app_anonymous')) + ' · ' + ui.timeAgo(x.created)));
    b.appendChild(foot);
    b.addEventListener('click', () => { haptic('light'); listingSheet(x, onChange); });
    return b;
  }

  const LF_PLACES = ['main', 'library', 'canteen', 'sport', 'dorm', 'transport', 'yard'];

  // `lostFound`: the lost & found board (only "lost" / "found"); otherwise the market (no lost / found).
  function listingForm(initial, onSaved, lostFound) {
    const lfMode = initial ? isLF(initial) : !!lostFound;
    const cats = (opts().listing_categories || []).filter((c) => (c === 'lost' || c === 'found') === lfMode);
    const v = Object.assign({ category: lfMode ? (lostFound === 'found' ? 'found' : 'lost') : 'books' }, initial || {});
    let photo = null;          // new photo (base64) to send
    let dropPhoto = false;     // remove the current one
    K.openPage(initial ? S('app_edit') : S(lfMode ? 'app_lf_new' : 'app_market_new'), (body) => {
      body.appendChild(el('p', 'fine cp-note', S(lfMode ? 'app_lf_rules' : 'app_market_rules')));
      body.appendChild(sectionTitle(S(lfMode ? 'app_lf_kind' : 'app_market_category')));
      body.appendChild(lfMode
        ? ui.segmented([['lost', S('app_lf_i_lost')], ['found', S('app_lf_i_found')]], v.category, (c) => { v.category = c; paintHints(); })
        : chipsFrom(cats, 'app_market_cat_', v.category, (c) => { v.category = c; }));
      const title = ui.textInput(v.title || '', 100, S(lfMode ? 'app_lf_title_ph' : 'app_market_title_ph'));
      const titleField = ui.field(S(lfMode ? 'app_lf_what' : 'app_market_name'), title);
      body.appendChild(titleField);
      let price = null;
      let place = null;
      let day = null;
      if (lfMode) {
        place = ui.textInput(v.place || '', 80, S('app_lf_place_ph'));
        const placeChips = el('div', 'chips pl-suggest');
        LF_PLACES.forEach((k) => {
          const b = el('button', 'chip', S('app_lf_place_' + k));
          b.type = 'button';
          b.addEventListener('click', () => { haptic('select'); place.value = S('app_lf_place_' + k); });
          placeChips.appendChild(b);
        });
        body.appendChild(ui.field(S('app_lf_where'), place));
        body.appendChild(placeChips);
        day = ui.textInput(v.happened_on || new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10), 10, '', 'date');
        day.max = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
        body.appendChild(ui.field(S('app_lf_when'), day));
      } else {
        price = ui.textInput(v.price != null ? v.price : '', 10, S('app_market_price_ph'), 'number');
        body.appendChild(ui.field(S('app_market_price'), price, S('app_market_price_hint')));
      }
      const desc = ui.textArea(v.description || '', 1500, S(lfMode ? 'app_lf_desc_ph_' + v.category : 'app_market_desc_ph'), 5);
      body.appendChild(desc);
      function paintHints() {
        if (!lfMode) return;
        desc.input.placeholder = S('app_lf_desc_ph_' + v.category);
        tip.textContent = S('app_lf_tip_' + v.category);
      }

      // one photo (optional)
      const photoRow = el('div', 'cp-photo-pick');
      const preview = el('img', 'cp-photo-pick__img');
      preview.alt = '';
      const pickBtn = ui.button(S('app_lf_photo_add'), 'btn--soft btn--sm', () => fileInput.click(), 'image');
      const dropBtn = ui.button(S('app_delete'), 'btn--soft btn--sm', () => {
        photo = null; dropPhoto = true; preview.removeAttribute('src'); photoRow.classList.remove('has-photo');
      }, 'trash');
      const fileInput = el('input');
      fileInput.type = 'file';
      fileInput.accept = 'image/*';
      fileInput.hidden = true;
      fileInput.addEventListener('change', async () => {
        const file = fileInput.files && fileInput.files[0];
        fileInput.value = '';
        if (!file) return;
        try {
          photo = await K.blobToBase64(await K.compressImage(file));
          dropPhoto = false;
          preview.src = 'data:image/jpeg;base64,' + photo;
          photoRow.classList.add('has-photo');
        } catch (err) { toast(S(err && err.message === 'too_large' ? 'app_image_too_large' : 'app_image_failed'), 'error'); }
      });
      if (v.photo) { preview.src = v.photo; photoRow.classList.add('has-photo'); }
      const btns = el('div', 'cp-photo-pick__btns');
      btns.append(pickBtn, dropBtn);
      photoRow.append(preview, btns, fileInput);
      body.appendChild(sectionTitle(S('app_lf_photo')));
      body.appendChild(photoRow);
      const tip = el('p', 'fine cp-note', lfMode ? S('app_lf_tip_' + v.category) : S('app_lf_photo_note'));
      body.appendChild(tip);

      const save = ui.button(S('app_save'), 'btn--primary btn--block', () => {
        if (title.value.trim().length < 3) { toast(S('app_err_market_title_short'), 'error'); title.focus(); return; }
        ui.busy(save, async () => {
          const p = { category: v.category, title: title.value.trim(), description: desc.input.value.trim(),
            price: price && price.value !== '' ? Math.max(0, parseInt(price.value, 10) || 0) : null };
          if (lfMode) { p.place = place.value.trim(); p.happened_on = day.value || null; }
          let matches = 0;
          if (initial) {
            await api('/api/market/' + initial.id, p);
            if (photo || dropPhoto) await api('/api/market/' + initial.id + '/photo', { image: photo });
          } else {
            if (photo) p.photo = photo;
            matches = (await api('/api/market', p)).matches || 0;
          }
          haptic('success');
          toast(matches ? S('app_lf_matches_found', { n: matches }) : S('app_saved'), 'success');
          K.closePage();
          if (onSaved) onSaved();
        });
      }, 'check');
      body.appendChild(save);
    });
  }

  /* ------------------------------------------------- lost & found (v22.1) */

  function openLost() {
    const f = { view: 'lost', q: '' };
    K.openPage('🔎 ' + S('app_lf_title'), (body, page) => {
      const add = el('button', 'icon-btn icon-btn--soft');
      add.type = 'button';
      add.setAttribute('aria-label', S('app_lf_new'));
      add.appendChild(icon('plus'));
      add.addEventListener('click', () => listingForm(null, () => list.reload(), f.view === 'found' ? 'found' : 'lost'));
      page.actions.appendChild(add);

      // two big actions: the two things people come here for
      const quick = el('div', 'cp-lf-quick');
      [['lost', 'search', 'app_lf_i_lost', 'app_lf_i_lost_sub'], ['found', 'gift', 'app_lf_i_found', 'app_lf_i_found_sub']].forEach(([kind, ic, t, sub]) => {
        const b = el('button', 'cp-lf-quick__btn cp-lf-quick__btn--' + kind);
        b.type = 'button';
        const i = el('span', 'cp-lf-quick__icon');
        i.appendChild(icon(ic));
        const txt = el('span', null);
        txt.append(el('b', null, S(t)), el('small', null, S(sub)));
        b.append(i, txt);
        b.addEventListener('click', () => { haptic('light'); listingForm(null, () => list.reload(), kind); });
        quick.appendChild(b);
      });
      body.appendChild(quick);

      body.appendChild(ui.segmented([['lost', S('app_lf_tab_lost')], ['found', S('app_lf_tab_found')], ['mine', S('app_market_mine')]], f.view,
        (x) => { f.view = x; search.hidden = x === 'mine'; list.reload(); }));
      const search = ui.textInput('', 60, S('app_lf_search'), 'search');
      let timer = null;
      search.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => { f.q = search.value.trim(); list.reload(); }, 400); });
      const filters = el('div', 'cp-filters');
      filters.appendChild(search);
      body.appendChild(filters);
      const box = el('div', 'cp-list');
      body.appendChild(box);
      const list = pagedList(box, async (offset) => {
        if (f.view === 'mine') return { items: offset ? [] : (await api('/api/market/mine?lf=1')).items, next: null };
        return api('/api/market?offset=' + offset + '&category=' + f.view + '&q=' + encodeURIComponent(f.q));
      }, (x) => listingCard(x, () => list.reload()),
      () => ui.empty('search', S(f.view === 'found' ? 'app_lf_empty_found' : 'app_lf_empty'), S('app_lf_empty_sub')));
      body.appendChild(el('p', 'fine cp-note', S('app_lf_safety')));
    });
  }

  function openMarket() {
    const f = { category: '', q: '', view: 'all' };
    K.openPage('🛒 ' + S('app_market_title'), (body, page) => {
      const add = el('button', 'icon-btn icon-btn--soft');
      add.type = 'button';
      add.setAttribute('aria-label', S('app_market_new'));
      add.appendChild(icon('plus'));
      add.addEventListener('click', () => listingForm(null, () => list.reload()));
      page.actions.appendChild(add);
      body.appendChild(ui.segmented([['all', S('app_market_all')], ['mine', S('app_market_mine')]], f.view, (v) => { f.view = v; filters.hidden = v === 'mine'; list.reload(); }));
      const filters = el('div', 'cp-filters');
      const search = ui.textInput('', 60, S('app_market_search'), 'search');
      let timer = null;
      search.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => { f.q = search.value.trim(); list.reload(); }, 400); });
      filters.append(search, chipsFrom((opts().listing_categories || []).filter((c) => c !== 'lost' && c !== 'found'), 'app_market_cat_', '',
        (c) => { f.category = c; list.reload(); }, true));
      const lfLink = el('button', 'cp-lf-link');
      lfLink.type = 'button';
      lfLink.append(icon('search'), el('span', null, S('app_lf_title')), icon('chevron'));
      lfLink.addEventListener('click', () => openLost());
      filters.appendChild(lfLink);
      body.appendChild(filters);
      const box = el('div', 'cp-list');
      body.appendChild(box);
      const list = pagedList(box, async (offset) => {
        if (f.view === 'mine') return { items: offset ? [] : (await api('/api/market/mine?lf=0')).items, next: null };
        return api('/api/market?offset=' + offset + '&category=' + encodeURIComponent(f.category) + '&q=' + encodeURIComponent(f.q));
      }, (x) => listingCard(x, () => list.reload()),
      () => ui.empty('gift', S('app_market_empty'), S('app_market_empty_sub')));
    });
  }

  /* ---------------------------------------------------------- study hub */

  function resourceCard(r, onChange) {
    const card = el('div', 'cp-card cp-res');
    const head = el('div', 'cp-card__head');
    head.append(pill(r.kind === 'link' ? '🔗 ' + (r.domain || S('app_study_link')) : '📝 ' + S('app_study_note'), 'soft'));
    if (r.subject) head.append(pill(r.subject));
    if (r.faculty) head.append(pill(facLabel(r.faculty), 'soft'));
    if (r.course) head.append(pill(S('app_study_course_n', { n: r.course }), 'soft'));
    card.appendChild(head);
    card.appendChild(el('b', 'cp-card__title', r.title));
    if (r.kind === 'note' && r.body) card.appendChild(el('p', 'cp-card__text cp-pre cp-clamp', r.body));
    card.appendChild(el('small', 'muted', (r.author || S('app_anonymous')) + ' · ' + ui.timeAgo(r.created)));
    const row = el('div', 'cp-row');
    if (r.kind === 'link') row.appendChild(ui.button(S('app_study_open'), 'btn--primary btn--sm', () => {
      K.confirmSheet(S('app_study_leave_app'), S('app_study_leave_app_text', { domain: r.domain }), S('app_study_open'), false, () => ui.openLink(r.url));
    }, 'link'));
    if (r.kind === 'note') row.appendChild(ui.button(S('app_study_read'), 'btn--soft btn--sm', () => K.openSheet(r.title, (b) => b.appendChild(el('p', 'sheet-sub cp-pre', r.body)))));
    if (r.mine) row.appendChild(ui.button(S('app_delete'), 'btn--ghost btn--sm', () => K.confirmSheet(S('app_delete'), S('app_study_delete_confirm'), S('app_delete'), true, async () => {
      try { await api('/api/study/resources/' + r.id + '/delete', {}); onChange(); } catch (err) { ui.showError(err); }
    })));
    else row.appendChild(ui.button(S('app_menu_report'), 'btn--ghost btn--sm', () => reportConfirm(async () => {
      try { await api('/api/study/resources/' + r.id + '/report', {}); toast(S('app_reported'), 'success'); } catch (err) { ui.showError(err); }
    })));
    card.appendChild(row);
    return card;
  }

  function resourceForm(group, onSaved) {
    const v = { kind: 'link', faculty: group ? group.faculty : null };
    K.openPage(S('app_study_add'), (body) => {
      body.appendChild(el('p', 'fine cp-note', S('app_study_rules')));
      body.appendChild(ui.segmented([['link', '🔗 ' + S('app_study_link')], ['note', '📝 ' + S('app_study_note')]], v.kind, (k) => { v.kind = k; paint(); }));
      const title = ui.textInput('', 120, S('app_study_title_ph'));
      body.appendChild(ui.field(S('app_study_res_title'), title));
      const subject = ui.textInput(group ? group.subject : '', 80, S('app_study_subject_ph'));
      body.appendChild(ui.field(S('app_study_subject'), subject));
      const url = ui.textInput('', 500, 'https://', 'url');
      const urlField = ui.field(S('app_study_url'), url, S('app_study_url_hint'));
      const note = ui.textArea('', 4000, S('app_study_note_ph'), 6);
      body.append(urlField, note);
      const course = ui.textInput(group && group.course ? group.course : '', 1, '1–6', 'number');
      body.appendChild(ui.field(S('app_study_course'), course));
      function paint() { urlField.hidden = v.kind !== 'link'; note.hidden = v.kind !== 'note'; }
      paint();
      const save = ui.button(S('app_save'), 'btn--primary btn--block', () => ui.busy(save, async () => {
        await api('/api/study/resources', {
          kind: v.kind, title: title.value.trim(), subject: subject.value.trim(), url: url.value.trim(),
          body: note.input.value.trim(), course: parseInt(course.value, 10) || null, faculty: v.faculty,
          group_id: group ? group.id : null,
        });
        haptic('success');
        toast(S('app_saved'), 'success');
        K.closePage();
        if (onSaved) onSaved();
      }), 'check');
      body.appendChild(save);
    });
  }

  function groupForm(onSaved) {
    const v = { faculty: null };
    K.openPage(S('app_study_group_new'), (body) => {
      const name = ui.textInput('', 80, S('app_study_group_name_ph'));
      body.appendChild(ui.field(S('app_study_group_name'), name));
      const subject = ui.textInput('', 80, S('app_study_subject_ph'));
      body.appendChild(ui.field(S('app_study_subject'), subject));
      body.appendChild(sectionTitle(S('app_voice_faculty')));
      if (K.facultySelect) body.appendChild(K.facultySelect('', (x) => { v.faculty = x; }, { options: opts(), noneLabel: S('app_any') }));
      const course = ui.textInput('', 1, '1–6', 'number');
      body.appendChild(ui.field(S('app_study_course'), course));
      const desc = ui.textArea('', 1000, S('app_study_group_desc_ph'), 4);
      body.appendChild(desc);
      const save = ui.button(S('app_study_group_create'), 'btn--primary btn--block', () => ui.busy(save, async () => {
        const res = await api('/api/study/groups', { name: name.value.trim(), subject: subject.value.trim(), faculty: v.faculty,
          course: parseInt(course.value, 10) || null, description: desc.input.value.trim() });
        haptic('success');
        K.closePage();
        if (onSaved) onSaved(res.group);
      }), 'check');
      body.appendChild(save);
    });
  }

  function groupCard(g, onChange) {
    const card = el('div', 'cp-card cp-group');
    const head = el('div', 'cp-card__head');
    if (g.subject) head.append(pill(g.subject));
    if (g.faculty) head.append(pill(facLabel(g.faculty), 'soft'));
    if (g.course) head.append(pill(S('app_study_course_n', { n: g.course }), 'soft'));
    card.appendChild(head);
    card.appendChild(el('b', 'cp-card__title', g.name));
    if (g.description) card.appendChild(el('p', 'cp-card__text cp-clamp', g.description));
    const row = el('div', 'cp-row');
    row.appendChild(el('small', 'muted', S('app_study_members', { n: g.members })));
    row.appendChild(ui.button(S('app_study_open_group'), 'btn--soft btn--sm', () => openGroup(g, onChange)));
    const jb = ui.button(g.joined ? S('app_study_leave') : S('app_study_join'), g.joined ? 'btn--ghost btn--sm' : 'btn--primary btn--sm', () => ui.busy(jb, async () => {
      const res = await api('/api/study/groups/' + g.id + '/' + (g.joined ? 'leave' : 'join'), {});
      haptic('success');
      onChange(res.group);
    }));
    row.appendChild(jb);
    card.appendChild(row);
    return card;
  }

  function openGroup(g, onChange) {
    K.openPage('📚 ' + g.name, (body, page) => {
      const add = el('button', 'icon-btn icon-btn--soft');
      add.type = 'button';
      add.setAttribute('aria-label', S('app_study_add'));
      add.appendChild(icon('plus'));
      add.addEventListener('click', () => {
        if (!g.joined) { toast(S('app_err_study_join_first')); return; }
        resourceForm(g, () => list.reload());
      });
      page.actions.appendChild(add);
      if (g.description) body.appendChild(el('p', 'cp-card__text', g.description));
      body.appendChild(el('small', 'muted', S('app_study_members', { n: g.members })));
      if (!g.joined) {
        const join = ui.button(S('app_study_join'), 'btn--primary btn--block', () => ui.busy(join, async () => {
          const res = await api('/api/study/groups/' + g.id + '/join', {});
          Object.assign(g, res.group);
          join.remove();
          if (onChange) onChange(res.group);
          toast(S('app_study_joined'), 'success');
        }));
        body.appendChild(join);
      }
      body.appendChild(sectionTitle(S('app_study_resources')));
      const box = el('div', 'cp-list');
      body.appendChild(box);
      const list = pagedList(box, (offset) => api('/api/study/resources?group_id=' + g.id + '&offset=' + offset),
        (r) => resourceCard(r, () => list.reload()),
        () => ui.empty('book', S('app_study_res_empty'), S('app_study_res_empty_sub')));
      body.appendChild(linkBtn(S('app_menu_report'), () => reportConfirm(async () => {
        try { await api('/api/study/groups/' + g.id + '/report', {}); toast(S('app_reported'), 'success'); } catch (err) { ui.showError(err); }
      })));
    });
  }

  function openStudy() {
    const f = { view: 'groups', q: '' };
    K.openPage('📚 ' + S('app_study_title'), (body, page) => {
      const add = el('button', 'icon-btn icon-btn--soft');
      add.type = 'button';
      add.setAttribute('aria-label', S('app_study_add'));
      add.appendChild(icon('plus'));
      add.addEventListener('click', () => {
        if (f.view === 'resources') resourceForm(null, () => list.reload());
        else groupForm((g) => { list.reload(); openGroup(g); });
      });
      page.actions.appendChild(add);
      body.appendChild(el('p', 'fine cp-note', S('app_study_lead')));
      body.appendChild(ui.segmented([['groups', S('app_study_groups')], ['mine', S('app_study_my_groups')], ['resources', S('app_study_resources')]],
        f.view, (v) => { f.view = v; list.reload(); }));
      const search = ui.textInput('', 60, S('app_study_search'), 'search');
      let timer = null;
      search.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => { f.q = search.value.trim(); list.reload(); }, 400); });
      body.appendChild(search);
      const box = el('div', 'cp-list');
      body.appendChild(box);
      const list = pagedList(box, (offset) => {
        const q = '&q=' + encodeURIComponent(f.q) + '&offset=' + offset;
        if (f.view === 'resources') return api('/api/study/resources?' + q.slice(1));
        return api('/api/study/groups?mine=' + (f.view === 'mine') + q);
      }, function card(x) {
        if (f.view === 'resources') return resourceCard(x, () => list.reload());
        const node = groupCard(x, (fresh) => node.replaceWith(card(fresh)));
        return node;
      }, () => ui.empty('book', S('app_study_empty'), S('app_study_empty_sub')));
    });
  }

  /* ---------------------------------------------------------------- tab */

  // v22: the student planner and the official links come first (planner.js).
  const planner = (fn) => () => K.planner && K.planner[fn]();
  const MODULES = [
    ['mafia', 'users', () => K.mafia && K.mafia.open()],  // v24.2: the game everyone can start
    ['vroom', 'mic', () => K.voiceRoom && K.voiceRoom.open()],  // v24.2: the live voice room
    ['planner', 'clock', planner('open')], ['links', 'link', planner('openLinks')],
    ['lost', 'search', () => openLost()], ['voice', 'megaphone', openVoice],
    ['events', 'calendar', openEvents], ['market', 'gift', openMarket], ['study', 'book', openStudy],
  ];

  function paintTab() {
    const root = $('campus-root');
    if (!root) return;
    root.textContent = '';
    const d = campus.data;

    // v22: today - classes and the next deadline
    if (d && d.today && K.planner) root.appendChild(K.planner.todayCard(d.today));

    // KIUT news (from kiut.uz)
    root.appendChild(sectionTitle('📰 ' + S('app_news_title'), linkBtn(S('app_see_all'), openNews)));
    if (!d) { root.appendChild(ui.skeleton(1)); }
    else if (d.news.length) {
      const rail = el('div', 'cp-rail');
      d.news.forEach((n) => rail.appendChild(newsCard(n, false)));
      root.appendChild(rail);
    } else root.appendChild(el('p', 'muted cp-empty', S('app_news_empty')));

    // modules
    const grid = el('div', 'cp-modules');
    MODULES.forEach(([key, ic, open]) => {
      const b = el('button', 'cp-module cp-module--' + key);
      b.type = 'button';
      const i = el('span', 'cp-module__icon');
      i.appendChild(icon(ic));
      b.append(i, el('b', null, S('app_campus_' + key)), el('small', null, S('app_campus_' + key + '_sub')));
      b.addEventListener('click', () => { haptic('light'); open(); });
      grid.appendChild(b);
    });
    root.appendChild(grid);

    // next events
    if (d && d.events.length) {
      root.appendChild(sectionTitle('📅 ' + S('app_events_next'), linkBtn(S('app_see_all'), openEvents)));
      const box = el('div', 'cp-list');
      d.events.forEach(function card(e) {
        const node = eventCard(e, (fresh) => node.replaceWith(card(fresh)));
        box.appendChild(node);
      });
      root.appendChild(box);
    }
    root.appendChild(el('p', 'fine cp-note', S('app_campus_independent')));
  }

  async function load(force) {
    const user = state.user;
    if (!user || !user.registered) return;
    if (!force && campus.data && Date.now() - campus.loadedAt < STALE_MS) return;
    try {
      campus.data = await api('/api/campus');
      campus.loadedAt = Date.now();
    } catch (err) { if (!campus.data) ui.showError(err); }
    paintTab();
  }

  K.tabs.campus = () => { paintTab(); load(false); };
  K.hooks.lang.push(() => { campus.data = null; if (state.tab === 'campus') load(true); });
  K.campus = { openVoice, openEvents, openMarket, openLost, openStudy, openNews, eventForm, load };

  document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('[data-campus]').forEach((b) => b.addEventListener('click', () => {
      haptic('light');
      const go = { voice: openVoice, events: openEvents, market: openMarket, lost: openLost, study: openStudy, news: openNews }[b.dataset.campus];
      if (go) go();
    }));
  });
})();
