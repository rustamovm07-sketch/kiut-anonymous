/* KIUT Anonymous v24 — Mafia: the live party game (Mini App), hosted by an admin.
 * The server deals the roles and runs the timers; this page shows what the person may know
 * (own role, mafia team mates, the dead) and sends their moves. Updates come over the
 * WebSocket ({type:"mafia"} = the whole view, {type:"mafia_msg"} = one chat line).
 * Admin panel: "Mafia" (open / run a game, group rewards, history) and "Gift to everyone". */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, icon, haptic, toast, api, ui } = K;
  const ROLE_EMOJI = { civilian: '👨‍💼', mafia: '🤵', don: '🎩', doctor: '👨‍⚕️', detective: '🕵️' };
  const PHASE_EMOJI = { lobby: '📝', night: '🌙', day: '☀️', vote: '🗳', end: '🏁' };
  const fmt = (n) => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
  const giftEmoji = (code) => (K.luxe && K.luxe.GIFTS && K.luxe.GIFTS[code]) || '🎁';

  let st = null; // the last view from the server
  let skew = 0; // server clock - phone clock (ms)
  let view = null; // the open game page: { page, parts... }
  let tick = null;
  let roleHidden = false;

  const live = () => !!(st && st.game && (st.game.status === 'lobby' || st.game.status === 'running'));
  const playerName = (p) => (p && p.name) || S('app_mf_player', { n: p ? p.seat : '?' });

  function setState(next) {
    if (!next) return;
    if (st && st.game && next.game && st.game.id === next.game.id && next.game.v < st.game.v) return; // an older view
    st = next;
    if (next.game && next.game.now) skew = next.game.now - Date.now();
    paintHome();
    if (view) render();
  }

  async function load() {
    const s = await api('/api/mafia');
    setState(s);
    return s;
  }

  /* ------------------------------------------------------------ home card */

  function paintHome() {
    const card = $('home-mafia');
    if (!card) return;
    if (!live()) { card.hidden = true; return; }
    card.hidden = false;
    const g = st.game;
    const sub = g.status === 'lobby'
      ? S('app_mf_home_lobby', { n: g.players_n })
      : S('app_mf_home_running', { phase: S('app_mf_phase_' + g.phase), round: g.round });
    $('home-mafia-sub').textContent = sub;
    $('home-mafia-action').textContent = g.status === 'lobby' ? S('app_mf_join_short') : PHASE_EMOJI[g.phase] || '🎭';
  }

  /* ------------------------------------------------------------ helpers */

  function rewardChips(r, play) {
    const box = el('div', 'qs-rewards');
    if (r.points) box.appendChild(el('span', 'qs-chip qs-chip--points', '🏆 +' + fmt(r.points) + ' ' + S('app_pts')));
    if (r.premium_days) box.appendChild(el('span', 'qs-chip qs-chip--premium', '👑 ' + S('app_qs_premium_days', { n: r.premium_days })));
    if (r.gift) box.appendChild(el('span', 'qs-chip qs-chip--gift', giftEmoji(r.gift) + ' ' + S('app_qs_gift')));
    if (play) box.appendChild(el('span', 'qs-chip mf-chip--play', '🎲 +' + fmt(play) + ' ' + S('app_mf_for_playing')));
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

  function eventText(e) {
    const name = e.name || S('app_mf_player', { n: e.seat });
    const role = e.role ? S('app_mf_role_' + e.role) : '';
    switch (e.k) {
      case 'start': return S('app_mf_ev_start', { n: e.n, mafia: e.mafia });
      case 'night': return S('app_mf_ev_night', { round: e.round });
      case 'kill': return S('app_mf_ev_kill', { name, role });
      case 'saved': return S('app_mf_ev_saved');
      case 'quiet': return S('app_mf_ev_quiet');
      case 'day': return S('app_mf_ev_day', { round: e.round });
      case 'vote': return S('app_mf_ev_vote');
      case 'lynch': return S('app_mf_ev_lynch', { name, role });
      case 'no_lynch': return S('app_mf_ev_no_lynch');
      case 'kicked': return S('app_mf_ev_kicked', { name, role });
      default: return '';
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
      body.append(hero, main, chatBox);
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
      view = { page, hero, main, feed, form, input, lastFeed: '' };
      page.onClose = () => { view = null; clearInterval(tick); tick = null; };
      clearInterval(tick);
      tick = setInterval(paintTimer, 500);
      body.appendChild(el('p', 'fine cp-note', S('app_mf_fair')));
      if (st) render(); else main.appendChild(ui.skeleton(3));
      load().catch((err) => ui.showError(err));
    });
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
    if (!g) {
      hero.className = 'mf-hero mf-hero--none';
      hero.append(el('b', 'mf-hero__title', '🎭 ' + S('app_mf_title')), el('small', null, S('app_mf_none_sub')));
      main.appendChild(rulesCard());
      paintFeed();
      return;
    }
    paintHero(g);
    if (st.result) main.appendChild(resultCard(st.result, g));
    else if (g.status === 'lobby') paintLobby(main, g);
    else paintRunning(main, g);
    if (st.host) main.appendChild(hostPanel(g));
    paintFeed();
  }

  function paintHero(g) {
    const hero = view.hero;
    const phase = g.status === 'running' ? g.phase : (st.result ? 'end' : g.status);
    hero.className = 'mf-hero mf-hero--' + phase;
    const top = el('div', 'mf-hero__top');
    top.append(el('span', 'mf-hero__phase', (PHASE_EMOJI[phase] || '🎭') + ' ' + S('app_mf_phase_' + phase)
      + (g.status === 'running' ? ' · ' + S('app_mf_round', { n: g.round }) : '')));
    if (g.ends_at && (g.status === 'running' || g.status === 'lobby')) top.appendChild(el('span', 'mf-timer', clock(left())));
    hero.appendChild(top);
    hero.appendChild(el('b', 'mf-hero__title', g.title || S('app_mf_title')));
    const stats = el('div', 'mf-hero__stats');
    if (g.status === 'running') {
      stats.append(el('span', null, '👥 ' + S('app_mf_alive', { a: g.alive_n, n: g.players_n })),
        el('span', null, '🤵 ' + S('app_mf_mafia_left', { n: g.mafia_n })));
    } else if (g.status === 'lobby') {
      stats.append(el('span', null, '👥 ' + S('app_mf_players_n', { n: g.players_n, max: g.max_players })));
    }
    hero.appendChild(stats);
    hero.appendChild(el('small', 'mf-hero__hint', phaseHint(g)));
  }

  function phaseHint(g) {
    if (st.result) return st.result.cancelled ? S('app_mf_cancelled') : S('app_mf_over_hint');
    if (g.status === 'lobby') return g.ends_at ? S('app_mf_starts_soon') : S('app_mf_lobby_hint', { min: g.min_players });
    const me = st.me;
    if (g.phase === 'night') {
      if (me && me.alive && me.action) return S('app_mf_hint_' + me.action.kind);
      return S('app_mf_hint_night');
    }
    if (g.phase === 'day') return S('app_mf_hint_day');
    if (g.phase === 'vote') return me && me.alive ? S('app_mf_hint_vote') : S('app_mf_hint_vote_watch');
    return '';
  }

  function rulesCard() {
    const box = el('div', 'mf-card mf-rules');
    box.appendChild(el('b', null, S('app_mf_rules_title')));
    ['civilian', 'don', 'mafia', 'doctor', 'detective'].forEach((r) => {
      const row = el('div', 'mf-rules__row');
      row.append(el('span', 'mf-rules__emoji', ROLE_EMOJI[r]),
        el('span', null, S('app_mf_role_' + r) + ' — ' + S('app_mf_hint_role_' + r)));
      box.appendChild(row);
    });
    box.appendChild(el('p', 'fine', S('app_mf_rules_win')));
    return box;
  }

  /* lobby */

  function paintLobby(main, g) {
    const card = el('div', 'mf-card');
    card.appendChild(el('b', null, S('app_mf_prizes')));
    card.appendChild(rewardChips(g.rewards, g.play_points));
    const joined = !!st.me;
    if (st.in_other) card.appendChild(el('p', 'fine', S('app_mf_in_other')));
    else if (joined) {
      card.appendChild(el('p', 'mf-ok', '✅ ' + S('app_mf_you_in', { n: st.me.seat })));
      const leave = ui.button(S('app_mf_leave'), 'btn--ghost btn--block', () => send('/api/mafia/leave', {}, leave), 'close');
      card.appendChild(leave);
    } else {
      const join = ui.button(S('app_mf_join'), 'btn--primary btn--block', async () => {
        const res = await send('/api/mafia/join', {}, join);
        if (res) { haptic('success'); toast(S('app_mf_joined'), 'success'); }
      }, 'plus');
      card.appendChild(join);
    }
    main.appendChild(card);
    main.appendChild(playersGrid(g));
    main.appendChild(rulesCard());
  }

  /* running */

  function roleCard() {
    const me = st.me;
    const card = el('button', 'mf-role' + (roleHidden ? ' is-hidden' : ''));
    card.type = 'button';
    card.addEventListener('click', () => { roleHidden = !roleHidden; haptic('light'); render(); });
    if (roleHidden) {
      card.append(el('span', 'mf-role__emoji', '🂠'), el('span', 'mf-role__text', S('app_mf_role_hidden')));
      return card;
    }
    const txt = el('span', 'mf-role__text');
    txt.append(el('small', null, S('app_mf_your_role')), el('b', null, S('app_mf_role_' + me.role)),
      el('span', null, S('app_mf_hint_role_' + me.role)));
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
          S('app_mf_round', { n: c.round }) + ' · ' + c.seat + '. ' + playerName(p) + ' — ' + S(c.mafia ? 'app_mf_is_mafia' : 'app_mf_not_mafia')));
      });
      main.appendChild(box);
    }
    main.appendChild(playersGrid(g));
    if (g.phase === 'vote' && me && me.alive) {
      const skip = ui.button(S('app_mf_skip') + (me.vote === 0 ? ' ✓' : ''), 'btn--ghost btn--block', () => vote(0, skip), 'close');
      main.appendChild(skip);
    }
  }

  function playersGrid(g) {
    const grid = el('div', 'mf-grid');
    const me = st.me;
    const myAction = me && me.action;
    st.players.forEach((p) => {
      const tile = el('button', 'mf-tile' + (p.alive ? '' : ' is-dead') + (p.me ? ' is-me' : ''));
      tile.type = 'button';
      const seat = el('span', 'mf-tile__seat', String(p.seat));
      const name = el('span', 'mf-tile__name', playerName(p));
      tile.append(seat, name);
      if (p.role) tile.appendChild(el('span', 'mf-tile__role', ROLE_EMOJI[p.role] + ' ' + S('app_mf_role_' + p.role)));
      else if (!p.alive) tile.appendChild(el('span', 'mf-tile__role', '💀'));
      if (g.phase === 'vote' && g.status === 'running') {
        if (p.votes) tile.appendChild(el('span', 'mf-tile__votes', '🗳 ' + p.votes));
        if (me && me.vote === p.seat) tile.classList.add('is-picked');
        if (p.vote_for != null) {
          const target = p.vote_for === 0 ? S('app_mf_nobody') : '→ ' + p.vote_for;
          tile.appendChild(el('small', 'mf-tile__voted', target));
        }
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
      if (res.move && res.move.check != null) {
        toast(p.seat + '. ' + playerName(p) + ' — ' + S(res.move.mafia ? 'app_mf_is_mafia' : 'app_mf_not_mafia'), res.move.mafia ? 'error' : 'success');
      } else toast(S('app_mf_move_saved'), 'success');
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
    const title = r.winner === 'town' ? '🏙 ' + S('app_mf_win_town') : r.winner === 'mafia' ? '🤵 ' + S('app_mf_win_mafia') : '🤝 ' + S('app_mf_draw');
    box.appendChild(el('b', 'mf-result__title', title));
    if (r.winners.length) {
      box.appendChild(el('small', 'muted', S('app_mf_winners')));
      const list = el('div', 'mf-winners');
      r.winners.forEach((w) => list.appendChild(el('span', 'mf-winner' + (w.me ? ' is-me' : ''), '🏆 ' + (w.name || S('app_mf_player', { n: w.seat })))));
      box.appendChild(list);
    }
    if (r.paid) {
      const mine = [];
      if (r.paid.points) mine.push('+' + fmt(r.paid.points) + ' ' + S('app_pts'));
      if (r.paid.days) mine.push('👑 ' + S('app_qs_premium_days', { n: r.paid.days }));
      if (r.paid.gift) mine.push(giftEmoji(r.paid.gift) + ' ' + S('app_qs_gift'));
      if (mine.length) {
        box.appendChild(el('p', 'mf-ok', S('app_mf_you_got', { what: mine.join(', ') })));
        if (r.paid.points && K.refreshProfile) K.refreshProfile().catch(() => {});
      }
    }
    box.appendChild(el('p', 'fine', S('app_mf_cleaned')));
    if (g) box.appendChild(rewardChips(g.rewards, g.play_points));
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
        const row = el('div', 'mf-msg' + (m.ch === 'mafia' ? ' mf-msg--mafia' : '') + (m.host ? ' mf-msg--host' : ''));
        const who = m.host ? '🛡 ' + S('app_mf_host') : m.seat + '. ' + (m.name || S('app_mf_player', { n: m.seat }));
        row.append(el('b', null, (m.ch === 'mafia' ? '🤵 ' : '') + who), el('span', null, m.text));
        feed.appendChild(row);
      });
      if (!items.length) feed.appendChild(el('p', 'muted mf-empty', S('app_mf_chat_empty')));
      if (nearBottom || feed.dataset.first !== '1') { feed.scrollTop = feed.scrollHeight; feed.dataset.first = '1'; }
    }
    const channel = st.can_say;
    form.hidden = !channel;
    input.placeholder = channel === 'mafia' ? S('app_mf_say_mafia') : st.host && !st.me ? S('app_mf_say_host') : S('app_mf_say');
    form.classList.toggle('is-mafia', channel === 'mafia');
  }

  /* host (admin) */

  function hostPanel(g) {
    const box = el('div', 'mf-card mf-host');
    box.appendChild(el('b', null, '🛡 ' + S('app_mf_host_panel')));
    box.appendChild(el('p', 'fine', S('app_mf_auto_host')));
    if (g.status === 'running') {
      // the owner's rule: an admin sees every role whenever they want (also while playing)
      box.appendChild(ui.toggleRow('👁 ' + S('app_mf_reveal'), S(st.me ? 'app_mf_reveal_sub_playing' : 'app_mf_reveal_sub'), !!st.host_view,
        async (on, sw) => {
          try { setState(await api('/api/admin/mafia/reveal', { on })); }
          catch (err) { sw.checked = !on; ui.showError(err); }
        }));
    }
    const bar = el('div', 'mf-host__bar');
    if (g.status === 'lobby') {
      const start = ui.button(S('app_mf_start'), 'btn--primary', () => {
        if (g.players_n < g.min_players) { toast(S('app_err_mafia_few_players'), 'error'); return; }
        K.confirmSheet(S('app_mf_start'), S('app_mf_start_text', { n: g.players_n }), S('app_mf_start'), false, () => send('/api/admin/mafia/start', {}, start));
      }, 'play');
      bar.appendChild(start);
    }
    if (g.status === 'running') {
      const next = ui.button(S('app_mf_next'), 'btn--primary', () => send('/api/admin/mafia/next', {}, next), 'play');
      const more = ui.button('+30s', 'btn--soft', () => send('/api/admin/mafia/extend', { seconds: 30 }, more), 'clock');
      bar.append(next, more);
    }
    if (g.status === 'lobby' || g.status === 'running') {
      const stop = ui.button(S('app_mf_cancel'), 'btn--ghost', () => {
        K.confirmSheet(S('app_mf_cancel'), S('app_mf_cancel_text'), S('app_mf_cancel'), true, () => send('/api/admin/mafia/cancel', {}, stop));
      }, 'close');
      bar.appendChild(stop);
    }
    if (bar.childNodes.length) box.appendChild(bar);
    if (g.status === 'lobby' || g.status === 'running') box.appendChild(el('p', 'fine', S('app_mf_host_kick_hint')));
    if (!live()) {
      const again = ui.button(S('app_mf_new'), 'btn--soft btn--block', () => openForm(), 'plus');
      box.appendChild(again);
    }
    return box;
  }

  function hostPlayerSheet(p) {
    K.confirmSheet(S('app_mf_kick'), S('app_mf_kick_text', { name: p.seat + '. ' + playerName(p) }), S('app_mf_kick'), true,
      () => send('/api/admin/mafia/kick', { seat: p.seat }));
  }

  /* ------------------------------------------------------------ admin: new game */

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
        open();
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
        if (g && (g.status === 'lobby' || g.status === 'running')) {
          card.appendChild(el('b', null, (PHASE_EMOJI[g.status === 'running' ? g.phase : 'lobby']) + ' ' + (g.title || S('app_mf_title'))));
          card.appendChild(el('p', 'fine', g.status === 'lobby' ? S('app_mf_players_n', { n: g.players_n, max: g.max_players })
            : S('app_mf_home_running', { phase: S('app_mf_phase_' + g.phase), round: g.round })));
          card.appendChild(ui.button(S('app_mf_open_game'), 'btn--primary btn--block', () => open(), 'play'));
        } else {
          card.appendChild(el('b', null, '🎭 ' + S('app_mf_admin_title')));
          card.appendChild(el('p', 'fine', S('app_mf_admin_sub')));
          card.appendChild(ui.button(S('app_mf_new'), 'btn--primary btn--block', () => openForm(() => { box.textContent = ''; adminView(box); }), 'plus'));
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
          const side = h.winner === 'town' ? '🏙 ' + S('app_mf_win_town') : h.winner === 'mafia' ? '🤵 ' + S('app_mf_win_mafia') : '🤝 ' + S('app_mf_draw');
          row.append(head, el('b', 'cp-card__title', (h.title || S('app_mf_title')) + ' · ' + side),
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
      const count = el('p', 'mf-ok', S('app_gift_count', { n: fmt(res.count) }));
      card.appendChild(count);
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
