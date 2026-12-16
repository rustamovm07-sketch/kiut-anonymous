/* KIUT Anonymous v5 "Luxe" — styled profiles (mood, status, goals, covers, frames, name glow),
   badges & levels, profile views, gifts, spotlight boosts, leaderboards, private notes, profile links,
   lucky spin, question of the day, and chat extras (truth or dare, would you rather, spoilers, pins,
   super reactions, wallpapers, bubble styles, saved phrases, emoji panel, search, timer, summary,
   message effects, drafts, compatibility). */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, icon, haptic, toast, api, ui, state } = K;
  const premium = () => !!(state.user && state.user.premium);

  const MOODS = {
    happy: '😊', chill: '😌', inlove: '🥰', bored: '🥱', study: '📚', party: '🥳',
    sleepy: '😴', hungry: '🍕', sad: '😔', excited: '🤩', busy: '⏳', gaming: '🎮',
  };
  const GOALS = { friends: '🤝', talk: '💬', study: '📖', dating: '💘', games: '🎮', networking: '💼' };
  const GIFT_MAX = 99; // v24.2: the most of one gift in one go (the server checks the same)
  const GIFTS = {
    rose: '🌹', coffee: '☕', chocolate: '🍫', balloon: '🎈', star: '⭐', heart: '💖', cake: '🎂', teddy: '🧸',
    bouquet: '💐', rocket: '🚀', trophy: '🏆', diamond: '💎', unicorn: '🦄', crown: '👑', ring: '💍', castle: '🏰',
    // v17
    lollipop: '🍭', icecream: '🍦', sunflower: '🌻', kitten: '🐱', panda: '🐼', guitar: '🎸', camera: '📷',
    lipstick: '💄', headphones: '🎧', sportscar: '🏎️', yacht: '🛥️', jet: '✈️',
    dragon: '🐉', peacock: '🦚', galaxy: '🌌', treasure: '💰',
  };
  const BADGES = {
    first_chat: '💬', talker: '🗣️', legend: '🏆', writer: '✍️', social: '🤝',
    loved: '💖', gifted: '🎁', famous: '🌟', premium: '👑', veteran: '🎖️',
  };
  const WALLS = { none: false, dots: false, aurora: false, midnight: false, galaxy: true, sunset: true, gold: true, ocean: true };
  const BUBBLES = { classic: false, glass: false, neon: true };
  const BURSTS = ['❤️', '🔥', '🎉', '😂', '👑', '💎', '🌹', '✨'];
  const EMOJI = ('😀 😂 🥹 😊 😍 🥰 😘 😎 🤩 🥳 😏 🤔 🙃 😴 😢 😭 😤 😡 🤯 😱 🤗 🤭 🙈 💀 '
    + '👍 👎 👏 🙌 🙏 🤝 💪 ✌️ 🤞 👋 ❤️ 🧡 💛 💚 💙 💜 🖤 💔 🔥 ✨ ⭐ 🌙 ☀️ 🌈 🎉 🎁 🍕 ☕ 🎮 📚 ⚽ 🎵').split(' ');
  const EFFECTS = [
    [/(tabrik|congrat|поздрав|🎉|🥳)/i, ['🎉', '🎊', '✨', '🥳']],
    [/(tug['ʻ’]ilgan|birthday|день рожд|🎂)/i, ['🎂', '🎈', '🎉', '🎁']],
    [/(sevaman|love you|люблю|❤️|💖|😍)/i, ['❤️', '💖', '💕', '😍']],
    [/(haha|xaxa|ахах|😂|🤣)/i, ['😂', '🤣', '😆']],
  ];
  const PREF_KEY = 'kiut.luxe';
  const PHRASES_FREE = 3;
  const PHRASES_PREMIUM = 15;

  const luxe = {
    me: null,          // last /api/me/profile response
    nextSpoiler: false,
    pinned: null,      // { id, text }
    qotdPending: null, // question to drop into the composer after the next match
    timer: null,
    prefs: loadPrefs(),
  };

  /* ------------------------------------------------------------ helpers */

  function loadPrefs() {
    try { return Object.assign({ wall: 'none', bubbles: 'classic', effects: true, phrases: [] }, JSON.parse(localStorage.getItem(PREF_KEY) || '{}')); }
    catch (_) { return { wall: 'none', bubbles: 'classic', effects: true, phrases: [] }; }
  }
  function savePrefs() { try { localStorage.setItem(PREF_KEY, JSON.stringify(luxe.prefs)); } catch (_) { /* private mode */ } }
  function ss(key, value) {
    try {
      // v6: chats survive app restarts, so pins / drafts / timers live in localStorage.
      if (value === undefined) return localStorage.getItem(key);
      if (value === null) localStorage.removeItem(key); else localStorage.setItem(key, value);
    } catch (_) { /* ignore */ }
    return null;
  }

  function lockBadge() {
    const l = el('span', 'lock-badge');
    l.append(icon('crown'), el('span', null, 'Premium'));
    return l;
  }
  function needPremium(title, text) {
    K.confirmSheet(title, text, S('app_premium_get'), false, () => K.me.openPremium());
  }
  function moodEmoji(code) { return MOODS[code] || ''; }

  function seenText(iso) {
    const t = Date.parse(iso);
    if (!t) return S('app_presence_offline');
    const min = Math.max(0, Math.round((Date.now() - t) / 60000));
    if (min < 2) return S('app_seen_now');
    if (min < 60) return S('app_seen_min', { n: min });
    const h = Math.round(min / 60);
    if (h < 24) return S('app_seen_hours', { n: h });
    return S('app_seen_days', { n: Math.round(h / 24) });
  }

  function setPoints(points) {
    if (typeof points !== 'number') return;
    K.setUser({ points });
  }

  /* -------------------------------------------------------------- effects */

  function fx(emojis, count) {
    const layer = el('div', 'fx-layer');
    const list = Array.isArray(emojis) ? emojis : [emojis];
    for (let i = 0; i < (count || 26); i += 1) {
      const s = el('span', 'fx', list[i % list.length]);
      s.style.setProperty('--x', (Math.random() * 100).toFixed(1) + 'vw');
      s.style.setProperty('--d', (1.4 + Math.random() * 1.4).toFixed(2) + 's');
      s.style.setProperty('--delay', (Math.random() * 0.5).toFixed(2) + 's');
      s.style.setProperty('--r', (Math.random() * 720 - 360).toFixed(0) + 'deg');
      s.style.setProperty('--s', (0.8 + Math.random() * 1.1).toFixed(2));
      layer.appendChild(s);
    }
    document.body.appendChild(layer);
    setTimeout(() => layer.remove(), 3400);
  }

  function effectFor(text) {
    if (!luxe.prefs.effects || !text) return;
    for (const [re, emojis] of EFFECTS) {
      if (re.test(text)) { fx(emojis, 22); return; }
    }
  }

  /* ---------------------------------------------------- profile styling */

  function coverize(node, card) {
    node.classList.add('has-cover');
    Array.from(node.classList).filter((c) => c.startsWith('cover--')).forEach((c) => node.classList.remove(c));
    node.classList.add('cover--' + ((card && card.cover) || 'classic'));
  }

  function compat(card) {
    const me = state.profile || {};
    if (!card || card.incognito) return null;
    const common = (card.interests || []).filter((i) => (me.interests || []).includes(i)).length;
    const goals = (card.looking_for || []).filter((g) => (me.looking_for || []).includes(g)).length;
    let score = 42 + Math.min(30, common * 10) + Math.min(10, goals * 5);
    if (card.faculty && card.faculty === me.faculty) score += 8;
    if (card.course && card.course === me.course) score += 5;
    if (card.language && card.language === state.lang) score += 4;
    return Math.min(99, score);
  }

  function compatMeter(card) {
    const score = compat(card);
    if (score == null) return null;
    const box = el('div', 'compat');
    const ring = el('span', 'compat__ring');
    ring.style.setProperty('--pct', score);
    ring.appendChild(el('b', null, score + '%'));
    const text = el('span', 'compat__text');
    const key = score >= 80 ? 'app_compat_high' : score >= 60 ? 'app_compat_mid' : 'app_compat_low';
    text.append(el('b', null, S('app_compat')), el('small', null, S(key)));
    box.append(ring, text);
    return box;
  }

  function levelBar(level) {
    const box = el('div', 'lvl');
    const top = el('div', 'lvl__top');
    top.append(el('b', 'lvl__badge', S('app_level_n', { n: level.level })), el('small', null, S('app_xp_left', { n: Math.max(0, level.next - level.xp) })));
    const bar = el('div', 'lvl__bar');
    const fill = el('i');
    fill.style.width = Math.max(4, Math.min(100, level.progress)) + '%';
    bar.appendChild(fill);
    box.append(top, bar);
    return box;
  }

  function badgeRow(codes) {
    const row = el('div', 'badges');
    codes.forEach((code) => {
      const b = el('span', 'badge-chip');
      b.append(el('i', null, BADGES[code] || '🏅'), el('span', null, S('app_badge_' + code)));
      row.appendChild(b);
    });
    return row;
  }

  function giftShelf(gifts) {
    const row = el('div', 'gift-shelf');
    Object.keys(GIFTS).forEach((code) => {
      const n = (gifts.counts || {})[code];
      if (!n) return;
      const g = el('span', 'gift-shelf__item');
      g.append(el('b', null, GIFTS[code]), el('small', null, '×' + n));
      row.appendChild(g);
    });
    return row;
  }

  function personExtras(body, card, opts) {
    if (card.mood || card.status) {
      const line = el('p', 'person-status');
      if (card.mood) line.appendChild(el('span', 'person-status__mood', moodEmoji(card.mood) + ' ' + S('app_mood_' + card.mood)));
      if (card.status) line.appendChild(el('span', null, '“' + card.status + '”'));
      const head = body.querySelector('.person-head');
      if (head) head.after(line); else body.appendChild(line);
    }
    if (card.looking_for && card.looking_for.length) {
      const row = el('div', 'goal-row');
      row.appendChild(el('small', 'goal-row__label', S('app_looking_for')));
      card.looking_for.forEach((g) => row.appendChild(el('span', 'goal', GOALS[g] + ' ' + S('app_goal_' + g))));
      body.appendChild(row);
    }
    const meter = state.user && card.id !== state.user.id ? compatMeter(card) : null;
    if (meter) body.appendChild(meter);
    const show = card.showcase;
    if (show) {
      body.appendChild(levelBar(show.level));
      if (show.badges.length) body.appendChild(badgeRow(show.badges));
      if (show.gifts.total) {
        body.appendChild(el('div', 'sheet-label', S('app_gifts_received', { n: show.gifts.total })));
        body.appendChild(giftShelf(show.gifts));
      }
    }
    if (card.note) {
      const note = el('div', 'note-card');
      note.append(icon('lock'), el('span', null, card.note));
      body.appendChild(note);
    }
    void opts;
  }

  function personActions(actions, card) {
    actions.appendChild(K.actionButton('gift', S('app_send_gift'), () => { K.closeSheet(); giftSheet(card); }));
    const note = K.actionButton('edit', S(card.note ? 'app_note_edit' : 'app_note_add'), () => {
      K.closeSheet();
      if (!premium()) { needPremium(S('app_note_add'), S('app_note_premium')); return; }
      noteSheet(card);
    });
    if (!premium()) note.appendChild(lockBadge());
    actions.appendChild(note);
  }

  /* --------------------------------------------------------------- gifts */

  function giftSheet(card) {
    if (!card || !card.id || card.incognito) { toast(S('app_partner_hidden')); return; }
    const catalog = (luxe.me && luxe.me.options && luxe.me.options.gifts)
      || Object.keys(GIFTS).map((code) => ({ code, price: 0, premium: false }));
    let anonymous = false;
    let count = 1; // v24.2: several of one gift in one go
    K.openSheet(S('app_send_gift'), (body) => {
      body.appendChild(el('p', 'sheet-sub', S('app_gift_to', { name: K.social.displayName(card) })));
      const balance = el('div', 'points-pill');
      balance.append(icon('star'), el('span', null, S('app_points_have',{ n: (state.user && state.user.points) || 0 })));
      body.appendChild(balance);
      // how many: quick chips + a − / + stepper (1..99); the tiles show the total price
      const qty = el('div', 'gift-qty');
      const minus = el('button', 'gift-qty__btn', '−');
      const plus = el('button', 'gift-qty__btn', '+');
      minus.type = 'button';
      plus.type = 'button';
      const value = el('b', 'gift-qty__value', '×1');
      const chips = el('div', 'gift-qty__chips');
      const tiles = [];
      const paint = () => {
        value.textContent = '×' + count;
        chips.querySelectorAll('button').forEach((c) => c.classList.toggle('is-on', +c.dataset.n === count));
        tiles.forEach(([small, g]) => { small.textContent = S('app_points_n', { n: g.price * count }); });
      };
      const setCount = (n) => { count = Math.max(1, Math.min(GIFT_MAX, n)); haptic('select'); paint(); };
      minus.addEventListener('click', () => setCount(count - 1));
      plus.addEventListener('click', () => setCount(count + 1));
      [1, 3, 5, 10, 25, 50, 99].forEach((n) => {
        const c = el('button', 'gift-qty__chip', '×' + n);
        c.type = 'button';
        c.dataset.n = n;
        c.addEventListener('click', () => setCount(n));
        chips.appendChild(c);
      });
      qty.append(el('span', 'gift-qty__label', S('app_gift_qty')), minus, value, plus);
      body.append(qty, chips);
      const grid = el('div', 'gift-grid');
      catalog.forEach((g) => {
        const locked = g.premium && !premium();
        const b = el('button', 'gift-tile' + (locked ? ' is-locked' : '') + (g.premium ? ' is-premium' : '') + (g.stars_only ? ' is-stars' : ''));
        b.type = 'button';
        // v20: every gift is bought with points
        const price = el('small', null, S('app_points_n', { n: g.price }));
        tiles.push([price, g]);
        b.append(el('b', 'gift-tile__emoji', GIFTS[g.code] || '🎁'), el('span', null, S('app_gift_' + g.code)), price);
        if (g.premium) { const l = el('i', 'plus-tile__lock'); l.appendChild(icon('crown')); b.appendChild(l); }
        if (g.base && g.price < g.base) b.appendChild(el('i', 'gift-tile__sale', '-' + Math.round(100 - (g.price * 100) / g.base) + '%'));
        b.addEventListener('click', () => {
          if (locked) { needPremium(S('app_send_gift'), S('app_gift_premium')); return; }
          const n = count;
          const total = g.price * n;
          const have = (state.user && state.user.points) || 0;
          if (have < total && K.shop) { K.closeSheet(); K.shop.needPoints(total); return; }
          const label = (GIFTS[g.code] || '🎁') + (n > 1 ? ' ×' + n : '');
          const go = () => ui.busy(b, async () => {
            const r = await api('/api/people/' + card.id + '/gift', { gift: g.code, anonymous, count: n });
            setPoints(r.points);
            K.closeSheet();
            fx(Array(Math.min(n, 8)).fill(GIFTS[g.code]).concat(['✨']), Math.min(18 + n * 2, 60));
            haptic('success');
            toast(S('app_gift_sent'), 'success');
            if (state.chat === 'chat' && state.partner && state.partner.id === card.id) K.addSystem(S('app_gift_sent_chat', { gift: label }));
          });
          if (n > 1) {
            // many at once: say the total before spending it
            K.confirmSheet(label, S('app_gift_qty_confirm', { n, gift: S('app_gift_' + g.code), total }), '🪙 ' + total, false, go);
          } else go();
        });
        grid.appendChild(b);
      });
      body.appendChild(grid);
      paint();
      const anon = ui.toggleRow(S('app_gift_anonymous'), S('app_gift_anonymous_sub'), false, (v, sw) => {
        if (v && !premium()) { sw.checked = false; needPremium(S('app_gift_anonymous'), S('app_gift_premium')); return; }
        anonymous = v;
      });
      if (!premium()) anon.querySelector('.toggle-row__text b').appendChild(lockBadge());
      const list = el('div', 'list');
      list.appendChild(anon);
      body.appendChild(list);
    });
  }

  function openGifts() {
    K.openPage(S('app_my_gifts'), (body) => {
      body.appendChild(ui.skeleton(3));
      api('/api/me/gifts').then((d) => {
        body.textContent = '';
        const hero = el('div', 'lux-hero lux-hero--gift');
        hero.append(el('b', null, String(d.total)), el('small', null, S('app_gifts_total')));
        body.appendChild(hero);
        if (d.total) body.appendChild(giftShelf(d));
        if (!d.items.length) { body.appendChild(ui.empty('gift', S('app_gifts_empty'), S('app_gifts_empty_sub'))); return; }
        const list = el('div', 'people-list');
        d.items.forEach((g) => {
          const row = el('button', 'person-row gift-row');
          row.type = 'button';
          row.appendChild(el('span', 'gift-row__emoji', GIFTS[g.gift] || '🎁'));
          const meta = el('span', 'person-row__meta');
          meta.append(el('b', null, S('app_gift_' + g.gift)),
            el('small', null, (g.from ? K.social.displayName(g.from) : S('app_secret_admirer')) + ' · ' + K.fmtShortDate(g.created)));
          row.appendChild(meta);
          if (g.from) { row.appendChild(icon('chevron')); row.addEventListener('click', () => K.social.openPerson(g.from)); }
          list.appendChild(row);
        });
        body.appendChild(list);
      }, (e) => { body.textContent = ''; ui.showError(e); });
    });
  }

  /* --------------------------------------------------------------- notes */

  function noteSheet(card) {
    K.openSheet(S('app_note_add'), (body) => {
      body.appendChild(el('p', 'sheet-sub', S('app_note_sub')));
      const area = ui.textArea(card.note || '', 200, S('app_note_ph'), 4);
      body.appendChild(area);
      const save = ui.button(S('app_save'), 'btn--primary btn--block', () => ui.busy(save, async () => {
        const r = await api('/api/people/' + card.id + '/note', { text: area.input.value.trim() }, 'PUT');
        card.note = r.note || null;
        K.closeSheet();
        toast(S('app_saved'), 'success');
        haptic('success');
      }), 'check');
      body.appendChild(save);
    });
  }

  /* ----------------------------------------------------- profile editor */

  function title(text, extra) {
    const t = el('div', 'section-title');
    t.appendChild(el('span', null, text));
    if (extra) t.appendChild(extra);
    return t;
  }

  function editorSection(body, draft, opts, refresh) {
    body.appendChild(title(S('app_mood_status')));
    const moods = el('div', 'chips chips--mood');
    const pickMood = (code, btn) => {
      draft.mood = draft.mood === code ? null : code;
      moods.querySelectorAll('.chip').forEach((x) => x.classList.toggle('is-active', x === btn && draft.mood === code));
      haptic('select');
      refresh();
    };
    (opts.moods || Object.keys(MOODS)).forEach((code) => {
      const c = el('button', 'chip' + (draft.mood === code ? ' is-active' : ''), moodEmoji(code) + ' ' + S('app_mood_' + code));
      c.type = 'button';
      c.addEventListener('click', () => pickMood(code, c));
      moods.appendChild(c);
    });
    body.appendChild(moods);
    const status = ui.textInput(draft.status, 40, S('app_status_ph'));
    status.addEventListener('input', () => { draft.status = status.value; refresh(); });
    body.appendChild(ui.field(S('app_status_line'), status, S('app_status_hint')));

    // Goals (up to 3)
    const max = opts.max_looking_for || 3;
    const head = el('div', 'section-title');
    const counter = el('span', 'section-title__count');
    head.append(el('span', null, S('app_looking_for')), counter);
    body.appendChild(head);
    const goals = el('div', 'chips');
    const count = () => { counter.textContent = draft.looking_for.length + ' / ' + max; };
    (opts.looking_for || Object.keys(GOALS)).forEach((code) => {
      const c = el('button', 'chip' + (draft.looking_for.includes(code) ? ' is-active' : ''), GOALS[code] + ' ' + S('app_goal_' + code));
      c.type = 'button';
      c.addEventListener('click', () => {
        const i = draft.looking_for.indexOf(code);
        if (i >= 0) draft.looking_for.splice(i, 1);
        else if (draft.looking_for.length >= max) { toast(S('app_err_too_many'), 'error'); haptic('error'); return; }
        else draft.looking_for.push(code);
        c.classList.toggle('is-active', i < 0);
        haptic('select');
        count();
      });
      goals.appendChild(c);
    });
    count();
    body.appendChild(goals);

    // Cover
    body.appendChild(title(S('app_cover')));
    const covers = el('div', 'cover-picker');
    const premCovers = new Set(opts.premium_covers || []);
    (opts.covers || ['classic']).forEach((code) => {
      const b = el('button', 'cover-pick cover--' + code + (draft.cover === code ? ' is-active' : ''));
      b.type = 'button';
      b.appendChild(el('span', null, S('app_cover_' + code)));
      if (premCovers.has(code)) { const l = el('i', 'avatar-pick__lock'); l.appendChild(icon('crown')); b.appendChild(l); }
      b.addEventListener('click', () => {
        if (premCovers.has(code) && !premium()) { needPremium(S('app_cover'), S('app_look_premium')); return; }
        draft.cover = code;
        covers.querySelectorAll('.cover-pick').forEach((x) => x.classList.toggle('is-active', x === b));
        haptic('select');
        refresh();
      });
      covers.appendChild(b);
    });
    body.appendChild(covers);

    // Frame + name glow (Premium)
    body.appendChild(title(S('app_frame'), premium() ? null : lockBadge()));
    const frames = el('div', 'frame-picker');
    (opts.frames || ['none']).forEach((code) => {
      const b = el('button', 'frame-pick' + (draft.frame === code ? ' is-active' : ''));
      b.type = 'button';
      b.appendChild(K.social.avatar({ avatar: draft.avatar, color: draft.color, frame: code }, 'md'));
      b.appendChild(el('small', null, S('app_frame_' + code)));
      b.addEventListener('click', () => {
        if (code !== 'none' && !premium()) { needPremium(S('app_frame'), S('app_look_premium')); return; }
        draft.frame = code;
        frames.querySelectorAll('.frame-pick').forEach((x) => x.classList.toggle('is-active', x === b));
        haptic('select');
        refresh();
      });
      frames.appendChild(b);
    });
    body.appendChild(frames);
    const list = el('div', 'list');
    const glow = ui.toggleRow(S('app_name_glow'), S('app_name_glow_sub'), !!draft.name_glow, (v, sw) => {
      if (v && !premium()) { sw.checked = false; needPremium(S('app_name_glow'), S('app_look_premium')); return; }
      draft.name_glow = v;
      refresh();
    });
    if (!premium()) glow.querySelector('.toggle-row__text b').appendChild(lockBadge());
    list.appendChild(glow);
    body.appendChild(list);
  }

  /* -------------------------------------------------------- profile hub */

  function renderHub() {
    const me = luxe.me;
    const anchor = $('open-friends');
    if (!me || !anchor) return;
    let hub = $('luxe-hub');
    if (!hub) {
      hub = el('div', 'luxe-hub');
      hub.id = 'luxe-hub';
      anchor.parentElement.after(hub);
    }
    hub.textContent = '';
    const show = me.showcase || { level: { level: 1, xp: 0, next: 25, floor: 0, progress: 0 }, badges: [], gifts: { total: 0 } };
    const card = el('button', 'lux-level');
    card.type = 'button';
    card.appendChild(levelBar(show.level));
    if (show.badges.length) {
      const mini = el('div', 'badges badges--mini');
      show.badges.forEach((b) => mini.appendChild(el('i', null, BADGES[b])));
      card.appendChild(mini);
    } else card.appendChild(el('small', 'muted', S('app_badges_hint')));
    card.addEventListener('click', badgesSheet);
    hub.appendChild(card);

    const list = el('div', 'list list--spaced');
    const item = (iconName, label, value, fn, cls) => {
      const b = el('button', 'list__item');
      b.type = 'button';
      const ic = el('span', 'list__icon' + (cls ? ' ' + cls : ''));
      ic.appendChild(icon(iconName));
      b.append(ic, el('span', 'list__label', label));
      if (value) b.appendChild(el('span', 'list__value', value));
      b.appendChild(icon('chevron'));
      b.lastChild.classList.add('list__chev');
      b.addEventListener('click', fn);
      list.appendChild(b);
      return b;
    };
    const p = me.profile || {};
    item('eye', S('app_profile_views'), String(p.views || 0), openViews);
    item('gift', S('app_my_gifts'), String(show.gifts.total || 0), openGifts, 'list__icon--gold');
    item('chart', S('app_leaderboard'), '', openLeaderboard);
    item('bolt', S('app_boost'), p.boosted ? S('app_boost_active') : '', boostSheet, p.boosted ? 'list__icon--gold' : '');
    item('share', S('app_share_profile'), '', shareProfile);
    item('image', S('app_chat_look'), '', lookSheet);
    hub.appendChild(list);
  }

  function badgesSheet() {
    const show = (luxe.me && luxe.me.showcase) || { badges: [], level: { level: 1, xp: 0, next: 25, progress: 0 } };
    K.openSheet(S('app_badges'), (body) => {
      body.appendChild(levelBar(show.level));
      body.appendChild(el('p', 'sheet-sub', S('app_level_sub')));
      const grid = el('div', 'badge-grid');
      Object.keys(BADGES).forEach((code) => {
        const has = show.badges.includes(code);
        const b = el('div', 'badge-cell' + (has ? ' is-on' : ''));
        b.append(el('b', null, BADGES[code]), el('span', null, S('app_badge_' + code)), el('small', null, S('app_badge_' + code + '_how')));
        grid.appendChild(b);
      });
      body.appendChild(grid);
    });
  }

  function openViews() {
    K.openPage(S('app_profile_views'), (body) => {
      body.appendChild(ui.skeleton(3));
      api('/api/me/views').then((d) => {
        body.textContent = '';
        const hero = el('div', 'lux-hero');
        hero.append(el('b', null, String(d.total)), el('small', null, S('app_views_month', { week: d.week })));
        body.appendChild(hero);
        if (d.locked) {
          const cta = el('div', 'lux-locked');
          cta.append(icon('crown'), el('b', null, S('app_views_who')), el('small', null, S('app_views_premium')));
          cta.appendChild(ui.button(S('app_premium_get'), 'btn--primary btn--block', () => K.me.openPremium(), 'crown'));
          body.appendChild(cta);
          return;
        }
        if (!d.items.length) { body.appendChild(ui.empty('eye', S('app_views_empty'), S('app_views_empty_sub'))); return; }
        const list = el('div', 'people-list');
        d.items.forEach((c) => {
          const when = el('span', 'list__value', seenTextShort(c.viewed_at));
          list.appendChild(K.social.personRow(c, when));
        });
        body.appendChild(list);
      }, (e) => { body.textContent = ''; ui.showError(e); });
    });
  }

  function seenTextShort(iso) {
    const t = Date.parse(iso);
    if (!t) return '';
    const h = (Date.now() - t) / 3600000;
    return h < 24 ? K.fmtTime(t) : K.fmtShortDate(iso);
  }

  function openLeaderboard() {
    K.openPage(S('app_leaderboard'), (body) => {
      let kind = 'rating';
      const list = el('div', 'people-list');
      body.appendChild(ui.segmented([['rating', S('app_lb_rating')], ['chats', S('app_lb_chats')], ['gifts', S('app_lb_gifts')]], kind, (v) => { kind = v; load(); }));
      body.appendChild(el('p', 'tiny muted', S('app_lb_note')));
      body.appendChild(list);
      async function load() {
        list.textContent = '';
        list.appendChild(ui.skeleton(5));
        try {
          const d = await api('/api/leaderboard?kind=' + kind);
          list.textContent = '';
          if (!d.items.length) { list.appendChild(ui.empty('chart', S('app_lb_empty'), S('app_lb_empty_sub'))); return; }
          d.items.forEach((c, i) => {
            const score = el('span', 'lb-score', S('app_lb_score_' + kind, { n: c.score }));
            const row = K.social.personRow(c, score);
            row.classList.add('lb-row');
            if (c.me) row.classList.add('is-me');
            row.prepend(el('b', 'lb-rank' + (i < 3 ? ' lb-rank--' + (i + 1) : ''), i < 3 ? ['🥇', '🥈', '🥉'][i] : String(i + 1)));
            list.appendChild(row);
          });
        } catch (err) { list.textContent = ''; ui.showError(err); }
      }
      load();
    });
  }

  function boostSheet() {
    const me = luxe.me || {};
    const p = me.profile || {};
    const cost = (me.options && me.options.boost_cost) || 60;
    const minutes = (me.options && me.options.boost_minutes) || 30;
    K.openSheet(S('app_boost'), (body) => {
      const hero = el('div', 'boost-hero');
      hero.append(el('b', null, '🚀'), el('span', null, S('app_boost_sub', { minutes })));
      body.appendChild(hero);
      if (p.boosted && p.boost_until) {
        const left = Math.max(1, Math.round((Date.parse(p.boost_until) - Date.now()) / 60000));
        body.appendChild(el('p', 'sheet-sub center', S('app_boost_left', { n: left })));
      }
      if (!p.nickname) body.appendChild(el('p', 'sheet-sub center', S('app_err_nickname_required')));
      const balance = el('div', 'points-pill');
      balance.append(icon('star'), el('span', null, S('app_points_have',{ n: (state.user && state.user.points) || 0 })));
      body.appendChild(balance);
      const go = ui.button(S('app_boost_go', { n: cost }), 'btn--primary btn--block', () => ui.busy(go, async () => {
        const r = await api('/api/me/boost', {});
        setPoints(r.points);
        K.closeSheet();
        fx(['🚀', '✨', '⭐'], 20);
        haptic('success');
        toast(S('app_boost_done', { minutes }), 'success');
        K.social.loadMe();
      }), 'bolt');
      body.appendChild(go);
      body.appendChild(el('p', 'tiny muted center', premium() ? S('app_boost_premium_price') : S('app_boost_premium_hint')));
    });
  }

  function profileLink() {
    const bot = state.config && state.config.bot_username;
    if (!bot || !state.user) return null;
    return 'https://t.me/' + bot.replace(/^@/, '') + '?start=p' + state.user.id;
  }

  function shareProfile() {
    const link = profileLink();
    if (!link) { toast(S('app_share_unavailable'), 'error'); return; }
    K.openSheet(S('app_share_profile'), (body) => {
      body.appendChild(el('p', 'sheet-sub', S('app_share_sub')));
      body.appendChild(el('div', 'contact-chip', link.replace('https://', '')));
      body.appendChild(ui.button(S('app_share_telegram'), 'btn--primary btn--block', () => {
        ui.openLink('https://t.me/share/url?url=' + encodeURIComponent(link) + '&text=' + encodeURIComponent(S('app_share_text')));
      }, 'share'));
      body.appendChild(ui.button(S('app_copy'), 'btn--ghost btn--block', () => ui.copyText(link), 'copy'));
    });
  }

  function openFromLink() {
    let id = null;
    try {
      const q = new URLSearchParams(location.search).get('p');
      const sp = K.tg && K.tg.initDataUnsafe && K.tg.initDataUnsafe.start_param;
      const raw = q || (sp && /^p\d+$/.test(sp) ? sp.slice(1) : null);
      if (raw && /^\d{1,11}$/.test(raw)) id = Number(raw);
    } catch (_) { id = null; }
    if (!id || (state.user && id === state.user.id) || luxe.linkOpened) return;
    luxe.linkOpened = true;
    api('/api/people/' + id).then((d) => K.social.openPerson(d.person), () => toast(S('app_err_not_found'), 'error'));
  }

  /* ------------------------------------------------------ chat look */

  function applyLook() {
    const room = $('chat-room');
    if (!room) return;
    let wall = luxe.prefs.wall in WALLS ? luxe.prefs.wall : 'none';
    let bub = luxe.prefs.bubbles in BUBBLES ? luxe.prefs.bubbles : 'classic';
    if (WALLS[wall] && !premium()) wall = 'none';
    if (BUBBLES[bub] && !premium()) bub = 'classic';
    Array.from(room.classList).filter((c) => c.startsWith('wall--') || c.startsWith('bubbles--')).forEach((c) => room.classList.remove(c));
    room.classList.add('wall--' + wall, 'bubbles--' + bub);
  }

  function lookSheet() {
    K.openSheet(S('app_chat_look'), (body) => {
      body.appendChild(el('div', 'sheet-label', S('app_wallpaper')));
      const walls = el('div', 'wall-picker');
      Object.entries(WALLS).forEach(([code, prem]) => {
        const b = el('button', 'wall-pick wall--' + code + (luxe.prefs.wall === code ? ' is-active' : ''));
        b.type = 'button';
        b.appendChild(el('span', null, S('app_wall_' + code)));
        if (prem) { const l = el('i', 'avatar-pick__lock'); l.appendChild(icon('crown')); b.appendChild(l); }
        b.addEventListener('click', () => {
          if (prem && !premium()) { needPremium(S('app_wallpaper'), S('app_look_premium')); return; }
          luxe.prefs.wall = code;
          savePrefs();
          applyLook();
          walls.querySelectorAll('.wall-pick').forEach((x) => x.classList.toggle('is-active', x === b));
          haptic('select');
        });
        walls.appendChild(b);
      });
      body.appendChild(walls);
      body.appendChild(el('div', 'sheet-label', S('app_bubble_style')));
      body.appendChild(ui.chips(Object.keys(BUBBLES).map((c) => [c, S('app_bubbles_' + c) + (BUBBLES[c] && !premium() ? ' 👑' : '')]), luxe.prefs.bubbles, (v) => {
        if (BUBBLES[v] && !premium()) { needPremium(S('app_bubble_style'), S('app_look_premium')); return; }
        luxe.prefs.bubbles = v;
        savePrefs();
        applyLook();
      }));
      const list = el('div', 'list');
      list.appendChild(ui.toggleRow(S('app_effects'), S('app_effects_sub'), luxe.prefs.effects !== false, (v) => { luxe.prefs.effects = v; savePrefs(); if (v) fx(['🎉', '✨'], 12); }));
      body.appendChild(list);
    });
  }

  /* ------------------------------------------------------ chat extras */

  function plusTiles(tile) {
    // v9: truth or dare / would you rather live in the games menu (K.gamesSheet)
    if (!K.gamesSheet) {
      tile('🎭', S('app_game_tod'), todSheet);
      tile('🤔', S('app_game_wyr'), () => K.send({ type: 'game', game: 'wyr' }));
    }
    tile('eye-off', S('app_spoiler'), armSpoiler);
    tile('😀', S('app_emoji'), emojiSheet);
    tile('list', S('app_phrases'), phrasesSheet);
    tile('search', S('app_chat_search'), searchSheet);
    tile('gift', S('app_send_gift'), () => giftSheet(state.partner));
    tile('✨', S('app_super_reaction'), () => {
      if (!premium()) { needPremium(S('app_super_reaction'), S('app_burst_premium')); return; }
      burstSheet();
    }, !premium());
    tile('image', S('app_chat_look'), lookSheet);
  }

  function todSheet() {
    K.openSheet(S('app_game_tod'), (body) => {
      body.appendChild(el('p', 'sheet-sub', S('app_tod_pick')));
      const row = el('div', 'rps-row');
      [['truth', '🗣️'], ['dare', '🔥'], ['random', '🎲']].forEach(([mode, e]) => {
        const b = el('button', 'rps-btn');
        b.type = 'button';
        b.append(el('b', null, e), el('span', null, S('app_tod_' + mode)));
        b.addEventListener('click', () => {
          K.closeSheet();
          K.send(mode === 'random' ? { type: 'game', game: 'tod' } : { type: 'game', game: 'tod', mode });
          haptic('medium');
        });
        row.appendChild(b);
      });
      body.appendChild(row);
    });
  }

  function burstSheet() {
    K.openSheet(S('app_super_reaction'), (body) => {
      body.appendChild(el('p', 'sheet-sub', S('app_burst_sub')));
      const grid = el('div', 'emoji-grid emoji-grid--big');
      BURSTS.forEach((e) => {
        const b = el('button', 'emoji-btn', e);
        b.type = 'button';
        b.addEventListener('click', () => { K.closeSheet(); K.send({ type: 'burst', emoji: e }); haptic('heavy'); });
        grid.appendChild(b);
      });
      body.appendChild(grid);
    });
  }

  function insertText(text) {
    const input = K.input();
    const start = input.selectionStart != null ? input.selectionStart : input.value.length;
    const end = input.selectionEnd != null ? input.selectionEnd : input.value.length;
    input.value = (input.value.slice(0, start) + text + input.value.slice(end)).slice(0, 2000);
    const pos = Math.min(input.value.length, start + text.length);
    try { input.setSelectionRange(pos, pos); } catch (_) { /* ignore */ }
    K.autoGrow();
    saveDraft();
  }

  function emojiSheet() {
    K.openSheet(S('app_emoji'), (body) => {
      const grid = el('div', 'emoji-grid');
      EMOJI.forEach((e) => {
        const b = el('button', 'emoji-btn', e);
        b.type = 'button';
        b.addEventListener('click', () => { insertText(e); haptic('light'); });
        grid.appendChild(b);
      });
      body.appendChild(grid);
      body.appendChild(ui.button(S('app_done'), 'btn--primary btn--block', () => { K.closeSheet(); K.input().focus(); }, 'check'));
    });
  }

  function phrasesSheet() {
    const limit = premium() ? PHRASES_PREMIUM : PHRASES_FREE;
    K.openSheet(S('app_phrases'), (body) => {
      body.appendChild(el('p', 'sheet-sub', S('app_phrases_sub', { n: limit })));
      const list = el('div', 'phrase-list');
      const render = () => {
        list.textContent = '';
        if (!luxe.prefs.phrases.length) list.appendChild(el('p', 'tiny muted center', S('app_phrases_empty')));
        luxe.prefs.phrases.forEach((text, i) => {
          const row = el('div', 'phrase');
          const use = el('button', 'phrase__text', text);
          use.type = 'button';
          use.addEventListener('click', () => { K.closeSheet(); insertText(text); K.input().focus(); });
          const del = el('button', 'icon-btn phrase__del');
          del.type = 'button';
          del.appendChild(icon('close'));
          del.addEventListener('click', () => { luxe.prefs.phrases.splice(i, 1); savePrefs(); render(); haptic('light'); });
          row.append(use, del);
          list.appendChild(row);
        });
      };
      render();
      body.appendChild(list);
      const input = ui.textInput('', 200, S('app_phrase_ph'));
      body.appendChild(input);
      body.appendChild(ui.button(S('app_phrase_add'), 'btn--soft btn--block', () => {
        const text = input.value.trim();
        if (!text) return;
        if (luxe.prefs.phrases.length >= limit) {
          if (!premium()) needPremium(S('app_phrases'), S('app_phrases_premium', { n: PHRASES_PREMIUM }));
          else toast(S('app_err_too_many'), 'error');
          return;
        }
        luxe.prefs.phrases.push(text);
        savePrefs();
        input.value = '';
        render();
        haptic('success');
      }, 'plus'));
    });
  }

  function flash(m) {
    if (!m || !m.el) return;
    m.el.scrollIntoView({ block: 'center', behavior: 'smooth' });
    m.el.classList.remove('is-flash');
    void m.el.offsetWidth;
    m.el.classList.add('is-flash');
  }

  function searchSheet() {
    K.openSheet(S('app_chat_search'), (body) => {
      const input = ui.textInput('', 60, S('app_chat_search_ph'), 'search');
      const results = el('div', 'search-results');
      body.append(input, results);
      const run = () => {
        const q = input.value.trim().toLowerCase();
        results.textContent = '';
        if (q.length < 2) return;
        const hits = state.messages.filter((m) => (m.kind === 'text' || m.kind === 'image') && !m.gone && m.text && m.text.toLowerCase().includes(q)).slice(-30).reverse();
        if (!hits.length) { results.appendChild(el('p', 'tiny muted center', S('app_chat_search_none'))); return; }
        hits.forEach((m) => {
          const b = el('button', 'search-hit');
          b.type = 'button';
          b.append(el('b', null, m.dir === 'out' ? S('app_you') : K.social.displayName(state.partner)), el('span', null, m.text.slice(0, 120)), el('small', null, K.fmtTime(m.ts)));
          b.addEventListener('click', () => { K.closeSheet(); flash(m); });
          results.appendChild(b);
        });
      };
      input.addEventListener('input', run);
      setTimeout(() => input.focus(), 250);
    });
  }

  /* spoilers */
  function armSpoiler() {
    luxe.nextSpoiler = !luxe.nextSpoiler;
    const field = document.querySelector('.composer__field');
    if (field) field.classList.toggle('is-spoiler', luxe.nextSpoiler);
    toast(S(luxe.nextSpoiler ? 'app_spoiler_on' : 'app_spoiler_off'));
    if (luxe.nextSpoiler) K.input().focus();
  }
  K.takeSendOptions = () => {
    const opts = { spoiler: luxe.nextSpoiler };
    if (luxe.nextSpoiler) {
      luxe.nextSpoiler = false;
      const field = document.querySelector('.composer__field');
      if (field) field.classList.remove('is-spoiler');
    }
    return opts;
  };

  const baseDecorate = K.decorateMessage;
  K.decorateMessage = (m) => {
    if (baseDecorate) baseDecorate(m);
    if (m.spoiler && m.kind === 'text' && m.bubble) {
      m.bubble.classList.add('bubble--spoiler');
      if (m.dir === 'in' && !m.revealed) {
        m.bubble.classList.add('is-veiled');
        m.bubble.addEventListener('click', () => {
          if (!m.bubble.classList.contains('is-veiled')) return;
          m.bubble.classList.remove('is-veiled');
          m.revealed = true;
          haptic('light');
        });
      }
    }
    if (luxe.pinned && m.id === luxe.pinned.id && m.el) m.el.classList.add('is-pinned');
  };

  /* pins */
  function pinKey() { return state.matchId ? 'kiut.pin.' + state.matchId : null; }

  function renderPin() {
    let bar = $('pin-bar');
    const head = document.querySelector('#chat-room .chat-head');
    if (!bar && head) {
      bar = el('button', 'pin-bar');
      bar.id = 'pin-bar';
      bar.type = 'button';
      head.after(bar);
      bar.addEventListener('click', (e) => {
        if (e.target.closest('.pin-bar__close')) { K.send({ type: 'pin', id: null }); return; }
        const m = luxe.pinned && state.messages.find((x) => x.id === luxe.pinned.id);
        if (m) flash(m);
      });
    }
    if (!bar) return;
    bar.textContent = '';
    bar.hidden = !(luxe.pinned && state.chat === 'chat');
    document.querySelectorAll('.msg.is-pinned').forEach((x) => x.classList.remove('is-pinned'));
    if (bar.hidden) return;
    const m = state.messages.find((x) => x.id === luxe.pinned.id);
    if (m && m.el) m.el.classList.add('is-pinned');
    const text = el('span', 'pin-bar__text');
    text.append(el('b', null, S('app_pinned')), el('small', null, luxe.pinned.text || S('app_photo')));
    const close = el('span', 'icon-btn pin-bar__close');
    close.appendChild(icon('close'));
    bar.append(icon('pin'), text, close);
  }

  function setPinned(id, text) {
    luxe.pinned = id == null ? null : { id, text };
    const key = pinKey();
    if (key) ss(key, luxe.pinned ? JSON.stringify(luxe.pinned) : null);
    renderPin();
  }

  function messageActions(body, m) {
    const isPinned = luxe.pinned && luxe.pinned.id === m.id;
    body.appendChild(K.actionButton('pin', S(isPinned ? 'app_unpin' : 'app_pin'), () => {
      K.closeSheet();
      const preview = (m.kind === 'image' ? S('app_photo') : m.kind === 'voice' ? '🎤 ' + S('app_voice')
        : m.kind === 'sticker' ? (K.stickerEmoji ? K.stickerEmoji(m.text) : '🙂') + ' ' + S('app_sticker')
          : (m.spoiler ? '••••••' : (m.text || ''))).slice(0, 120);
      K.send(isPinned ? { type: 'pin', id: null } : { type: 'pin', id: m.id, text: preview });
    }));
  }

  /* drafts */
  function draftKey() { return state.matchId ? 'kiut.draft.' + state.matchId : null; }
  function saveDraft() {
    const key = draftKey();
    if (key) ss(key, K.input().value || null);
  }
  function restoreDraft() {
    const key = draftKey();
    const input = K.input();
    if (!key || input.value) return;
    const saved = ss(key);
    if (saved) { input.value = saved; K.autoGrow(); }
  }

  /* timer */
  function startKey(matchId) { return 'kiut.start.' + matchId; }
  function chatStart(matchId) {
    if (!matchId) return null;
    let t = Number(ss(startKey(matchId)));
    if (!t) { t = Date.now(); ss(startKey(matchId), String(t)); }
    return t;
  }
  function fmtDuration(ms) {
    const s = Math.max(0, Math.floor(ms / 1000));
    const h = Math.floor(s / 3600);
    const mm = String(Math.floor((s % 3600) / 60)).padStart(2, '0');
    const sec = String(s % 60).padStart(2, '0');
    return h ? h + ':' + mm + ':' + sec : mm + ':' + sec;
  }
  function tickTimer() {
    let pill = $('chat-timer');
    const more = $('chat-more');
    if (!pill && more) {
      pill = el('span', 'chat-timer');
      pill.id = 'chat-timer';
      more.before(pill);
    }
    if (!pill) return;
    const hide = state.chat !== 'chat' || !state.matchId;
    if (pill.hidden !== hide) pill.hidden = hide;
    // v10: no layout work while the app is in the background or no chat is open
    if (hide || document.hidden) return;
    const text = fmtDuration(Date.now() - chatStart(state.matchId));
    if (pill.textContent !== text) pill.textContent = text;
  }

  /* summary card when a chat ends */
  function summary(matchId) {
    const box = $('ended-extra');
    if (!box || !matchId) return;
    const msgs = state.messages;
    const out = msgs.filter((m) => m.dir === 'out' && m.kind !== 'event').length;
    const inc = msgs.filter((m) => m.dir === 'in').length;
    const games = msgs.filter((m) => m.kind === 'event').length;
    const reactions = msgs.reduce((n, m) => n + Object.values(m.reactions || {}).filter(Boolean).length, 0);
    const start = Number(ss(startKey(matchId)));
    ss(startKey(matchId), null);
    ss('kiut.pin.' + matchId, null);
    ss('kiut.draft.' + matchId, null);
    if (!out && !inc) return;
    const card = el('div', 'chat-summary');
    card.appendChild(el('b', 'chat-summary__title', S('app_summary_title')));
    const grid = el('div', 'chat-summary__grid');
    [[start ? fmtDuration(Date.now() - start) : '—', 'app_summary_time'], [String(out), 'app_summary_sent'], [String(inc), 'app_summary_received'],
      [String(reactions), 'app_summary_reactions'], [String(games), 'app_summary_games']].forEach(([v, k]) => {
      const c = el('div');
      c.append(el('b', null, v), el('small', null, S(k)));
      grid.appendChild(c);
    });
    card.appendChild(grid);
    box.prepend(card);
  }

  /* event cards: truth or dare, would you rather */
  const baseRender = K.renderEvent;
  K.renderEvent = (m) => {
    const x = m.extra || {};
    if (x.game === 'tod') {
      const card = el('div', 'event-card event-card--tod is-' + x.mode);
      card.appendChild(el('small', 'event-card__label', (x.mode === 'dare' ? '🔥 ' : '🗣️ ') + S('app_tod_' + x.mode)));
      card.appendChild(el('b', 'event-card__q', S('app_' + x.mode + '_' + x.value)));
      card.appendChild(el('small', 'event-card__by', x.by === 'you' ? S('app_you') : K.social.displayName(state.partner)));
      return card;
    }
    if (x.game === 'wyr') return wyrCard(m);
    return baseRender(m);
  };

  function wyrCard(m) {
    const x = m.extra;
    const votes = x.votes || {};
    const card = el('div', 'event-card event-card--wyr');
    card.appendChild(el('small', 'event-card__label', '🤔 ' + S('app_game_wyr')));
    const row = el('div', 'wyr');
    ['a', 'b'].forEach((pick) => {
      const b = el('button', 'wyr__opt' + (votes.you === pick ? ' is-mine' : ''));
      b.type = 'button';
      b.appendChild(el('span', null, S('app_wyr_' + x.value + '_' + pick)));
      const marks = el('span', 'wyr__marks');
      if (votes.you === pick) marks.appendChild(el('i', 'wyr__mark', S('app_you')));
      if (votes.partner === pick && votes.you) marks.appendChild(el('i', 'wyr__mark wyr__mark--p', K.social.displayName(state.partner)));
      b.appendChild(marks);
      b.addEventListener('click', () => {
        if (state.chat !== 'chat' || votes.you || m.id == null) return;
        K.send({ type: 'wyr_vote', id: m.id, pick });
        haptic('select');
      });
      row.appendChild(b);
      if (pick === 'a') row.appendChild(el('b', 'wyr__or', S('app_or')));
    });
    card.appendChild(row);
    if (votes.you && votes.partner) {
      card.appendChild(el('b', 'event-card__result is-' + (votes.you === votes.partner ? 'win' : 'draw'), S(votes.you === votes.partner ? 'app_wyr_same' : 'app_wyr_diff')));
    } else if (votes.partner && !votes.you) {
      card.appendChild(el('small', 'event-card__by', S('app_wyr_partner_voted')));
    } else if (votes.you) {
      card.appendChild(el('small', 'event-card__by', S('app_wyr_waiting')));
    }
    return card;
  }

  function onWyrVote(msg) {
    const m = state.messages.find((x) => x.id === msg.id && x.extra && x.extra.game === 'wyr');
    if (!m) return;
    m.extra.votes = Object.assign({}, m.extra.votes, { [msg.by]: msg.pick });
    if (m.el) { m.el.textContent = ''; m.el.appendChild(wyrCard(m)); }
    K.persist();
    if (msg.by === 'partner') haptic('light');
    const v = m.extra.votes;
    if (v.you && v.partner && v.you === v.partner) fx(['💞', '✨'], 14);
  }

  /* -------------------------------------------------------------- home */

  function renderHome() {
    const daily = $('home-daily');
    if (!daily || !state.user || !state.user.registered) return;
    let box = $('luxe-home');
    if (!box) {
      box = el('div', 'luxe-home');
      box.id = 'luxe-home';
      daily.after(box);
    }
    box.textContent = '';
    // Lucky spin
    const spin = el('button', 'lux-card lux-card--spin');
    spin.type = 'button';
    const wheelMini = el('span', 'lux-card__wheel');
    wheelMini.appendChild(el('i', null, '🎡'));
    const t = el('span', 'lux-card__text');
    const left = luxe.spin ? luxe.spin.left : null;
    t.append(el('b', null, S('app_spin_title')), el('small', null, left == null ? S('app_spin_sub') : (left ? S('app_spin_left', { n: left }) : S('app_spin_tomorrow'))));
    spin.append(wheelMini, t);
    if (left) spin.appendChild(el('span', 'lux-card__dot'));
    spin.addEventListener('click', openSpin);
    box.appendChild(spin);
    // Question of the day
    const n = (Math.floor((Date.now() + 5 * 3600000) / 86400000) % 30) + 1;
    const q = el('div', 'lux-card lux-card--qotd');
    q.append(el('small', 'lux-card__label', '💭 ' + S('app_qotd')), el('b', 'lux-card__q', S('app_ice_' + n)));
    const go = ui.button(S('app_qotd_go'), 'btn--soft btn--sm', () => {
      luxe.qotdPending = S('app_ice_' + n);
      K.startSearch();
    }, 'chat');
    q.appendChild(go);
    box.appendChild(q);
  }

  async function loadSpin() {
    try { luxe.spin = await api('/api/me/spin'); renderHome(); } catch (_) { /* offline */ }
  }

  function openSpin() {
    const status = luxe.spin || { left: 0, prizes: [5, 10, 15, 20, 30, 50, 100] };
    K.openSheet(S('app_spin_title'), (body) => {
      body.appendChild(el('p', 'sheet-sub center', S(premium() ? 'app_spin_rules_premium' : 'app_spin_rules')));
      const stage = el('div', 'wheel-stage');
      const wheel = el('div', 'wheel');
      const n = status.prizes.length;
      status.prizes.forEach((p, i) => {
        const label = el('span', 'wheel__label', String(p));
        label.style.transform = 'rotate(' + ((i + 0.5) * 360 / n) + 'deg) translateY(calc(min(78vw, 280px) * -0.36))';
        wheel.appendChild(label);
      });
      stage.append(wheel, el('i', 'wheel__pointer'), el('b', 'wheel__hub', '★'));
      body.appendChild(stage);
      const result = el('p', 'wheel-result');
      body.appendChild(result);
      let spun = 0;
      const btn = ui.button(status.left ? S('app_spin_go') : S('app_spin_tomorrow'), 'btn--primary btn--block', () => ui.busy(btn, async () => {
        const r = await api('/api/me/spin', {});
        luxe.spin = r;
        const slice = 360 / n;
        spun += 360 * 5 + (360 - (r.index + 0.5) * slice) - (spun % 360);
        wheel.style.transform = 'rotate(' + spun + 'deg)';
        haptic('medium');
        await new Promise((res) => setTimeout(res, 4200));
        result.textContent = S('app_spin_won', { n: r.prize });
        result.classList.add('is-on');
        setPoints(r.points);
        fx(r.prize >= 50 ? ['💰', '⭐', '✨', '🎉'] : ['⭐', '✨'], r.prize >= 50 ? 34 : 18);
        haptic('success');
        btn.querySelector('span').textContent = r.left ? S('app_spin_again') : S('app_spin_tomorrow');
        renderHome();
        if (!r.left) setTimeout(() => { btn.disabled = true; }, 0);
      }), 'sparkle');
      if (!status.left) btn.disabled = true;
      body.appendChild(btn);
    });
  }

  /* ------------------------------------------------------- level up */

  function checkLevel(show) {
    if (!show || !show.level) return;
    let prev = 0;
    try { prev = Number(localStorage.getItem('kiut.level') || 0); } catch (_) { prev = 0; }
    const now = show.level.level;
    try { localStorage.setItem('kiut.level', String(now)); } catch (_) { /* ignore */ }
    if (prev && now > prev) {
      setTimeout(() => { fx(['⭐', '🏆', '✨', '🎉'], 30); toast(S('app_level_up', { n: now }), 'success'); haptic('success'); }, 600);
    }
  }

  /* ---------------------------------------------------------- hooks */

  K.hooks.ws.push((msg) => {
    switch (msg.type) {
      case 'message': if (msg.kind === 'text') effectFor(msg.text); break;
      case 'pin':
        setPinned(msg.id, msg.text);
        K.addSystem(S(msg.id == null ? 'app_unpinned_by' : 'app_pinned_by', { who: msg.by === 'you' ? S('app_you') : K.social.displayName(state.partner) }));
        break;
      case 'burst': fx(msg.emoji, 36); haptic(msg.by === 'you' ? 'medium' : 'heavy'); break;
      case 'wyr_vote': onWyrVote(msg); break;
      case 'gift': {
        const name = msg.from ? K.social.displayName(msg.from) : S('app_secret_admirer');
        const n = msg.count > 1 ? msg.count : 1;
        const label = (GIFTS[msg.gift] || '🎁') + (n > 1 ? ' ×' + n : '');
        fx(Array(Math.min(n, 8)).fill(GIFTS[msg.gift] || '🎁').concat(['✨']), Math.min(24 + n * 2, 70));
        haptic('success');
        toast(S('app_gift_received', { name, gift: label }), 'success');
        if (state.chat === 'chat' && msg.from && state.partner && msg.from.id === state.partner.id) {
          K.addSystem(S('app_gift_received_chat', { gift: label }));
        }
        K.social.loadMe();
        break;
      }
      case 'ended': renderPin(); break;
      default: break;
    }
  });

  // v6: a chat was opened from the list: its own pin, draft and timer.
  K.hooks.open.push((chat, fresh) => {
    try { luxe.pinned = JSON.parse(ss(pinKey()) || 'null'); } catch (_) { luxe.pinned = null; }
    renderPin();
    chatStart(chat.id);
    tickTimer();
    restoreDraft();
    if (fresh) {
      const intro = document.querySelector('#messages .intro-card');
      if (intro && !intro.querySelector('.compat')) {
        const meter = compatMeter(chat.partner);
        if (meter) intro.appendChild(meter);
      }
    }
    if (luxe.qotdPending) {
      const input = K.input();
      if (!input.value) { input.value = luxe.qotdPending; K.autoGrow(); }
      luxe.qotdPending = null;
    }
  });
  K.hooks.leave.push(() => {
    saveDraft();
    luxe.pinned = null;
    luxe.nextSpoiler = false;
    const field = document.querySelector('.composer__field');
    if (field) field.classList.remove('is-spoiler');
    renderPin();
  });
  K.hooks.sent.push((m) => { effectFor(m.text); saveDraft(); });
  K.hooks.ended.push((by, matchId) => {
    luxe.pinned = null;
    luxe.nextSpoiler = false;
    const field = document.querySelector('.composer__field');
    if (field) field.classList.remove('is-spoiler');
    summary(matchId);
    renderPin();
    tickTimer();
  });
  K.hooks.main.push(() => { applyLook(); renderHome(); loadSpin(); openFromLink(); });
  K.hooks.lang.push(() => { renderHub(); renderHome(); renderPin(); });
  K.hooks.profile.push(() => { applyLook(); });

  document.addEventListener('DOMContentLoaded', () => {
    const input = $('input');
    if (input) input.addEventListener('input', saveDraft);
    setInterval(tickTimer, 1000);
  });

  K.luxe = {
    moodEmoji, seenText, coverize, personExtras, personActions, editorSection, plusTiles, messageActions,
    GIFTS, giftSheet, openGifts, openViews, openLeaderboard, shareProfile, lookSheet, boostSheet, fx, todSheet,
    onMe(data) { luxe.me = data; renderHub(); checkLevel(data.showcase); applyLook(); },
  };
})();
