/* KIUT Anonymous v24.2 — Mafia: the live party game (Mini App). The bot is the host.
 * Everyone can open a game ("Play"); admins open the prize games. The server deals the roles and
 * runs the timers; this page shows only what the person may know and sends their moves.
 * Animations: night / morning / vote overlays, the role card flip, deaths, confetti for winners.
 * Updates come over the WebSocket ({type:"mafia"} = the whole view, {type:"mafia_msg"} = a line).
 * Admin panel: "Mafia" (prize games, group rewards, history) and "Gift to everyone". */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, icon, haptic, toast, api, ui } = K;
  const ROLE_EMOJI = { civilian: '👨‍💼', mafia: '🤵', don: '🎩', doctor: '👨‍⚕️', detective: '🕵️', lover: '💃', maniac: '🔪', suicide: '🤡' };
  const ROLE_ORDER = ['civilian', 'don', 'mafia', 'detective', 'doctor', 'lover', 'maniac', 'suicide'];
  const PHASE_EMOJI = { lobby: '📝', night: '🌙', day: '☀️', vote: '🗳', end: '🏁', finished: '🏁', cancelled: '❌' };
  const fmt = (n) => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
  const giftEmoji = (code) => (K.luxe && K.luxe.GIFTS && K.luxe.GIFTS[code]) || '🎁';
  const reduced = () => window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  let st = null; // the last view from the server
  let skew = 0; // server clock - phone clock (ms)
  let view = null; // the open game page
  let tick = null;
  let roleHidden = false;
  // what this phone has already shown (animations run once per change)
  const seen = { phaseKey: '', dead: new Set(), revealed: 0, notes: 0, result: 0 };

  const live = () => !!(st && st.game && (st.game.status === 'lobby' || st.game.status === 'running'));
  const playerName = (p) => (p && p.name) || S('app_mf_player', { n: p ? p.seat : '?' });
  const roleName = (r) => S('app_mf_role_' + r);

  function setState(next) {
    if (!next) return;
    if (st && st.game && next.game && st.game.id === next.game.id && next.game.v < st.game.v) return; // an older view
    const before = st;
    st = next;
    if (next.game && next.game.now) skew = next.game.now - Date.now();
    paintHome();
    if (view) {
      render();
      animateChanges(before);
    }
  }

  async function load() {
    const s = await api('/api/mafia');
    setState(s);
    return s;
  }

  /* ------------------------------------------------------------ home card (always there) */

  function paintHome() {
    const card = $('home-mafia');
    if (!card) return;
    card.hidden = false;
    const g = st && st.game;
    let sub;
    let action;
    if (g && g.status === 'lobby') {
      sub = S('app_mf_home_lobby', { n: g.players_n });
      action = S('app_mf_join_short');
    } else if (g && g.status === 'running') {
      sub = S('app_mf_home_running', { phase: S('app_mf_phase_' + g.phase), round: g.round });
      action = PHASE_EMOJI[g.phase] || '🎭';
    } else {
      sub = S('app_mf_home_none');
      action = S('app_mf_play_short');
    }
    $('home-mafia-sub').textContent = sub;
    $('home-mafia-action').textContent = action;
    card.classList.toggle('is-live', live());
  }

  /* ------------------------------------------------------------ helpers */

  function rewardChips(g) {
    const box = el('div', 'qs-rewards');
    const r = g.rewards || {};
    if (g.community) {
      box.appendChild(el('span', 'qs-chip qs-chip--points', '🏆 ' + S('app_mf_free_prize', { n: fmt(g.free_points), min: g.free_min_players })));
      return box;
    }
    if (r.points) box.appendChild(el('span', 'qs-chip qs-chip--points', '🏆 +' + fmt(r.points) + ' ' + S('app_pts')));
    if (r.premium_days) box.appendChild(el('span', 'qs-chip qs-chip--premium', '👑 ' + S('app_qs_premium_days', { n: r.premium_days })));
    if (r.gift) box.appendChild(el('span', 'qs-chip qs-chip--gift', giftEmoji(r.gift) + ' ' + S('app_qs_gift')));
    if (g.play_points) box.appendChild(el('span', 'qs-chip mf-chip--play', '🎲 +' + fmt(g.play_points) + ' ' + S('app_mf_for_playing')));
    return box;
  }

  function left() {
    if (!st || !st.game || !st.game.ends_at) return null;
    return Math.max(0, Math.round((st.game.ends_at - (Date.now() + skew)) / 1000));
  }

  function clock(sec) {
    if (sec == null) return '';
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return m + ':' + (s < 10 ? '0' : '') + s;
  }

  async function send(path, payload, btn) {
    return ui.busy(btn, async () => {
      const res = await api(path, payload || {});
      if (res && res.game !== undefined) setState(res);
      return res;
    });
  }

  function inviteLink() {
    const bot = K.state.config && K.state.config.bot_username;
    return bot ? 'https://t.me/' + bot + '?start=mafia' : '';
  }

  function invite() {
    const link = inviteLink();
    if (!link) return;
    haptic('light');
    ui.openLink('https://t.me/share/url?url=' + encodeURIComponent(link) + '&text=' + encodeURIComponent(S('app_mf_invite_text')));
  }

  function eventText(e) {
    const name = e.name || S('app_mf_player', { n: e.seat });
    const role = e.role ? roleName(e.role) : '';
    switch (e.k) {
      case 'start': return S('app_mf_ev_start', { n: e.n, mafia: e.mafia })
        + (e.roles && e.roles.length ? ' ' + S('app_mf_in_game_roles', { roles: e.roles.map((r) => ROLE_EMOJI[r] + ' ' + roleName(r)).join(', ') }) : '');
      case 'night': return S('app_mf_ev_night', { round: e.round });
      case 'kill': return S(e.by === 'maniac' ? 'app_mf_ev_kill_maniac' : 'app_mf_ev_kill', { name, role });
      case 'saved': return S('app_mf_ev_saved');
      case 'quiet': return S('app_mf_ev_quiet');
      case 'day': return S('app_mf_ev_day', { round: e.round });
      case 'vote': return S('app_mf_ev_vote');
      case 'lynch': return S('app_mf_ev_lynch', { name, role });
      case 'suicide_win': return S('app_mf_ev_suicide_win', { name });
      case 'no_lynch': return S('app_mf_ev_no_lynch');
      case 'kicked': return S('app_mf_ev_kicked', { name, role });
      default: return '';
    }
  }

  /* ------------------------------------------------------------ animations */

  // A full-screen moment: "🌙 Night 2", "☀️ Morning", "🗳 Vote!", the role card, the result.
  function overlay(cls, build, ms) {
    if (reduced()) ms = Math.min(ms, 900);
    const layer = el('div', 'mf-overlay ' + cls);
    build(layer);
    document.body.appendChild(layer);
    requestAnimationFrame(() => layer.classList.add('is-on'));
    const close = () => { layer.classList.remove('is-on'); layer.classList.add('is-off'); setTimeout(() => layer.remove(), 450); };
    layer.addEventListener('click', close);
    if (ms) setTimeout(close, ms);
    return { layer, close };
  }

  function phaseOverlay(phase, round) {
    const icons = { night: '🌙', day: '☀️', vote: '🗳' };
    overlay('mf-overlay--' + phase, (layer) => {
      if (phase === 'night') {
        const sky = el('div', 'mf-sky');
        for (let i = 0; i < 28; i += 1) {
          const s = el('i');
          s.style.left = Math.random() * 100 + '%';
          s.style.top = Math.random() * 70 + '%';
          s.style.animationDelay = (Math.random() * 1.5).toFixed(2) + 's';
          sky.appendChild(s);
        }
        layer.appendChild(sky);
      }
      if (phase === 'day') layer.appendChild(el('div', 'mf-rays'));
      layer.appendChild(el('div', 'mf-overlay__icon', icons[phase] || '🎭'));
      layer.appendChild(el('b', 'mf-overlay__title', S('app_mf_overlay_' + phase, { round })));
      layer.appendChild(el('small', 'mf-overlay__sub', S('app_mf_overlay_' + phase + '_sub')));
    }, 1900);
    haptic(phase === 'night' ? 'warning' : 'light');
  }

  function roleReveal(me) {
    const { close } = overlay('mf-overlay--role', (layer) => {
      layer.appendChild(el('small', 'mf-overlay__sub', S('app_mf_role_reveal_title')));
      const card = el('div', 'mf-flip');
      const inner = el('div', 'mf-flip__inner');
      const back = el('div', 'mf-flip__face mf-flip__back', '🂠');
      const front = el('div', 'mf-flip__face mf-flip__front mf-flip__front--' + me.team);
      front.append(el('span', 'mf-flip__emoji', ROLE_EMOJI[me.role] || '🎭'), el('b', null, roleName(me.role)),
        el('small', null, S('app_mf_hint_role_' + me.role)));
      inner.append(back, front);
      card.appendChild(inner);
      layer.appendChild(card);
      layer.appendChild(ui.button(S('app_mf_role_reveal_ok'), 'btn--primary', () => close()));
      setTimeout(() => card.classList.add('is-flipped'), reduced() ? 50 : 700);
    }, 0);
    haptic('success');
  }

  function confetti() {
    if (reduced()) return;
    const layer = el('div', 'mf-confetti');
    const colors = ['#FFD166', '#EF476F', '#06D6A0', '#118AB2', '#8B5CF6', '#FF8A3D'];
    for (let i = 0; i < 90; i += 1) {
      const p = el('i');
      p.style.left = Math.random() * 100 + '%';
      p.style.background = colors[i % colors.length];
      p.style.animationDelay = (Math.random() * 0.8).toFixed(2) + 's';
      p.style.animationDuration = (2.2 + Math.random() * 1.6).toFixed(2) + 's';
      p.style.setProperty('--r', (Math.random() * 720 - 360).toFixed(0) + 'deg');
      layer.appendChild(p);
    }
    document.body.appendChild(layer);
    setTimeout(() => layer.remove(), 4500);
  }

  function resultOverlay(r) {
    const mine = r.winners.some((w) => w.me);
    overlay('mf-overlay--end ' + (mine ? 'is-win' : 'is-lose'), (layer) => {
      layer.appendChild(el('div', 'mf-overlay__icon mf-trophy', r.cancelled ? '❌' : mine ? '🏆' : r.winner === 'mafia' ? '🤵' : r.winner === 'maniac' ? '🔪' : '🏙'));
      layer.appendChild(el('b', 'mf-overlay__title', r.cancelled ? S('app_mf_cancelled') : mine ? S('app_mf_you_won') : winTitle(r.winner)));
      if (!r.cancelled && !mine && r.played) layer.appendChild(el('small', 'mf-overlay__sub', S('app_mf_you_lost')));
    }, 3200);
    if (mine) { confetti(); haptic('success'); } else haptic('warning');
  }

  function winTitle(w) {
    return w === 'town' ? S('app_mf_win_town') : w === 'mafia' ? S('app_mf_win_mafia') : w === 'maniac' ? S('app_mf_win_maniac') : S('app_mf_draw');
  }

  // Compare the new view with the one before: run each animation once.
  function animateChanges(before) {
    const g = st.game;
    if (!g) return;
    if (st.result && seen.result !== g.id) {
      seen.result = g.id;
      if (before && before.game && before.game.id === g.id && before.game.status === 'running') resultOverlay(st.result);
      return;
    }
    if (g.status !== 'running') return;
    const me = st.me;
    if (me && me.role && seen.revealed !== g.id) {
      seen.revealed = g.id;
      roleReveal(me);
    } else {
      const key = g.id + ':' + g.phase + ':' + g.round;
      if (seen.phaseKey && seen.phaseKey !== key) phaseOverlay(g.phase, g.round);
      seen.phaseKey = key;
    }
    if (!seen.phaseKey) seen.phaseKey = g.id + ':' + g.phase + ':' + g.round;
    // deaths: the tile shakes and turns grey once
    st.players.forEach((p) => {
      const id = g.id + ':' + p.seat;
      if (!p.alive && !seen.dead.has(id)) {
        seen.dead.add(id);
        const tile = view && view.main.querySelector('[data-seat="' + p.seat + '"]');
        if (tile) tile.classList.add('is-dying');
        if (p.me) { haptic('error'); toast('💀 ' + S('app_mf_you_dead'), 'error'); }
      }
    });
    // private news: the detective's answer, "the lover kept you busy"
    const notes = (me && me.notes) || [];
    if (notes.length > seen.notes) {
      notes.slice(seen.notes).forEach((n) => {
        if (n.k === 'check') toast('🔎 ' + S('app_mf_note_check', { name: n.name || S('app_mf_player', { n: n.seat }), role: ROLE_EMOJI[n.role] + ' ' + roleName(n.role) }), n.role === 'don' || n.role === 'mafia' ? 'error' : 'success');
        if (n.k === 'blocked') toast('💃 ' + S('app_mf_note_blocked'));
      });
      seen.notes = notes.length;
    }
  }

  /* ------------------------------------------------------------ the game page */

  function open() {
    if (view) { view.page.close(); view = null; }
    K.openPage('🎭 ' + S('app_mf_title'), (body, page) => {
      page.el.classList.add('page--mafia');
      const hero = el('div', 'mf-hero');
      const main = el('div', 'mf-main');
      const chatBox = el('div', 'mf-chat');
      const feed = el('div', 'mf-feed');
      const form = el('form', 'mf-say');
      const input = el('input', 'mf-say__input');
      input.type = 'text';
      input.maxLength = 300;
      input.autocomplete = 'off';
      const sendBtn = el('button', 'mf-say__send');
      sendBtn.type = 'submit';
      sendBtn.appendChild(icon('send'));
      form.append(input, sendBtn);
      chatBox.append(el('div', 'section-title', S('app_mf_chat')), feed, form);
      const topBox = el('div', 'mf-top');
      body.append(hero, main, chatBox, topBox);
      form.addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const text = input.value.trim();
        if (!text) return;
        try {
          const res = await api('/api/mafia/say', { text });
          input.value = '';
          addMsg(res.msg);
        } catch (err) { ui.showError(err); }
      });
      view = { page, hero, main, feed, form, input, chatBox, topBox, lastFeed: '' };
      page.onClose = () => { view = null; clearInterval(tick); tick = null; };
      clearInterval(tick);
      tick = setInterval(paintTimer, 500);
      body.appendChild(el('p', 'fine cp-note', S('app_mf_fair')));
      if (st) render(); else main.appendChild(ui.skeleton(3));
      load().catch((err) => ui.showError(err));
      loadTop();
    });
  }

  async function loadTop() {
    if (!view) return;
    try {
      const top = await api('/api/mafia/top');
      if (!view) return;
      const box = view.topBox;
      box.textContent = '';
      const head = el('div', 'section-title', '🏆 ' + S('app_mf_top'));
      box.appendChild(head);
      const card = el('div', 'mf-card mf-top__card');
      if (top.my_wins != null) card.appendChild(el('p', 'mf-ok', S('app_mf_my_wins', { n: top.my_wins })));
      if (!top.items.length) card.appendChild(el('p', 'muted', S('app_mf_top_empty')));
      top.items.forEach((x) => {
        const row = el('div', 'mf-top__row' + (x.me ? ' is-me' : ''));
        const medal = ['🥇', '🥈', '🥉'][x.place - 1] || x.place + '.';
        row.append(el('span', 'mf-top__place', medal), el('span', 'mf-top__name', x.name || '—'),
          el('b', 'mf-top__wins', S('app_mf_wins', { n: x.wins })));
        card.appendChild(row);
      });
      box.appendChild(card);
    } catch (_) { /* the board is extra */ }
  }

  function paintTimer() {
    if (!view) return;
    const t = view.hero.querySelector('.mf-timer');
    if (t) {
      const sec = left();
      t.textContent = clock(sec);
      t.classList.toggle('is-low', sec != null && sec <= 10);
    }
  }

  function render() {
    if (!view || !st) return;
    const { hero, main } = view;
    const g = st.game;
    hero.textContent = '';
    main.textContent = '';
    view.page.el.dataset.phase = g ? (g.status === 'running' ? g.phase : g.status) : 'none';
    view.chatBox.hidden = !g || !!st.result;
    if (!g || (st.result && !live())) {
      if (st.result && g) {
        paintHero(g);
        main.appendChild(resultCard(st.result, g));
      } else {
        hero.className = 'mf-hero mf-hero--none';
        hero.append(el('div', 'mf-hero__masks', '🎭'), el('b', 'mf-hero__title', S('app_mf_title')), el('small', null, S('app_mf_none_sub')));
      }
      main.appendChild(playCard());
      main.appendChild(rulesCard());
      if (st.host) main.appendChild(hostPanel(g));
      paintFeed();
      return;
    }
    paintHero(g);
    if (g.status === 'lobby') paintLobby(main, g);
    else paintRunning(main, g);
    if (st.host) main.appendChild(hostPanel(g));
    paintFeed();
  }

  function playCard() {
    const card = el('div', 'mf-card mf-play');
    const btn = ui.button('🎭 ' + S('app_mf_play'), 'btn--primary btn--block mf-play__btn', async () => {
      const res = await send('/api/mafia/play', {}, btn);
      if (res) { haptic('success'); toast(S('app_mf_joined'), 'success'); }
    });
    card.append(el('p', 'fine', S('app_mf_play_sub')), btn);
    if (inviteLink()) card.appendChild(ui.button(S('app_mf_invite'), 'btn--soft btn--block', invite, 'share'));
    return card;
  }

  function paintHero(g) {
    const hero = view.hero;
    const phase = g.status === 'running' ? g.phase : (st.result ? 'end' : g.status);
    hero.className = 'mf-hero mf-hero--' + phase;
    const top = el('div', 'mf-hero__top');
    top.append(el('span', 'mf-hero__phase', (PHASE_EMOJI[phase] || '🎭') + ' ' + S('app_mf_phase_' + phase)
      + (g.status === 'running' ? ' · ' + S('app_mf_round', { n: g.round }) : '')));
    if (g.ends_at && live()) top.appendChild(el('span', 'mf-timer', clock(left())));
    hero.appendChild(top);
    hero.appendChild(el('b', 'mf-hero__title', g.title || (g.community ? S('app_mf_title_community') : S('app_mf_title'))));
    const stats = el('div', 'mf-hero__stats');
    if (g.status === 'running') {
      stats.append(el('span', null, '👥 ' + S('app_mf_alive', { a: g.alive_n, n: g.players_n })),
        el('span', null, '🤵 ' + S('app_mf_mafia_left', { n: g.mafia_n })));
      if (g.roles && g.roles.length) stats.appendChild(el('span', 'mf-hero__roles', g.roles.map((r) => ROLE_EMOJI[r]).join(' ')));
    } else if (g.status === 'lobby') {
      stats.append(el('span', null, '👥 ' + S('app_mf_players_n', { n: g.players_n, max: g.max_players })));
      const bar = el('div', 'mf-fill');
      const inner = el('i');
      inner.style.width = Math.min(100, Math.round(g.players_n * 100 / Math.max(g.min_players, 1))) + '%';
      bar.appendChild(inner);
      hero.appendChild(bar);
    }
    hero.appendChild(stats);
    hero.appendChild(el('small', 'mf-hero__hint', phaseHint(g)));
  }

  function phaseHint(g) {
    if (st.result) return st.result.cancelled ? S('app_mf_cancelled') : S('app_mf_over_hint');
    if (g.status === 'lobby') return g.ends_at ? S('app_mf_starts_soon') : S('app_mf_lobby_hint', { min: g.min_players });
    const me = st.me;
    if (st.can_say === 'last') return S('app_mf_last_word_hint');
    if (g.phase === 'night') {
      if (me && me.alive && me.action) return S('app_mf_hint_' + me.action.kind);
      return S('app_mf_hint_night');
    }
    if (g.phase === 'day') return S('app_mf_hint_day');
    if (g.phase === 'vote') return me && me.alive ? S('app_mf_hint_vote') : S('app_mf_hint_vote_watch');
    return '';
  }

  function rulesCard() {
    const box = el('details', 'mf-card mf-rules');
    box.appendChild(el('summary', null, '📖 ' + S('app_mf_rules_title')));
    ROLE_ORDER.forEach((r) => {
      const row = el('div', 'mf-rules__row');
      row.append(el('span', 'mf-rules__emoji', ROLE_EMOJI[r]), el('span', null, roleName(r) + ' — ' + S('app_mf_hint_role_' + r)));
      box.appendChild(row);
    });
    box.appendChild(el('p', 'fine', S('app_mf_rules_win')));
    return box;
  }

  /* lobby */

  function paintLobby(main, g) {
    const card = el('div', 'mf-card');
    card.appendChild(el('b', null, S('app_mf_prizes')));
    card.appendChild(rewardChips(g));
    const joined = !!st.me;
    if (st.in_other) card.appendChild(el('p', 'fine', S('app_mf_in_other')));
    else if (joined) {
      card.appendChild(el('p', 'mf-ok mf-pop', '✅ ' + S('app_mf_you_in', { n: st.me.seat })));
      const leave = ui.button(S('app_mf_leave'), 'btn--ghost btn--block', () => send('/api/mafia/leave', {}, leave), 'close');
      card.appendChild(leave);
    } else {
      const join = ui.button('🎭 ' + S('app_mf_join'), 'btn--primary btn--block mf-play__btn', async () => {
        const res = await send('/api/mafia/join', {}, join);
        if (res) { haptic('success'); toast(S('app_mf_joined'), 'success'); }
      });
      card.appendChild(join);
    }
    if (inviteLink()) card.appendChild(ui.button(S('app_mf_invite'), 'btn--soft btn--block', invite, 'share'));
    main.appendChild(card);
    main.appendChild(playersGrid(g));
    main.appendChild(rulesCard());
  }

  /* running */

  function roleCard() {
    const me = st.me;
    const card = el('button', 'mf-role mf-role--' + me.team + (roleHidden ? ' is-hidden' : ''));
    card.type = 'button';
    card.addEventListener('click', () => { roleHidden = !roleHidden; haptic('light'); render(); });
    if (roleHidden) {
      card.append(el('span', 'mf-role__emoji', '🂠'), el('span', 'mf-role__text', S('app_mf_role_hidden')));
      return card;
    }
    const txt = el('span', 'mf-role__text');
    txt.append(el('small', null, S('app_mf_your_role')), el('b', null, roleName(me.role)), el('span', null, S('app_mf_hint_role_' + me.role)));
    if (!me.alive) txt.appendChild(el('span', 'mf-role__dead', '💀 ' + S('app_mf_you_dead')));
    card.append(el('span', 'mf-role__emoji', ROLE_EMOJI[me.role] || '🎭'), txt);
    return card;
  }

  function paintRunning(main, g) {
    const me = st.me;
    if (me && me.role) main.appendChild(roleCard());
    if (me && me.role === 'detective' && me.checks.length) {
      const box = el('div', 'mf-card mf-checks');
      box.appendChild(el('b', null, '🕵️ ' + S('app_mf_checks')));
      me.checks.forEach((c) => {
        const p = st.players.find((x) => x.seat === c.seat);
        box.appendChild(el('div', 'mf-check mf-check--' + (c.mafia ? 'bad' : 'ok'),
          S('app_mf_round', { n: c.round }) + ' · ' + c.seat + '. ' + playerName(p) + ' — ' + ROLE_EMOJI[c.role] + ' ' + roleName(c.role)));
      });
      main.appendChild(box);
    }
    main.appendChild(playersGrid(g));
    if (g.phase === 'vote' && me && me.alive) {
      const skip = ui.button(S('app_mf_skip') + (me.vote === 0 ? ' ✓' : ''), 'btn--ghost btn--block', () => vote(0, skip), 'close');
      main.appendChild(skip);
    }
    if (!me && !st.in_other) main.appendChild(el('p', 'fine cp-note', S('app_mf_watching')));
  }

  function playersGrid(g) {
    // the tiles come in once per phase (not on every update)
    const enterKey = g.id + ':' + g.status + ':' + g.phase + ':' + g.round;
    const grid = el('div', 'mf-grid' + (view && view.gridKey !== enterKey ? ' is-enter' : ''));
    if (view) view.gridKey = enterKey;
    const me = st.me;
    const myAction = me && me.action;
    const maxVotes = Math.max(0, ...st.players.map((p) => p.votes || 0));
    st.players.forEach((p, i) => {
      const dead = !p.alive && seen.dead.has(g.id + ':' + p.seat);
      const tile = el('button', 'mf-tile' + (p.alive ? '' : ' is-dead') + (dead ? ' is-gone' : '') + (p.me ? ' is-me' : ''));
      tile.type = 'button';
      tile.dataset.seat = p.seat;
      tile.style.setProperty('--i', i);
      const seat = el('span', 'mf-tile__seat', String(p.seat));
      const name = el('span', 'mf-tile__name', playerName(p));
      tile.append(seat, name);
      if (p.role) tile.appendChild(el('span', 'mf-tile__role', ROLE_EMOJI[p.role] + ' ' + roleName(p.role)));
      else if (!p.alive) tile.appendChild(el('span', 'mf-tile__role', '💀'));
      if (!p.alive) tile.appendChild(el('span', 'mf-tile__skull', '💀'));
      if (g.phase === 'vote' && g.status === 'running') {
        if (p.votes) {
          const badge = el('span', 'mf-tile__votes' + (p.votes === maxVotes ? ' is-top' : ''), '🗳 ' + p.votes);
          tile.appendChild(badge);
        }
        if (me && me.vote === p.seat) tile.classList.add('is-picked');
        if (p.vote_for != null) tile.appendChild(el('small', 'mf-tile__voted', p.vote_for === 0 ? S('app_mf_nobody') : '→ ' + p.vote_for));
      }
      if (g.phase === 'night' && myAction && myAction.target === p.seat) tile.classList.add('is-picked');
      if (g.phase === 'night' && p.pick != null) {
        const victim = st.players.find((x) => x.seat === p.pick);
        tile.appendChild(el('small', 'mf-tile__voted', '🎯 ' + p.pick + (victim ? ' ' + playerName(victim) : '')));
      }
      tile.addEventListener('click', () => onTile(p, tile));
      grid.appendChild(tile);
    });
    if (!st.players.length) grid.appendChild(el('p', 'muted mf-empty', S('app_mf_nobody_yet')));
    return grid;
  }

  async function vote(seat, btn) {
    const res = await send('/api/mafia/vote', { seat }, btn);
    if (res) haptic('select');
  }

  async function onTile(p, tile) {
    const g = st.game;
    const me = st.me;
    if (g.status === 'running' && g.phase === 'night' && me && me.alive && me.action) {
      if (me.action.kind === 'check' && me.action.target != null) { toast(S('app_err_mafia_checked')); return; }
      const res = await send('/api/mafia/act', { seat: p.seat }, tile);
      if (!res) return;
      haptic('success');
      tile.classList.add('mf-pop');
      toast(S(me.action.kind === 'check' ? 'app_mf_check_wait' : 'app_mf_move_saved'), 'success');
      return;
    }
    if (g.status === 'running' && g.phase === 'vote' && me && me.alive) { vote(p.seat, tile); return; }
    if (st.host && (g.status === 'lobby' || (g.status === 'running' && p.alive))) hostPlayerSheet(p);
  }

  /* result */

  function resultCard(r, g) {
    const box = el('div', 'mf-card mf-result mf-result--' + (r.cancelled ? 'cancel' : r.winner || 'draw'));
    if (r.cancelled) {
      box.append(el('b', 'mf-result__title', '❌ ' + S('app_mf_cancelled')), el('p', 'fine', S('app_mf_cleaned')));
      return box;
    }
    const icons = { town: '🏙', mafia: '🤵', maniac: '🔪' };
    box.appendChild(el('b', 'mf-result__title', (icons[r.winner] || '🤝') + ' ' + winTitle(r.winner)));
    if (r.winners.length) {
      box.appendChild(el('small', 'muted', S('app_mf_winners')));
      const list = el('div', 'mf-winners');
      r.winners.forEach((w, i) => {
        const chip = el('span', 'mf-winner' + (w.me ? ' is-me' : ''),
          (w.role ? ROLE_EMOJI[w.role] + ' ' : '🏆 ') + (w.name || S('app_mf_player', { n: w.seat })) + (w.solo ? ' · ' + S('app_mf_solo') : ''));
        chip.style.setProperty('--i', i);
        list.appendChild(chip);
      });
      box.appendChild(list);
    }
    if (r.paid) {
      const mine = [];
      if (r.paid.points) mine.push('+' + fmt(r.paid.points) + ' ' + S('app_pts'));
      if (r.paid.days) mine.push('👑 ' + S('app_qs_premium_days', { n: r.paid.days }));
      if (r.paid.gift) mine.push(giftEmoji(r.paid.gift) + ' ' + S('app_qs_gift'));
      if (mine.length) {
        box.appendChild(el('p', 'mf-ok mf-pop', S('app_mf_you_got', { what: mine.join(', ') })));
        if (r.paid.points && K.refreshProfile) K.refreshProfile().catch(() => {});
      }
    }
    box.appendChild(el('p', 'fine', S('app_mf_cleaned')));
    if (g) box.appendChild(rewardChips(g));
    return box;
  }

  /* chat */

  function addMsg(msg) {
    if (!st || !msg) return;
    st.chat = st.chat || [];
    if (st.chat.some((m) => m.id === msg.id)) return;
    st.chat.push(msg);
    if (st.chat.length > 120) st.chat.splice(0, st.chat.length - 120);
    paintFeed();
  }

  function paintFeed() {
    if (!view || !st) return;
    const { feed, form, input } = view;
    const items = [];
    (st.chat || []).forEach((m) => items.push({ ts: m.ts, msg: m }));
    (st.events || []).forEach((e) => { const text = eventText(e); if (text) items.push({ ts: e.ts, sys: text, k: e.k }); });
    items.sort((a, b) => a.ts - b.ts);
    const key = items.length + ':' + (items.length ? items[items.length - 1].ts : 0) + ':' + (st.can_say || '');
    const nearBottom = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 80;
    if (key !== view.lastFeed) {
      view.lastFeed = key;
      feed.textContent = '';
      items.slice(-100).forEach((it) => {
        if (it.sys) { feed.appendChild(el('div', 'mf-sys mf-sys--' + it.k, it.sys)); return; }
        const m = it.msg;
        const row = el('div', 'mf-msg' + (m.ch === 'mafia' ? ' mf-msg--mafia' : '') + (m.host ? ' mf-msg--host' : '') + (m.last ? ' mf-msg--last' : ''));
        const who = m.host ? '🛡 ' + S('app_mf_host') : m.seat + '. ' + (m.name || S('app_mf_player', { n: m.seat }));
        row.append(el('b', null, (m.ch === 'mafia' ? '🤵 ' : '') + (m.last ? '💬 ' + S('app_mf_last_tag') + ' · ' : '') + who), el('span', null, m.text));
        feed.appendChild(row);
      });
      if (!items.length) feed.appendChild(el('p', 'muted mf-empty', S('app_mf_chat_empty')));
      if (nearBottom || feed.dataset.first !== '1') { feed.scrollTop = feed.scrollHeight; feed.dataset.first = '1'; }
    }
    const channel = st.can_say;
    form.hidden = !channel;
    input.placeholder = channel === 'mafia' ? S('app_mf_say_mafia') : channel === 'last' ? S('app_mf_say_last')
      : st.host && !st.me ? S('app_mf_say_host') : S('app_mf_say');
    form.classList.toggle('is-mafia', channel === 'mafia');
    form.classList.toggle('is-last', channel === 'last');
  }

  /* admin (optional: the bot hosts) */

  function hostPanel(g) {
    const box = el('div', 'mf-card mf-host');
    box.appendChild(el('b', null, '🛡 ' + S('app_mf_host_panel')));
    box.appendChild(el('p', 'fine', S('app_mf_auto_host')));
    if (g && g.status === 'lobby' && !st.me && !st.in_other) {
      // the owner plays too
      const me = ui.button('🙋 ' + S('app_mf_join_me'), 'btn--primary btn--block', () => send('/api/mafia/join', {}, me));
      box.appendChild(me);
    }
    if (g && g.status === 'running') {
      // the owner's rule: an admin sees every role whenever they want (also while playing)
      box.appendChild(ui.toggleRow('👁 ' + S('app_mf_reveal'), S(st.me ? 'app_mf_reveal_sub_playing' : 'app_mf_reveal_sub'), !!st.host_view,
        async (on, sw) => {
          try { setState(await api('/api/admin/mafia/reveal', { on })); }
          catch (err) { sw.checked = !on; ui.showError(err); }
        }));
    }
    const bar = el('div', 'mf-host__bar');
    if (g && g.status === 'lobby') {
      const start = ui.button(S('app_mf_start'), 'btn--soft', () => {
        if (g.players_n < g.min_players) { toast(S('app_err_mafia_few_players'), 'error'); return; }
        K.confirmSheet(S('app_mf_start'), S('app_mf_start_text', { n: g.players_n }), S('app_mf_start'), false, () => send('/api/admin/mafia/start', {}, start));
      }, 'play');
      bar.appendChild(start);
    }
    if (g && g.status === 'running') {
      const next = ui.button(S('app_mf_next'), 'btn--soft', () => send('/api/admin/mafia/next', {}, next), 'play');
      const more = ui.button('+30s', 'btn--soft', () => send('/api/admin/mafia/extend', { seconds: 30 }, more), 'clock');
      bar.append(next, more);
    }
    if (g && (g.status === 'lobby' || g.status === 'running')) {
      const stop = ui.button(S('app_mf_cancel'), 'btn--ghost', () => {
        K.confirmSheet(S('app_mf_cancel'), S('app_mf_cancel_text'), S('app_mf_cancel'), true, () => send('/api/admin/mafia/cancel', {}, stop));
      }, 'close');
      bar.appendChild(stop);
    }
    if (bar.childNodes.length) box.appendChild(bar);
    if (g && g.status === 'lobby' && g.community) box.appendChild(ui.button('🎁 ' + S('app_mf_upgrade'), 'btn--soft btn--block', () => openForm(), 'gift'));
    if (g && (g.status === 'lobby' || g.status === 'running')) box.appendChild(el('p', 'fine', S('app_mf_host_kick_hint')));
    if (!live()) box.appendChild(ui.button('🎁 ' + S('app_mf_new'), 'btn--soft btn--block', () => openForm(), 'plus'));
    return box;
  }

  function hostPlayerSheet(p) {
    K.confirmSheet(S('app_mf_kick'), S('app_mf_kick_text', { name: p.seat + '. ' + playerName(p) }), S('app_mf_kick'), true,
      () => send('/api/admin/mafia/kick', { seat: p.seat }));
  }

  /* ------------------------------------------------------------ admin: a prize game */

  function openForm(onDone) {
    const v = { reward_points: 5000, reward_premium_days: 3, reward_gift: '', play_points: 200, max_players: 20, night: 60, day: 90, vote: 45,
      auto_start: 120, announce: true };
    K.openPage(S('app_mf_new'), (body, page) => {
      const title = ui.textInput('', 80, S('app_mf_title_ph'));
      body.appendChild(ui.field(S('app_mf_title_label'), title));
      body.appendChild(el('div', 'section-title', S('app_mf_win_points')));
      body.appendChild(ui.chips([0, 1000, 2000, 5000, 10000].map((n) => [String(n), n ? fmt(n) : S('app_pl_off')]), String(v.reward_points), (x) => { v.reward_points = parseInt(x, 10); }));
      body.appendChild(el('div', 'section-title', S('app_qs_reward_premium')));
      body.appendChild(ui.chips([0, 1, 3, 7, 30].map((n) => [String(n), n ? S('app_qs_premium_days', { n }) : S('app_pl_off')]), String(v.reward_premium_days), (x) => { v.reward_premium_days = parseInt(x, 10); }));
      body.appendChild(el('div', 'section-title', S('app_qs_reward_gift')));
      const gifts = Object.keys((K.luxe && K.luxe.GIFTS) || {}).slice(0, 12);
      body.appendChild(ui.chips([['', S('app_pl_off')]].concat(gifts.map((x) => [x, giftEmoji(x)])), '', (x) => { v.reward_gift = x; }));
      body.appendChild(el('div', 'section-title', S('app_mf_play_points')));
      body.appendChild(ui.chips([0, 100, 200, 500].map((n) => [String(n), n ? fmt(n) : S('app_pl_off')]), String(v.play_points), (x) => { v.play_points = parseInt(x, 10); }));
      body.appendChild(el('div', 'section-title', S('app_mf_max_players')));
      body.appendChild(ui.segmented([10, 15, 20, 30].map((n) => [String(n), String(n)]), String(v.max_players), (x) => { v.max_players = parseInt(x, 10); }));
      body.appendChild(el('div', 'section-title', S('app_mf_speed')));
      const speeds = { fast: [40, 60, 30], normal: [60, 90, 45], slow: [90, 150, 60] };
      body.appendChild(ui.segmented(Object.keys(speeds).map((k) => [k, S('app_mf_speed_' + k)]), 'normal', (x) => {
        [v.night, v.day, v.vote] = speeds[x];
      }));
      body.appendChild(el('p', 'fine', S('app_mf_speed_note')));
      body.appendChild(el('div', 'section-title', S('app_mf_auto_start')));
      body.appendChild(ui.segmented([[60, '1'], [120, '2'], [300, '5'], [600, '10']].map(([s, m]) => [String(s), S('app_mf_minutes', { n: m })]),
        String(v.auto_start), (x) => { v.auto_start = parseInt(x, 10); }));
      body.appendChild(el('p', 'fine', S('app_mf_auto_start_note')));
      body.appendChild(ui.toggleRow(S('app_mf_announce'), S('app_mf_announce_sub'), v.announce, (on) => { v.announce = on; }));
      body.appendChild(el('p', 'fine cp-note', S('app_mf_form_note')));
      const save = ui.button(S('app_mf_open_lobby'), 'btn--primary btn--block', () => ui.busy(save, async () => {
        const res = await api('/api/admin/mafia', Object.assign({}, v, { title: title.value.trim() }));
        setState(res);
        haptic('success');
        toast(S('app_mf_lobby_opened'), 'success');
        page.close();
        if (onDone) onDone();
        if (!view) open();
      }), 'play');
      body.appendChild(save);
    });
  }

  function adminView(box) {
    box.appendChild(ui.skeleton(2));
    (async () => {
      try {
        const res = await api('/api/admin/mafia');
        setState(res.state);
        box.textContent = '';
        const g = res.state.game;
        const card = el('div', 'mf-card');
        const isLive = g && (g.status === 'lobby' || g.status === 'running');
        if (isLive) {
          card.appendChild(el('b', null, (PHASE_EMOJI[g.status === 'running' ? g.phase : 'lobby']) + ' ' + (g.title || (g.community ? S('app_mf_title_community') : S('app_mf_title')))));
          card.appendChild(el('p', 'fine', g.status === 'lobby' ? S('app_mf_players_n', { n: g.players_n, max: g.max_players })
            : S('app_mf_home_running', { phase: S('app_mf_phase_' + g.phase), round: g.round })));
          card.appendChild(ui.button(S('app_mf_open_game'), 'btn--primary btn--block', () => open(), 'play'));
          if (g.status === 'lobby' && g.community) card.appendChild(ui.button('🎁 ' + S('app_mf_upgrade'), 'btn--soft btn--block', () => openForm(() => { box.textContent = ''; adminView(box); }), 'gift'));
        } else {
          card.appendChild(el('b', null, '🎭 ' + S('app_mf_admin_title')));
          card.appendChild(el('p', 'fine', S('app_mf_admin_sub')));
          card.appendChild(ui.button('🎁 ' + S('app_mf_new'), 'btn--primary btn--block', () => openForm(() => { box.textContent = ''; adminView(box); }), 'plus'));
          card.appendChild(ui.button('🎭 ' + S('app_mf_play'), 'btn--soft btn--block', () => open()));
        }
        box.appendChild(card);

        const groups = el('div', 'mf-card');
        groups.appendChild(el('b', null, '👥 ' + S('app_mf_groups_title')));
        groups.appendChild(el('p', 'fine', S('app_mf_groups_sub', { games: res.group_games, players: res.group_players })));
        groups.appendChild(el('small', 'muted', S('app_mf_group_points')));
        groups.appendChild(ui.segmented([0, 100, 200, 500, 1000].map((n) => [String(n), n ? fmt(n) : S('app_pl_off')]), String(res.group_points), async (x) => {
          try { await api('/api/admin/mafia/group-points', { points: parseInt(x, 10) }); toast(S('app_saved'), 'success'); }
          catch (err) { ui.showError(err); }
        }));
        groups.appendChild(el('p', 'fine', S('app_mf_group_rules')));
        box.appendChild(groups);

        box.appendChild(el('div', 'section-title', S('app_mf_history')));
        if (!res.history.length) box.appendChild(ui.empty('users', S('app_mf_history_empty')));
        res.history.forEach((h) => {
          const row = el('div', 'cp-card');
          const head = el('div', 'cp-card__head');
          head.append(el('span', 'cp-pill', h.group ? S('app_mf_in_group') : S('app_mf_in_app')),
            el('span', 'cp-pill cp-pill--soft', h.ended ? ui.timeAgo(h.ended) : ''));
          const icons = { town: '🏙', mafia: '🤵', maniac: '🔪' };
          row.append(head, el('b', 'cp-card__title', (h.title || S('app_mf_title')) + ' · ' + (icons[h.winner] || '🤝') + ' ' + winTitle(h.winner)),
            el('small', 'muted', '🏆 ' + (h.winners.join(', ') || '—')));
          box.appendChild(row);
        });
      } catch (err) { box.textContent = ''; ui.showError(err); }
    })();
  }

  /* ------------------------------------------------------------ admin: gift to everyone */

  function giftView(box) {
    const v = { segment: 'all', days: 7, points: 0, notify: true };
    box.appendChild(ui.skeleton(2));
    async function paint() {
      let res;
      try { res = await api('/api/admin/gift-all?segment=' + v.segment); }
      catch (err) { box.textContent = ''; ui.showError(err); return; }
      box.textContent = '';
      const card = el('div', 'mf-card mf-gift');
      card.appendChild(el('b', null, '🎁 ' + S('app_gift_title')));
      card.appendChild(el('p', 'fine', S('app_gift_sub')));
      card.appendChild(el('div', 'section-title', S('app_gift_who')));
      card.appendChild(ui.segmented(res.segments.map((s) => [s, S('app_gift_seg_' + s)]), v.segment, (x) => { v.segment = x; paint(); }));
      card.appendChild(el('p', 'mf-ok', S('app_gift_count', { n: fmt(res.count) })));
      card.appendChild(el('div', 'section-title', S('app_qs_reward_premium')));
      card.appendChild(ui.chips([0, 1, 3, 7, 14, 30].map((n) => [String(n), n ? S('app_qs_premium_days', { n }) : S('app_pl_off')]), String(v.days), (x) => { v.days = parseInt(x, 10); }));
      card.appendChild(el('div', 'section-title', S('app_qs_reward_points')));
      card.appendChild(ui.chips([0, 500, 1000, 2000, 5000].map((n) => [String(n), n ? fmt(n) : S('app_pl_off')]), String(v.points), (x) => { v.points = parseInt(x, 10); }));
      card.appendChild(ui.toggleRow(S('app_gift_notify'), S('app_gift_notify_sub'), v.notify, (on) => { v.notify = on; }));
      const go = ui.button(S('app_gift_send'), 'btn--primary btn--block', () => {
        if (!v.days && !v.points) { toast(S('app_err_gift_bad_amount'), 'error'); return; }
        const what = [];
        if (v.days) what.push('👑 ' + S('app_qs_premium_days', { n: v.days }));
        if (v.points) what.push('+' + fmt(v.points) + ' ' + S('app_pts'));
        K.confirmSheet(S('app_gift_send'), S('app_gift_confirm', { n: fmt(res.count), what: what.join(' + ') }), S('app_gift_send'), false,
          () => ui.busy(go, async () => {
            await api('/api/admin/gift-all', v);
            haptic('success');
            toast(S('app_gift_started'), 'success');
            paint();
          }));
      }, 'gift');
      card.appendChild(go);
      card.appendChild(el('p', 'fine', S('app_gift_note')));
      box.appendChild(card);
      if (res.runs.length) box.appendChild(el('div', 'section-title', S('app_gift_runs')));
      res.runs.forEach((r) => {
        const row = el('div', 'cp-card');
        const head = el('div', 'cp-card__head');
        head.append(el('span', 'cp-pill' + (r.status === 'done' ? ' cp-pill--ok' : r.status === 'running' ? ' cp-pill--warn' : ''), S('app_gift_status_' + r.status)),
          el('span', 'cp-pill cp-pill--soft', ui.timeAgo(r.created)));
        const what = [];
        if (r.days) what.push('👑 ' + S('app_qs_premium_days', { n: r.days }));
        if (r.points) what.push('+' + fmt(r.points) + ' ' + S('app_pts'));
        row.append(head, el('b', 'cp-card__title', what.join(' + ') + ' · ' + S('app_gift_seg_' + r.segment)),
          el('small', 'muted', S('app_gift_progress', { done: fmt(r.done), total: fmt(r.total) })));
        if (r.status === 'interrupted') {
          const again = ui.button(S('app_gift_resume'), 'btn--soft btn--sm', () => ui.busy(again, async () => {
            await api('/api/admin/gift-all/' + r.id + '/resume', {});
            toast(S('app_gift_started'), 'success');
            paint();
          }), 'refresh');
          row.appendChild(again);
        }
        box.appendChild(row);
      });
      if (res.runs.some((r) => r.status === 'running')) setTimeout(() => { if (box.isConnected) paint(); }, 4000);
    }
    paint();
  }

  /* ------------------------------------------------------------ wiring */

  K.mafia = { open, load };
  K.adminCampus = K.adminCampus || {};
  K.adminCampus.mafia = adminView;
  K.adminCampus.giftall = giftView;
  K.hooks.ws.push((msg) => {
    if (msg.type === 'mafia') setState(msg.state);
    else if (msg.type === 'mafia_msg' && st && st.game && st.game.id === msg.game) addMsg(msg.msg);
    else if (msg.type === 'ready' && view) load().catch(() => {});
  });
  K.hooks.main.push(() => { load().catch(() => {}); });
  if (K.tabs) {
    const prev = K.tabs.home;
    K.tabs.home = () => { if (prev) prev(); load().catch(() => {}); };
  }
  document.addEventListener('DOMContentLoaded', () => {
    const card = $('home-mafia');
    if (card) card.addEventListener('click', () => { haptic('light'); open(); });
  });
})();
