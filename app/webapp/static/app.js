/* KIUT Anonymous — Mini App client (no build step, no dependencies).
   v6: several chats at once (chat list in the lobby), voice messages, chats kept on the device. */
(() => {
  'use strict';

  const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
  const $ = (id) => document.getElementById(id);
  const LANG_NAMES = { uz: 'Oʻzbekcha', ru: 'Русский', en: 'English' };
  const LOCALES = { uz: 'uz-UZ', ru: 'ru-RU', en: 'en-GB' };
  const MAX_IMAGE = 1400 * 1024;
  const SVG_NS = 'http://www.w3.org/2000/svg';
  const MEDIA_KEEP = 4;      // photos / voice messages kept on the device per chat (newest)
  const BACKLOG_MAX = 400;   // events kept for a chat that is not open
  // Events that belong to one chat: routed to the open chat, or kept for later.
  const ROOM_EVENTS = new Set(['message', 'ack', 'typing', 'read', 'react', 'unsend', 'unsent', 'edit', 'edited',
    'game', 'icebreaker', 'wyr_vote', 'duo', 'board', 'pin', 'burst', 'contact_request', 'contact_requested', 'contact',
    'admin_note']);
  // Outgoing events about the open chat: K.send adds its match_id.
  const ROOM_ACTIONS = new Set(['message', 'typing', 'read', 'react', 'unsend', 'edit', 'game', 'icebreaker',
    'wyr_vote', 'duo_pick', 'board_move', 'stake_answer', 'pin', 'burst', 'contact', 'friend', 'stop', 'next']);

  const state = {
    auth: null,
    strings: {},
    lang: 'uz',
    user: null,
    retentionDays: 90,
    searchMinutes: 15,
    online: 0,
    tab: 'home',
    chat: 'idle',          // view of the chat tab: idle (chat list) | searching | chat | ended
    searching: false,      // in the search queue (the search goes on while the user reads other chats)
    chats: {},             // match_id -> { id, partner, nick, online, premium, unread, last, lastTs, incoming, backlog }
    chatLimit: 5,
    meta: {},              // match_id -> { unread, last, lastTs, incoming } (saved on the device)
    matchId: null,         // the open chat
    lastMatchId: null,
    partnerOnline: false,
    partnerPremium: false,
    partner: null,
    partnerNick: null,     // nickname in a dating chat, null in random chat
    messages: [],
    lastIncomingId: 0,
    readSent: 0,
    ws: null,
    wsReady: false,
    wsClosedByUs: false,
    retry: 0,
    queued: [],
    searchStart: 0,
    searchTimer: null,
    typingTimer: null,
    lastTypingSent: 0,
    sheetOpen: false,
    replaying: false,
    restored: false,
    config: {},
  };

  // Shared namespace for the feature modules (pages.js, feed.js, dating.js, me.js, admin.js ...).
  // hooks.ws: every WebSocket message for the open chat or the whole app, after the built-in handling.
  // hooks.open(chat, fresh): a chat was opened; hooks.leave(matchId): the open chat is being left.
  // hooks.ended / hooks.partner / hooks.sent / hooks.chats (chat list changed).
  const K = window.KIUT = {
    state, tabs: {},
    hooks: { main: [], profile: [], lang: [], ws: [], ended: [], partner: [], sent: [], open: [], leave: [], chats: [] },
    // v21: does the signed-in staff member hold this permission? (the server checks again)
    can: (perm) => !!(state.user && Array.isArray(state.user.perms) && state.user.perms.includes(perm)),
  };

  /* ------------------------------------------------------ v10 designs */

  // "minimal" for everyone; Premium may choose "glass" or "amoled" (the server decides).
  // The last design is remembered on the phone so the next start does not flash another one.
  // v22: the official KIUT look. "minimal" has a light and a dark mode (KIUT blue on white /
  // on the kiut.uz night navy); "auto" follows Telegram's own theme. Glass and AMOLED stay dark.
  const DESIGNS = { minimal: '#111723', glass: '#09090F', amoled: '#000000' };
  const LIGHT_COLOR = '#F4F8FB';
  const DESIGN_KEY = 'kiut.design';
  const MODE_KEY = 'kiut.mode';
  const MODES = ['auto', 'light', 'dark'];

  function getMode() {
    try {
      const fromLink = new URLSearchParams(location.search).get('theme');
      if (MODES.includes(fromLink)) return fromLink;
    } catch (_) { /* old webview */ }
    try { const m = localStorage.getItem(MODE_KEY); return MODES.includes(m) ? m : 'auto'; } catch (_) { return 'auto'; }
  }

  function systemScheme() {
    if (tg && (tg.colorScheme === 'light' || tg.colorScheme === 'dark')) return tg.colorScheme;
    try { return window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'; } catch (_) { return 'dark'; }
  }

  function paintDesign(name) {
    const design = DESIGNS[name] ? name : 'minimal';
    const root = document.documentElement;
    const mode = getMode();
    const scheme = design !== 'minimal' ? 'dark' : (mode === 'auto' ? systemScheme() : mode);
    root.dataset.design = design;
    root.dataset.theme = scheme;
    root.style.colorScheme = scheme;
    const color = scheme === 'light' ? LIGHT_COLOR : DESIGNS[design];
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = color;
    const cs = document.querySelector('meta[name="color-scheme"]');
    if (cs) cs.content = scheme;
    if (tg) {
      try {
        tg.setHeaderColor(color);
        tg.setBackgroundColor(color);
        if (tg.setBottomBarColor) tg.setBottomBarColor(color);
      } catch (_) { /* older clients */ }
    }
    return design;
  }

  function setMode(mode) {
    if (!MODES.includes(mode)) return;
    try { localStorage.setItem(MODE_KEY, mode); } catch (_) { /* private mode */ }
    paintDesign(document.documentElement.dataset.design);
  }
  if (tg && tg.onEvent) {
    try { tg.onEvent('themeChanged', () => { if (getMode() === 'auto') paintDesign(document.documentElement.dataset.design); }); } catch (_) { /* old client */ }
  }

  function applyDesign(view) {
    if (!view) return;
    state.design = view;
    const design = paintDesign(view.design);
    try { localStorage.setItem(DESIGN_KEY, design); } catch (_) { /* private mode */ }
  }

  try { paintDesign(localStorage.getItem(DESIGN_KEY) || 'minimal'); } catch (_) { paintDesign('minimal'); }

  /* ------------------------------------------------------------ i18n */

  function S(key, vars) {
    let text = state.strings[key];
    if (text == null) return key;
    if (vars) for (const k of Object.keys(vars)) text = text.split('{' + k + '}').join(String(vars[k]));
    return text;
  }

  function escapeHtml(s) {
    return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  // Locale texts may contain <b>; everything else is escaped.
  function rich(key, vars) {
    return escapeHtml(S(key, vars))
      .replace(/&lt;b&gt;/g, '<b>').replace(/&lt;\/b&gt;/g, '</b>')
      .replace(/\n/g, '<br>');
  }

  function richVars() {
    return { retention_days: state.retentionDays, minutes: state.searchMinutes };
  }

  function applyI18n() {
    document.documentElement.lang = state.lang;
    document.querySelectorAll('[data-i18n]').forEach((el) => { el.textContent = S(el.dataset.i18n); });
    document.querySelectorAll('[data-rich]').forEach((el) => { el.innerHTML = rich(el.dataset.rich, richVars()); });
    $('input').placeholder = S('app_input_placeholder');
    $('current-lang').textContent = LANG_NAMES[state.lang] || state.lang;
    updatePartnerStatus();
    renderProfile();
    renderChatList();
    K.hooks.lang.forEach((fn) => fn());
  }

  /* ------------------------------------------------------- utilities */

  function haptic(kind) {
    if (!tg || !tg.HapticFeedback || document.documentElement.dataset.haptics === 'off' || state.replaying) return;
    try {
      if (kind === 'success' || kind === 'error' || kind === 'warning') tg.HapticFeedback.notificationOccurred(kind);
      else if (kind === 'select') tg.HapticFeedback.selectionChanged();
      else tg.HapticFeedback.impactOccurred(kind || 'light');
    } catch (_) { /* older clients */ }
  }

  let toastTimer = null;
  function toast(text, kind) {
    const el = $('toast');
    el.textContent = text;
    el.className = 'toast is-on' + (kind ? ' toast--' + kind : '');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.className = 'toast'; }, 2600);
  }

  function icon(name) {
    const svg = document.createElementNS(SVG_NS, 'svg');
    const use = document.createElementNS(SVG_NS, 'use');
    use.setAttribute('href', '#i-' + name);
    svg.appendChild(use);
    return svg;
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  }

  function fmtTime(ts) {
    const d = new Date(ts);
    return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
  }

  function fmtDate(iso) {
    try { return new Date(iso).toLocaleDateString(LOCALES[state.lang] || 'en-GB', { day: 'numeric', month: 'short', year: 'numeric' }); }
    catch (_) { return iso.slice(0, 10); }
  }

  function fmtShortDate(iso) {
    const d = new Date(iso);
    return String(d.getDate()).padStart(2, '0') + '.' + String(d.getMonth() + 1).padStart(2, '0') + '.' + d.getFullYear();
  }

  function fmtClock(sec) {
    const s = Math.max(0, Math.round(sec));
    return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
  }

  function uid() { return 'c' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8); }

  /* ---------------------------------------------------- device storage */

  const store = {
    get(key) { try { return localStorage.getItem(key); } catch (_) { return null; } },
    set(key, value) { try { localStorage.setItem(key, value); return true; } catch (_) { return false; } },
    del(key) { try { localStorage.removeItem(key); } catch (_) { /* ignore */ } },
    keys() { try { return Object.keys(localStorage); } catch (_) { return []; } },
  };
  const session = {
    get(key) { try { return sessionStorage.getItem(key); } catch (_) { return null; } },
    set(key, value) { try { if (value == null) sessionStorage.removeItem(key); else sessionStorage.setItem(key, value); } catch (_) { /* ignore */ } },
  };

  // Keys carry the user id: one phone can be used by several Telegram accounts.
  function prefix() { return 'kiut.' + (state.user ? state.user.id : 0) + '.'; }
  function msgKey(id) { return prefix() + 'chat.' + id; }
  function queueKey(id) { return prefix() + 'chatq.' + id; }
  function metaKey() { return prefix() + 'chatmeta'; }

  function readJSON(key, fallback) {
    try { const v = JSON.parse(store.get(key) || 'null'); return v == null ? fallback : v; } catch (_) { return fallback; }
  }

  function stripMedia(list) {
    list.forEach((m) => {
      if (isInline(m.image) || isInline(m.audio)) {
        if (isInline(m.image)) delete m.image;
        if (isInline(m.audio)) delete m.audio;
        m.expired = true;
      }
    });
  }

  function writeList(key, list) {
    if (store.set(key, JSON.stringify(list))) return;
    stripMedia(list);  // device storage full: keep the words, drop the heavy parts
    if (store.set(key, JSON.stringify(list))) return;
    pruneStorage();
    store.set(key, JSON.stringify(list.slice(-80)));
  }

  // v9: how long a chat keeps its history (server and phone): 24 h, Premium 5 days.
  function historyWindowMs() {
    const c = state.config || {};
    const hours = (state.user && state.user.premium ? c.history_hours_premium : c.history_hours) || 24;
    return hours * 3600 * 1000;
  }

  function isInline(src) { return typeof src === 'string' && src.startsWith('data:'); }

  function slimMessages(list) {
    const since = Date.now() - historyWindowMs();
    const out = list.slice(-300).filter((m) => !m.gone && !(m.ts && m.ts < since && m.status !== 'failed')).map((m) => ({
      dir: m.dir, kind: m.kind, text: m.text, ts: m.ts, id: m.id, clientId: m.clientId || undefined,
      status: m.status === 'sending' ? 'failed' : m.status,
      reply: m.reply || undefined, reactions: m.reactions || undefined, edited: m.edited || undefined, extra: m.extra || undefined,
      once: m.once || undefined, spoiler: m.spoiler || undefined, duration: m.duration || undefined, expired: m.expired || undefined,
      // view-once photos are never stored; other media only for the newest few
      image: m.image && !m.once ? m.image : undefined, audio: m.audio || undefined,
    }));
    // Photos / voice stored on the server are just short URLs; only inline copies (still
    // sending, or from before v9) take room on the phone, so only those are limited.
    let media = 0;
    for (let i = out.length - 1; i >= 0; i -= 1) {
      const m = out[i];
      if (isInline(m.image) || isInline(m.audio)) {
        media += 1;
        if (media > MEDIA_KEEP) {
          if (isInline(m.image)) delete m.image;
          if (isInline(m.audio)) delete m.audio;
          m.expired = true;
        }
      }
    }
    return out;
  }

  function saveMeta() {
    const meta = {};
    Object.values(state.chats).forEach((c) => {
      meta[c.id] = { unread: c.unread, last: c.last, lastTs: c.lastTs, incoming: c.incoming || undefined };
    });
    state.meta = meta;
    store.set(metaKey(), JSON.stringify(meta));
  }

  function saveBacklog(c) {
    const list = c.backlog.slice(-BACKLOG_MAX);
    if (!list.length) { store.del(queueKey(c.id)); return; }
    writeList(queueKey(c.id), list);
  }

  // Remove what belongs to chats that are over (keeps the device storage small).
  function pruneStorage() {
    const p = prefix();
    store.keys().forEach((key) => {
      if (!key.startsWith(p + 'chat.') && !key.startsWith(p + 'chatq.')) return;
      const id = Number(key.slice(key.lastIndexOf('.') + 1));
      if (!state.chats[id] && id !== state.lastMatchId) store.del(key);
    });
    // v5 kept chats in sessionStorage without the user id: nothing to migrate, just clean.
    try { Object.keys(sessionStorage).forEach((k) => { if (/^kiut\.chat\.\d+$/.test(k)) sessionStorage.removeItem(k); }); } catch (_) { /* ignore */ }
  }

  /* ------------------------------------------------------- navigation */

  function showScreen(id) {
    document.querySelectorAll('.screen').forEach((s) => s.classList.toggle('is-active', s.id === id));
  }

  function setTab(name) {
    const changed = state.tab !== name;
    state.tab = name;
    if (changed && state.pickChats) { state.pickChats = null; renderChatList(); }
    document.querySelectorAll('.tab').forEach((t) => t.classList.toggle('is-active', t.id === 'tab-' + name));
    document.querySelectorAll('.tabbar__item').forEach((b) => b.classList.toggle('is-active', b.dataset.tab === name));
    if (name === 'chat') { sendRead(); scrollToBottom(true); }
    if (name === 'profile') refreshProfile();
    if (K.tabs[name]) K.tabs[name](changed);
    updateBadge();
    syncChrome();
  }

  function pageDepth() { return K.pageDepth ? K.pageDepth() : 0; }

  function syncChrome() {
    const inRoom = state.tab === 'chat' && state.chat === 'chat';
    $('tabbar').classList.toggle('is-hidden', inRoom || pageDepth() > 0);
    if (!tg) return;
    try {
      if (state.sheetOpen || pageDepth() > 0 || state.tab !== 'home' || document.querySelector('.story-viewer')) tg.BackButton.show();
      else tg.BackButton.hide();
      if (rec.active || state.chat === 'searching' || (state.chat === 'chat' && $('input').value.trim())) tg.enableClosingConfirmation();
      else tg.disableClosingConfirmation();
    } catch (_) { /* ignore */ }
  }

  function onBack() {
    // A sheet opened over a story (delete / report / viewers) closes first, then the story.
    if (state.sheetOpen) { closeSheet(); return; }
    if (document.querySelector('.story-viewer') && K.v6) { K.v6.closeStoryViewer(); return; }
    if (document.querySelector('.viewer.is-on')) { closeViewer(); return; }
    if (pageDepth() > 0) { K.closePage(); return; }
    // v10.5: "back" first leaves the picking of messages / chats
    if (K.pickActive && K.pickActive()) { K.stopPick(); return; }
    if (state.pickChats && state.tab === 'chat' && state.chat === 'idle') { stopChatPick(); return; }
    if (state.tab === 'chat' && state.chat !== 'idle') { toLobby(); return; }
    if (state.tab !== 'home') setTab('home');
  }

  /* ------------------------------------------------------------ sheet */

  // `onClose` (optional) runs when the sheet closes in any way (button, backdrop, back).
  function openSheet(title, build, onClose) {
    if (state.sheetOpen) runSheetClose();  // a sheet replacing another one
    $('sheet-title').textContent = title || '';
    const body = $('sheet-body');
    body.textContent = '';
    build(body);
    state.sheetOnClose = onClose || null;
    $('sheet-backdrop').classList.add('is-on');
    $('sheet').classList.add('is-on');
    state.sheetOpen = true;
    haptic('light');
    syncChrome();
  }

  function runSheetClose() {
    const fn = state.sheetOnClose;
    state.sheetOnClose = null;
    if (fn) try { fn(); } catch (e) { console.error(e); }
  }

  function closeSheet() {
    $('sheet-backdrop').classList.remove('is-on');
    $('sheet').classList.remove('is-on');
    state.sheetOpen = false;
    runSheetClose();
    syncChrome();
  }

  function actionButton(iconName, label, onClick, extra) {
    const b = el('button', 'action' + (extra ? ' ' + extra : ''));
    b.type = 'button';
    b.appendChild(icon(iconName));
    b.appendChild(el('span', null, label));
    b.addEventListener('click', onClick);
    return b;
  }

  // `onCancel` (optional): the sheet was closed without confirming (cancel, backdrop, back).
  function confirmSheet(title, text, confirmLabel, danger, onConfirm, onCancel) {
    openSheet(title, (body) => {
      body.appendChild(el('p', 'sheet-sub', text));
      const ok = el('button', 'btn btn--block ' + (danger ? 'btn--danger' : 'btn--primary'), confirmLabel);
      ok.type = 'button';
      ok.addEventListener('click', () => { state.sheetOnClose = null; closeSheet(); onConfirm(); });
      const cancel = el('button', 'btn btn--ghost btn--block', S('app_cancel'));
      cancel.type = 'button';
      cancel.addEventListener('click', closeSheet);
      body.append(ok, cancel);
    }, onCancel);
  }

  function richSheet(titleKey, key) {
    openSheet(S(titleKey), (body) => {
      const div = el('div', 'rich');
      div.innerHTML = rich(key, richVars());
      body.appendChild(div);
    });
  }

  /* -------------------------------------------------------------- API */

  // Every request gives up after API_TIMEOUT so a dropped network never freezes the app.
  const API_TIMEOUT = 20000;

  async function api(path, body, method) {
    const ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), API_TIMEOUT) : null;
    let res;
    try {
      res = await fetch(path, {
        method: method || (body === undefined ? 'GET' : 'POST'),
        headers: { Authorization: state.auth, 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body),
        cache: 'no-store',
        signal: ctrl ? ctrl.signal : undefined,
      });
    } catch (_) {
      const err = new Error('network');
      err.status = 0;
      throw err;
    } finally { if (timer) clearTimeout(timer); }
    let data = null;
    try { data = await res.json(); } catch (_) { /* empty */ }
    if (!res.ok) {
      const err = new Error((data && data.detail) || ('http_' + res.status));
      err.status = res.status;
      throw err;
    }
    return data;
  }

  /* ------------------------------------------------------------- boot */

  function resolveAuth() {
    if (tg && tg.initData) return 'tma ' + tg.initData;
    const dev = new URLSearchParams(location.search).get('dev_user');
    if (dev && /^\d{1,11}$/.test(dev)) return 'dev ' + dev;
    return null;
  }

  function fatal(text) {
    $('error-text').textContent = text;
    showScreen('screen-error');
  }

  async function boot() {
    state.auth = resolveAuth();
    if (!state.auth) {
      fatal('Ilovani Telegram ichida oching · Откройте в Telegram · Open inside Telegram');
      $('error-retry').hidden = true;
      return;
    }
    let data;
    try {
      data = await api('/api/bootstrap', {});
    } catch (err) {
      fatal(err.status === 401 ? 'Ilovani Telegram ichida oching · Откройте в Telegram · Open inside Telegram'
        : 'Connection error');
      $('error-retry').hidden = err.status === 401;
      return;
    }
    state.strings = data.strings;
    state.lang = data.lang;
    state.user = data.user;
    state.profile = data.profile || null;
    state.retentionDays = data.retention_days;
    state.searchMinutes = data.search_timeout_minutes;
    state.online = data.online;
    state.config = data.config || {};
    state.chatLimit = state.config.chats_mine || (data.user.premium ? state.config.premium_chats : state.config.free_chats) || state.chatLimit;
    state.meta = readJSON(metaKey(), {});
    applyDesign(data.design);
    applyI18n();

    if (data.banned) { showBanned(data.banned); return; }
    // No language step: the server starts everyone in English (Settings -> Language to switch).
    if (!data.user.registered) { showScreen('screen-terms'); return; }
    enterMain();
  }

  function showBanned(ban) {
    closeSocket();
    const text = ban.until
      ? S('banned_temp', { until: fmtDate(ban.until), reason: ban.reason })
      : S('banned_perm', { reason: ban.reason });
    $('banned-text').textContent = text;
    showScreen('screen-banned');
  }

  async function setLanguage(code) {
    const data = await api('/api/language', { lang: code });
    state.lang = data.lang;
    state.strings = data.strings;
    state.user = data.user;
    applyI18n();
  }

  async function acceptTerms() {
    const btn = $('accept-terms');
    btn.disabled = true;
    try {
      const data = await api('/api/accept-terms', {});
      state.user = data.user;
      haptic('success');
      enterMain();
      // v6: a welcome gift of Premium days for new people (shown by v6.js).
      if (data.welcome_days && K.welcomeGift) K.welcomeGift(data.welcome_days);
    } catch (err) {
      toast(err.status === 0 ? S('app_err_network') : S('error_generic'), 'error');
    } finally { btn.disabled = false; }
  }

  function enterMain() {
    showScreen('screen-main');
    $('online-count').textContent = state.online;
    renderProfile();
    setChat('idle');
    setTab('home');
    connect();
    K.hooks.main.forEach((fn) => fn());
  }

  /* ---------------------------------------------------------- profile */

  function renderProfile() {
    const u = state.user;
    if (!u) return;
    $('profile-id').textContent = '#' + u.id;
    $('stat-chats').textContent = u.chats;
    $('stat-messages').textContent = u.messages;
    $('stat-points').textContent = u.points != null ? u.points : 0;
    $('stat-joined').textContent = u.joined ? fmtShortDate(u.joined) : '-';
    $('premium-sub').textContent = u.premium
      ? (u.premium_until ? S('app_premium_until', { date: fmtShortDate(u.premium_until) }) : S('app_premium_active'))
      : S('app_premium_pitch');
    $('premium-badge').textContent = u.premium ? S('app_premium_on') : S('app_premium_get');
    $('premium-card').classList.toggle('is-active', !!u.premium);
    $('profile-premium-mark').hidden = !u.premium;
    $('open-admin').hidden = !u.staff;
    K.hooks.profile.forEach((fn) => fn(u));
  }

  async function refreshProfile() {
    try {
      const data = await api('/api/profile');
      state.user = data.user;
      setOnline(data.online);
      applyDesign(data.design);
      renderProfile();
    } catch (_) { /* keep old data */ }
  }

  function setOnline(n) {
    if (typeof n !== 'number') return;
    state.online = n;
    $('online-count').textContent = n;
  }

  /* -------------------------------------------------------- websocket */

  function connect() {
    if (state.ws && (state.ws.readyState === 0 || state.ws.readyState === 1)) return;
    state.wsClosedByUs = false;
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const ws = new WebSocket(proto + '//' + location.host + '/ws');
    state.ws = ws;
    const bannerTimer = setTimeout(() => { if (!state.wsReady) $('conn-banner').classList.add('is-on'); }, 1500);

    ws.onopen = () => ws.send(JSON.stringify({ type: 'auth', auth: state.auth }));
    ws.onmessage = (ev) => {
      let msg;
      try { msg = JSON.parse(ev.data); } catch (_) { return; }
      handle(msg);
    };
    ws.onclose = (ev) => {
      clearTimeout(bannerTimer);
      state.wsReady = false;
      if (state.ws === ws) state.ws = null;
      if (state.wsClosedByUs || ev.code === 4001 || ev.code === 4003) return;
      $('conn-banner').classList.add('is-on');
      const delay = Math.min(10000, 800 * Math.pow(1.8, state.retry++));
      setTimeout(connect, delay);
    };
  }

  function closeSocket() {
    state.wsClosedByUs = true;
    if (state.ws) try { state.ws.close(); } catch (_) { /* ignore */ }
  }

  // Chat actions without a match_id are about the open chat.
  function withMatch(payload) {
    if (payload && ROOM_ACTIONS.has(payload.type) && payload.match_id == null && payload.user_id == null
        && state.chat === 'chat' && state.matchId) {
      return Object.assign({ match_id: state.matchId }, payload);
    }
    return payload;
  }

  function send(payload) {
    if (state.ws && state.wsReady) {
      state.ws.send(JSON.stringify(withMatch(payload)));
      return true;
    }
    return false;
  }

  function sendOrQueue(payload) {
    const p = withMatch(payload);
    if (!send(p)) { state.queued.push(p); connect(); }
  }

  setInterval(() => send({ type: 'ping' }), 25000);

  function isOpen(matchId) { return state.chat === 'chat' && state.matchId === matchId; }

  function handle(msg) {
    // An event of a chat that is not open: keep it (and count it) until the chat is opened.
    if (ROOM_EVENTS.has(msg.type) && msg.match_id != null && !isOpen(msg.match_id)) {
      background(msg);
      return;
    }
    switch (msg.type) {
      case 'ready': onReady(msg); break;
      case 'pong': setOnline(msg.online); break;
      case 'searching': state.searching = true; renderSearchStrip(); break;
      case 'idle': stopSearching(); break;
      case 'matched': onMatched(msg); return;  // modules react through hooks.open
      case 'partner': if (msg.match_id && state.chats[msg.match_id]) updateChat(msg.match_id, { partner: msg.partner || null }); break;
      case 'direct_failed': {
        if (msg.reason === 'you_busy') { limitSheet(); break; }
        const key = msg.reason === 'partner_busy' ? 'app_direct_partner_busy' : 'app_direct_unavailable';
        toast(S(key), 'error');
        haptic('error');
        break;
      }
      case 'message': onIncoming(msg); break;
      case 'admin_note':
        // v10: a note from the administration inside this chat (marked with 🛡, never as the partner)
        if (msg.id != null && state.messages.some((m) => m.id === msg.id)) break;
        addMessage({ dir: 'event', kind: 'event', text: '', ts: msg.ts || Date.now(), id: msg.id, extra: { type: 'admin', text: msg.text || '' } });
        if (!state.replaying) haptic('warning');
        break;
      case 'streak': onStreak(msg); break;
      case 'ack': onAck(msg); break;
      case 'typing': onTyping(); break;
      case 'read': onRead(msg.id); break;
      case 'partner_status': if (state.chats[msg.match_id]) updateChat(msg.match_id, { online: !!msg.online }); break;
      case 'partner_premium': if (state.chats[msg.match_id]) updateChat(msg.match_id, { premium: !!msg.premium }); break;
      case 'ended':
        if (!isOpen(msg.match_id)) { endedInBackground(msg); return; }
        onEnded(msg.by, msg.match_id);
        break;
      case 'blocked':
        toast(S(msg.created ? 'partner_blocked' : 'already_blocked'), 'success');
        if (isOpen(msg.match_id)) onEnded('you', msg.match_id);
        else dropChat(msg.match_id);
        break;
      case 'reported': {
        const key = { created: 'report_sent', duplicate: 'report_duplicate' }[msg.status] || 'report_invalid';
        toast(S(key), msg.status === 'created' ? 'success' : 'error');
        if (msg.status !== 'invalid' && msg.match_id) {
          if (isOpen(msg.match_id)) onEnded('you', msg.match_id); else dropChat(msg.match_id);
        }
        break;
      }
      case 'limit':
        stopSearching();
        if (msg.kind === 'chats') { limitSheet(msg.limit); return; }
        break;
      case 'search_timeout':
        stopSearching();
        toast(S('search_timeout', { minutes: state.searchMinutes }));
        haptic('warning');
        break;
      case 'banned': boot(); break;
      case 'deleted': break;
      case 'error': onError(msg); break;
      default: break;
    }
    K.hooks.ws.forEach((fn) => { try { fn(msg); } catch (e) { console.error(e); } });
  }

  function onReady(msg) {
    state.wsReady = true;
    state.retry = 0;
    $('conn-banner').classList.remove('is-on');
    setOnline(msg.online);
    if (typeof msg.chat_limit === 'number') state.chatLimit = msg.chat_limit;
    const live = new Set();
    (msg.chats || []).forEach((entry) => { upsertChat(entry); live.add(entry.match_id); });
    state.searching = msg.state === 'searching';
    if (!state.searching && state.chat === 'searching') setChat('idle');
    // Messages that came while the app was closed (routed to their chats).
    (msg.pending || []).forEach((p) => handle(p));
    // v9: the newest stored message of each chat (a new phone, or messages the buffer lost).
    (msg.chats || []).forEach((entry) => {
      const c = state.chats[entry.match_id];
      const last = entry.last;
      if (!c || !last || isOpen(c.id) || (c.lastTs && last.ts <= c.lastTs + 500)) return;
      c.last = (last.mine ? S('app_you') + ': ' : '') + previewOf(last);
      c.lastTs = last.ts;
      if (!last.mine) c.unread = Math.max(c.unread || 0, 1);
    });
    if (state.chat === 'chat' && state.matchId && state.restored) syncHistory(state.matchId);
    // Chats that ended while we were away.
    Object.keys(state.chats).map(Number).forEach((id) => {
      if (live.has(id)) return;
      if (isOpen(id)) onEnded('left', id); else dropChat(id);
    });
    if (!state.restored) {
      // Reopen the chat that was open before the app was reloaded.
      state.restored = true;
      const last = Number(session.get('kiut.open'));
      if (last && state.chats[last] && state.chat !== 'chat') openChat(last, { quiet: true });
    }
    pruneStorage();
    saveMeta();
    renderChatList();
    renderSearchStrip();
    updateBadge();
    const queued = state.queued.splice(0);
    queued.forEach(send);
  }

  function onError(msg) {
    const map = {
      throttled: 'throttled', links_blocked: 'links_blocked', too_long: 'app_message_too_long',
      image_too_large: 'app_image_too_large', image_failed: 'app_image_failed', report_invalid: 'report_invalid',
      premium_required: 'app_err_premium_required', cannot_unsend: 'app_err_cannot_unsend', cannot_edit: 'app_err_cannot_edit',
      friends_limit: 'app_err_friends_limit', not_found: 'app_err_not_found',
      voice_too_long: 'app_err_voice_too_long', voice_failed: 'app_err_voice_failed', not_in_chat: 'app_err_not_in_chat',
      sticker_locked: 'app_err_sticker_locked', stake_invalid: 'app_err_stake_invalid', not_enough_points: 'app_err_not_enough_points',
    };
    if (msg.code === 'auth' || msg.code === 'not_registered' || msg.code === 'banned') { boot(); return; }
    if (msg.client_id) {
      const failed = state.messages.find((x) => x.clientId === msg.client_id);
      // Refused by the server (links, too long ...): sending it again would not help.
      if (failed && msg.code !== 'throttled' && msg.code !== 'not_in_chat') { failed.retry = null; failed.noRetry = true; }
      markFailed(msg.client_id);
    }
    if (msg.code === 'edit_window') {
      confirmSheet(S('app_edit'), S('app_err_edit_window'), S('app_premium_get'), false, () => K.me && K.me.openPremium());
      return;
    }
    if (map[msg.code]) { toast(S(map[msg.code]), 'error'); haptic('error'); }
  }

  /* -------------------------------------------------------- chat list */

  function chatName(c) {
    if (!c) return S('app_partner');
    if (c.nick) return c.nick;
    const card = c.partner;
    if (!card) return S('app_partner');
    if (card.staff) return '🛡 ' + S('app_staff_name');
    if (card.incognito) return S('app_incognito_user');
    return card.nickname || S('app_anonymous');
  }

  function previewOf(msg) {
    if (msg.type === 'admin_note') return '🛡 ' + (msg.text || '');
    if (msg.type === 'game' || msg.type === 'icebreaker') return '🎲 ' + S('app_game_event');
    if (msg.kind === 'image') return '📷 ' + (msg.text || S('app_photo'));
    if (msg.kind === 'voice') return '🎤 ' + S('app_voice') + (msg.duration ? ' ' + fmtClock(msg.duration) : '');
    if (msg.kind === 'sticker') return (K.stickerEmoji ? K.stickerEmoji(msg.text) : '🙂') + ' ' + S('app_sticker');
    if (msg.spoiler) return '••••••';
    return msg.text || '';
  }

  function upsertChat(entry) {
    const id = entry.match_id;
    let c = state.chats[id];
    if (!c) {
      const m = state.meta[id] || {};
      c = state.chats[id] = {
        // lastTs 0 when this phone knows nothing yet: the server's last message (v9) fills it in.
        id, unread: m.unread || 0, last: m.last || '', lastTs: m.lastTs || 0, incoming: !!m.incoming,
        backlog: readJSON(queueKey(id), []),
      };
    }
    c.partner = entry.partner || c.partner || null;
    c.nick = entry.nickname || null;
    c.online = !!entry.partner_online;
    c.premium = !!entry.partner_premium;
    c.staff = entry.staff_chat || null;  // v17: "them" = the administration writes to me, "me" = I write as staff
    if (entry.streak) c.streak = entry.streak;  // v8 🔥 { n, best, today, risk }
    if (isOpen(id)) syncPartner(c);
    return c;
  }

  /* v8 streaks: both people write every day -> the flame grows. */
  function streakChip(s, extra) {
    const chip = el('span', 'streak-chip' + (s.risk ? ' is-risk' : '') + (s.today ? ' is-done' : '') + (extra || ''));
    chip.textContent = '🔥' + s.n + (s.risk ? ' ⏳' : '');
    return chip;
  }

  function paintStreak() {
    const chip = $('partner-streak');
    if (!chip) return;
    const c = state.chats[state.matchId];
    const s = c && c.streak;
    if (!s || !s.n) { chip.hidden = true; return; }
    chip.hidden = false;
    chip.className = 'streak-chip streak-chip--head' + (s.risk ? ' is-risk' : '') + (s.today ? ' is-done' : '');
    chip.textContent = '🔥 ' + s.n + (s.risk ? ' ⏳' : '');
  }

  function streakSheet() {
    const c = state.chats[state.matchId];
    const s = (c && c.streak) || { n: 0, best: 0 };
    openSheet(S('app_streak_title', { n: s.n }), (body) => {
      body.appendChild(el('p', 'sheet-sub', S(s.risk ? 'app_streak_sheet_risk' : 'app_streak_sheet', { n: s.n, best: s.best || s.n })));
      body.appendChild(el('small', 'fine', S('app_streak_rules')));
    });
  }

  function onStreak(msg) {
    const c = state.chats[msg.match_id];
    if (!c) return;
    c.streak = { n: msg.n, best: msg.best, today: !!msg.today, risk: !!msg.risk };
    renderChatList();
    if (isOpen(msg.match_id)) paintStreak();
    if (msg.reward) {
      if (state.user) state.user.points = (state.user.points || 0) + msg.reward;
      toast(S('app_streak_reward', { n: msg.n, points: msg.reward }), 'success');
      haptic('success');
    } else if (msg.celebrate || msg.n === 1 || isOpen(msg.match_id)) {
      toast(S(msg.n === 1 ? 'app_streak_started' : 'app_streak_grew', { n: msg.n, name: chatName(c) }), 'success');
      haptic('light');
    }
  }

  function syncPartner(c) {
    state.partner = c.partner;
    state.partnerNick = c.nick;
    state.partnerOnline = c.online;
    state.partnerPremium = c.premium;
    updatePartnerStatus();
  }

  function updateChat(id, patch) {
    const c = state.chats[id];
    if (!c) return;
    Object.assign(c, patch);
    if (isOpen(id)) syncPartner(c);
    renderChatList();
  }

  function touchChat(id, text, ts) {
    const c = state.chats[id];
    if (!c) return;
    c.last = text;
    c.lastTs = ts || Date.now();
    saveMeta();
    renderChatList();
  }

  function dropChat(id, keepExtras) {
    const c = state.chats[id];
    if (!c) return;
    delete state.chats[id];
    store.del(msgKey(id));
    store.del(queueKey(id));
    // pin / draft / timer of luxe.js (the ended screen still reads the timer of the open chat)
    if (!keepExtras) ['pin', 'draft', 'start'].forEach((k) => store.del('kiut.' + k + '.' + id));
    saveMeta();
    renderChatList();
    updateBadge();
  }

  function background(msg) {
    const c = state.chats[msg.match_id];
    if (!c) return;
    if (msg.type === 'typing') {
      c.typingUntil = Date.now() + 3500;
      renderChatList();
      setTimeout(renderChatList, 3600);
      return;
    }
    if (msg.type === 'burst') return;  // a visual effect only makes sense live
    c.backlog.push(msg);
    if (c.backlog.length > BACKLOG_MAX) c.backlog.splice(0, c.backlog.length - BACKLOG_MAX);
    saveBacklog(c);
    if (msg.type === 'message' || msg.type === 'game' || msg.type === 'icebreaker' || msg.type === 'admin_note') {
      if (msg.type !== 'message' && msg.by === 'you') return;
      c.unread += 1;
      c.typingUntil = 0;
      touchChat(c.id, previewOf(msg), msg.ts);
      updateBadge();
      if (!state.replaying) {
        haptic('light');
        if (state.tab === 'chat' && state.chat !== 'idle') toast(S('app_new_message_from', { name: chatName(c) }));
      }
    }
  }

  function endedInBackground(msg) {
    const c = state.chats[msg.match_id];
    if (!c) return;
    if (msg.by === 'admin') toast(S('app_ended_by_admin'));
    else if (msg.by !== 'you') toast(S(msg.by === 'idle' ? 'app_chat_idle_ended' : 'app_chat_ended_with', { name: chatName(c) }));
    dropChat(msg.match_id);
  }

  function sortedChats() {
    return Object.values(state.chats).sort((a, b) => (b.lastTs || 0) - (a.lastTs || 0));
  }

  function updateBadge() {
    const total = Object.values(state.chats).reduce((n, c) => n + (c.unread || 0) + (c.incoming ? 1 : 0), 0)
      + (K.groupUnread ? K.groupUnread() : 0);  // v10.5 group chats
    const badge = $('chat-badge');
    badge.classList.toggle('is-on', total > 0 && !(state.tab === 'chat' && state.chat === 'idle'));
    badge.textContent = total > 0 ? (total > 99 ? '99+' : String(total)) : '';
    const head = $('chat-list-count');
    if (head) head.textContent = Object.keys(state.chats).length + '/' + (state.chatLimit >= 10000 ? '∞' : state.chatLimit);
  }

  function renderChatList() {
    const box = $('chat-list');
    if (!box) return;
    const chats = sortedChats();
    $('chat-list-wrap').hidden = !chats.length;
    // The search card said "No active chat" even with chats in the list.
    const meta = document.querySelector('.search-card__meta');
    if (meta) {
      const set = (node, key) => { node.dataset.i18n = key; node.textContent = S(key); };  // data-i18n: survives a language switch
      set(meta.querySelector('b'), chats.length ? 'app_more_chat_title' : 'app_no_chat_title');
      set(meta.querySelector('small'), chats.length ? 'app_more_chat_sub' : 'app_no_chat_sub');
    }
    box.textContent = '';
    const picking = !!state.pickChats;
    if (picking) [...state.pickChats].forEach((id) => { if (!state.chats[id]) state.pickChats.delete(id); });
    paintChatPickBar(chats.length);
    chats.forEach((c) => {
      const picked = picking && state.pickChats.has(c.id);
      const row = el('button', 'chat-row' + (c.unread || c.incoming ? ' is-unread' : '') + (picking ? ' is-picking' : '') + (picked ? ' is-picked' : ''));
      row.type = 'button';
      if (picking) {
        const check = el('span', 'pick-check');
        check.appendChild(icon('check'));
        row.appendChild(check);
      }
      const card = Object.assign({}, c.partner || {}, { presence: c.online ? 'online' : 'offline' });
      let av;
      if (c.nick) { av = el('span', 'p-avatar p-avatar--md p-avatar--heart'); av.appendChild(icon('heart-fill')); }
      else av = K.social ? K.social.avatar(c.partner ? card : null, 'md') : el('span', 'p-avatar p-avatar--md');
      if (c.online) av.appendChild(el('i', 'chat-row__online'));
      const meta = el('span', 'chat-row__meta');
      const top = el('span', 'chat-row__top');
      const name = el('b', 'chat-row__name' + (c.premium ? ' is-premium' : ''), chatName(c));
      top.appendChild(name);
      if (c.streak && c.streak.n) top.appendChild(streakChip(c.streak));
      top.appendChild(el('small', 'chat-row__time', fmtTime(c.lastTs || Date.now())));
      const bottom = el('span', 'chat-row__bottom');
      const typing = c.typingUntil && c.typingUntil > Date.now();
      const text = typing ? S('app_status_typing') + '…' : (c.last || S(c.incoming ? 'app_chat_incoming' : 'app_chat_new'));
      bottom.appendChild(el('span', 'chat-row__last' + (typing ? ' is-typing' : ''), text));
      if (c.unread) bottom.appendChild(el('i', 'chat-row__badge', c.unread > 99 ? '99+' : String(c.unread)));
      else if (c.incoming) bottom.appendChild(el('i', 'chat-row__badge chat-row__badge--new', S('app_new')));
      meta.append(top, bottom);
      row.append(av, meta);
      let held = false;
      onLongPress(row, () => { held = true; startChatPick(c.id); });
      row.addEventListener('click', () => {
        if (held) { held = false; return; }  // the long press already started picking
        haptic('select');
        if (state.pickChats) { togglePickedChat(c.id); return; }
        openChat(c.id);
      });
      box.appendChild(row);
    });
    updateBadge();
    K.hooks.chats.forEach((fn) => fn(chats));
  }

  /* v10.5: pick several chats in the list (long press or "Select") and delete them at once. */
  function onLongPress(node, fn) {
    let timer = null;
    let x = 0;
    let y = 0;
    const cancel = () => { if (timer) { clearTimeout(timer); timer = null; } };
    node.addEventListener('pointerdown', (e) => {
      if (e.button && e.button !== 0) return;
      x = e.clientX; y = e.clientY;
      cancel();
      timer = setTimeout(() => { timer = null; haptic('medium'); fn(); }, 480);
    });
    node.addEventListener('pointermove', (e) => { if (Math.abs(e.clientX - x) + Math.abs(e.clientY - y) > 10) cancel(); });
    node.addEventListener('pointerup', cancel);
    node.addEventListener('pointerleave', cancel);
    node.addEventListener('pointercancel', cancel);
    node.addEventListener('contextmenu', (e) => { e.preventDefault(); cancel(); fn(); });
  }

  function startChatPick(firstId) {
    state.pickChats = new Set(firstId != null ? [firstId] : []);
    renderChatList();
  }

  function stopChatPick() {
    if (!state.pickChats) return;
    state.pickChats = null;
    renderChatList();
  }

  function togglePickedChat(id) {
    if (!state.pickChats) return;
    if (state.pickChats.has(id)) state.pickChats.delete(id); else state.pickChats.add(id);
    haptic('select');
    renderChatList();
  }

  function paintChatPickBar(total) {
    const wrap = $('chat-list-wrap');
    if (!wrap) return;
    const head = wrap.querySelector('.rail-head');
    let edit = $('chat-list-edit');
    if (!edit && head) {
      edit = el('button', 'link-btn chat-list-edit');
      edit.type = 'button';
      edit.id = 'chat-list-edit';
      edit.addEventListener('click', () => { haptic('select'); startChatPick(null); });
      head.appendChild(edit);
    }
    if (edit) edit.textContent = S('app_select');
    let bar = $('chat-pick-bar');
    if (!state.pickChats) {
      if (bar) bar.hidden = true;
      if (head) head.hidden = false;
      return;
    }
    if (!bar) {
      bar = el('div', 'pick-bar');
      bar.id = 'chat-pick-bar';
      const cancel = el('button', 'icon-btn icon-btn--sm');
      cancel.type = 'button';
      cancel.setAttribute('aria-label', 'Cancel');
      cancel.appendChild(icon('close'));
      cancel.addEventListener('click', () => { haptic('light'); stopChatPick(); });
      const count = el('b', 'pick-bar__count');
      const all = el('button', 'link-btn pick-bar__all');
      all.type = 'button';
      all.addEventListener('click', () => {
        const ids = Object.keys(state.chats).map(Number);
        state.pickChats = state.pickChats && state.pickChats.size === ids.length ? new Set() : new Set(ids);
        haptic('select');
        renderChatList();
      });
      const del = el('button', 'pick-bar__delete');
      del.type = 'button';
      del.append(icon('trash'), el('span'));
      del.addEventListener('click', deletePickedChats);
      bar.append(cancel, count, all, del);
      wrap.insertBefore(bar, wrap.firstChild);
    }
    const n = state.pickChats.size;
    bar.hidden = false;
    if (head) head.hidden = true;
    bar.querySelector('.pick-bar__count').textContent = S('app_picked_n', { n });
    bar.querySelector('.pick-bar__all').textContent = S(n && n === total ? 'app_pick_none' : 'app_pick_all');
    const del = bar.querySelector('.pick-bar__delete');
    del.disabled = !n;
    del.querySelector('span').textContent = S('app_delete');
  }

  function deletePickedChats() {
    const ids = [...(state.pickChats || [])].filter((id) => state.chats[id]);
    if (!ids.length) return;
    confirmSheet(S('app_chats_delete_title', { n: ids.length }), S('app_chats_delete_confirm'), S('app_delete'), true, () => {
      sendOrQueue({ type: 'stop_many', match_ids: ids });
      ids.forEach((id) => {
        if (isOpen(id)) leaveRoom();
        dropChat(id);
      });
      state.pickChats = null;
      renderChatList();
      haptic('success');
      toast(S('app_chats_deleted', { n: ids.length }), 'success');
    });
  }

  function renderSearchStrip() {
    const strip = $('search-strip');
    if (strip) strip.hidden = !(state.searching && state.chat !== 'searching');
  }

  function limitSheet(limit) {
    const n = limit || state.chatLimit;
    haptic('error');
    if (state.user && state.user.premium) {
      // v17: a higher tier opens more chats (VIP: no limit)
      if (K.shop && !/^vip/.test(state.user.tier || '')) {
        confirmSheet(S('app_limit_title'), S('app_limit_chats_premium', { n }) + '\n\n' + S('app_shop_more_chats'),
          S('app_shop_upgrade'), false, () => K.shop.open('tiers'));
        return;
      }
      openSheet(S('app_limit_title'), (body) => body.appendChild(el('p', 'sheet-sub', S('app_limit_chats_premium', { n }))));
      return;
    }
    confirmSheet(S('app_limit_title'), S('app_limit_chats', { n, premium: state.config.premium_chats || 20 }),
      S('app_premium_get'), false, () => K.me && K.me.openPremium());
  }

  /* ------------------------------------------------------- chat state */

  function setChat(name) {
    state.chat = name;
    const ids = { idle: 'chat-idle', searching: 'chat-searching', chat: 'chat-room', ended: 'chat-ended' };
    document.querySelectorAll('.chat-state').forEach((s) => s.classList.toggle('is-active', s.id === ids[name]));
    clearInterval(state.searchTimer);
    if (name === 'searching') {
      if (!state.searchStart) state.searchStart = Date.now();
      const tick = () => {
        const s = Math.floor((Date.now() - state.searchStart) / 1000);
        $('search-timer').textContent = String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0');
      };
      tick();
      state.searchTimer = setInterval(tick, 1000);
    }
    renderSearchStrip();
    updateBadge();
    syncChrome();
  }

  function stopSearching() {
    state.searching = false;
    state.searchStart = 0;
    if (state.chat === 'searching') setChat('idle');
    renderSearchStrip();
  }

  // Leave the open chat (it stays in the list and keeps going).
  function leaveRoom() {
    if (rec.active) stopRecording(false);
    if (state.chat === 'chat' && state.matchId) {
      persist();
      flushPersist();
      const id = state.matchId;
      K.hooks.leave.forEach((fn) => { try { fn(id); } catch (e) { console.error(e); } });
    }
    state.matchId = null;
    session.set('kiut.open', null);
    const input = $('input');
    input.value = '';
    autoGrow();
  }

  function toLobby() {
    leaveRoom();
    setChat('idle');
    renderChatList();
    if (K.tabs.chat) K.tabs.chat(false);
  }

  function startSearch() {
    haptic('medium');
    if (Object.keys(state.chats).length >= state.chatLimit) { setTab('chat'); toLobby(); limitSheet(); return; }
    leaveRoom();
    setTab('chat');
    state.searching = true;
    state.searchStart = Date.now();
    setChat('searching');
    const filters = K.searchFilters ? K.searchFilters() : null;
    sendOrQueue(filters ? { type: 'search', filters } : { type: 'search' });
  }

  // v10: saving a chat (JSON of up to 300 messages into localStorage) ran on every message,
  // read tick and game move - a visible stall on slower Android phones. It is batched now;
  // leaving the chat, hiding or closing the app still save at once (flushPersist).
  let persistTimer = null;
  let persistJob = null;

  function persist() {
    if (!state.matchId || !state.chats[state.matchId]) return;
    persistJob = { id: state.matchId, list: state.messages };
    if (!persistTimer) persistTimer = setTimeout(flushPersist, 700);
  }

  function flushPersist() {
    clearTimeout(persistTimer);
    persistTimer = null;
    const job = persistJob;
    persistJob = null;
    if (job && state.chats[job.id]) writeList(msgKey(job.id), slimMessages(job.list));
  }

  function dropPendingPersist() {
    clearTimeout(persistTimer);
    persistTimer = null;
    persistJob = null;
  }

  function resetMessages() {
    state.messages = [];
    state.lastIncomingId = 0;
    state.readSent = 0;
    const box = $('messages');
    box.textContent = '';
    const typing = el('div', 'typing');
    typing.id = 'typing';
    typing.append(el('i'), el('i'), el('i'));
    box.appendChild(typing);
  }

  function openChat(id, opts) {
    const c = state.chats[id];
    if (!c) return;
    if (isOpen(id)) { if (state.tab !== 'chat') setTab('chat'); return; }
    leaveRoom();
    state.matchId = id;
    state.lastMatchId = id;
    syncPartner(c);
    resetMessages();
    const saved = readJSON(msgKey(id), []);
    saved.forEach((m) => addMessage(m, false));
    const fresh = !saved.length;
    if (fresh) {
      addSystem(S(c.incoming ? 'app_chat_incoming_started' : 'app_chat_started'));
      const cfg = state.config || {};
      addSystem(S('app_history_note', { free: cfg.history_hours || 24, premium_days: Math.round((cfg.history_hours_premium || 120) / 24) }));
    }
    c.incoming = false;
    setChat('chat');
    if (state.tab !== 'chat') setTab('chat');
    K.hooks.open.forEach((fn) => { try { fn(c, fresh); } catch (e) { console.error(e); } });
    // Replay what came while the chat was closed (messages, edits, reactions ...).
    const backlog = c.backlog.splice(0);
    store.del(queueKey(id));
    state.replaying = true;
    try { backlog.forEach((msg) => handle(msg)); } finally { state.replaying = false; }
    c.unread = 0;
    saveMeta();
    persist();
    renderChatList();
    session.set('kiut.open', String(id));
    if (!(opts && opts.quiet)) haptic('light');
    scrollToBottom(true);
    sendRead();
    syncHistory(id);  // v9: the server copy (other phone, cleared storage, missed messages)
  }

  /* ---------------------------------------------- v9: server chat history */

  async function syncHistory(id) {
    let data;
    try { data = await api('/api/chats/' + id + '/messages'); } catch (_) { return; }
    if (!isOpen(id) || !data || !Array.isArray(data.items)) return;
    mergeHistory(data.items);
  }

  function fromServer(s) {
    return {
      dir: s.dir, kind: s.kind, text: s.text || '', image: s.image || null, audio: s.audio || null,
      duration: s.duration || 0, ts: s.ts, id: s.id, reply: s.reply || null, spoiler: !!s.spoiler,
      edited: !!s.edited, reactions: s.reactions || undefined, status: s.dir === 'out' ? 'sent' : undefined,
    };
  }

  function mergeHistory(items) {
    const since = Date.now() - historyWindowMs();
    const server = new Map(items.map((s) => [s.id, s]));
    const minId = items.length ? items[0].id : Infinity;
    const local = new Set();
    let changed = false;
    const list = [];
    state.messages.forEach((m) => {
      if (m.ts && m.ts < since && m.status !== 'failed') { changed = true; return; }  // older than the window
      const s = m.id != null ? server.get(m.id) : null;
      if (!s) {
        // A stored message the server no longer has (taken back / expired): gone here too.
        if (m.id != null && m.kind !== 'event' && !m.once && m.id >= minId) { changed = true; return; }
        list.push(m);
        return;
      }
      local.add(m.id);
      const patch = {};
      if ((s.text || '') !== (m.text || '')) patch.text = s.text || '';
      if (!!s.edited !== !!m.edited) patch.edited = !!s.edited;
      if (JSON.stringify(s.reactions || null) !== JSON.stringify(m.reactions || null)) patch.reactions = s.reactions || undefined;
      if (s.image && (!m.image || m.expired)) { patch.image = s.image; patch.expired = false; }
      if (s.audio && (!m.audio || m.expired)) { patch.audio = s.audio; patch.expired = false; }
      if (Object.keys(patch).length) { Object.assign(m, patch); changed = true; }
      list.push(m);
    });
    items.forEach((s) => {
      if (local.has(s.id)) return;
      list.push(fromServer(s));
      changed = true;
    });
    if (!changed) return;
    list.sort((a, b) => (a.ts || 0) - (b.ts || 0));
    const keepScroll = !nearBottom();
    const box = $('messages');
    const top = box.scrollTop;
    resetMessages();
    list.forEach((m) => { delete m.el; addMessage(m, false); });
    list.forEach((m) => { if (m.dir === 'in' && m.id != null) state.lastIncomingId = Math.max(state.lastIncomingId, m.id); });
    persist();
    if (keepScroll) box.scrollTop = top; else scrollToBottom(true);
    const last = list[list.length - 1];
    if (last) touchChat(state.matchId, (last.dir === 'out' ? S('app_you') + ': ' : '') + previewOf(last), last.ts);
    sendRead();
  }

  function onMatched(msg) {
    const c = upsertChat(msg);
    if (msg.open) { state.searching = false; state.searchStart = 0; }
    // Never pull someone out of another chat they are reading right now.
    const readingOther = state.tab === 'chat' && state.chat === 'chat' && !isOpen(msg.match_id);
    if (msg.open && !readingOther && !isOpen(msg.match_id)) {
      haptic('success');
      c.lastTs = Date.now();
      openChat(msg.match_id, { quiet: true });
    } else if (msg.open && isOpen(msg.match_id)) {
      // already open (a dating chat that existed)
    } else {
      c.lastTs = Date.now();
      if (msg.open) toast(S('app_partner_found_bg', { name: chatName(c) }), 'success');
      else { c.incoming = true; toast(S('app_chat_incoming_toast', { name: chatName(c) }), 'success'); }
      haptic('success');
      saveMeta();
    }
    renderSearchStrip();
    renderChatList();
  }

  function onEnded(by, matchId) {
    if (matchId) state.lastMatchId = matchId;
    if (rec.active) stopRecording(false);
    const key = { you: 'app_ended_by_you', left: 'app_ended_partner_left', idle: 'app_ended_idle', admin: 'app_ended_by_admin' }[by] || 'app_ended_by_partner';
    $('ended-text').textContent = S(key);
    const id = state.matchId;
    state.matchId = null;
    session.set('kiut.open', null);
    if (id) dropChat(id, true);
    setChat('ended');
    if (by !== 'you') haptic('warning');
    K.hooks.ended.forEach((fn) => fn(by, state.lastMatchId, state.partner));
  }

  function updatePartnerStatus(typing) {
    const status = $('partner-status');
    const dot = $('partner-dot');
    if (!status) return;
    const card = state.partner;
    $('partner-name').textContent = state.partnerNick || (card && !card.incognito && card.nickname) || S('app_partner');
    $('partner-name').classList.toggle('is-premium', !!state.partnerPremium);
    $('partner-avatar').classList.toggle('avatar--heart', !!state.partnerNick);
    K.hooks.partner.forEach((fn) => fn(card));
    status.classList.remove('is-online', 'is-typing');
    if (typing) { status.textContent = S('app_status_typing') + '…'; status.classList.add('is-typing'); }
    else if (state.partnerOnline) { status.textContent = S('app_status_online'); status.classList.add('is-online'); }
    else { status.textContent = S('app_status_offline_bot'); }
    dot.classList.toggle('is-online', state.partnerOnline);
    paintStreak();
  }

  function onTyping() {
    const t = $('typing');
    if (!t) return;
    t.classList.add('is-on');
    updatePartnerStatus(true);
    scrollToBottom(false);
    clearTimeout(state.typingTimer);
    state.typingTimer = setTimeout(() => { t.classList.remove('is-on'); updatePartnerStatus(false); }, 3200);
  }

  /* --------------------------------------------------------- messages */

  function nearBottom() {
    const box = $('messages');
    return box.scrollHeight - box.scrollTop - box.clientHeight < 140;
  }

  function scrollToBottom(force) {
    const box = $('messages');
    if (force || nearBottom()) requestAnimationFrame(() => { box.scrollTop = box.scrollHeight; });
  }

  function addSystem(text) {
    const box = $('messages');
    box.insertBefore(el('div', 'sys', text), $('typing'));
    scrollToBottom(true);
  }

  function statusIcon(meta, status) {
    if (!meta) return;
    meta.querySelectorAll('svg').forEach((s) => s.remove());
    meta.classList.toggle('is-read', status === 'read');
    if (status === 'sending') meta.appendChild(icon('clock'));
    else if (status === 'sent') meta.appendChild(icon('check'));
    else if (status === 'read') meta.appendChild(icon('check2'));
  }

  /* voice player: one plays at a time */
  let playing = null;

  function voiceBubble(m, bubble, meta) {
    bubble.classList.add('bubble--voice');
    const btn = el('button', 'voice__play');
    btn.type = 'button';
    btn.appendChild(icon('play'));
    const track = el('span', 'voice__track');
    const bars = el('span', 'voice__bars');
    // A fixed pseudo-waveform from the message id: same shape on both phones.
    let seed = Number(m.id || m.ts || 7) % 9973;
    for (let i = 0; i < 28; i += 1) {
      seed = (seed * 37 + 11) % 9973;
      const b = el('i');
      b.style.height = (22 + (seed % 70)) + '%';
      bars.appendChild(b);
    }
    const fill = el('span', 'voice__fill');
    track.append(bars, fill);
    const time = el('small', 'voice__time', fmtClock(m.duration || 0));
    bubble.append(btn, track, time, meta);
    if (!m.audio) {
      bubble.classList.add('is-expired');
      btn.disabled = true;
      time.textContent = S('app_voice_expired');
      return;
    }
    let audio = null;
    const setIcon = (name) => { btn.textContent = ''; btn.appendChild(icon(name)); };
    const stop = () => { setIcon('play'); bubble.classList.remove('is-playing'); };
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      if (!audio) {
        audio = new Audio(m.audio);
        audio.preload = 'auto';
        audio.addEventListener('timeupdate', () => {
          const d = audio.duration && isFinite(audio.duration) ? audio.duration : (m.duration || 1);
          fill.style.width = Math.min(100, 100 * audio.currentTime / d) + '%';
          time.textContent = fmtClock(audio.currentTime);
        });
        audio.addEventListener('ended', () => { stop(); fill.style.width = '0%'; time.textContent = fmtClock(m.duration || 0); if (playing === audio) playing = null; });
        audio.addEventListener('pause', stop);
        audio.addEventListener('error', () => { stop(); toast(S('app_voice_play_failed'), 'error'); });
      }
      if (audio.paused) {
        if (playing && playing !== audio) playing.pause();
        playing = audio;
        audio.play().then(() => { setIcon('pause'); bubble.classList.add('is-playing'); }, () => toast(S('app_voice_play_failed'), 'error'));
      } else audio.pause();
      if (m.dir === 'in' && !m.listened) { m.listened = true; bubble.classList.add('is-listened'); }
    });
    track.addEventListener('click', (e) => {
      e.stopPropagation();
      if (!audio || !audio.duration || !isFinite(audio.duration)) return;
      const r = track.getBoundingClientRect();
      audio.currentTime = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * audio.duration;
    });
  }

  function addMessage(m, persistNow = true) {
    const box = $('messages');
    const prev = state.messages[state.messages.length - 1];
    state.messages.push(m);
    const wrap = el('div', 'msg msg--' + m.dir + (!prev || prev.dir !== m.dir ? ' msg--first' : ''));
    if (m.kind === 'event' && K.renderEvent) {
      // Games, icebreakers ...: a centered card both people see.
      wrap.className = 'msg msg--event';
      wrap.appendChild(K.renderEvent(m));
      m.el = wrap;
      box.insertBefore(wrap, $('typing'));
      scrollToBottom(true);
      if (persistNow) persist();
      return;
    }
    const bubble = el('div', 'bubble' + (m.kind === 'image' ? ' bubble--image' : ''));
    const meta = el('span', 'bubble__meta', fmtTime(m.ts || Date.now()));
    if (m.edited) meta.prepend(el('i', 'bubble__edited', S('app_edited') + ' '));
    if (m.reply) {
      const q = el('div', 'bubble__reply');
      q.append(el('b', null, m.reply.mine ? S('app_you') : (state.partnerNick || (state.partner && state.partner.nickname) || S('app_partner'))),
        el('span', null, m.reply.text || S('app_photo')));
      bubble.appendChild(q);
    }

    if (m.kind === 'voice') {
      voiceBubble(m, bubble, meta);
    } else if (m.kind === 'sticker' && K.stickerNode) {
      bubble.classList.add('bubble--sticker');  // v17
      bubble.append(K.stickerNode(m.text), meta);
    } else if (m.kind === 'image' && m.once && !m.image) {
      // View-once photo already opened (or restored after reload): only a placeholder stays.
      bubble.classList.add('bubble--once-gone');
      bubble.append(icon('eye-off'), el('span', null, S('app_once_opened')));
      bubble.appendChild(meta);
    } else if (m.kind === 'image' && m.once && m.dir === 'in') {
      bubble.classList.add('bubble--once');
      bubble.append(icon('eye'), el('span', null, S('app_once_tap')));
      bubble.appendChild(meta);
      bubble.addEventListener('click', () => {
        if (!m.image) return;
        openViewer(m.image);
        m.image = null;  // gone after one look
        bubble.textContent = '';
        bubble.className = 'bubble bubble--once-gone';
        bubble.append(icon('eye-off'), el('span', null, S('app_once_opened')), meta);
        persist();
      });
    } else if (m.kind === 'image' && m.image) {
      const img = el('img');
      img.alt = S('app_photo');
      img.src = m.image;
      img.decoding = 'async';
      img.addEventListener('load', () => scrollToBottom(false));
      bubble.appendChild(img);
      if (m.dir === 'in' && !m.revealed) {
        bubble.classList.add('is-hidden');
        const reveal = el('div', 'reveal');
        reveal.append(icon('image'), el('span', null, S('app_tap_to_reveal')));
        bubble.appendChild(reveal);
      }
      bubble.addEventListener('click', () => {
        if (bubble.classList.contains('is-hidden')) { bubble.classList.remove('is-hidden'); m.revealed = true; haptic('light'); }
        else openViewer(m.image);
      });
      const cap = el('div', 'caption');
      if (m.text) cap.appendChild(document.createTextNode(m.text));
      cap.appendChild(meta);
      bubble.appendChild(cap);
    } else {
      bubble.appendChild(document.createTextNode(m.kind === 'image' ? '📷 ' + (m.text || S('app_photo')) : m.text));
      bubble.appendChild(meta);
    }
    if (m.dir === 'out') statusIcon(meta, m.status);
    if (m.status === 'failed') wrap.classList.add('is-failed');

    wrap.appendChild(bubble);
    m.el = wrap;
    m.meta = meta;
    m.bubble = bubble;
    paintFailed(m);
    if (K.decorateMessage) K.decorateMessage(m);
    box.insertBefore(wrap, $('typing'));
    scrollToBottom(m.dir === 'out');
    if (persistNow) persist();
  }

  function onIncoming(msg) {
    // Already here (history sync and a buffered copy can both bring the same message).
    if (msg.id != null && state.messages.some((m) => m.id === msg.id)) return;
    $('typing') && $('typing').classList.remove('is-on');
    clearTimeout(state.typingTimer);
    updatePartnerStatus(false);
    addMessage({
      dir: 'in', kind: msg.kind, text: msg.text || '', image: msg.image || null, audio: msg.audio || null,
      duration: msg.duration || 0, ts: msg.ts, id: msg.id, reply: msg.reply || null, once: !!msg.once,
      spoiler: !!msg.spoiler, expired: !!msg.expired,
    });
    state.lastIncomingId = Math.max(state.lastIncomingId, msg.id);
    touchChat(msg.match_id || state.matchId, previewOf(msg), msg.ts);
    haptic('light');
    if (state.tab !== 'chat') {
      const c = state.chats[state.matchId];
      if (c) { c.unread += 1; saveMeta(); }
      updateBadge();
    }
    sendRead();
  }

  function onAck(msg) {
    const m = state.messages.find((x) => x.clientId === msg.client_id);
    if (!m) return;
    m.id = msg.id;
    m.status = 'sent';
    clearTimeout(m.failTimer);
    m.retry = null;
    if (msg.audio) m.audio = msg.audio;  // the server's copy (re-encoded) plays everywhere
    if (msg.image && !m.once) {
      // v9: the stored copy - a short URL instead of the big inline photo
      m.image = msg.image;  // the bubble keeps showing the local copy (no flicker)
    }
    if (m.el) m.el.classList.remove('is-failed');
    statusIcon(m.meta, 'sent');
    persist();
  }

  function onRead(id) {
    state.messages.forEach((m) => {
      if (m.dir === 'out' && m.id != null && m.id <= id && m.status !== 'read') {
        m.status = 'read';
        statusIcon(m.meta, 'read');
      }
    });
    persist();
  }

  function markFailed(clientId) {
    const m = state.messages.find((x) => x.clientId === clientId);
    if (!m) return;
    clearTimeout(m.failTimer);
    m.status = 'failed';
    if (m.el) m.el.classList.add('is-failed');
    statusIcon(m.meta, 'failed');
    paintFailed(m);
    persist();
  }

  function sendRead() {
    if (state.tab !== 'chat' || state.chat !== 'chat' || document.visibilityState !== 'visible') return;
    if (state.lastIncomingId > state.readSent && send({ type: 'read', id: state.lastIncomingId })) {
      state.readSent = state.lastIncomingId;
    }
    const c = state.chats[state.matchId];
    if (c && c.unread) { c.unread = 0; saveMeta(); updateBadge(); }
  }

  function sendText() {
    const input = $('input');
    const text = input.value.trim();
    if (!text || state.chat !== 'chat') return;
    if (text.length > 2000) { toast(S('app_message_too_long'), 'error'); return; }
    if (K.composeHook && K.composeHook(text)) { input.value = ''; autoGrow(); return; }  // e.g. editing a message
    const clientId = uid();
    const reply = K.takeReply ? K.takeReply() : null;
    const opts = K.takeSendOptions ? K.takeSendOptions() : {};  // e.g. { spoiler: true }
    const m = { dir: 'out', kind: 'text', text, ts: Date.now(), status: 'sending', clientId, reply: reply ? { id: reply.id, text: reply.text, mine: reply.mine } : null, spoiler: !!opts.spoiler };
    addMessage(m);
    touchChat(state.matchId, S('app_you') + ': ' + (opts.spoiler ? '••••••' : text), m.ts);
    input.value = '';
    autoGrow();
    haptic('light');
    const payload = { type: 'message', kind: 'text', text, client_id: clientId, match_id: state.matchId };
    if (reply) payload.reply = { id: reply.id, text: reply.text };
    if (opts.spoiler) payload.spoiler = true;
    K.hooks.sent.forEach((fn) => fn(m));
    deliver(m, payload);
  }

  /* v9: sending survives a short disconnect (queued until the socket is back); a message
     that still got no answer is marked failed and can be sent again with one tap. */
  const SEND_TIMEOUT = 25000;

  function deliver(m, payload) {
    m.retry = payload;
    m.status = 'sending';
    if (m.el) m.el.classList.remove('is-failed');
    statusIcon(m.meta, 'sending');
    paintFailed(m);
    clearTimeout(m.failTimer);
    state.queued = state.queued.filter((p) => p.client_id !== payload.client_id);
    if (!send(payload)) { state.queued.push(payload); connect(); }
    m.failTimer = setTimeout(() => { if (m.status === 'sending') markFailed(m.clientId); }, SEND_TIMEOUT);
  }

  function retryPayload(m) {
    if (m.noRetry) return null;
    if (m.retry) return m.retry;
    const match = state.matchId;
    if (m.kind === 'text' && m.text) return { type: 'message', kind: 'text', text: m.text, client_id: m.clientId || uid(), match_id: match };
    if (m.kind === 'sticker' && m.text) return { type: 'message', kind: 'sticker', text: m.text, client_id: m.clientId || uid(), match_id: match };
    if (m.kind === 'image' && isInline(m.image)) {
      return { type: 'message', kind: 'image', image: m.image.split(',')[1], client_id: m.clientId || uid(), match_id: match };
    }
    return null;  // e.g. a voice message after a reload: the recording is gone
  }

  function paintFailed(m) {
    if (!m.el) return;
    let btn = m.el.querySelector('.msg-retry');
    if (m.status !== 'failed' || m.dir !== 'out') { if (btn) btn.remove(); return; }
    if (btn) return;
    btn = el('button', 'msg-retry');
    btn.type = 'button';
    btn.appendChild(icon('refresh'));
    btn.setAttribute('aria-label', S('app_msg_retry'));
    btn.addEventListener('click', (e) => { e.stopPropagation(); failedSheet(m); });
    m.el.appendChild(btn);
  }

  function failedSheet(m) {
    openSheet(S('app_msg_failed_title'), (body) => {
      body.appendChild(el('p', 'sheet-sub', S('app_msg_failed_sub')));
      const payload = retryPayload(m);
      if (payload) {
        body.appendChild(actionButton('refresh', S('app_msg_retry'), () => {
          closeSheet();
          m.clientId = payload.client_id;
          deliver(m, payload);
          haptic('light');
        }));
      }
      body.appendChild(actionButton('trash', S('app_msg_delete_local'), () => {
        closeSheet();
        const i = state.messages.indexOf(m);
        if (i >= 0) state.messages.splice(i, 1);
        if (m.el) m.el.remove();
        persist();
      }, 'action--danger'));
    });
  }

  function autoGrow() {
    const input = $('input');
    input.style.height = 'auto';
    // While the chat room is hidden, scrollHeight is 0: keep the natural height (the
    // placeholder was cut in half when a chat opened with a restored empty draft).
    if (input.offsetParent !== null) input.style.height = Math.min(120, input.scrollHeight) + 'px';
    else input.style.height = '';
    const has = !!input.value.trim();
    $('send').disabled = !has;
    $('composer').classList.toggle('has-text', has);
  }

  async function compressImage(file) {
    const url = URL.createObjectURL(file);
    try {
      const img = await new Promise((resolve, reject) => {
        const i = new Image();
        i.onload = () => resolve(i);
        i.onerror = reject;
        i.src = url;
      });
      const scale = Math.min(1, 1280 / Math.max(img.naturalWidth, img.naturalHeight));
      const canvas = document.createElement('canvas');
      canvas.width = Math.round(img.naturalWidth * scale);
      canvas.height = Math.round(img.naturalHeight * scale);
      const ctx = canvas.getContext('2d');
      ctx.fillStyle = '#ffffff';  // transparent PNG / stickers: white, not black, behind them
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      let quality = 0.85;
      let blob = null;
      while (quality > 0.35) {
        blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', quality));
        if (blob && blob.size <= MAX_IMAGE) break;
        quality -= 0.15;
      }
      if (!blob || blob.size > MAX_IMAGE) throw new Error('too_large');
      return blob;
    } finally { URL.revokeObjectURL(url); }
  }

  function blobToBase64(blob) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result).split(',')[1]);
      reader.onerror = reject;
      reader.readAsDataURL(blob);
    });
  }

  const MAX_BATCH = 10;  // v9: photos sent at once

  // `target`: the chat the photo was picked in (the person may open another chat meanwhile).
  async function sendImage(file, once, target) {
    target = target || state.matchId;
    if (!file || !target || !state.chats[target]) return;
    let b64;
    try { b64 = await blobToBase64(await compressImage(file)); }
    catch (err) { toast(S(err.message === 'too_large' ? 'app_image_too_large' : 'app_image_failed'), 'error'); return; }
    if (!state.chats[target]) return;  // the chat ended while the photo was being prepared
    const clientId = uid();
    const dataUrl = 'data:image/jpeg;base64,' + b64;
    const payload = { type: 'message', kind: 'image', image: b64, client_id: clientId, match_id: target };
    if (once) payload.once = true;
    touchChat(target, S('app_you') + ': 📷 ' + S('app_photo'));
    haptic('light');
    if (isOpen(target)) {
      const m = { dir: 'out', kind: 'image', text: once ? S('app_once_sent') : '', image: once ? null : dataUrl, once: !!once, ts: Date.now(), status: 'sending', clientId };
      addMessage(m);
      deliver(m, payload);
    } else if (!send(payload)) {
      state.queued.push(payload);  // shows up in that chat from the server history
      connect();
    }
  }

  async function sendImages(files, once) {
    const target = state.matchId;
    const list = Array.from(files || []).filter(Boolean);
    if (!list.length || !target) return;
    const batch = list.slice(0, once ? 1 : MAX_BATCH);
    if (list.length > batch.length && !once) toast(S('app_photos_max', { n: MAX_BATCH }));
    for (const file of batch) {
      // one after another: keeps the order and the memory use of big photos low
      await sendImage(file, once, target);  // eslint-disable-line no-await-in-loop
    }
  }

  let nextImageOnce = false;
  function pickImage(once) {
    nextImageOnce = !!once;
    const input = $('file-input');
    input.multiple = !once;  // view-once: one photo
    input.click();
  }

  function openViewer(src) {
    $('viewer-img').src = src;
    $('viewer').classList.add('is-on');
    if (tg) try { tg.BackButton.show(); } catch (_) { /* ignore */ }
  }
  function closeViewer() { $('viewer').classList.remove('is-on'); $('viewer-img').removeAttribute('src'); syncChrome(); }

  /* ---------------------------------------------------- voice recorder */

  const rec = { active: false, mr: null, stream: null, chunks: [], start: 0, timer: null, send: false, matchId: null };

  function voiceLimit() {
    const c = state.config || {};
    return (state.user && state.user.premium ? c.premium_voice_seconds : c.free_voice_seconds) || 60;
  }

  function pickMime() {
    if (!window.MediaRecorder || !MediaRecorder.isTypeSupported) return '';
    return ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/mp4', 'audio/webm', 'audio/aac']
      .find((t) => { try { return MediaRecorder.isTypeSupported(t); } catch (_) { return false; } }) || '';
  }

  // v10.5: the microphone is asked for once. Between voice messages the stream stays open but
  // switched off (track.enabled = false: nothing is recorded or sent), so the phone does not ask
  // again for every message. It is closed after MIC_KEEP_MS without recording and when the app closes.
  const MIC_KEEP_MS = 10 * 60 * 1000;
  const mic = { stream: null, timer: null };

  function micLive() {
    return !!mic.stream && mic.stream.getAudioTracks().some((t) => t.readyState === 'live' && !t.muted);
  }

  async function getMic() {
    clearTimeout(mic.timer);
    if (!micLive()) {
      closeMic();
      // v17: clearer voice - mono 48 kHz, gain control, a higher bitrate below
      mic.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1, sampleRate: 48000 } });
    }
    mic.stream.getAudioTracks().forEach((t) => { t.enabled = true; });
    return mic.stream;
  }

  function parkMic() {
    if (!mic.stream) return;
    mic.stream.getAudioTracks().forEach((t) => { t.enabled = false; });
    clearTimeout(mic.timer);
    mic.timer = setTimeout(closeMic, MIC_KEEP_MS);
  }

  function closeMic() {
    clearTimeout(mic.timer);
    if (mic.stream) mic.stream.getTracks().forEach((t) => t.stop());
    mic.stream = null;
  }

  function newRecorder(stream) {
    const mime = pickMime();
    // v24.2: 128 kbit/s Opus - the server cleans and levels the voice (hub.VOICE_FILTER)
    try { return new MediaRecorder(stream, Object.assign({ audioBitsPerSecond: 128000 }, mime ? { mimeType: mime } : {})); }
    catch (_) {
      try { return new MediaRecorder(stream); } catch (e) { return null; }
    }
  }

  async function startRecording() {
    if (state.chat !== 'chat' || rec.active) return;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder) {
      toast(S('app_voice_unsupported'), 'error');
      return;
    }
    let stream;
    try { stream = await getMic(); }
    catch (_) { toast(S('app_voice_denied'), 'error'); haptic('error'); return; }
    if (state.chat !== 'chat') { parkMic(); return; }
    const mr = newRecorder(stream);
    if (!mr) { parkMic(); toast(S('app_voice_unsupported'), 'error'); return; }
    Object.assign(rec, { active: true, mr, stream, chunks: [], start: Date.now(), send: false, matchId: state.matchId });
    mr.ondataavailable = (e) => { if (e.data && e.data.size) rec.chunks.push(e.data); };
    mr.onstop = finishRecording;
    mr.start(250);
    $('composer').classList.add('is-recording');
    haptic('medium');
    const limit = voiceLimit();
    const tick = () => {
      const sec = (Date.now() - rec.start) / 1000;
      $('rec-time').textContent = fmtClock(sec) + ' / ' + fmtClock(limit);
      if (sec >= limit) stopRecording(true);
    };
    tick();
    rec.timer = setInterval(tick, 250);
    // typing-like signal for the partner
    send({ type: 'typing' });
    syncChrome();
  }

  function stopRecording(sendIt) {
    if (!rec.active) return;
    rec.send = !!sendIt;
    rec.active = false;
    clearInterval(rec.timer);
    $('composer').classList.remove('is-recording');
    try { if (rec.mr && rec.mr.state !== 'inactive') rec.mr.stop(); else finishRecording(); } catch (_) { finishRecording(); }
    syncChrome();
  }

  async function finishRecording() {
    if (rec.stream) parkMic();  // kept (switched off) for the next voice message
    rec.stream = null;
    const chunks = rec.chunks;
    rec.chunks = [];
    if (!rec.send) return;
    rec.send = false;
    const duration = Math.min(voiceLimit(), (Date.now() - rec.start) / 1000);
    if (duration < 0.8 || !chunks.length) { toast(S('app_voice_too_short')); return; }
    if (!isOpen(rec.matchId)) return;  // the chat was left or ended meanwhile
    const type = (rec.mr && rec.mr.mimeType) || chunks[0].type || 'audio/webm';
    const blob = new Blob(chunks, { type });
    let b64;
    try { b64 = await blobToBase64(blob); } catch (_) { toast(S('app_err_voice_failed'), 'error'); return; }
    const clientId = uid();
    const m = { dir: 'out', kind: 'voice', text: '', audio: 'data:' + type.split(';')[0] + ';base64,' + b64, duration: Math.round(duration * 10) / 10, ts: Date.now(), status: 'sending', clientId };
    addMessage(m);
    touchChat(state.matchId, S('app_you') + ': 🎤 ' + S('app_voice') + ' ' + fmtClock(duration));
    haptic('light');
    if (!send({ type: 'message', kind: 'voice', audio: b64, duration: m.duration, client_id: clientId })) markFailed(clientId);
  }

  /* ---------------------------------------------------------- actions */

  function chatMenu() {
    openSheet(state.partnerNick || (state.partner && !state.partner.incognito && state.partner.nickname) || S('app_partner'), (body) => {
      body.appendChild(actionButton('chat', S('app_menu_all_chats'), () => { closeSheet(); toLobby(); }));
      // v10.5: pick messages to delete; clear the chat for me
      if (K.startPick) body.appendChild(actionButton('check', S('app_pick_messages'), () => { closeSheet(); K.startPick(null); }));
      if (K.clearChat) body.appendChild(actionButton('trash', S('app_clear_chat'), () => { closeSheet(); K.clearChat(); }));
      body.appendChild(actionButton('next', S('app_menu_next'), () => { closeSheet(); doNext(); }));
      body.appendChild(actionButton('stop', S('app_menu_stop'), () => { closeSheet(); send({ type: 'stop' }); haptic('medium'); }));
      body.appendChild(actionButton('flag', S('app_menu_report'), () => openReport(state.matchId), 'action--danger'));
      body.appendChild(actionButton('block', S('app_menu_block'), () => confirmBlock(state.matchId), 'action--danger'));
    });
  }

  // End this chat and look for a new partner.
  function doNext() {
    haptic('medium');
    const id = state.matchId;
    if (!id) { startSearch(); return; }
    const payload = { type: 'next', match_id: id };
    const filters = K.searchFilters ? K.searchFilters() : null;
    if (filters) payload.filters = filters;
    leaveRoom();
    dropChat(id);
    state.searching = true;
    state.searchStart = Date.now();
    setChat('searching');
    sendOrQueue(payload);
  }

  function openReport(matchId) {
    if (!matchId) return;
    openSheet(S('app_report_title'), (body) => {
      body.appendChild(el('p', 'sheet-sub', S('app_report_sub')));
      ['spam', 'abuse', 'sexual', 'personal_data', 'threat', 'other'].forEach((reason) => {
        body.appendChild(actionButton('flag', S('reason_' + reason), () => {
          closeSheet();
          haptic('warning');
          sendOrQueue({ type: 'report', reason, match_id: matchId });
        }));
      });
    });
  }

  function confirmBlock(matchId) {
    if (!matchId) return;
    confirmSheet(S('app_menu_block'), S('app_block_confirm'), S('app_menu_block'), true, () => {
      haptic('warning');
      sendOrQueue({ type: 'block', match_id: matchId });
    });
  }

  function languageSheet() {
    openSheet(S('app_language'), (body) => {
      ['uz', 'ru', 'en'].forEach((code) => {
        const b = actionButton('globe', LANG_NAMES[code], async () => {
          closeSheet();
          try { await setLanguage(code); haptic('success'); } catch (_) { toast(S('error_generic'), 'error'); }
        }, code === state.lang ? 'is-selected' : '');
        body.appendChild(b);
      });
    });
  }

  function deleteSheet() {
    confirmSheet(S('app_delete_data'), S('app_delete_confirm'), S('app_delete_data'), true, async () => {
      try {
        await api('/api/delete', {});
        closeSocket();
        dropPendingPersist();  // a batched save must not write the deleted chat back
        const p = prefix();
        store.keys().forEach((k) => { if (k.startsWith(p)) store.del(k); });
        haptic('success');
        fatal(S('app_deleted'));
        $('error-retry').hidden = true;
        setTimeout(() => { if (tg) try { tg.close(); } catch (_) { /* ignore */ } }, 2200);
      } catch (err) {
        toast(S(err.status === 403 ? 'app_delete_banned' : 'error_generic'), 'error');
      }
    });
  }

  /* ------------------------------------------------------------ wiring */

  function wire() {
    $('accept-terms').addEventListener('click', acceptTerms);
    $('terms-language').addEventListener('click', languageSheet);
    $('error-retry').addEventListener('click', boot);
    $('home-start').addEventListener('click', () => {
      if (state.chat === 'searching' || state.searching) { setTab('chat'); setChat('searching'); return; }
      startSearch();
    });
    $('idle-start').addEventListener('click', () => {
      if (state.searching) { setChat('searching'); return; }
      startSearch();
    });
    $('cancel-search').addEventListener('click', () => { haptic('light'); stopSearching(); sendOrQueue({ type: 'cancel_search' }); });
    $('search-back').addEventListener('click', () => { haptic('select'); setChat('idle'); renderChatList(); });
    $('search-strip').addEventListener('click', (e) => {
      if (e.target.closest('#search-strip-cancel')) { e.stopPropagation(); haptic('light'); stopSearching(); sendOrQueue({ type: 'cancel_search' }); return; }
      setChat('searching');
    });
    $('chat-back').addEventListener('click', toLobby);
    $('chat-more').addEventListener('click', chatMenu);
    $('partner-streak').addEventListener('click', () => { haptic('select'); streakSheet(); });
    $('ended-next').addEventListener('click', startSearch);
    $('ended-report').addEventListener('click', () => openReport(state.lastMatchId));
    $('ended-block').addEventListener('click', () => confirmBlock(state.lastMatchId));
    $('ended-home').addEventListener('click', () => { setChat('idle'); renderChatList(); if (!Object.keys(state.chats).length) setTab('home'); });
    document.querySelectorAll('.tabbar__item').forEach((b) => b.addEventListener('click', () => { haptic('select'); setTab(b.dataset.tab); }));

    $('composer').addEventListener('submit', (e) => { e.preventDefault(); sendText(); $('input').focus(); });
    $('input').addEventListener('input', () => {
      autoGrow();
      syncChrome();
      const now = Date.now();
      if (now - state.lastTypingSent > 2500 && $('input').value.trim()) { state.lastTypingSent = now; send({ type: 'typing' }); }
    });
    $('input').addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey && !('ontouchstart' in window)) { e.preventDefault(); sendText(); }
    });
    $('attach').addEventListener('click', () => { if (K.plusMenu) K.plusMenu(); else pickImage(false); });
    $('mic').addEventListener('click', startRecording);
    $('rec-cancel').addEventListener('click', () => { haptic('light'); stopRecording(false); });
    $('rec-send').addEventListener('click', () => stopRecording(true));
    $('file-input').addEventListener('change', (e) => {
      const files = Array.from(e.target.files || []);
      e.target.value = '';  // the same photo can be picked again
      const once = nextImageOnce;
      nextImageOnce = false;
      sendImages(files, once);
    });
    $('partner-open').addEventListener('click', () => { if (K.openPartner) K.openPartner(); });

    $('copy-id').addEventListener('click', async () => {
      try { await navigator.clipboard.writeText($('profile-id').textContent); toast(S('app_copied'), 'success'); haptic('light'); }
      catch (_) { /* clipboard not available */ }
    });
    $('open-language').addEventListener('click', languageSheet);

    $('sheet-backdrop').addEventListener('click', closeSheet);
    $('viewer').addEventListener('click', closeViewer);

    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState !== 'visible') { persist(); flushPersist(); return; }
      if (!state.ws && state.user && state.user.registered && !state.wsClosedByUs) connect();
      sendRead();
    });
    window.addEventListener('pagehide', () => { persist(); flushPersist(); closeMic(); });

    if (tg) {
      try {
        tg.ready();
        tg.expand();
        paintDesign(document.documentElement.dataset.design);  // header / background colours of the design
        if (tg.disableVerticalSwipes) tg.disableVerticalSwipes();
        tg.BackButton.onClick(onBack);
      } catch (_) { /* older clients */ }
    }
  }

  /* ------------------------------------------------- shared namespace */

  Object.assign(K, {
    tg, $, S, rich, escapeHtml, el, icon, haptic, toast, api,
    fmtDate, fmtShortDate, fmtTime, fmtClock,
    openSheet, closeSheet, confirmSheet, actionButton, richSheet, languageSheet, deleteSheet,
    setTab, syncChrome, setOnline, renderProfile, refreshProfile, applyDesign, setMode, getMode,
    sendOrQueue, applyI18n, send, setChat, addMessage, addSystem, persist, scrollToBottom, pickImage,
    startSearch, updatePartnerStatus, openViewer, input: () => $('input'), autoGrow,
    openChat, toLobby, chatName, limitSheet, renderChatList, blobToBase64, compressImage,
    chatCount: () => Object.keys(state.chats).length,
    // v10.5: shared by group chats (the microphone is asked for once), chat clearing
    mic: { get: getMic, park: parkMic, close: closeMic, recorder: newRecorder, mime: pickMime, limit: voiceLimit },
    voiceBubble, flushPersist, msgStorageKey: msgKey, storeDel: (key) => store.del(key), isOpen, previewOf,
    // Open a chat with a mutual dating match (server checks the match; an existing chat is reused).
    startDirect(profileId) {
      haptic('medium');
      sendOrQueue({ type: 'direct', profile_id: profileId });
    },
    setUser(user) {
      if (!user) return;
      state.user = Object.assign(state.user || {}, user);
      if (state.config) state.chatLimit = (user.chats_limit || state.config.chats_mine) || (state.user.premium ? state.config.premium_chats : state.config.free_chats) || state.chatLimit;
      renderProfile();
      updateBadge();
    },
  });

  // Feature modules are loaded with `defer` after this file; start once all ran.
  document.addEventListener('DOMContentLoaded', () => { wire(); boot(); });
})();
