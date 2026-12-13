/* KIUT Anonymous v4 — open profiles, smart search lobby, people online, friends, invites,
   chat extras (reply, reactions, edit, unsend, view-once photos, games, icebreakers, contact exchange). */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, icon, haptic, toast, api, ui, state } = K;

  const AVATAR = {
    mask: '🎭', fox: '🦊', cat: '🐱', owl: '🦉', panda: '🐼', bear: '🐻', rabbit: '🐰', tiger: '🐯', koala: '🐨', penguin: '🐧',
    alien: '👽', robot: '🤖', ghost: '👻', unicorn: '🦄', dragon: '🐉', star: '⭐', moon: '🌙', fire: '🔥', rocket: '🚀', crown: '👑',
  };
  const COLOR = {
    violet: ['#8B5CF6', '#A78BFA'], blue: ['#3B82F6', '#60A5FA'], pink: ['#EC4899', '#F472B6'], emerald: ['#10B981', '#34D399'],
    cyan: ['#06B6D4', '#22D3EE'], amber: ['#F59E0B', '#FBBF24'], rose: ['#F43F5E', '#FB7185'], indigo: ['#6366F1', '#818CF8'],
  };
  const REACTIONS = ['❤️', '😂', '😮', '😢', '🔥', '👍'];
  const QUICK = ['👋', '😂', '❤️', '🔥', '👍', '🤝'];
  const RPS = { rock: '✊', paper: '✋', scissors: '✌️' };
  const UNSEND_MS = 3600 * 1000;
  const EDIT_MS = 900 * 1000;              // free plan
  const EDIT_PREMIUM_MS = 48 * 3600 * 1000; // Premium
  const FILTER_KEY = 'kiut.filters';

  const social = {
    options: null,      // avatars, colors, interests, faculties (from /api/me/profile)
    limits: null,
    friendsCount: 0,
    requests: 0,
    replyTo: null,
    editing: null,
    inviteSheet: null,  // invite_id shown in the sheet
    filters: loadFilters(),
  };

  const premium = () => !!(state.user && state.user.premium);
  const profile = () => state.profile || {};

  function loadFilters() {
    try { return JSON.parse(localStorage.getItem(FILTER_KEY) || '{}') || {}; } catch (_) { return {}; }
  }
  function saveFilters() {
    try { localStorage.setItem(FILTER_KEY, JSON.stringify(social.filters)); } catch (_) { /* private mode */ }
  }

  /* ------------------------------------------------------------ avatar */

  function avatar(card, size) {
    const a = el('span', 'p-avatar' + (size ? ' p-avatar--' + size : ''));
    if (card && card.staff) {  // v17: the administration, never a person's profile
      a.classList.add('p-avatar--staff');
      a.appendChild(el('span', 'p-avatar__emoji', '🛡'));
      return a;
    }
    if (!card || card.incognito) {
      a.classList.add('p-avatar--incognito');
      a.appendChild(icon('mask'));
      return a;
    }
    const [c1, c2] = COLOR[card.color] || COLOR.violet;
    a.style.background = 'linear-gradient(135deg, ' + c1 + ', ' + c2 + ')';
    if (card.photo) {
      // v6 profile photo (falls back to the emoji if it cannot load)
      const img = el('img', 'p-avatar__img');
      img.alt = '';
      img.loading = 'lazy';
      img.src = card.photo;
      img.addEventListener('error', () => { img.remove(); a.prepend(el('span', 'p-avatar__emoji', AVATAR[card.avatar] || AVATAR.mask)); });
      a.appendChild(img);
    } else a.appendChild(el('span', 'p-avatar__emoji', AVATAR[card.avatar] || AVATAR.mask));
    if (card.has_story) a.classList.add('p-avatar--story');
    if (card.premium) {
      const crown = el('i', 'p-avatar__crown');
      if (card.tier && card.tier !== 'premium' && K.tierIcon) {  // v17 tiers: ✚ ⚡ 💠 💎 🔱
        crown.classList.add('p-avatar__crown--tier');
        crown.textContent = K.tierIcon(card.tier);
        a.dataset.tier = card.tier;
      } else crown.appendChild(icon('crown'));
      a.appendChild(crown);
    }
    if (card.presence && card.presence !== 'offline') a.appendChild(el('i', 'p-avatar__dot p-avatar__dot--' + card.presence));
    if (card.frame && card.frame !== 'none') a.classList.add('p-avatar--frame', 'frame--' + card.frame);
    if (card.boosted) a.classList.add('p-avatar--boosted');
    return a;
  }

  function nameEl(tag, cls, card) {
    // The glow sits on an inner span so emoji appended next to the name keep their colours.
    const n = el(tag, cls);
    n.appendChild(el('span', card && card.name_glow && !card.incognito ? 'name-glow' : null, displayName(card)));
    return n;
  }

  function displayName(card) {
    if (!card) return S('app_partner');
    if (card.staff) return '🛡 ' + S('app_staff_name');
    if (card.incognito) return S('app_incognito_user');
    return card.nickname || S('app_anonymous');
  }

  function presenceText(p) {
    return S({ online: 'app_presence_online', searching: 'app_presence_searching', chat: 'app_presence_chat' }[p] || 'app_presence_offline');
  }

  function facts(card) {
    const out = [];
    if (card.gender) out.push(S('app_gender_' + card.gender));
    if (card.course) out.push(S('app_course_n', { n: card.course }));
    if (card.faculty) out.push(S('fac_' + card.faculty));
    return out;
  }

  /* -------------------------------------------------------------- data */

  async function loadMe() {
    try {
      const data = await api('/api/me/profile');
      state.profile = data.profile;
      social.options = data.options;
      social.limits = data.limits;
      social.friendsCount = data.friends;
      social.showcase = data.showcase;
      renderProfileTab();
      renderLobby();
      if (K.luxe) K.luxe.onMe(data);
    } catch (_) { /* offline: keep old */ }
  }

  async function saveProfile(patch, quiet) {
    const data = await api('/api/me/profile', patch, 'PUT');
    state.profile = data.profile;
    renderProfileTab();
    renderLobby();
    if (!quiet) { toast(S('app_saved'), 'success'); haptic('success'); }
    return data.profile;
  }

  function clockOf(iso) {
    const d = iso ? new Date(iso) : null;
    if (!d || isNaN(d.getTime())) return '';
    return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
  }

  /* ------------------------------------------------------- chat lobby */

  function renderLobby() {
    const p = profile();
    const me = $('lobby-avatar');
    if (me) {
      me.textContent = '';
      me.appendChild(avatar({ avatar: p.avatar, color: p.color, premium: premium() }, 'lg'));
    }
    const lim = social.limits;
    const limitEl = $('lobby-limit');
    if (limitEl) {
      if (!lim) limitEl.textContent = '';
      else if (lim.searches_limit == null) limitEl.innerHTML = '';
      else if (lim.hour_searches_limit != null) {
        // v7: free plan = a few searches per clock hour
        const left = lim.searches_left != null ? lim.searches_left : Math.max(0, lim.hour_searches_limit - (lim.hour_searches_used || 0));
        limitEl.textContent = left > 0
          ? S('app_searches_left', { n: left, total: lim.hour_searches_limit })
          : S('app_searches_next', { time: clockOf(lim.searches_reset_at) });
      } else limitEl.textContent = S('app_searches_left', { n: Math.max(0, lim.searches_limit - lim.searches_used), total: lim.searches_limit });
      if (lim && lim.searches_limit == null) {
        limitEl.textContent = '';
        const b = el('span', 'lock-badge');
        b.append(icon('crown'), el('span', null, S('app_unlimited_searches')));
        limitEl.appendChild(b);
      }
    }
    const nudge = $('profile-nudge');
    if (nudge) {
      const pct = p.completeness || 0;
      nudge.hidden = pct >= 100;
      $('profile-nudge-ring').style.setProperty('--pct', pct);
      $('profile-nudge-ring').textContent = pct + '%';
    }
    const ns = $('notify-searches');
    if (ns) ns.checked = !!p.notify_searches;
    renderFilterRow();
  }

  function filterLabel() {
    const f = social.filters;
    const parts = [];
    if (f.gender) parts.push(S('app_gender_' + f.gender));
    if (f.course) parts.push(S('app_course_n', { n: f.course }));
    if (f.faculty) parts.push(S('fac_' + f.faculty));
    return parts.join(' · ');
  }

  function renderFilterRow() {
    const row = $('filter-row');
    if (!row) return;
    row.textContent = '';
    const active = premium() && filterLabel();
    const main = el('button', 'filter-chip' + (active ? ' is-active' : ''));
    main.type = 'button';
    main.append(icon('filter'), el('span', null, active ? filterLabel() : S('app_search_filters')));
    if (!premium()) {
      const lock = el('span', 'lock-badge');
      lock.append(icon('crown'), el('span', null, 'Premium'));
      main.appendChild(lock);
    }
    main.addEventListener('click', openFilters);
    row.appendChild(main);
    if (active) {
      const clear = el('button', 'filter-chip filter-chip--icon');
      clear.type = 'button';
      clear.appendChild(icon('close'));
      clear.addEventListener('click', () => { social.filters = {}; saveFilters(); renderFilterRow(); haptic('select'); });
      row.appendChild(clear);
    }
  }

  function openFilters() {
    if (!premium()) {
      K.confirmSheet(S('app_search_filters'), S('app_filters_premium'), S('app_premium_get'), false, () => K.me.openPremium());
      return;
    }
    const f = Object.assign({}, social.filters);
    K.openSheet(S('app_search_filters'), (body) => {
      body.appendChild(el('p', 'sheet-sub', S('app_filters_sub')));
      body.appendChild(el('div', 'sheet-label', S('app_gender')));
      body.appendChild(ui.chips([['', S('app_any')], ['f', S('app_gender_f')], ['m', S('app_gender_m')]], f.gender || '', (v) => { f.gender = v || undefined; }));
      body.appendChild(el('div', 'sheet-label', S('app_course')));
      body.appendChild(ui.chips([['', S('app_any')]].concat([1, 2, 3, 4, 5, 6].map((n) => [String(n), String(n)])), f.course ? String(f.course) : '', (v) => { f.course = v ? Number(v) : undefined; }));
      body.appendChild(el('div', 'sheet-label', S('app_faculty')));
      const facs = (social.options && social.options.faculties) || [];
      if (K.facultySelect) body.appendChild(K.facultySelect(f.faculty || '', (v) => { f.faculty = v || undefined; }, { options: social.options, noneLabel: S('app_any') }));
      else body.appendChild(ui.chips([['', S('app_any')]].concat(facs.map((x) => [x, S('fac_' + x)])), f.faculty || '', (v) => { f.faculty = v || undefined; }));
      const save = ui.button(S('app_apply'), 'btn--primary btn--block', () => {
        social.filters = JSON.parse(JSON.stringify(f));
        saveFilters();
        renderFilterRow();
        K.closeSheet();
        haptic('success');
      }, 'check');
      body.appendChild(save);
    });
  }

  K.searchFilters = () => {
    if (!premium()) return null;
    const f = social.filters;
    return f.gender || f.course || f.faculty ? Object.assign({}, f) : null;
  };

  async function refreshCounters() {
    try {
      const data = await api('/api/me/limits');
      social.limits = data;
      K.setOnline(data.online);
      $('lobby-online').textContent = data.online;
      $('lobby-searching').textContent = data.searching;
      renderLobby();
    } catch (_) { /* ignore */ }
  }

  function personChip(card, onClick) {
    const b = el('button', 'rail-person');
    b.type = 'button';
    b.appendChild(avatar(card, 'md'));
    b.appendChild(el('b', null, displayName(card)));
    const sub = card.common && card.common.length
      ? S('app_common_n', { n: card.common.length })
      : presenceText(card.presence);
    b.appendChild(el('small', null, sub));
    b.addEventListener('click', () => onClick(card));
    return b;
  }

  function railEmpty(text, action) {
    const box = el('div', 'rail-empty');
    box.appendChild(el('span', null, text));
    if (action) box.appendChild(action);
    return box;
  }

  async function loadRails() {
    const online = $('rail-online');
    const friends = $('rail-friends');
    if (!online) return;
    try {
      const [people, fr] = await Promise.all([api('/api/people/online'), api('/api/friends')]);
      online.textContent = '';
      if (!people.items.length) online.appendChild(railEmpty(S('app_people_empty')));
      people.items.slice(0, 20).forEach((c) => online.appendChild(personChip(c, openPerson)));
      friends.textContent = '';
      social.friendsCount = fr.items.length;
      social.requests = fr.requests.length;
      if (fr.requests.length) {
        const req = el('button', 'rail-person rail-person--req');
        req.type = 'button';
        const badge = el('span', 'p-avatar p-avatar--md p-avatar--req');
        badge.appendChild(el('b', null, String(fr.requests.length)));
        req.append(badge, el('b', null, S('app_friend_requests')), el('small', null, S('app_tap_to_view')));
        req.addEventListener('click', () => openPeople('friends'));
        friends.appendChild(req);
      }
      if (!fr.items.length && !fr.requests.length) friends.appendChild(railEmpty(S('app_friends_empty')));
      fr.items.forEach((c) => friends.appendChild(personChip(c, openPerson)));
      renderProfileTab();
    } catch (_) { /* offline */ }
  }

  function refreshLobby() {
    if (!state.user || !state.user.registered) return;
    refreshCounters();
    loadRails();
  }

  K.tabs.chat = () => { if (state.chat === 'idle' || state.chat === 'ended') refreshLobby(); };

  /* ---------------------------------------------------- profile editor */

  function openProfileEditor() {
    const run = (opts) => K.openPage(S('app_my_profile'), (body, page) => buildEditor(body, page, opts), { className: 'page--profile' });
    if (social.options) { run(social.options); return; }
    api('/api/me/profile').then((d) => { state.profile = d.profile; social.options = d.options; social.limits = d.limits; run(d.options); })
      .catch((e) => ui.showError(e));
  }

  function buildEditor(body, page, opts) {
    const p = Object.assign({}, profile());
    const draft = {
      nickname: p.nickname || '', avatar: p.avatar || 'mask', color: p.color || 'violet', gender: p.gender || null,
      course: p.course || null, faculty: p.faculty || null, bio: p.bio || '', interests: (p.interests || []).slice(),
      mood: p.mood || null, status: p.status || '', looking_for: (p.looking_for || []).slice(),
      cover: p.cover || 'classic', frame: p.frame || 'none', name_glow: !!p.name_glow,
    };

    const hero = el('div', 'pe-hero');
    const preview = el('div', 'pe-preview');
    const meter = el('div', 'pe-meter');
    const meterBar = el('i');
    meter.appendChild(meterBar);
    const meterText = el('small', 'pe-meter__text');
    hero.append(preview, el('div', 'pe-hero__meta'));
    hero.lastChild.append(el('b', null, S('app_profile_open_title')), el('small', null, S('app_profile_open_sub')), meter, meterText);
    body.appendChild(hero);

    function score() {
      const parts = [!!draft.nickname, draft.avatar !== 'mask' || !!profile().photo, !!draft.gender, !!draft.course, !!draft.faculty, !!draft.bio.trim(), draft.interests.length >= 3];
      return Math.round(100 * parts.filter(Boolean).length / parts.length);
    }
    function refresh() {
      preview.textContent = '';
      const look = { avatar: draft.avatar, color: draft.color, premium: premium(), frame: draft.frame, cover: draft.cover, name_glow: draft.name_glow, nickname: draft.nickname, photo: profile().photo || null };
      if (K.luxe) K.luxe.coverize(preview, look);
      preview.appendChild(avatar(look, 'xl'));
      preview.appendChild(nameEl('b', null, look));
      if (K.luxe && (draft.mood || draft.status)) preview.appendChild(el('small', 'pe-preview__status', (draft.mood ? K.luxe.moodEmoji(draft.mood) + ' ' : '') + draft.status));
      const pct = score();
      meterBar.style.width = pct + '%';
      meterText.textContent = S('app_profile_complete', { n: pct });
    }

    // Nickname
    const nick = ui.textInput(draft.nickname, 24, S('app_nickname_ph'));
    nick.addEventListener('input', () => { draft.nickname = nick.value.trim(); refresh(); });
    body.appendChild(ui.field(S('app_nickname'), nick, S('app_nickname_hint')));

    // v6: profile photo
    if (K.v6) K.v6.photoSection(body, refresh);

    // v5: mood, status, goals, cover, frame, name glow
    if (K.luxe) K.luxe.editorSection(body, draft, opts, refresh);

    // Avatar grid
    body.appendChild(sectionTitle(S('app_avatar')));
    const grid = el('div', 'avatar-grid');
    const prem = new Set(opts.premium_avatars || []);
    (opts.avatars || Object.keys(AVATAR)).forEach((code) => {
      const b = el('button', 'avatar-pick' + (code === draft.avatar ? ' is-active' : ''));
      b.type = 'button';
      b.appendChild(el('span', null, AVATAR[code] || '?'));
      if (prem.has(code)) { const l = el('i', 'avatar-pick__lock'); l.appendChild(icon('crown')); b.appendChild(l); }
      b.addEventListener('click', () => {
        if (prem.has(code) && !premium()) { K.confirmSheet(S('app_avatar'), S('app_avatar_premium'), S('app_premium_get'), false, () => K.me.openPremium()); return; }
        draft.avatar = code;
        grid.querySelectorAll('.avatar-pick').forEach((x) => x.classList.toggle('is-active', x === b));
        haptic('select');
        refresh();
      });
      grid.appendChild(b);
    });
    body.appendChild(grid);

    // Color
    body.appendChild(sectionTitle(S('app_color')));
    const sw = el('div', 'swatches');
    (opts.colors || Object.keys(COLOR)).forEach((c) => {
      const b = el('button', 'swatch' + (c === draft.color ? ' is-active' : ''));
      b.type = 'button';
      b.style.background = 'linear-gradient(135deg, ' + COLOR[c][0] + ', ' + COLOR[c][1] + ')';
      b.appendChild(icon('check'));
      b.addEventListener('click', () => {
        draft.color = c;
        sw.querySelectorAll('.swatch').forEach((x) => x.classList.toggle('is-active', x === b));
        haptic('select');
        refresh();
      });
      sw.appendChild(b);
    });
    body.appendChild(sw);

    // About
    body.appendChild(sectionTitle(S('app_about_me')));
    body.appendChild(el('div', 'sheet-label', S('app_gender')));
    body.appendChild(ui.chips([['', S('app_not_set')], ['f', S('app_gender_f')], ['m', S('app_gender_m')]], draft.gender || '', (v) => { draft.gender = v || null; refresh(); }));
    body.appendChild(el('div', 'sheet-label', S('app_course')));
    body.appendChild(ui.chips([['', S('app_not_set')]].concat([1, 2, 3, 4, 5, 6].map((n) => [String(n), String(n)])), draft.course ? String(draft.course) : '', (v) => { draft.course = v ? Number(v) : null; refresh(); }));
    body.appendChild(el('div', 'sheet-label', S('app_faculty')));
    // v9: all KIUT programmes (ISE, BMA, BAN ...) in a searchable list grouped by faculty
    if (K.facultyField) body.appendChild(K.facultyField(draft.faculty || '', (v) => { draft.faculty = v || null; refresh(); }, { options: opts, noneLabel: S('app_not_set') }));
    else body.appendChild(ui.chips([['', S('app_not_set')]].concat((opts.faculties || []).map((f) => [f, S('fac_' + f)])), draft.faculty || '', (v) => { draft.faculty = v || null; refresh(); }));
    const bio = ui.textArea(draft.bio, 160, S('app_bio_ph'), 3);
    bio.input.addEventListener('input', () => { draft.bio = bio.input.value; refresh(); });
    body.appendChild(ui.field(S('app_bio'), bio));

    // Interests
    const max = opts.max_interests || 8;
    const head = el('div', 'section-title');
    const counter = el('span', 'section-title__count');
    head.append(el('span', null, S('app_interests')), counter);
    body.appendChild(head);
    const chipsBox = el('div', 'chips chips--interests');
    const updateCounter = () => { counter.textContent = draft.interests.length + ' / ' + max; };
    (opts.interests || []).forEach((code) => {
      const c = el('button', 'chip' + (draft.interests.includes(code) ? ' is-active' : ''), S('int_' + code));
      c.type = 'button';
      c.addEventListener('click', () => {
        const i = draft.interests.indexOf(code);
        if (i >= 0) draft.interests.splice(i, 1);
        else if (draft.interests.length >= max) { toast(S('app_err_too_many'), 'error'); haptic('error'); return; }
        else draft.interests.push(code);
        c.classList.toggle('is-active', i < 0);
        haptic('select');
        updateCounter();
        refresh();
      });
      chipsBox.appendChild(c);
    });
    updateCounter();
    body.appendChild(chipsBox);

    // Privacy
    body.appendChild(sectionTitle(S('app_privacy_section')));  // not "Privacy policy": these are the visibility switches
    const list = el('div', 'list');
    list.appendChild(ui.toggleRow(S('app_visible_online'), S('app_visible_online_sub'), p.visible_online !== false, (v, sw2) => {
      saveProfile({ visible_online: v }, true).catch((e) => { sw2.checked = !v; ui.showError(e); });
    }));
    const inc = ui.toggleRow(S('app_incognito'), S('app_incognito_sub'), !!p.incognito, (v, sw2) => {
      if (v && !premium()) { sw2.checked = false; K.me.openPremium(); return; }
      saveProfile({ incognito: v }, true).catch((e) => { sw2.checked = !v; ui.showError(e); });
    });
    if (!premium()) {
      const lock = el('span', 'lock-badge');
      lock.append(icon('crown'), el('span', null, 'Premium'));
      inc.querySelector('.toggle-row__text b').appendChild(lock);
      inc.classList.add('is-locked');
    }
    list.appendChild(inc);
    body.appendChild(list);

    const save = ui.button(S('app_save'), 'btn--primary btn--block btn--sticky', () => ui.busy(save, async () => {
      await saveProfile({
        nickname: draft.nickname, avatar: draft.avatar, color: draft.color, gender: draft.gender, course: draft.course,
        faculty: draft.faculty, bio: draft.bio.trim(), interests: draft.interests,
        mood: draft.mood, status: draft.status.trim(), looking_for: draft.looking_for, cover: draft.cover,
        frame: premium() ? draft.frame : 'none', name_glow: premium() ? draft.name_glow : false,
      });
      page.close();
    }), 'check');
    body.appendChild(save);
    refresh();
  }

  /* ---------------------------------------------------- people & friends */

  function personRow(card, extra) {
    const row = el('button', 'person-row' + (card.boosted ? ' is-boosted' : ''));
    row.type = 'button';
    row.appendChild(avatar(card, 'md'));
    const meta = el('span', 'person-row__meta');
    const nm = nameEl('b', null, card);
    if (K.luxe && card.mood) nm.append(' ', K.luxe.moodEmoji(card.mood));
    meta.appendChild(nm);
    const line = facts(card);
    line.unshift(card.presence === 'offline' && card.seen && K.luxe ? K.luxe.seenText(card.seen) : presenceText(card.presence));
    if (card.status) line.splice(1, 0, '“' + card.status + '”');
    meta.appendChild(el('small', null, line.join(' · ')));
    if (card.common && card.common.length) {
      const tags = el('span', 'person-row__tags');
      card.common.slice(0, 3).forEach((c) => tags.appendChild(el('i', null, S('int_' + c))));
      meta.appendChild(tags);
    }
    row.appendChild(meta);
    if (extra) row.appendChild(extra);
    else row.appendChild(icon('chevron'));
    row.addEventListener('click', () => openPerson(card));
    return row;
  }

  function openPeople(which) {
    K.openPage(S('app_people'), (body) => {
      let mode = which || 'online';
      const list = el('div', 'people-list');
      body.appendChild(ui.segmented([['online', S('app_people_online')], ['friends', S('app_friends')]], mode, (v) => { mode = v; load(); }));
      body.appendChild(list);
      async function load() {
        list.textContent = '';
        list.appendChild(ui.skeleton(4));
        try {
          if (mode === 'online') {
            const data = await api('/api/people/online');
            list.textContent = '';
            list.appendChild(el('p', 'tiny muted', S('app_people_online_sub', { n: data.online })));
            if (!data.items.length) list.appendChild(ui.empty('users', S('app_people_empty'), S('app_people_empty_sub')));
            data.items.forEach((c) => list.appendChild(personRow(c)));
          } else {
            const data = await api('/api/friends');
            list.textContent = '';
            if (data.requests.length) {
              list.appendChild(el('div', 'section-title', S('app_friend_requests')));
              data.requests.forEach((c) => {
                const accept = el('span', 'mini-btn mini-btn--primary', S('app_invite_accept'));
                accept.addEventListener('click', (e) => {
                  e.stopPropagation();
                  api('/api/friends/' + c.id + '/add', {}).then(() => { toast(S('app_friend_added'), 'success'); haptic('success'); load(); }, ui.showError);
                });
                list.appendChild(personRow(c, accept));
              });
            }
            list.appendChild(el('div', 'section-title', S('app_friends_count', { n: data.items.length, limit: data.limit })));
            if (!data.items.length) list.appendChild(ui.empty('users', S('app_friends_empty'), S('app_friends_empty_sub')));
            data.items.forEach((c) => list.appendChild(personRow(c)));
          }
        } catch (err) { list.textContent = ''; ui.showError(err); }
      }
      load();
    });
  }

  function personSheet(card, opts) {
    opts = opts || {};
    K.openSheet('', (body) => {
      const head = el('div', 'person-head');
      if (K.luxe && !card.incognito) K.luxe.coverize(head, card);
      head.appendChild(avatar(card, 'xl'));
      const name = nameEl('b', 'person-head__name', card);
      head.appendChild(name);
      const pres = card.presence || (opts.inChat ? (state.partnerOnline ? 'online' : 'offline') : 'offline');
      const sub = [pres === 'offline' && card.seen && K.luxe ? K.luxe.seenText(card.seen) : presenceText(pres)];
      if (card.rating != null) sub.push(S('app_rating_pct', { n: card.rating }));
      if (card.chats != null && !card.incognito) sub.push(S('app_chats_n', { n: card.chats }));
      head.appendChild(el('small', null, sub.join(' · ')));
      body.appendChild(head);
      if (card.incognito) {
        body.appendChild(el('p', 'sheet-sub center', S('app_incognito_note')));
      } else {
        const f = facts(card);
        if (f.length) {
          const row = el('div', 'fact-row');
          f.forEach((x) => row.appendChild(el('span', 'fact', x)));
          body.appendChild(row);
        }
        if (card.bio) body.appendChild(el('p', 'person-bio', card.bio));
        if (card.interests && card.interests.length) {
          const tags = el('div', 'chips chips--static');
          card.interests.forEach((c) => tags.appendChild(el('span', 'chip' + ((card.common || []).includes(c) ? ' is-active' : ''), S('int_' + c))));
          body.appendChild(tags);
        }
        if (K.luxe) K.luxe.personExtras(body, card, opts);
      }
      const actions = el('div', 'stack');
      if (K.luxe && !card.incognito && card.id) K.luxe.personActions(actions, card, opts);
      if (opts.inChat) {
        if (!card.friend) actions.appendChild(K.actionButton('users', S('app_add_friend'), () => { K.closeSheet(); K.send({ type: 'friend' }); }));
        actions.appendChild(K.actionButton('share', S('app_exchange_contacts'), () => { K.closeSheet(); K.send({ type: 'contact' }); }));
      } else {
        if (card.presence !== 'chat') {
          actions.appendChild(K.actionButton('chat', S('app_invite_chat'), () => { K.closeSheet(); invite(card); }, 'action--primary'));
        }
        if (card.friend) {
          actions.appendChild(K.actionButton('trash', S('app_remove_friend'), () => {
            K.closeSheet();
            K.confirmSheet(S('app_remove_friend'), S('app_remove_friend_confirm'), S('app_remove_friend'), true, () => {
              api('/api/friends/' + card.id + '/remove', {}).then(() => { toast(S('app_done'), 'success'); loadRails(); }, ui.showError);
            });
          }, 'action--danger'));
        } else if (!card.incognito) {
          actions.appendChild(K.actionButton('users', S('app_add_friend'), () => {
            K.closeSheet();
            api('/api/friends/' + card.id + '/add', {}).then((r) => {
              toast(S(r.status === 'friends' ? 'app_friend_added' : 'app_friend_requested'), 'success');
              haptic('success');
              loadRails();
            }, ui.showError);
          }));
        }
      }
      body.appendChild(actions);
    });
  }

  async function openPerson(card) {
    personSheet(card);
    if (card.friend == null && card.id) {
      try { const d = await api('/api/people/' + card.id); if (state.sheetOpen) personSheet(d.person); } catch (_) { /* keep */ }
    }
  }

  K.openPartner = () => {
    const card = state.partner;
    if (!card) { toast(S('app_partner_hidden')); return; }
    personSheet(card, { inChat: true });
  };

  /* ------------------------------------------------------------ invites */

  function invite(card) {
    // v6: several chats at once - the server checks the chat limit.
    haptic('medium');
    K.sendOrQueue({ type: 'invite', user_id: card.id });
  }

  function showInvite(msg) {
    social.inviteSheet = msg.invite_id;
    const card = msg.from || {};
    K.openSheet(S('app_invite_title'), (body) => {
      const head = el('div', 'person-head');
      head.appendChild(avatar(card, 'xl'));
      head.appendChild(el('b', 'person-head__name', displayName(card)));
      head.appendChild(el('small', null, msg.friend ? S('app_invite_friend') : S('app_invite_stranger')));
      body.appendChild(head);
      if (card.common && card.common.length) body.appendChild(el('p', 'sheet-sub center', S('app_common_n', { n: card.common.length })));
      const timer = el('div', 'invite-timer');
      const bar = el('i');
      timer.appendChild(bar);
      body.appendChild(timer);
      const total = Math.max(1, msg.expires - Date.now());
      const tick = () => {
        const left = msg.expires - Date.now();
        bar.style.width = Math.max(0, 100 * left / total) + '%';
        if (left <= 0 || social.inviteSheet !== msg.invite_id) clearInterval(iv);
      };
      const iv = setInterval(tick, 250);
      tick();
      const ok = ui.button(S('app_invite_accept'), 'btn--primary btn--block', () => { answer(msg.invite_id, true); }, 'chat');
      const no = ui.button(S('app_decline'), 'btn--ghost btn--block', () => { answer(msg.invite_id, false); });
      body.append(ok, no);
    });
    haptic('success');
  }

  function answer(id, accept) {
    social.inviteSheet = null;
    K.closeSheet();
    if (accept && K.chatCount() >= state.chatLimit) { K.limitSheet(); return; }
    K.sendOrQueue({ type: 'invite_answer', invite_id: id, accept });
  }

  /* ---------------------------------------------------- message actions */

  function findMsg(id) { return state.messages.find((m) => m.id === id); }

  function textNodeOf(bubble) {
    for (const n of bubble.childNodes) if (n.nodeType === 3) return n;
    return null;
  }

  function renderReactions(m) {
    if (!m.el) return;
    let box = m.el.querySelector('.reactions');
    const entries = Object.entries(m.reactions || {}).filter(([, v]) => v);
    if (!entries.length) { if (box) box.remove(); return; }
    if (!box) { box = el('div', 'reactions'); m.el.appendChild(box); }
    box.textContent = '';
    const counts = {};
    entries.forEach(([, e]) => { counts[e] = (counts[e] || 0) + 1; });
    Object.entries(counts).forEach(([e, n]) => box.appendChild(el('span', 'reaction' + (m.reactions.you === e ? ' is-mine' : ''), n > 1 ? e + ' ' + n : e)));
  }

  K.decorateMessage = (m) => {
    const target = m.bubble;
    if (!target) return;
    let timer = null;
    let moved = false;
    target.addEventListener('pointerdown', (e) => {
      moved = false;
      if (e.button && e.button !== 0) return;
      if (K.pickActive && K.pickActive()) return;  // v10.5: picking messages - a tap selects
      timer = setTimeout(() => { timer = null; if (!moved) { haptic('medium'); messageMenu(m); } }, 430);
    });
    const cancel = () => { if (timer) { clearTimeout(timer); timer = null; } };
    target.addEventListener('pointermove', () => { moved = true; cancel(); });
    target.addEventListener('pointerup', cancel);
    target.addEventListener('pointerleave', cancel);
    target.addEventListener('contextmenu', (e) => { e.preventDefault(); cancel(); if (!(K.pickActive && K.pickActive())) messageMenu(m); });
    target.addEventListener('dblclick', () => { if (m.id != null && !(K.pickActive && K.pickActive())) react(m, '❤️'); });
    if (m.reactions) renderReactions(m);
    // v20: swipe left to reply, as in Telegram
    if (K.swipeReply && m.el) {
      K.swipeReply(m.el, () => m.id != null && !m.gone && state.chat === 'chat' && !(K.pickActive && K.pickActive()),
        () => setReply(m));
    }
  };

  function react(m, emoji) {
    if (m.id == null || state.chat !== 'chat') return;
    const mine = m.reactions && m.reactions.you;
    K.send({ type: 'react', id: m.id, emoji: mine === emoji ? null : emoji });
    haptic('light');
  }

  function messageMenu(m) {
    if (state.chat !== 'chat' || m.gone) return;
    K.openSheet('', (body) => {
      if (m.id != null) {
        const bar = el('div', 'react-bar');
        REACTIONS.forEach((e) => {
          const b = el('button', 'react-bar__btn' + (m.reactions && m.reactions.you === e ? ' is-active' : ''), e);
          b.type = 'button';
          b.addEventListener('click', () => { K.closeSheet(); react(m, e); });
          bar.appendChild(b);
        });
        body.appendChild(bar);
        body.appendChild(K.actionButton('back', S('app_reply'), () => { K.closeSheet(); setReply(m); }));
        if (K.luxe) K.luxe.messageActions(body, m);
      }
      if (m.kind === 'text' && m.text) body.appendChild(K.actionButton('copy', S('app_copy'), () => { K.closeSheet(); ui.copyText(m.text); }));
      const own = m.dir === 'out' && m.id != null;
      // v6: everyone edits for 15 minutes, Premium for 48 hours.
      const age = Date.now() - m.ts;
      if (own && m.kind === 'text' && age < EDIT_PREMIUM_MS) {
        const locked = !premium() && age >= EDIT_MS;
        const b = K.actionButton('edit', S('app_edit'), () => {
          K.closeSheet();
          if (locked) { K.confirmSheet(S('app_edit'), S('app_err_edit_window'), S('app_premium_get'), false, () => K.me.openPremium()); return; }
          startEdit(m);
        });
        if (locked) { const l = el('span', 'lock-badge'); l.append(icon('crown'), el('span', null, 'Premium')); b.appendChild(l); }
        body.appendChild(b);
      }
      if (own && Date.now() - m.ts < UNSEND_MS) {
        body.appendChild(K.actionButton('trash', S('app_unsend'), () => { K.closeSheet(); K.send({ type: 'unsend', id: m.id }); }, 'action--danger'));
      }
      // v10.5: delete only from my view, or pick more messages
      if (K.deleteForMe) body.appendChild(K.actionButton('eye-off', S('app_delete_for_me'), () => { K.closeSheet(); K.deleteForMe([m]); }, 'action--danger'));
      if (K.startPick) body.appendChild(K.actionButton('check', S('app_select'), () => { K.closeSheet(); K.startPick(m); }));
    });
  }

  function setReply(m) {
    social.editing = null;
    const text = m.kind === 'image' ? S('app_photo') : m.kind === 'voice' ? '🎤 ' + S('app_voice')
      : m.kind === 'sticker' ? (K.stickerEmoji ? K.stickerEmoji(m.text) : '🙂') + ' ' + S('app_sticker') : (m.text || '');
    social.replyTo = { id: m.id, text: text.slice(0, 120), mine: m.dir === 'out' };
    $('reply-bar-title').textContent = m.dir === 'out' ? S('app_you') : displayName(state.partner);
    $('reply-bar-body').textContent = social.replyTo.text;
    $('reply-bar').hidden = false;
    $('reply-bar').classList.remove('is-edit');
    K.input().focus();
  }

  function startEdit(m) {
    social.replyTo = null;
    social.editing = m;
    $('reply-bar-title').textContent = S('app_editing');
    $('reply-bar-body').textContent = m.text;
    $('reply-bar').hidden = false;
    $('reply-bar').classList.add('is-edit');
    const input = K.input();
    input.value = m.text;
    K.autoGrow();
    input.focus();
  }

  function clearBar() {
    social.replyTo = null;
    social.editing = null;
    $('reply-bar').hidden = true;
  }

  K.takeReply = () => {
    const r = social.replyTo;
    if (r) clearBar();
    return r;
  };

  K.composeHook = (text) => {
    const m = social.editing;
    if (!m) return false;
    clearBar();
    if (text !== m.text) K.send({ type: 'edit', id: m.id, text });
    return true;
  };

  function applyEdit(id, text) {
    const m = findMsg(id);
    if (!m || !m.bubble) return;
    m.text = text;
    m.edited = true;
    const node = textNodeOf(m.bubble);
    if (node) node.textContent = text;
    const meta = m.bubble.querySelector('.bubble__meta');
    if (meta && !meta.querySelector('.bubble__edited')) meta.prepend(el('i', 'bubble__edited', S('app_edited') + ' '));
    K.persist();
  }

  function applyUnsend(id) {
    const m = findMsg(id);
    if (!m || !m.el) return;
    m.gone = true;
    m.el.className = 'msg msg--' + m.dir + ' msg--gone';
    m.el.textContent = '';
    const b = el('div', 'bubble bubble--gone');
    b.append(icon('trash'), el('span', null, S('app_message_unsent')));
    m.el.appendChild(b);
    K.persist();
  }

  /* --------------------------------------------------------- plus menu */

  K.plusMenu = () => {
    if (state.chat !== 'chat') return;
    K.openSheet(S('app_more_actions'), (body) => {
      const grid = el('div', 'plus-grid');
      const tile = (iconName, label, fn, locked) => {
        const b = el('button', 'plus-tile' + (locked ? ' is-locked' : ''));
        b.type = 'button';
        const ic = el('span', 'plus-tile__icon');
        ic.appendChild(typeof iconName === 'string' && iconName.length > 2 ? icon(iconName) : el('b', null, iconName));
        b.append(ic, el('span', null, label));
        if (locked) { const l = el('i', 'plus-tile__lock'); l.appendChild(icon('crown')); b.appendChild(l); }
        b.addEventListener('click', () => { K.closeSheet(); fn(); });
        grid.appendChild(b);
      };
      tile('image', S('app_photo'), () => K.pickImage(false));
      tile('eye', S('app_once_photo'), () => {
        if (!premium()) { K.confirmSheet(S('app_once_photo'), S('app_once_premium'), S('app_premium_get'), false, () => K.me.openPremium()); return; }
        K.pickImage(true);
      }, !premium());
      // v9: every game in one place (get-closer games + the classic ones)
      if (K.gamesSheet) tile('🎮', S('app_games'), () => setTimeout(K.gamesSheet, 60));
      else {
        tile('🎲', S('app_game_dice'), () => K.send({ type: 'game', game: 'dice' }));
        tile('✊', S('app_game_rps'), rpsSheet);
      }
      tile('sparkle', S('app_icebreaker'), () => K.send({ type: 'icebreaker' }));
      tile('share', S('app_exchange_contacts'), () => K.confirmSheet(S('app_exchange_contacts'), S('app_contact_confirm'), S('app_send_request'), false, () => K.send({ type: 'contact' })));
      tile('users', S('app_add_friend'), () => K.send({ type: 'friend' }));
      if (K.luxe) K.luxe.plusTiles(tile);
      body.appendChild(grid);
    });
  };

  function rpsSheet() {
    if (state.chat !== 'chat') return;
    K.openSheet(S('app_game_rps'), (body) => {
      body.appendChild(el('p', 'sheet-sub', S('app_rps_pick')));
      const row = el('div', 'rps-row');
      Object.entries(RPS).forEach(([k, e]) => {
        const b = el('button', 'rps-btn');
        b.type = 'button';
        b.append(el('b', null, e), el('span', null, S('app_rps_' + k)));
        b.addEventListener('click', () => { K.closeSheet(); K.send({ type: 'game', game: 'rps', choice: k }); haptic('medium'); });
        row.appendChild(b);
      });
      body.appendChild(row);
    });
  }

  K.rpsSheet = rpsSheet;

  /* ------------------------------------------------------- event cards */

  K.renderEvent = (m) => {
    const x = m.extra || {};
    const card = el('div', 'event-card event-card--' + (x.game || x.type));
    const who = x.by === 'you' ? S('app_you') : displayName(state.partner);
    if (x.type === 'icebreaker') {
      card.appendChild(el('small', 'event-card__label', S('app_icebreaker')));
      card.appendChild(el('b', 'event-card__q', S('app_ice_' + x.n)));
      card.appendChild(el('small', 'event-card__by', who));
      return card;
    }
    if (x.game === 'rps') {
      card.appendChild(el('small', 'event-card__label', S('app_game_rps')));
      const row = el('div', 'event-card__vs');
      row.append(el('span', null, RPS[x.you] || '?'), el('i', null, 'vs'), el('span', null, RPS[x.partner] || '?'));
      card.appendChild(row);
      card.appendChild(el('b', 'event-card__result is-' + x.outcome, S('app_rps_' + x.outcome)));
      return card;
    }
    const big = { dice: ['🎲', String(x.value)], coin: ['🪙', S('app_coin_' + x.value)], number: ['🔢', String(x.value)] }[x.game] || ['?', ''];
    card.appendChild(el('small', 'event-card__label', S('app_game_' + x.game)));
    const v = el('div', 'event-card__value');
    v.append(el('span', 'event-card__emoji', big[0]), el('b', null, big[1]));
    card.appendChild(v);
    card.appendChild(el('small', 'event-card__by', who));
    return card;
  };

  function addEvent(msg, extra) {
    K.addMessage({ dir: 'event', kind: 'event', text: '', ts: msg.ts || Date.now(), id: msg.id, extra });
    if (state.tab !== 'chat') $('chat-badge').classList.add('is-on');
  }

  /* ------------------------------------------------------- quick bar */

  function renderQuickBar() {
    const bar = $('quick-bar');
    if (!bar) return;
    const fresh = state.chat === 'chat' && !state.messages.some((m) => m.dir === 'out');
    bar.classList.toggle('is-on', fresh);
    if (bar.childElementCount) return;
    QUICK.forEach((e) => {
      const b = el('button', 'quick-bar__btn', e);
      b.type = 'button';
      b.addEventListener('click', () => { const i = K.input(); i.value = e; K.autoGrow(); $('composer').requestSubmit(); });
      bar.appendChild(b);
    });
    const ice = el('button', 'quick-bar__btn quick-bar__btn--wide');
    ice.type = 'button';
    ice.append(icon('sparkle'), el('span', null, S('app_icebreaker')));
    ice.addEventListener('click', () => K.send({ type: 'icebreaker' }));
    bar.appendChild(ice);
    if (K.gamesSheet) {
      // v9: the get-closer games right where a new chat starts
      const games = el('button', 'quick-bar__btn quick-bar__btn--wide');
      games.type = 'button';
      games.append(el('span', null, '💞'), el('span', null, S('app_game_match')));
      games.addEventListener('click', () => K.games.start('match'));
      bar.appendChild(games);
    }
  }

  /* --------------------------------------------------------- partner */

  K.hooks.partner.push((card) => {
    const a = $('partner-avatar');
    if (!a) return;
    const dot = $('partner-dot');
    a.textContent = '';
    a.className = 'avatar';
    a.style.background = '';
    if (state.partnerNick) { a.classList.add('avatar--heart'); a.appendChild(icon('heart-fill')); }
    else if (card && !card.incognito) {
      const [c1, c2] = COLOR[card.color] || COLOR.violet;
      a.style.background = 'linear-gradient(135deg, ' + c1 + ', ' + c2 + ')';
      if (card.photo) {
        const img = el('img', 'avatar__img');
        img.alt = '';
        img.src = card.photo;
        a.appendChild(img);
      } else a.appendChild(el('span', 'avatar__emoji', AVATAR[card.avatar] || AVATAR.mask));
    } else a.appendChild(icon('mask'));
    a.appendChild(dot);
  });

  function partnerIntro(card) {
    if (!card || card.incognito) return;
    const box = el('div', 'intro-card');
    box.appendChild(avatar(card, 'lg'));
    const meta = el('div', 'intro-card__meta');
    meta.appendChild(el('b', null, displayName(card)));
    const f = facts(card);
    if (f.length) meta.appendChild(el('small', null, f.join(' · ')));
    if (card.common && card.common.length) {
      const tags = el('span', 'person-row__tags');
      card.common.forEach((c) => tags.appendChild(el('i', null, S('int_' + c))));
      meta.appendChild(el('small', 'intro-card__common', S('app_common_n', { n: card.common.length })));
      meta.appendChild(tags);
    }
    box.appendChild(meta);
    box.addEventListener('click', K.openPartner);
    const box2 = $('messages');
    box2.insertBefore(box, $('typing'));
  }

  /* --------------------------------------------------------- ended */

  K.hooks.ended.push((by, matchId, card) => {
    clearBar();
    if (state.sheetOpen && social.inviteSheet == null) K.closeSheet();  // chat menus make no sense any more
    const box = $('ended-extra');
    box.textContent = '';
    if (!matchId) return;
    const rate = el('div', 'rate-box');
    rate.appendChild(el('b', null, S('app_rate_title')));
    const row = el('div', 'rate-row');
    [[1, '👍', 'app_rate_good'], [-1, '👎', 'app_rate_bad']].forEach(([v, e, k]) => {
      const b = el('button', 'rate-btn');
      b.type = 'button';
      b.append(el('span', null, e), el('small', null, S(k)));
      b.addEventListener('click', () => {
        row.querySelectorAll('button').forEach((x) => { x.disabled = true; });
        b.classList.add('is-active');
        api('/api/chat/rate', { match_id: matchId, value: v }).then(() => { toast(S('app_rate_thanks'), 'success'); haptic('success'); },
          (err) => { if (err.message !== 'already_rated') ui.showError(err); });
      });
      row.appendChild(b);
    });
    rate.appendChild(row);
    box.appendChild(rate);
    if (card && !card.incognito && !card.friend) {
      const add = ui.button(S('app_add_friend'), 'btn--soft btn--block', () => {
        add.disabled = true;
        K.sendOrQueue({ type: 'friend', match_id: matchId });
      }, 'users');
      box.appendChild(add);
    }
    refreshLobby();
  });

  /* -------------------------------------------------------- websocket */

  K.hooks.ws.push((msg) => {
    switch (msg.type) {
      case 'searching': {
        const w = $('search-waiting');
        if (w && typeof msg.waiting === 'number') w.textContent = msg.waiting;
        const lbl = state.user && state.user.premium ? filterLabel() : '';
        $('search-filter-pill').hidden = !lbl;
        $('search-filter-text').textContent = lbl;
        // v7: the free hourly counter in the lobby goes down with every search
        if (!(state.user && state.user.premium) && Date.now() - (social.limitsAt || 0) > 5000) { social.limitsAt = Date.now(); loadMe(); }
        break;
      }
      case 'limit': {
        haptic('error');
        let key = msg.kind === 'invites' ? 'app_limit_invites' : 'app_limit_searches';
        if (msg.kind === 'searches' && msg.period === 'hour') key = 'app_limit_searches_hour';
        K.confirmSheet(S('app_limit_title'), S(key, { n: msg.limit, time: clockOf(msg.reset_at) }), S('app_premium_get'), false, () => K.me.openPremium());
        loadMe();
        break;
      }
      case 'react': {
        const m = findMsg(msg.id);
        if (!m) break;
        m.reactions = m.reactions || {};
        m.reactions[msg.by] = msg.emoji || null;
        renderReactions(m);
        K.persist();
        if (msg.by === 'partner' && msg.emoji) haptic('light');
        break;
      }
      case 'unsend': case 'unsent': applyUnsend(msg.id); break;
      case 'edit': case 'edited': applyEdit(msg.id, msg.text); break;
      case 'game':
        if (msg.game === 'rps' && msg.state === 'waiting') K.addSystem(S('app_rps_waiting'));
        else if (msg.game === 'rps' && msg.state === 'invited') {
          K.addSystem(S('app_rps_invited'));
          // v9: not when an old invite is replayed on opening the chat (the sheet popped up out of nowhere)
          if (state.tab === 'chat' && !state.replaying && !state.sheetOpen) rpsSheet();
        } else if (msg.game === 'rps') addEvent(msg, { type: 'game', game: 'rps', you: msg.you, partner: msg.partner, outcome: msg.outcome });
        else {
          addEvent(msg, { type: 'game', game: msg.game, value: msg.value, by: msg.by, mode: msg.mode, level: msg.level, max: msg.max, size: msg.size, theme: msg.theme,
            stake: msg.stake || undefined });  // v20 fix: the points stake was dropped, so it could never be accepted
        }
        if (!state.replaying) haptic('medium');
        break;
      case 'icebreaker': addEvent(msg, { type: 'icebreaker', n: msg.n, by: msg.by }); break;
      case 'contact_requested': K.addSystem(S('app_contact_requested')); break;
      case 'contact_request':
        K.addSystem(S('app_contact_request'));
        K.confirmSheet(S('app_exchange_contacts'), S('app_contact_request_sheet'), S('app_agree'), false, () => K.send({ type: 'contact' }));
        break;
      case 'contact': {
        const c = msg.contact || {};
        K.openSheet(S('app_contact_title'), (body) => {
          body.appendChild(el('p', 'sheet-sub', S('app_contact_sub')));
          if (c.username) body.appendChild(el('div', 'contact-chip', '@' + c.username));
          body.appendChild(ui.button(S('app_open_telegram'), 'btn--primary btn--block', () => ui.openLink(c.link), 'share'));
          if (c.username) body.appendChild(ui.button(S('app_copy'), 'btn--ghost btn--block', () => ui.copyText('@' + c.username), 'copy'));
        });
        haptic('success');
        break;
      }
      case 'friend_requested': toast(S('app_friend_requested'), 'success'); break;
      case 'friend_request':
        if (state.chat === 'chat' && state.partner && msg.user && msg.user.id === state.partner.id) K.addSystem(S('app_friend_request_in_chat'));
        else toast(S('app_friend_request_toast', { name: displayName(msg.user) }));
        loadRails();
        break;
      case 'friends':
        toast(S('app_friend_added'), 'success');
        haptic('success');
        if (state.partner && msg.user && state.partner.id === msg.user.id) state.partner.friend = true;
        if (state.chat === 'chat') K.addSystem(S('app_friends_now'));
        loadRails();
        break;
      case 'invite': showInvite(msg); break;
      case 'invite_sent': toast(S(msg.online ? 'app_invite_sent' : 'app_invite_sent_offline'), 'success'); break;
      case 'invite_declined': toast(S('app_invite_declined'), 'error'); break;
      case 'invite_failed': {
        if (msg.reason === 'you_busy') { K.limitSheet(); break; }
        const key = { busy: 'app_invite_busy', you_busy: 'app_direct_you_busy', partner_busy: 'app_invite_busy' }[msg.reason] || 'app_invite_unavailable';
        toast(S(key), 'error');
        break;
      }
      case 'invite_closed':
        if (social.inviteSheet === msg.invite_id) {
          social.inviteSheet = null;
          K.closeSheet();
          if (msg.reason === 'expired' || msg.reason === 'cancelled') toast(S('app_invite_expired'));
        }
        break;
      case 'ended':
        clearBar();
        break;
      default: break;
    }
    if (msg.type === 'message' || msg.type === 'ack') renderQuickBar();
  });

  /* -------------------------------------------------------- profile tab */

  // Editor section heading: same look as the v5/v6 sections on the same page (big title in a span).
  function sectionTitle(text) {
    const t = el('div', 'section-title');
    t.appendChild(el('span', null, text));
    return t;
  }

  function renderProfileTab() {
    const p = profile();
    const sub = $('my-profile-sub');
    if (sub) sub.textContent = (p.nickname ? p.nickname + ' · ' : '') + S('app_profile_complete', { n: p.completeness || 0 });
    const fc = $('friends-count');
    if (fc) fc.textContent = social.friendsCount || '';
    const badge = $('friend-req-badge');
    if (badge) { badge.hidden = !social.requests; badge.textContent = social.requests; }
    // v6: your own photo on the profile tab (the mask stays when there is none)
    const big = document.querySelector('#tab-profile .avatar--xl');
    if (big) {
      let img = big.querySelector('.avatar__img');
      if (p.photo) {
        if (!img) { img = document.createElement('img'); img.className = 'avatar__img'; img.alt = ''; big.prepend(img); }
        if (img.getAttribute('src') !== p.photo) img.src = p.photo;
      } else if (img) img.remove();
    }
  }

  /* ------------------------------------------------------------- boot */

  // v6: a chat was opened from the list (or a new partner was found).
  K.hooks.open.push((chat, fresh) => {
    clearBar();
    if (fresh) partnerIntro(chat.partner);
    const bar = $('quick-bar');
    if (bar) bar.classList.remove('is-on');
    renderQuickBar();
  });
  K.hooks.leave.push(() => { clearBar(); });

  K.hooks.main.push(() => { loadMe(); refreshLobby(); renderLobby(); });
  K.hooks.profile.push(() => { renderProfileTab(); renderLobby(); });
  K.hooks.lang.push(() => { renderLobby(); renderProfileTab(); const bar = $('quick-bar'); if (bar) { bar.textContent = ''; renderQuickBar(); } });

  document.addEventListener('DOMContentLoaded', () => {
    $('lobby-people').addEventListener('click', () => openPeople('online'));
    $('lobby-profile').addEventListener('click', openProfileEditor);
    $('profile-nudge').addEventListener('click', openProfileEditor);
    $('rail-online-all').addEventListener('click', () => openPeople('online'));
    $('rail-friends-all').addEventListener('click', () => openPeople('friends'));
    $('open-my-profile').addEventListener('click', openProfileEditor);
    $('open-friends').addEventListener('click', () => openPeople('friends'));
    $('reply-bar-close').addEventListener('click', () => { const editing = !!social.editing; clearBar(); if (editing) { K.input().value = ''; K.autoGrow(); } });
    $('notify-searches').addEventListener('change', (e) => {
      const v = e.target.checked;
      haptic('select');
      saveProfile({ notify_searches: v }, true).then(() => toast(S(v ? 'app_notify_searches_on' : 'app_notify_searches_off'), 'success'),
        (err) => { e.target.checked = !v; ui.showError(err); });
    });
    // Live counters on the lobby while it is visible.
    setInterval(() => { if (state.tab === 'chat' && state.chat === 'idle' && document.visibilityState === 'visible') refreshCounters(); }, 20000);
  });

  K.social = { openProfileEditor, openPeople, openPerson, avatar, refreshLobby, displayName, nameEl, personRow, loadMe, social };
})();
