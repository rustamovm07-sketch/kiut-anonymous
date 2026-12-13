/* KIUT Anonymous v17 — the shop. Everything is paid with Telegram Stars:
   tiers (Plus … VIP+), points packs, spotlight boosts and lucky spins, sticker packs and gifts.
   Goods arrive only after Telegram confirms the payment (the bot gives them). */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, icon, haptic, toast, api, state } = K;
  const ui = K.ui;
  const TABS = ['tiers', 'points', 'extras', 'stickers', 'gifts'];
  const TAB_ICONS = { tiers: '👑', points: '🪙', extras: '🚀', stickers: '🎨', gifts: '🎁' };
  const ICONS = { free: '🙂', plus: '✚', pro: '⚡', premium: '👑', premium_plus: '💠', vip: '💎', vip_plus: '🔱' };
  const RANK = { free: 0, plus: 1, pro: 2, premium: 3, premium_plus: 4, vip: 5, vip_plus: 6 };
  const TAGS = { premium: 'app_shop_tag_popular', vip: 'app_shop_tag_best' };

  const tierIcon = (t) => ((state.config && state.config.tier_icons) || ICONS)[t] || '👑';
  const tierName = (t) => S('app_tier_' + t);
  const fx = (list, n) => { if (K.luxe && K.luxe.fx) K.luxe.fx(list, n); };
  const myTier = () => (state.user && state.user.tier) || (state.user && state.user.premium ? 'premium' : 'free');

  /* ---------------------------------------------------------- paying */

  // Ask the server for a Stars invoice, open it inside Telegram; onPaid runs once the bot has the goods.
  function pay(sku, extra, btn, onPaid) {
    return ui.busy(btn, async () => {
      const res = await api('/api/shop/invoice', Object.assign({ sku }, extra || {}));
      const tg = K.tg;
      if (!tg || !tg.openInvoice) { ui.openLink(res.link); return; }
      tg.openInvoice(res.link, (status) => {
        if (status === 'paid') {
          haptic('success');
          fx(['⭐', '✨', '🎉'], 22);
          toast(S('app_shop_paid'), 'success');
          // The bot gives the goods when Telegram confirms the payment: refresh a moment later.
          setTimeout(async () => { try { await K.refreshProfile(); } catch (_) { /* offline */ } if (onPaid) onPaid(); }, 1600);
        } else if (status === 'failed') {
          toast(S('app_payment_failed'), 'error');
        }
      });
    });
  }

  const myPoints = () => (state.user && state.user.points) || 0;

  function setPoints(n) {
    if (typeof n !== 'number' || !state.user) return;
    state.user.points = n;
    const stat = $('stat-points');
    if (stat) stat.textContent = String(n);
  }

  // v20: not enough points - offer to get more (points packs are sold for Stars).
  function needPoints(price) {
    haptic('error');
    K.confirmSheet('🪙 ' + S('app_err_not_enough_points'), S('app_shop_need_points', { n: price, have: myPoints() }),
      S('app_shop_buy_points'), false, () => open('points'));
  }

  // v20: pay with points (tiers, sticker packs, boosts, spins).
  function payPoints(sku, price, title, btn, onPaid) {
    if (myPoints() < price) { needPoints(price); return; }
    K.confirmSheet(title, S('app_shop_points_confirm', { n: price, have: myPoints() }), '🪙 ' + price, false, () => ui.busy(btn, async () => {
      const res = await api('/api/shop/points', { sku });
      setPoints(res.points);
      haptic('success');
      fx(['🪙', '✨', '🎉'], 20);
      toast(S('app_shop_paid_points'), 'success');
      try { await K.refreshProfile(); } catch (_) { /* offline */ }
      if (K.stickers) K.stickers.reset();
      if (onPaid) onPaid();
    }));
  }

  // v20: gifts are bought with points only (the same as the gift sheet in a profile).
  function giftPoints(card, g, btn) {
    if (!card || !card.id || card.incognito || card.staff) { toast(S('app_partner_hidden')); return; }
    const gifts = (K.luxe && K.luxe.GIFTS) || {};
    if (g.premium && !(state.user && state.user.premium)) { K.closeSheet(); open('tiers'); toast(S('app_gift_premium')); return; }
    if (myPoints() < g.price) { needPoints(g.price); return; }
    K.confirmSheet((gifts[g.code] || '🎁') + ' ' + S('app_gift_' + g.code),
      S('app_shop_gift_points', { n: g.price, name: K.social.displayName(card) }), '🪙 ' + g.price, false, () => ui.busy(btn, async () => {
        const r = await api('/api/people/' + card.id + '/gift', { gift: g.code, anonymous: false });
        setPoints(r.points);
        haptic('success');
        fx([gifts[g.code] || '🎁', '✨'], 18);
        toast(S('app_gift_sent'), 'success');
        if (state.chat === 'chat' && state.partner && state.partner.id === card.id) K.addSystem(S('app_gift_sent_chat', { gift: gifts[g.code] || '🎁' }));
      }));
  }

  // Two ways to pay: Stars and points.
  function payRow(stars, points, onStars, onPoints) {
    const row = el('div', 'pay-row');
    if (stars) {
      const s = el('button', 'btn btn--primary pay-row__stars');
      s.type = 'button';
      s.textContent = '⭐ ' + stars;
      s.addEventListener('click', () => onStars(s));
      row.appendChild(s);
    }
    if (points) {
      const p = el('button', 'btn btn--soft pay-row__points' + (myPoints() < points ? ' is-short' : ''));
      p.type = 'button';
      p.textContent = '🪙 ' + points;
      p.addEventListener('click', () => onPoints(p));
      row.appendChild(p);
    }
    return row;
  }

  /* ------------------------------------------------------------ parts */

  function perkLines(row) {
    const out = [];
    out.push(row.chats == null ? '💬 ' + S('app_perk_chats_unlimited') : '💬 ' + S('app_perk_chats', { n: row.chats }));
    if (row.history_hours == null) out.push('🗂 ' + S('app_perk_history_forever'));
    else if (row.history_hours >= 48) out.push('🗂 ' + S('app_perk_history_days', { n: Math.round(row.history_hours / 24) }));
    else out.push('🗂 ' + S('app_perk_history_hours', { n: row.history_hours }));
    out.push('🎙 ' + S('app_perk_voice', { n: Math.max(1, Math.round((row.voice_seconds || 60) / 60)) }));
    if (row.groups > 0) out.push('👥 ' + S('app_perk_groups', { n: row.groups, size: row.group_size }));
    if (row.daily_x > 1) out.push('🎁 ' + S('app_perk_daily_x', { n: row.daily_x }));
    if (row.spins) out.push('🎰 ' + S('app_perk_spins', { n: row.spins }));
    if (row.gift_discount) out.push('🏷 ' + S('app_perk_gift_discount', { n: row.gift_discount }));
    if (row.stickers_all) out.push('🎨 ' + S('app_perk_stickers_all'));
    if (row.idle_forever) out.push('♾ ' + S('app_perk_idle_forever'));
    out.push('✨ ' + S(row.rank >= RANK.premium ? 'app_perk_premium_all' : 'app_perk_premium_base'));
    return out;
  }

  function sectionTitle(text) { return el('div', 'section-title', text); }

  function hero(data) {
    const box = el('div', 'shop-hero');
    const tier = data.tier || 'free';
    const badge = el('div', 'shop-hero__tier tier--' + tier);
    badge.append(el('span', 'shop-hero__icon', tierIcon(tier)), el('b', null, tier === 'free' ? S('app_tier_free') : tierName(tier)));
    if (data.premium_until && tier !== 'free') badge.appendChild(el('small', null, S('app_premium_until', { date: K.fmtShortDate(data.premium_until) })));
    const bal = el('div', 'shop-hero__balance');
    const b = data.balance || {};
    [['🪙', b.points, 'app_points'], ['🚀', b.boosts, 'app_shop_boosts'], ['🎰', b.spins, 'app_shop_spins']].forEach(([e, n, key]) => {
      const cell = el('div', 'shop-hero__cell');
      cell.append(el('b', null, e + ' ' + (n || 0)), el('small', null, S(key)));
      bal.appendChild(cell);
    });
    box.append(badge, bal);
    return box;
  }

  /* ------------------------------------------------------------- tabs */

  function tiers(view, data, reload) {
    let plan = (data.plans || []).includes('1m') ? '1m' : (data.plans || ['1m'])[0];
    const mine = RANK[data.tier || 'free'] || 0;
    view.appendChild(el('p', 'muted page-sub', S('app_shop_tiers_lead')));
    const plans = ui.chips((data.plans || []).map((p) => [p, S('app_plan_' + p)]), plan, (p) => { plan = p; paint(); });
    plans.classList.add('shop-plans');
    view.appendChild(plans);
    const list = el('div', 'tier-list');
    view.appendChild(list);
    function paint() {
      list.textContent = '';
      (data.tiers || []).filter((r) => r.tier !== 'free').forEach((row) => {
        const card = el('div', 'tier-card tier--' + row.tier + (row.rank === mine ? ' is-current' : ''));
        const head = el('div', 'tier-card__head');
        head.append(el('span', 'tier-card__icon', row.icon || tierIcon(row.tier)), el('b', 'tier-card__name', tierName(row.tier)));
        if (row.rank === mine) head.appendChild(el('span', 'tier-card__tag tier-card__tag--now', S('app_shop_tag_current')));
        else if (TAGS[row.tier]) head.appendChild(el('span', 'tier-card__tag', S(TAGS[row.tier])));
        card.appendChild(head);
        const ul = el('ul', 'tier-card__perks');
        perkLines(row).forEach((line) => ul.appendChild(el('li', null, line)));
        card.appendChild(ul);
        const price = (row.prices || {})[plan];
        const pts = (row.points || {})[plan];
        const days = (row.days || {})[plan];
        const lower = row.rank < mine;
        const sku = 't.' + row.tier + '.' + plan;
        if (lower || !price) {
          const btn = el('button', 'btn btn--block btn--ghost tier-card__buy');
          btn.type = 'button';
          btn.disabled = true;
          btn.textContent = S('app_shop_tier_lower');
          card.appendChild(btn);
        } else {
          card.appendChild(el('small', 'tier-card__action', row.rank === mine ? S('app_shop_extend') : S('app_shop_get')));
          card.appendChild(payRow(price, pts, (b) => pay(sku, null, b, reload),
            (b) => payPoints(sku, pts, tierIcon(row.tier) + ' ' + tierName(row.tier) + ' · ' + S('app_plan_' + plan), b, reload)));
        }
        if (days) card.appendChild(el('small', 'tier-card__days', S('app_days', { n: days })));
        list.appendChild(card);
      });
    }
    paint();
    view.appendChild(el('small', 'fine', S('app_shop_tiers_fine')));
  }

  // A tile with a Stars price (and, v20, a points price when it can be paid with points).
  function packTile(emoji, title, sub, stars, tag, onStars, points, onPoints) {
    const b = el('div', 'shop-tile');
    b.append(el('span', 'shop-tile__emoji', emoji));
    const t = el('span', 'shop-tile__text');
    t.append(el('b', null, title));
    if (sub) t.appendChild(el('small', null, sub));
    b.appendChild(t);
    b.appendChild(payRow(stars, points, onStars, onPoints || (() => {})));
    if (tag) b.appendChild(el('i', 'shop-tile__tag', tag));
    return b;
  }

  function points(view, data, reload) {
    view.appendChild(el('p', 'muted page-sub', S('app_shop_points_lead')));
    const packs = data.points || [];
    const base = packs.length ? packs[0].points / packs[0].stars : 1;
    const grid = el('div', 'shop-grid');
    packs.forEach((p) => {
      const bonus = Math.round(((p.points / p.stars) / base - 1) * 100);
      grid.appendChild(packTile('🪙', S('app_points_n', { n: p.points }), null, p.stars, bonus > 0 ? '+' + bonus + '%' : null,
        (b) => pay(p.sku, null, b, reload)));
    });
    view.appendChild(grid);
    view.appendChild(sectionTitle('🪙 ' + S('app_shop_earn_title')));
    const earn = el('ul', 'earn-list');
    ['daily', 'streak', 'invite', 'spin', 'games'].forEach((k) => earn.appendChild(el('li', null, S('app_shop_earn_' + k))));
    view.appendChild(earn);
    if (K.me && K.me.openRewards) {
      view.appendChild(ui.button(S('app_shop_earn_open'), 'btn--soft btn--block', () => { K.closePage(); K.me.openRewards(); }, 'gift'));
    }
    view.appendChild(el('small', 'fine', S('app_shop_points_use')));
  }

  function extras(view, data, reload) {
    view.appendChild(sectionTitle('🚀 ' + S('app_shop_boosts')));
    view.appendChild(el('p', 'muted page-sub', S('app_shop_boosts_lead')));
    const g1 = el('div', 'shop-grid');
    (data.boosts || []).forEach((p) => {
      const title = S('app_shop_n_boosts', { n: p.count });
      g1.appendChild(packTile('🚀', title, null, p.stars, null, (b) => pay(p.sku, null, b, reload),
        p.points, (b) => payPoints(p.sku, p.points, '🚀 ' + title, b, reload)));
    });
    view.appendChild(g1);
    view.appendChild(sectionTitle('🎰 ' + S('app_shop_spins')));
    view.appendChild(el('p', 'muted page-sub', S('app_shop_spins_lead')));
    const g2 = el('div', 'shop-grid');
    (data.spins || []).forEach((p) => {
      const title = S('app_shop_n_spins', { n: p.count });
      g2.appendChild(packTile('🎰', title, null, p.stars, null, (b) => pay(p.sku, null, b, reload),
        p.points, (b) => payPoints(p.sku, p.points, '🎰 ' + title, b, reload)));
    });
    view.appendChild(g2);
    view.appendChild(sectionTitle('🎮 ' + S('app_stake_title')));
    view.appendChild(el('p', 'muted page-sub', S('app_stake_lead')));
  }

  function stickers(view, data, reload) {
    view.appendChild(el('p', 'muted page-sub', S('app_shop_stickers_lead')));
    (data.stickers || []).forEach((p) => {
      const card = el('div', 'stk-pack' + (p.owned ? ' is-owned' : ''));
      const head = el('div', 'stk-pack__head');
      head.append(el('span', 'stk-pack__icon', p.icon), el('b', null, S('app_stk_pack_' + p.code)));
      if (p.owned) head.appendChild(el('span', 'stk-pack__state', '✓ ' + S(p.access === 'free' ? 'app_shop_free' : 'app_shop_owned')));
      else if (p.access === 'tier') {
        const action = el('button', 'btn btn--soft btn--sm');
        action.type = 'button';
        action.textContent = tierIcon(p.value) + ' ' + tierName(p.value);
        action.addEventListener('click', () => { haptic('select'); K.closePage(); open('tiers'); });
        head.appendChild(action);
      }
      card.appendChild(head);
      const row = el('div', 'stk-pack__row');
      p.stickers.forEach((e) => row.appendChild(el('span', 'stk-pack__item', e)));
      card.appendChild(row);
      if (!p.owned && p.access === 'stars') {
        const sku = 'stk.' + p.code;
        card.appendChild(payRow(p.value, p.points, (b) => pay(sku, null, b, reload),
          (b) => payPoints(sku, p.points, p.icon + ' ' + S('app_stk_pack_' + p.code), b, reload)));
      }
      view.appendChild(card);
    });
    view.appendChild(el('small', 'fine', S('app_shop_stickers_fine')));
  }

  // People the buyer can give a gift to: partners of open chats (not hidden, not the administration).
  function giftTargets() {
    return Object.values(state.chats || {}).map((c) => c.partner)
      .filter((p) => p && p.id && !p.incognito && !p.staff);
  }

  // v20: gifts for points only.
  function gifts(view, data) {
    view.appendChild(el('p', 'muted page-sub', S('app_shop_gifts_lead')));
    view.appendChild(el('div', 'stake-balance', S('app_stake_balance', { n: myPoints() })));
    const emoji = (K.luxe && K.luxe.GIFTS) || {};
    const grid = el('div', 'gift-grid');
    const list = (data.gifts || []).slice().sort((a, b) => a.price - b.price);
    list.forEach((g) => {
      const b = el('button', 'gift-tile' + (g.premium ? ' is-premium' : '') + (g.base >= 700 ? ' is-stars' : ''));
      b.type = 'button';
      b.append(el('b', 'gift-tile__emoji', emoji[g.code] || '🎁'), el('span', null, S('app_gift_' + g.code)), el('small', null, '🪙 ' + g.price));
      if (g.base >= 700) b.appendChild(el('i', 'gift-tile__sale', S('app_shop_exclusive')));
      b.addEventListener('click', () => {
        haptic('select');
        const people = giftTargets();
        K.openSheet(S('app_shop_gift_who'), (body) => {
          if (!people.length) { body.appendChild(el('p', 'sheet-sub', S('app_shop_gift_nobody'))); return; }
          body.appendChild(el('p', 'sheet-sub', S('app_shop_gift_pick')));
          people.forEach((p) => body.appendChild(K.actionButton('gift', K.social.displayName(p), () => {
            K.closeSheet();
            giftPoints(p, g, b);
          })));
        });
      });
      grid.appendChild(b);
    });
    view.appendChild(grid);
  }

  /* ------------------------------------------------------------- page */

  function open(tab) {
    let current = TABS.includes(tab) ? tab : 'tiers';
    K.openPage('🛍 ' + S('app_shop'), async (body, page) => {
      page.el.classList.add('page--shop');
      body.appendChild(ui.skeleton(3));
      let data;
      try { data = await api('/api/shop'); } catch (err) { body.textContent = ''; ui.showError(err); return; }
      body.textContent = '';
      const top = el('div');
      const view = el('div', 'shop-view');
      const tabs = ui.segmented(TABS.map((k) => [k, TAB_ICONS[k] + ' ' + S('app_shop_tab_' + k)]), current, (v) => { current = v; paint(); }, 'shop-tabs');
      body.append(top, tabs, view);
      function paint() {
        top.textContent = '';
        top.appendChild(hero(data));
        view.textContent = '';
        ({ tiers, points, extras, stickers, gifts })[current](view, data, reload);
      }
      async function reload() {
        try { data = await api('/api/shop'); } catch (_) { return; }
        if (page.el.isConnected) paint();
        if (K.stickers) K.stickers.reset();
      }
      paint();
    }, { className: 'page--shop' });
  }

  // A big button that opens the shop (profile, Premium page).
  function entry(tab, before) {
    const b = el('button', 'shop-entry');
    b.type = 'button';
    b.append(el('span', 'shop-entry__icon', '🛍'));
    const t = el('span', 'shop-entry__text');
    // v20.1: data-i18n - the profile button is built before the texts arrive (it showed "app_shop")
    const name = el('b', null, S('app_shop'));
    const sub = el('small', null, S('app_shop_entry_sub'));
    name.dataset.i18n = 'app_shop';
    sub.dataset.i18n = 'app_shop_entry_sub';
    t.append(name, sub);
    b.append(t, el('span', 'shop-entry__tiers', '✚ ⚡ 👑 💠 💎 🔱'));
    b.addEventListener('click', () => { haptic('medium'); if (before) before(); open(tab); });
    return b;
  }

  document.addEventListener('DOMContentLoaded', () => {
    const card = $('premium-card');
    if (card) card.after(entry('tiers'));
  });

  K.tierIcon = tierIcon;
  K.shop = { open, pay, payPoints, giftPoints, needPoints, entry, tierIcon, myTier };
})();
