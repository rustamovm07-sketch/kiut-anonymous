/* KIUT Anonymous v9 — chat games.
   "Get closer" games for two people: compatibility test, how well do you know me,
   which of us, never have I ever (answers stay secret until both picked), deeper
   questions in 3 levels and compliment prompts; plus the classic fun games in one menu. */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, icon, haptic, toast, state } = K;

  const DUO = {
    match: { emoji: '💞', picks: ['a', 'b', 'c'] },
    guess: { emoji: '🔮', picks: ['a', 'b', 'c'] },
    who: { emoji: '👉👈', picks: ['me', 'you'] },
    never: { emoji: '🙈', picks: ['yes', 'no'] },
    quiz: { emoji: '🧠', picks: ['a', 'b', 'c'] },
  };
  const BOARD = { ttt: '❌⭕', c4: '🔴🟡', numduel: '🔢', react: '⚡', memory: '🍓🃏' };
  const MEMORY_SIZE = 16;
  const C4_COLS = 7;
  const C4_ROWS = 6;
  const LEVELS = [1, 2, 3];

  const partnerName = () => (K.social ? K.social.displayName(state.partner) : S('app_partner'));
  const fx = (list, n) => { if (K.luxe && K.luxe.fx) K.luxe.fx(list, n); };
  const inChat = () => state.chat === 'chat' && state.matchId;

  function start(game, extra) {
    if (!inChat()) return;
    K.send(Object.assign({ type: 'game', game }, extra || {}));
    haptic('medium');
  }

  /* ------------------------------------------------------------ menu */

  function gameTile(emoji, title, sub, fn, wide) {
    const b = el('button', 'game-tile' + (wide ? ' game-tile--wide' : ''));
    b.type = 'button';
    b.append(el('span', 'game-tile__emoji', emoji));
    const t = el('span', 'game-tile__text');
    t.append(el('b', null, title));
    if (sub) t.appendChild(el('small', null, sub));
    b.appendChild(t);
    b.addEventListener('click', () => { K.closeSheet(); fn(); });
    return b;
  }

  function gamesSheet() {
    if (!inChat()) return;
    K.openSheet(S('app_games'), (body) => {
      body.appendChild(el('p', 'sheet-sub', S('app_games_lead')));
      const close = el('div', 'game-section');
      close.appendChild(el('div', 'game-section__title', '💞 ' + S('app_games_close')));
      const g1 = el('div', 'game-grid');
      g1.append(
        gameTile('💞', S('app_game_match'), S('app_game_match_sub'), () => start('match'), true),
        gameTile('🔮', S('app_game_guess'), S('app_game_guess_sub'), () => start('guess')),
        gameTile('👉👈', S('app_game_who'), S('app_game_who_sub'), () => start('who')),
        gameTile('🙈', S('app_game_never'), S('app_game_never_sub'), () => start('never')),
        gameTile('💬', S('app_game_closer'), S('app_game_closer_sub'), closerSheet),
        gameTile('💐', S('app_game_compliment'), S('app_game_compliment_sub'), () => start('compliment')),
      );
      close.appendChild(g1);
      body.appendChild(close);

      // v9: two-player games for everyone (not only for couples)
      const duel = el('div', 'game-section');
      duel.appendChild(el('div', 'game-section__title', '⚔️ ' + S('app_games_duel')));
      const gd = el('div', 'game-grid');
      gd.append(
        // v10: find the two same cards - as rivals or together
        gameTile('🍓🃏', S('app_game_memory'), S('app_game_memory_sub'), memorySheet, true),
        gameTile('❌⭕', S('app_game_ttt'), S('app_game_ttt_sub'), () => start('ttt')),
        gameTile('🔴🟡', S('app_game_c4'), S('app_game_c4_sub'), () => start('c4')),
        gameTile('🔢', S('app_game_numduel'), S('app_game_numduel_sub'), () => start('numduel')),
        gameTile('⚡', S('app_game_react'), S('app_game_react_sub'), () => start('react')),
        gameTile('🧠', S('app_game_quiz'), S('app_game_quiz_sub'), () => start('quiz')),
        gameTile('🤩', S('app_game_emoji'), S('app_game_emoji_sub'), () => start('emoji')),
      );
      // v17: play for points - both put the same stake, the winner takes both
      if (!state.staffChat) gd.prepend(gameTile('💰', S('app_stake_title'), S('app_stake_sub'), stakeSheet, true));
      duel.appendChild(gd);
      body.insertBefore(duel, close);  // first in the menu

      const fun = el('div', 'game-section');
      fun.appendChild(el('div', 'game-section__title', '🎲 ' + S('app_games_fun')));
      const g2 = el('div', 'game-grid game-grid--small');
      g2.append(
        gameTile('🎭', S('app_game_tod'), null, () => K.luxe && K.luxe.todSheet ? K.luxe.todSheet() : start('tod')),
        gameTile('🤔', S('app_game_wyr'), null, () => start('wyr')),
        gameTile('✊', S('app_game_rps'), null, () => K.rpsSheet && K.rpsSheet()),
        gameTile('✨', S('app_icebreaker'), null, () => { K.send({ type: 'icebreaker' }); haptic('medium'); }),
        gameTile('🎲', S('app_game_dice'), null, () => start('dice')),
        gameTile('🪙', S('app_game_coin'), null, () => start('coin')),
        gameTile('🔢', S('app_game_number'), null, () => start('number')),
      );
      fun.appendChild(g2);
      body.appendChild(fun);
      body.appendChild(el('small', 'fine', S('app_games_secret')));
    });
  }

  /* v17 points stakes */
  const STAKE_GAMES = ['ttt', 'c4', 'numduel', 'react', 'memory'];
  const STAKE_STEPS = [10, 25, 50, 100, 250, 500, 1000];

  // v20: the balance is read from the server first (the one on the phone may be old).
  async function stakeSheet() {
    try {
      const r = await K.api('/api/me/rewards');
      if (state.user && typeof r.points === 'number') state.user.points = r.points;
    } catch (_) { /* offline: use what we have */ }
    if (!inChat()) return;
    const points = (state.user && state.user.points) || 0;
    let game = 'ttt';
    let amount = STAKE_STEPS.find((n) => n <= points && n >= 50) || 10;
    K.openSheet('💰 ' + S('app_stake_title'), (body) => {
      body.appendChild(el('p', 'sheet-sub', S('app_stake_lead')));
      body.appendChild(el('div', 'stake-balance', S('app_stake_balance', { n: points })));
      const games = el('div', 'stake-games');
      const paintGames = () => games.querySelectorAll('button').forEach((b) => b.classList.toggle('is-on', b.dataset.g === game));
      STAKE_GAMES.forEach((g) => {
        const b = el('button', 'stake-game');
        b.type = 'button';
        b.dataset.g = g;
        b.append(el('span', null, BOARD[g]), el('small', null, S('app_game_' + g)));
        b.addEventListener('click', () => { game = g; paintGames(); haptic('select'); });
        games.appendChild(b);
      });
      paintGames();
      body.appendChild(games);
      const chips = el('div', 'stake-chips');
      const paintChips = () => chips.querySelectorAll('button').forEach((b) => b.classList.toggle('is-on', +b.dataset.n === amount));
      STAKE_STEPS.forEach((n) => {
        const b = el('button', 'stake-chip');
        b.type = 'button';
        b.dataset.n = String(n);
        b.textContent = n;
        b.disabled = n > points;
        b.addEventListener('click', () => { amount = n; paintChips(); haptic('select'); });
        chips.appendChild(b);
      });
      paintChips();
      body.appendChild(chips);
      const go = el('button', 'btn btn--primary btn--block');
      go.type = 'button';
      go.textContent = S('app_stake_go');
      go.disabled = points < STAKE_STEPS[0];
      go.addEventListener('click', () => {
        if (amount > points) { toast(S('app_err_not_enough_points'), 'error'); return; }
        K.closeSheet();
        start(game, game === 'memory' ? { mode: 'duel', stake: amount } : { stake: amount });
      });
      body.appendChild(go);
      if (points < STAKE_STEPS[0]) {
        body.appendChild(K.actionButton('star', S('app_shop_buy_points'), () => { K.closeSheet(); if (K.shop) K.shop.open('points'); }));
      }
      body.appendChild(el('small', 'fine', S('app_stake_rules')));
    });
  }

  function answerStake(m, accept) {
    if (!inChat()) return;
    K.send({ type: 'stake_answer', id: m.id, accept });
    haptic(accept ? 'medium' : 'light');
  }

  function stakeBar(x, b) {
    const bar = el('div', 'stake-bar');
    bar.append(el('span', 'stake-bar__coin', '💰'), el('b', null, S('app_stake_pot', { n: x.stake * 2 })));
    if (b.result && b.payout != null) {
      const won = b.payout > x.stake;
      bar.appendChild(el('span', 'stake-bar__payout' + (won ? ' is-win' : (b.payout ? '' : ' is-lose')),
        b.payout ? '+' + b.payout : '−' + x.stake));
    }
    return bar;
  }

  function stakeAsk(m, x, b) {
    const box = el('div', 'stake-ask');
    if (b.result === 'declined' || b.result === 'expired') {
      box.appendChild(el('p', null, S(b.result === 'declined' ? 'app_stake_declined' : 'app_stake_expired')));
      return box;
    }
    const starter = b.starter || (x.by === 'you' ? 'you' : 'partner');
    if (starter === 'you') {
      box.appendChild(el('p', null, S('app_stake_waiting', { name: partnerName(), n: x.stake })));
      return box;
    }
    box.appendChild(el('p', null, S('app_stake_offer', { name: partnerName(), n: x.stake })));
    const row = el('div', 'event-card__actions');
    const yes = el('button', 'duo-again stake-yes');
    yes.type = 'button';
    yes.append(el('span', null, '✅ ' + S('app_stake_accept', { n: x.stake })));
    yes.addEventListener('click', () => answerStake(m, true));
    const no = el('button', 'duo-again stake-no');
    no.type = 'button';
    no.append(el('span', null, S('app_stake_decline')));
    no.addEventListener('click', () => answerStake(m, false));
    row.append(yes, no);
    box.appendChild(row);
    return box;
  }

  function memorySheet() {
    let theme = 'random';
    K.openSheet(S('app_game_memory'), (body) => {
      body.appendChild(el('p', 'sheet-sub', S('app_memory_lead')));
      body.appendChild(K.ui.segmented([
        ['random', '🎲 ' + S('app_memory_theme_random')],
        ['fruit', '🍓 ' + S('app_memory_theme_fruit')],
        ['sticker', '🐶 ' + S('app_memory_theme_sticker')],
      ], theme, (v) => { theme = v; }));
      const opts = (mode) => (theme === 'random' ? { mode } : { mode, theme });
      body.appendChild(gameTile('⚔️', S('app_memory_duel'), S('app_memory_duel_sub'), () => start('memory', opts('duel')), true));
      body.appendChild(gameTile('🤝', S('app_memory_coop'), S('app_memory_coop_sub'), () => start('memory', opts('coop')), true));
    });
  }

  function closerSheet() {
    K.openSheet(S('app_game_closer'), (body) => {
      body.appendChild(el('p', 'sheet-sub', S('app_closer_lead')));
      LEVELS.forEach((lv) => {
        body.appendChild(gameTile(['🌱', '🌿', '🌹'][lv - 1], S('app_closer_level_' + lv), S('app_closer_level_' + lv + '_sub'),
          () => start('closer', { level: lv }), true));
      });
    });
  }

  /* ------------------------------------------------------------ cards */

  function header(card, emoji, key) {
    card.appendChild(el('small', 'event-card__label', emoji + ' ' + S(key)));
  }

  function byLine(x) {
    return x.by === 'you' ? S('app_you') : partnerName();
  }

  function pickLabel(game, n, pick) {
    if (game === 'who') return S(pick === 'me' ? 'app_who_me' : 'app_who_you');
    if (game === 'never') return S(pick === 'yes' ? 'app_never_yes' : 'app_never_no');
    return S('app_' + game + '_' + n + '_' + pick);
  }

  function matchScore() {
    let same = 0;
    let total = 0;
    state.messages.forEach((m) => {
      const x = m.extra;
      if (x && x.game === 'match' && x.reveal) { total += 1; if (x.reveal.same) same += 1; }
    });
    return { same, total };
  }

  function duoCard(m) {
    const x = m.extra;
    const game = x.game;
    const card = el('div', 'event-card event-card--duo event-card--' + game);
    header(card, DUO[game].emoji, 'app_game_' + game);
    const starterIsMe = x.by === 'you';
    if (game === 'guess') {
      card.appendChild(el('small', 'event-card__hint', starterIsMe ? S('app_guess_you_answer') : S('app_guess_partner_asks', { name: partnerName() })));
    }
    card.appendChild(el('b', 'event-card__q', S('app_' + game + '_' + x.value)));
    const picks = x.picks || {};
    const reveal = x.reveal;
    const row = el('div', 'duo-opts duo-opts--' + DUO[game].picks.length);
    DUO[game].picks.forEach((p) => {
      const b = el('button', 'duo-opt');
      b.type = 'button';
      b.appendChild(el('span', null, pickLabel(game, x.value, p)));
      const marks = el('span', 'duo-opt__marks');
      const mine = reveal ? reveal.you : picks.you;
      if (reveal && reveal.correct === p) b.classList.add('is-correct');
      if (mine === p) { b.classList.add('is-mine'); marks.appendChild(el('i', 'duo-mark', S('app_you'))); }
      if (reveal && reveal.partner === p) { b.classList.add('is-partner'); marks.appendChild(el('i', 'duo-mark duo-mark--p', partnerName())); }
      b.appendChild(marks);
      b.disabled = !!(reveal || picks.you || x.expired);
      b.addEventListener('click', () => {
        if (!inChat() || picks.you || reveal || m.id == null) return;
        x.picks = Object.assign({}, picks, { you: p });  // shown at once; the server confirms
        repaint(m);
        K.send({ type: 'duo_pick', id: m.id, pick: p });
        haptic('select');
      });
      row.appendChild(b);
    });
    card.appendChild(row);

    const foot = el('div', 'event-card__foot');
    if (x.expired) {
      foot.appendChild(el('small', 'event-card__by', S('app_game_expired')));
    } else if (reveal) {
      foot.appendChild(resultLine(game, x, reveal));
      if (game === 'match') {
        const sc = matchScore();
        if (sc.total) foot.appendChild(el('small', 'duo-score', S('app_match_score', { same: sc.same, total: sc.total, pct: Math.round(100 * sc.same / sc.total) })));
      }
      foot.appendChild(againButton(game));
    } else if (picks.you && picks.partner) {
      foot.appendChild(el('small', 'event-card__by', S('app_duo_opening')));
    } else if (picks.you) {
      foot.appendChild(el('small', 'event-card__by', S('app_duo_wait', { name: partnerName() })));
    } else if (picks.partner) {
      foot.appendChild(el('small', 'event-card__by is-hot', S('app_duo_partner_done', { name: partnerName() })));
    } else {
      foot.appendChild(el('small', 'event-card__by', S('app_duo_hint') + ' · ' + byLine(x)));
    }
    card.appendChild(foot);
    return card;
  }

  function resultLine(game, x, r) {
    let key;
    let vars = { name: partnerName() };
    if (game === 'who') {
      if (r.same) { key = 'app_who_agree'; vars = { who: r.you_think === 'you' ? S('app_you') : partnerName() }; }
      else key = 'app_who_disagree';
    } else if (game === 'guess') {
      const iAmStarter = r.starter === 'you';
      if (r.same) key = iAmStarter ? 'app_guess_partner_right' : 'app_guess_right';
      else {
        key = iAmStarter ? 'app_guess_partner_wrong' : 'app_guess_wrong';
        vars.answer = pickLabel('guess', x.value, iAmStarter ? r.you : r.partner);
      }
    } else if (game === 'quiz') {
      if (r.you_right && r.partner_right) key = 'app_quiz_both_right';
      else if (r.you_right) key = 'app_quiz_you_right';
      else if (r.partner_right) key = 'app_quiz_partner_right';
      else key = 'app_quiz_none_right';
      return el('b', 'event-card__result is-' + (r.you_right ? 'win' : 'draw'), S(key, vars));
    } else if (game === 'never') {
      if (r.you === 'yes' && r.partner === 'yes') key = 'app_never_both_yes';
      else if (r.you === 'no' && r.partner === 'no') key = 'app_never_both_no';
      else key = 'app_never_mixed';
    } else key = r.same ? 'app_duo_same' : 'app_duo_diff';
    return el('b', 'event-card__result is-' + (r.same ? 'win' : 'draw'), S(key, vars));
  }

  function againButton(game, extra) {
    const b = el('button', 'duo-again');
    b.type = 'button';
    b.append(icon('refresh'), el('span', null, S('app_game_again')));
    b.addEventListener('click', () => start(game, extra));
    return b;
  }

  function promptCard(m) {
    const x = m.extra;
    const card = el('div', 'event-card event-card--' + x.game);
    if (x.game === 'closer') {
      header(card, ['🌱', '🌿', '🌹'][(x.level || 1) - 1], 'app_game_closer');
      card.appendChild(el('small', 'event-card__hint', S('app_closer_level_' + (x.level || 1))));
      card.appendChild(el('b', 'event-card__q', S('app_closer_' + x.value)));
    } else {
      header(card, '💐', 'app_game_compliment');
      card.appendChild(el('b', 'event-card__q', S('app_compliment_' + x.value)));
    }
    const foot = el('div', 'event-card__foot');
    foot.appendChild(el('small', 'event-card__by', byLine(x)));
    const actions = el('div', 'event-card__actions');
    const write = el('button', 'duo-again');
    write.type = 'button';
    write.append(icon('send'), el('span', null, S('app_game_write')));
    write.addEventListener('click', () => { const i = K.input && K.input(); if (i) i.focus(); });
    const next = el('button', 'duo-again');
    next.type = 'button';
    next.append(icon('refresh'), el('span', null, S('app_game_next')));
    next.addEventListener('click', () => start(x.game, x.game === 'closer' ? { level: x.level || 1 } : null));
    actions.append(write, next);
    foot.appendChild(actions);
    card.appendChild(foot);
    return card;
  }

  /* --------------------------------------------- v9 two-player board games */

  function boardState(x) {
    if (x.board) return x.board;
    // before the first server update: the starter moves first (v17: after a stake is accepted)
    const turn = x.game === 'react' || x.stake ? null : (x.by === 'you' ? 'you' : 'partner');
    if (x.game === 'memory') {
      const size = x.size || MEMORY_SIZE;
      return { turn, mode: x.mode || 'duel', cards: Array(size).fill(null), scores: { you: 0, partner: 0 }, pairs: 0, total: size / 2, attempts: 0 };
    }
    return { turn, state: 'wait', lo: 1, hi: x.max || 100 };
  }

  function memoryStars(attempts) {
    return attempts <= 10 ? '⭐⭐⭐' : (attempts <= 14 ? '⭐⭐' : '⭐');
  }

  function turnLine(b) {
    if (b.result === 'team') {
      // memory "together": the board is clear
      const box = el('div', 'event-card__foot');
      box.append(el('span', 'memory-stars', memoryStars(b.attempts || 0)),
        el('b', 'event-card__result is-win', S('app_memory_team_done', { n: b.attempts || 0 })));
      return box;
    }
    if (b.mode && !b.result) {
      if (b.busy) return el('small', 'event-card__by', S('app_memory_peek'));
      if (b.turn === 'you') return el('small', 'event-card__by is-hot', S(b.mode === 'coop' ? 'app_memory_coop_your_turn' : 'app_board_your_turn'));
      return el('small', 'event-card__by', S('app_board_their_turn', { name: partnerName() }));
    }
    if (b.result) {
      const key = { win: 'app_board_win', lose: 'app_board_lose', draw: 'app_board_draw' }[b.result];
      return el('b', 'event-card__result is-' + (b.result === 'win' ? 'win' : 'draw'), S(key, { name: partnerName() }));
    }
    if (b.turn === 'you') return el('small', 'event-card__by is-hot', S('app_board_your_turn'));
    return el('small', 'event-card__by', S('app_board_their_turn', { name: partnerName() }));
  }

  function move(m, value) {
    const b = boardState(m.extra);
    if (!inChat() || m.extra.expired || b.result || b.busy || (m.extra.game !== 'react' && b.turn !== 'you')) return;
    K.send({ type: 'board_move', id: m.id, value });
    haptic('select');
  }

  function tttGrid(m, b) {
    const grid = el('div', 'ttt');
    const cells = b.cells || Array(9).fill(null);
    const line = new Set(b.line || []);
    cells.forEach((c, i) => {
      const cell = el('button', 'ttt__cell' + (c ? ' is-' + c : '') + (line.has(i) ? ' is-line' : ''));
      cell.type = 'button';
      cell.textContent = c === 'you' ? '❌' : (c === 'partner' ? '⭕' : '');
      cell.disabled = !!(c || b.result || b.turn !== 'you' || m.extra.expired);
      cell.addEventListener('click', () => move(m, i));
      grid.appendChild(cell);
    });
    return grid;
  }

  function c4Grid(m, b) {
    const grid = el('div', 'c4');
    const cells = b.cells || Array(C4_COLS * C4_ROWS).fill(null);
    const line = new Set(b.line || []);
    for (let col = 0; col < C4_COLS; col += 1) {
      const column = el('button', 'c4__col');
      column.type = 'button';
      const full = cells[col] !== null;
      column.disabled = !!(full || b.result || b.turn !== 'you' || m.extra.expired);
      for (let row = 0; row < C4_ROWS; row += 1) {
        const i = row * C4_COLS + col;
        const c = cells[i];
        column.appendChild(el('i', 'c4__cell' + (c ? ' is-' + c : '') + (line.has(i) ? ' is-line' : '')));
      }
      column.addEventListener('click', () => move(m, col));
      grid.appendChild(column);
    }
    return grid;
  }

  // v10 memory: 16 cards face down. Only turned cards carry their picture (the server keeps the rest).
  // Cards that changed side since the last paint flip with an animation.
  function memoryGrid(m, b) {
    const grid = el('div', 'memory');
    const cards = b.cards || [];
    const before = m.memUp || null;
    const now = new Set();
    const canFlip = !b.result && !b.busy && b.turn === 'you' && !m.extra.expired;
    cards.forEach((c, i) => {
      if (c) now.add(i);
      const wasUp = before ? before.has(i) : !!c;
      const card = el('button', 'memory__card' + (wasUp ? ' is-up' : '') +
        (c && c.by ? ' is-' + c.by : '') + (c && c.open ? ' is-open' : ''));
      card.type = 'button';
      card.append(el('span', 'memory__face memory__back', '?'),
        el('span', 'memory__face memory__front', c ? c.e : ((m.memFaces && m.memFaces[i]) || '')));
      card.disabled = !canFlip || !!c;
      card.addEventListener('click', () => { if (!card.disabled) move(m, i); });
      if (wasUp !== !!c) {
        // after the card is on screen: turn it (two frames, so the start state is painted first)
        requestAnimationFrame(() => requestAnimationFrame(() => card.classList.toggle('is-up', !!c)));
      }
      grid.appendChild(card);
    });
    // Keep the picture of a card that turns back, so the flip does not show an empty face.
    m.memFaces = cards.map((c, i) => (c ? c.e : ((m.memFaces && m.memFaces[i]) || '')));
    m.memUp = now;
    return grid;
  }

  function memoryBar(b) {
    const bar = el('div', 'memory-bar');
    if (b.mode === 'coop') {
      bar.append(el('span', null, S('app_memory_pairs', { n: b.pairs || 0, total: b.total || MEMORY_SIZE / 2 })),
        el('span', null, S('app_memory_moves', { n: b.attempts || 0 })));
    } else {
      const sc = b.scores || {};
      bar.append(el('span', 'is-you', S('app_you') + ': ' + (sc.you || 0)),
        el('span', 'is-partner', partnerName() + ': ' + (sc.partner || 0)));
    }
    return bar;
  }

  function numduelBox(m, b) {
    const box = el('div', 'numduel');
    box.appendChild(el('div', 'numduel__range', S('app_numduel_range', { lo: b.lo || 1, hi: b.hi || 100 })));
    if (b.last) {
      const hint = b.last.hint === 'exact' ? '🎯' : (b.last.hint === 'higher' ? '⬆️ ' + S('app_numduel_higher') : '⬇️ ' + S('app_numduel_lower'));
      box.appendChild(el('div', 'numduel__last', S('app_numduel_last', { who: b.last.by === 'you' ? S('app_you') : partnerName(), n: b.last.value }) + ' — ' + hint));
    }
    if (b.result && b.secret) box.appendChild(el('div', 'numduel__secret', S('app_numduel_secret', { n: b.secret })));
    if (!b.result && b.turn === 'you' && !m.extra.expired) {
      const row = el('form', 'numduel__form');
      const input = el('input');
      input.type = 'number';
      input.inputMode = 'numeric';
      input.min = String(b.lo || 1);
      input.max = String(b.hi || 100);
      input.placeholder = (b.lo || 1) + '–' + (b.hi || 100);
      const go = el('button', 'duo-again');
      go.type = 'submit';
      go.append(icon('send'), el('span', null, S('app_numduel_guess')));
      row.append(input, go);
      row.addEventListener('submit', (e) => {
        e.preventDefault();
        const v = parseInt(input.value, 10);
        if (!Number.isFinite(v) || v < (b.lo || 1) || v > (b.hi || 100)) { toast(S('app_numduel_range', { lo: b.lo || 1, hi: b.hi || 100 }), 'error'); return; }
        move(m, v);
      });
      box.appendChild(row);
    }
    return box;
  }

  function reactBox(m, b) {
    const st = b.result ? 'done' : (b.state || 'wait');
    const btn = el('button', 'react-pad is-' + st);
    btn.type = 'button';
    let label;
    if (st === 'go') label = S('app_react_go');
    else if (st === 'wait') label = S('app_react_wait');
    else if (b.reason === 'early') label = S(b.result === 'win' ? 'app_react_partner_early' : 'app_react_you_early', { name: partnerName() });
    else if (b.reason === 'timeout') label = S('app_react_timeout');
    else label = S(b.result === 'win' ? 'app_react_you_fast' : 'app_react_partner_fast', { name: partnerName(), ms: b.ms || 0 });
    btn.textContent = label;
    btn.disabled = st === 'done' || !!m.extra.expired;
    btn.addEventListener('pointerdown', (e) => { e.preventDefault(); move(m, 0); });
    return btn;
  }

  function boardCard(m) {
    const x = m.extra;
    if (!x.stake && x.board && x.board.stake) x.stake = x.board.stake;  // v20: also from the server's board update
    const b = boardState(x);
    const card = el('div', 'event-card event-card--board event-card--' + x.game + (x.stake ? ' event-card--stake' : ''));
    header(card, BOARD[x.game], 'app_game_' + x.game);
    if (x.stake) {
      card.appendChild(stakeBar(x, b));
      // v17: the game waits until the partner puts the same points
      if (!b.accepted && (!b.result || b.result === 'declined' || b.result === 'expired')) {
        if (x.expired && !b.result) b.result = 'expired';
        card.appendChild(stakeAsk(m, x, b));
        return card;
      }
    }
    if (x.game === 'memory') {
      card.appendChild(el('small', 'event-card__hint', S(b.mode === 'coop' ? 'app_memory_coop' : 'app_memory_duel')));
      card.appendChild(memoryGrid(m, b));
      card.appendChild(memoryBar(b));
    } else if (x.game === 'ttt') card.appendChild(tttGrid(m, b));
    else if (x.game === 'c4') card.appendChild(c4Grid(m, b));
    else if (x.game === 'numduel') card.appendChild(numduelBox(m, b));
    else card.appendChild(reactBox(m, b));
    const foot = el('div', 'event-card__foot');
    if (x.expired) foot.appendChild(el('small', 'event-card__by', S('app_game_expired')));
    else {
      if (x.game !== 'react' || b.result) foot.appendChild(turnLine(b));
      if (b.result && !x.stake) foot.appendChild(againButton(x.game, x.game === 'memory' ? { mode: b.mode || 'duel' } : null));
      if (b.result && b.reason === 'left') foot.appendChild(el('small', 'event-card__by', S('app_stake_left')));
    }
    card.appendChild(foot);
    return card;
  }

  function emojiCard(m) {
    const x = m.extra;
    const card = el('div', 'event-card event-card--emoji');
    header(card, '🤩', 'app_game_emoji');
    card.appendChild(el('small', 'event-card__hint', S('app_emoji_hint')));
    card.appendChild(el('div', 'emoji-riddle', S('app_emoji_' + x.value)));
    const answer = el('b', 'emoji-answer' + (x.shown ? ' is-on' : ''), S('app_emoji_' + x.value + '_a'));
    card.appendChild(answer);
    const foot = el('div', 'event-card__foot');
    const actions = el('div', 'event-card__actions');
    if (!x.shown) {
      const show = el('button', 'duo-again');
      show.type = 'button';
      show.append(icon('eye'), el('span', null, S('app_emoji_show')));
      show.addEventListener('click', () => { x.shown = true; repaint(m); haptic('light'); });
      actions.appendChild(show);
    }
    actions.appendChild(againButton('emoji'));
    foot.append(el('small', 'event-card__by', byLine(x)), actions);
    card.appendChild(foot);
    return card;
  }

  function onBoard(msg) {
    const m = state.messages.find((x) => x.id === msg.id && x.extra);
    if (!m) return;
    const x = m.extra;
    if (msg.state === 'expired') { x.expired = true; repaint(m); return; }
    x.board = msg;
    repaint(m);
    if (state.replaying) return;
    if (msg.stake && msg.accepted && !msg.result && msg.moves === 0) haptic('medium');
    if (msg.result === 'team') { haptic('success'); fx(['🤝', '🍓', '✨'], 20); }
    else if (msg.result === 'win') { haptic('success'); fx(['🏆', '🎉', '✨'], 20); }
    else if (msg.result === 'lose') haptic('error');
    else if (msg.state === 'go') haptic('heavy');
    else if (msg.turn === 'you') haptic('light');
  }

  function repaint(m) {
    if (!m.el) return;
    m.el.textContent = '';
    m.el.appendChild(K.renderEvent(m));
    K.persist();
  }

  const baseRender = K.renderEvent;
  K.renderEvent = (m) => {
    const x = m.extra || {};
    if (DUO[x.game]) return duoCard(m);
    if (BOARD[x.game]) return boardCard(m);
    if (x.game === 'emoji') return emojiCard(m);
    if (x.game === 'closer' || x.game === 'compliment') return promptCard(m);
    return baseRender(m);
  };

  /* -------------------------------------------------------- websocket */

  function onDuo(msg) {
    const m = state.messages.find((x) => x.id === msg.id && x.extra);
    if (!m) return;
    const x = m.extra;
    if (msg.state === 'expired') {
      if (x.game === 'wyr') { toast(S('app_game_expired'), 'error'); return; }
      x.expired = true;
      x.picks = {};
    } else if (msg.state === 'picked') {
      x.picks = Object.assign({}, x.picks, msg.by === 'you' ? { you: msg.pick || (x.picks && x.picks.you) } : { partner: true });
      if (msg.by === 'partner' && !state.replaying) haptic('light');
    } else if (msg.state === 'reveal') {
      // v10 fix: the quiz fields were dropped here, so every quiz ended "nobody was right"
      // and the right answer was never marked.
      x.reveal = {
        you: msg.you, partner: msg.partner, same: !!msg.same, you_think: msg.you_think, partner_thinks: msg.partner_thinks,
        starter: msg.starter, correct: msg.correct, you_right: !!msg.you_right, partner_right: !!msg.partner_right,
      };
      x.picks = { you: msg.you, partner: true };
      if (!state.replaying) {
        haptic(msg.same ? 'success' : 'light');
        if (msg.same) fx(x.game === 'match' ? ['💞', '✨', '💜'] : ['✨', '🎉'], 18);
      }
    }
    repaint(m);
  }

  K.hooks.ws.push((msg) => {
    if (msg.type === 'duo') onDuo(msg);
    else if (msg.type === 'board') onBoard(msg);
  });

  K.gamesSheet = gamesSheet;
  K.games = { open: gamesSheet, start };
})();
