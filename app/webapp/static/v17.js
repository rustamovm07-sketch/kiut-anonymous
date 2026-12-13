/* KIUT Anonymous v17 — stickers in chats and groups, chats with the administration,
   live points (game stakes, shop) and the staff "all chats" entry in the chat tab. */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, haptic, toast, api, state } = K;

  /* --------------------------------------------------------- stickers */

  // The same packs as app/core/stickers.py (a sticker travels as "pack.n").
  const PACKS = {
    basic: '😀 😂 🥰 😍 😎 🤔 😭 😡 👍 👋 🙏 🔥 ❤️ 🎉 💯 😴',
    kiut: '👋 🙏 😂 🔥 😳 🤝 🌙 ☀️ 🥺 😎 📚 ☕',
    love: '💖 💘 💝 💞 💕 😘 🥰 💋 🌹 💐 🫶 💌',
    animals: '🐶 🐱 🦊 🐼 🐸 🦄 🐵 🐧 🐨 🐯 🐰 🐙',
    party: '🎉 🥳 🎊 🎂 🍾 🎈 🪩 💃 🕺 🎁 🎆 ✨',
    mood: '😤 🤯 🥶 🥵 🤡 👻 💀 🙈 🤌 🫠 🤓 😈',
    food: '🍕 🍔 🍟 🌮 🍣 🍩 🍪 🍫 🍿 🧋 ☕ 🍉',
    vip: '💎 👑 🔱 🏆 💰 🥂 🛥️ 🏎️ 🚁 🏰 🌌 ⭐',
  };
  const ITEMS = Object.fromEntries(Object.entries(PACKS).map(([k, v]) => [k, v.split(' ')]));
  const CAPTIONED = { kiut: true };
  const ANIM = ['bounce', 'wiggle', 'pulse', 'float'];
  const RECENT_KEY = 'kiut.stickers.recent';
  let packs = null;  // from /api/stickers: [{ code, access, value, icon, owned }]

  function parse(code) {
    const m = /^([a-z]+)\.(\d+)$/.exec(String(code || ''));
    if (!m || !ITEMS[m[1]]) return null;
    const n = +m[2];
    return n >= 1 && n <= ITEMS[m[1]].length ? [m[1], n] : null;
  }

  function stickerEmoji(code) {
    const p = parse(code);
    return p ? ITEMS[p[0]][p[1] - 1] : '🎭';
  }

  function stickerNode(code) {
    const p = parse(code);
    const box = el('span', 'sticker');
    if (!p) { box.appendChild(el('span', 'sticker__emoji', '🎭')); return box; }
    box.classList.add('sticker--' + ANIM[(p[1] - 1) % ANIM.length], 'sticker--' + p[0]);
    box.appendChild(el('span', 'sticker__emoji', ITEMS[p[0]][p[1] - 1]));
    if (CAPTIONED[p[0]]) box.appendChild(el('span', 'sticker__caption', S('app_stk_' + p[0] + '_' + p[1])));
    // replay the little animation on tap
    box.addEventListener('click', (e) => {
      e.stopPropagation();
      box.classList.remove('is-play');
      void box.offsetWidth;  // restart the CSS animation
      box.classList.add('is-play');
      haptic('light');
    });
    return box;
  }

  function recent() {
    try { return JSON.parse(localStorage.getItem(RECENT_KEY) || '[]').filter((c) => parse(c)); } catch (_) { return []; }
  }

  function remember(code) {
    const list = [code, ...recent().filter((c) => c !== code)].slice(0, 16);
    try { localStorage.setItem(RECENT_KEY, JSON.stringify(list)); } catch (_) { /* private mode */ }
  }

  async function loadPacks() {
    if (packs) return packs;
    try { packs = (await api('/api/stickers')).packs; } catch (_) {
      packs = Object.keys(PACKS).map((code) => ({ code, access: code === 'basic' || code === 'kiut' ? 'free' : 'stars', owned: code === 'basic' || code === 'kiut' }));
    }
    return packs;
  }

  async function stickerSheet(onPick) {
    const list = await loadPacks();
    let current = recent().length ? 'recent' : 'basic';
    K.openSheet(S('app_stickers'), (body) => {
      const tabs = el('div', 'stk-tabs');
      const grid = el('div', 'stk-grid');
      const foot = el('div', 'stk-foot');
      const entries = [['recent', '🕘']].concat(list.map((p) => [p.code, p.icon || ITEMS[p.code][0]]));
      function paint() {
        tabs.querySelectorAll('button').forEach((b) => b.classList.toggle('is-on', b.dataset.p === current));
        grid.textContent = '';
        foot.textContent = '';
        const pack = list.find((p) => p.code === current);
        const codes = current === 'recent' ? recent() : ITEMS[current].map((_, i) => current + '.' + (i + 1));
        if (!codes.length) { grid.appendChild(el('p', 'muted', S('app_stickers_recent_empty'))); return; }
        const locked = pack && !pack.owned;
        grid.classList.toggle('is-locked', !!locked);
        codes.forEach((code) => {
          const b = el('button', 'stk-cell');
          b.type = 'button';
          b.appendChild(stickerNode(code));
          b.addEventListener('click', (e) => {
            e.stopPropagation();
            if (locked) { haptic('error'); return; }
            remember(code);
            K.closeSheet();
            onPick(code);
          }, true);
          grid.appendChild(b);
        });
        if (locked) {
          const text = pack.access === 'tier'
            ? S('app_stickers_need_tier', { tier: (K.tierIcon ? K.tierIcon(pack.value) + ' ' : '') + S('app_tier_' + pack.value) })
            : S('app_stickers_buy', { n: pack.value });
          const go = K.ui.button(text, 'btn--primary btn--block', () => {
            K.closeSheet();
            if (!K.shop) return;
            if (pack.access === 'tier') K.shop.open('tiers');
            else K.shop.pay('stk.' + pack.code, null, go, () => { packs = null; });
          }, 'star');
          foot.appendChild(go);
        }
      }
      entries.forEach(([code, ic]) => {
        const b = el('button', 'stk-tab');
        b.type = 'button';
        b.dataset.p = code;
        b.textContent = ic;
        const pack = list.find((p) => p.code === code);
        if (pack && !pack.owned) b.classList.add('is-locked');
        b.addEventListener('click', () => { current = code; haptic('select'); paint(); });
        tabs.appendChild(b);
      });
      body.append(tabs, grid, foot);
      paint();
    });
  }

  // A small sticker button for a composer field (pair chats and groups).
  function stickerButton(onPick) {
    const b = el('button', 'composer__stk');
    b.type = 'button';
    b.setAttribute('aria-label', 'Stickers');
    b.textContent = '🙂';
    b.addEventListener('click', (e) => { e.preventDefault(); haptic('light'); stickerSheet(onPick); });
    return b;
  }

  const uid = () => 's' + Date.now().toString(36) + Math.random().toString(36).slice(2, 7);

  function sendSticker(code) {
    if (state.chat !== 'chat' || !state.matchId) return;
    const clientId = uid();
    const m = { dir: 'out', kind: 'sticker', text: code, ts: Date.now(), status: 'sending', clientId };
    K.addMessage(m);
    const payload = { type: 'message', kind: 'sticker', text: code, client_id: clientId, match_id: state.matchId };
    m.retry = payload;
    K.hooks.sent.forEach((fn) => { try { fn(m); } catch (_) { /* ignore */ } });
    K.sendOrQueue(payload);
    haptic('light');
  }

  /* ------------------------------------------- chats with the administration */

  function staffBanner(c) {
    let bar = $('staff-banner');
    const room = $('chat-room');
    if (!bar && room) {
      bar = el('div', 'staff-banner');
      bar.id = 'staff-banner';
      const box = $('messages');
      if (box) box.before(bar); else room.prepend(bar);
    }
    if (!bar) return;
    const kind = c && c.staff;
    bar.hidden = !kind;
    if (room) room.classList.toggle('is-staff-chat', kind === 'them');
    if (kind) bar.textContent = '🛡 ' + S(kind === 'them' ? 'app_staff_chat_them' : 'app_staff_chat_me');
    state.staffChat = kind || null;
  }

  /* ----------------------------------------------- staff: all chats */

  function staffEntry() {
    let b = $('staff-all-chats');
    const isStaff = K.can('chats');
    if (!b) {
      const anchor = $('chat-list-wrap');
      if (!anchor || !isStaff) return;
      b = el('button', 'staff-entry');
      b.type = 'button';
      b.id = 'staff-all-chats';
      b.append(el('span', 'staff-entry__icon', '🛡'), el('span', 'staff-entry__text'));
      b.addEventListener('click', () => { haptic('medium'); if (K.adminTools) K.adminTools.openAllChats(); });
      anchor.before(b);
    }
    b.hidden = !isStaff;
    const text = b.querySelector('.staff-entry__text');
    text.textContent = '';
    text.append(el('b', null, S('app_admin_all_chats')), el('small', null, S('app_admin_all_chats_sub')));
  }

  /* -------------------------------------------------------- websocket */

  function setPoints(n) {
    if (typeof n !== 'number' || !state.user) return;
    state.user.points = n;
    const stat = $('stat-points');
    if (stat) stat.textContent = String(n);
  }

  K.hooks.ws.push((msg) => {
    if (msg.type === 'points') setPoints(msg.points);
    else if (msg.type === 'shop') {
      setPoints(msg.points);
      packs = null;
      K.refreshProfile();
    }
  });

  K.hooks.open.push((c) => staffBanner(c));
  K.hooks.leave.push(() => staffBanner(null));
  K.hooks.main.push(staffEntry);
  K.hooks.profile.push(staffEntry);
  K.hooks.lang.push(() => { staffEntry(); if (state.matchId) staffBanner(state.chats[state.matchId]); });

  document.addEventListener('DOMContentLoaded', () => {
    const field = document.querySelector('#composer .composer__field');
    if (field) field.appendChild(stickerButton(sendSticker));
  });

  Object.assign(K, {
    stickerNode, stickerEmoji, stickerButton, sendSticker,
    stickers: { open: stickerSheet, reset: () => { packs = null; } },
  });
})();
