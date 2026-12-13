/* KIUT Anonymous — rewards, referral, Premium and notification settings. */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, icon, haptic, toast, api, ui } = K;
  let rewards = null;

  /* ---------------------------------------------------------- rewards */

  async function loadRewards() {
    try {
      rewards = await api('/api/me/rewards');
      paintHomeDaily();
      $('profile-streak').textContent = rewards.streak ? S('app_streak_days', { n: rewards.streak }) : '';
      if (K.state.user) K.state.user.points = rewards.points;
      $('stat-points').textContent = rewards.points;
    } catch (_) { /* home card stays hidden */ }
    return rewards;
  }

  function paintHomeDaily() {
    const card = $('home-daily');
    if (!rewards) { card.hidden = true; return; }
    card.hidden = false;
    card.classList.toggle('is-claimed', rewards.claimed_today);
    $('home-daily-sub').textContent = rewards.claimed_today
      ? S('app_daily_done', { n: rewards.streak })
      : S('app_daily_ready', { points: rewards.next_points });
    $('home-daily-action').textContent = rewards.claimed_today ? rewards.points + ' ' + S('app_pts') : '+' + rewards.next_points;
  }

  async function claimDaily(btn, after) {
    return ui.busy(btn, async () => {
      const res = await api('/api/me/daily', {});
      Object.assign(rewards, res);
      if (res.claimed) {
        haptic('success');
        burst(btn);
        toast(S('app_daily_claimed', { points: res.awarded }), 'success');
      } else {
        toast(S('app_daily_already'));
      }
      paintHomeDaily();
      $('stat-points').textContent = rewards.points;
      if (K.state.user) K.state.user.points = rewards.points;
      if (after) after();
    });
  }

  // Small celebratory particle burst (pure CSS animation).
  function burst(anchor) {
    if (!anchor) return;
    const rect = anchor.getBoundingClientRect();
    const layer = el('div', 'burst');
    layer.style.left = rect.left + rect.width / 2 + 'px';
    layer.style.top = rect.top + rect.height / 2 + 'px';
    for (let i = 0; i < 14; i += 1) {
      const p = el('i');
      const angle = (Math.PI * 2 * i) / 14;
      p.style.setProperty('--x', Math.cos(angle) * (60 + Math.random() * 40) + 'px');
      p.style.setProperty('--y', Math.sin(angle) * (60 + Math.random() * 40) + 'px');
      layer.appendChild(p);
    }
    document.body.appendChild(layer);
    setTimeout(() => layer.remove(), 900);
  }

  function openRewards() {
    K.openPage(S('app_rewards'), async (body) => {
      body.appendChild(ui.skeleton(2));
      const data = await loadRewards();
      body.textContent = '';
      if (!data) { body.appendChild(ui.empty('gift', S('error_generic'))); return; }
      const paint = () => {
        body.textContent = '';
        const hero = el('div', 'points-hero');
        hero.appendChild(el('small', null, S('app_points_balance')));
        hero.appendChild(el('b', 'points-hero__value grad-text', String(rewards.points)));
        const streak = el('div', 'streak');
        for (let i = 1; i <= 7; i += 1) {
          const day = el('span', 'streak__day' + (i <= (rewards.streak % 7 || (rewards.streak ? 7 : 0)) ? ' is-on' : ''));
          day.appendChild(icon('flame'));
          day.appendChild(el('small', null, String(i)));
          streak.appendChild(day);
        }
        hero.appendChild(streak);
        hero.appendChild(el('p', 'muted', rewards.streak ? S('app_streak_days', { n: rewards.streak }) : S('app_streak_start')));
        const claim = ui.button(rewards.claimed_today ? S('app_daily_come_back') : S('app_daily_claim', { points: rewards.next_points }),
          'btn--primary btn--block', () => claimDaily(claim, paint), 'gift');
        claim.disabled = rewards.claimed_today;
        hero.appendChild(claim);
        body.appendChild(hero);

        body.appendChild(sectionTitle('app_referral'));
        const ref = el('div', 'card');
        ref.appendChild(el('p', 'muted', S('app_referral_sub', { points: rewards.referral.bonus })));
        const link = el('button', 'link-box');
        link.type = 'button';
        link.appendChild(el('span', null, rewards.referral.link));
        link.appendChild(icon('copy'));
        link.addEventListener('click', () => ui.copyText(rewards.referral.link));
        ref.appendChild(link);
        // v8: Telegram's own chat picker with the invite card (inline mode); plain link share as fallback.
        const tgApp = window.Telegram && window.Telegram.WebApp;
        const canPick = rewards.referral.inline && tgApp && tgApp.switchInlineQuery && tgApp.isVersionAtLeast && tgApp.isVersionAtLeast('6.7');
        if (canPick) {
          ref.appendChild(ui.button(S('app_share_telegram'), 'btn--primary btn--block', () => {
            haptic('select');
            try { tgApp.switchInlineQuery('', ['users', 'groups', 'channels']); } catch (_) { shareLink(); }
          }, 'share'));
        }
        ref.appendChild(ui.button(S('app_share'), 'btn--soft btn--block', shareLink, canPick ? 'copy' : 'share'));
        const stats = el('div', 'mini-stats');
        stats.appendChild(miniStat(rewards.referral.invited, S('app_referral_invited')));
        stats.appendChild(miniStat(rewards.referral.qualified, S('app_referral_qualified')));
        ref.appendChild(stats);
        ref.appendChild(el('small', 'fine', S('app_referral_rule')));
        body.appendChild(ref);
        if (rewards.referral.milestones && rewards.referral.milestones.length) body.appendChild(milestonesCard(rewards.referral));

        body.appendChild(sectionTitle('app_spend_points'));
        const spend = el('div', 'card card--row');
        const ic = el('div', 'premium__icon');
        ic.appendChild(icon('crown'));
        const txt = el('div', 'grow');
        txt.appendChild(el('b', null, S('app_redeem_title', { days: rewards.redeem.days })));
        txt.appendChild(el('small', 'muted', S('app_redeem_cost', { points: rewards.redeem.cost })));
        const go = ui.button(S('app_redeem'), 'btn--primary btn--sm', () => redeem(go, paint));
        go.disabled = rewards.points < rewards.redeem.cost;
        spend.append(ic, txt, go);
        body.appendChild(spend);
        body.appendChild(el('small', 'fine', S('app_points_how')));
      };
      paint();
    });
  }

  function shareLink() {
    const url = 'https://t.me/share/url?url=' + encodeURIComponent(rewards.referral.link) + '&text=' + encodeURIComponent(S('app_share_text'));
    ui.openLink(url);
  }

  /* v8 invite milestones: Premium gifts for 1, 3, 5, 10 friends. */
  function milestonesCard(ref) {
    const card = el('div', 'card milestones');
    const head = el('div', 'milestones__head');
    head.appendChild(el('b', null, S('app_milestones_title')));
    const nxt = ref.next;
    head.appendChild(el('small', 'muted', nxt
      ? S('app_milestones_next', { n: Math.max(0, nxt.friends - ref.qualified), days: nxt.days })
      : S('app_milestones_all_done')));
    card.appendChild(head);
    if (nxt) {
      const prev = ref.milestones.filter((m) => m.done).map((m) => m.friends).pop() || 0;
      const span = Math.max(1, nxt.friends - prev);
      const bar = el('div', 'milestones__bar');
      const fill = el('i');
      fill.style.width = Math.min(100, Math.round(((ref.qualified - prev) / span) * 100)) + '%';
      bar.appendChild(fill);
      card.appendChild(bar);
    }
    const list = el('div', 'milestones__list');
    ref.milestones.forEach((m) => {
      const item = el('div', 'milestone' + (m.done ? ' is-done' : (nxt && m.friends === nxt.friends ? ' is-next' : '')));
      const dot = el('span', 'milestone__dot');
      dot.appendChild(icon(m.done ? 'check' : 'gift'));
      const txt = el('span', 'milestone__text');
      txt.appendChild(el('b', null, S('app_milestone_friends', { n: m.friends })));
      txt.appendChild(el('small', null, S('app_milestone_reward', { days: m.days })));
      item.append(dot, txt);
      list.appendChild(item);
    });
    card.appendChild(list);
    card.appendChild(el('small', 'fine', S('app_milestones_rule')));
    return card;
  }

  function miniStat(value, label) {
    const s = el('div', 'mini-stat');
    s.appendChild(el('b', null, String(value)));
    s.appendChild(el('small', null, label));
    return s;
  }

  function sectionTitle(key) {
    const t = el('div', 'section-title');
    t.appendChild(el('span', null, S(key)));
    return t;
  }

  async function redeem(btn, after) {
    K.confirmSheet(S('app_redeem'), S('app_redeem_confirm', { points: rewards.redeem.cost, days: rewards.redeem.days }), S('app_redeem'), false, () => ui.busy(btn, async () => {
      const res = await api('/api/me/redeem', {});
      rewards.points = res.points;
      K.setUser({ premium: res.premium, premium_until: res.premium_until, points: res.points });
      haptic('success');
      burst(btn);
      toast(S('app_premium_activated'), 'success');
      after();
    }));
  }

  /* ---------------------------------------------------------- premium */

  const BENEFITS = [
    // v10: the designs
    ['sparkle', 'app_benefit_designs'],
    // v6 first: what people notice most
    ['chat', 'app_benefit_chats'], ['mic', 'app_benefit_voice'], ['camera', 'app_benefit_stories'],
    ['eye', 'app_benefit_story_viewers'], ['edit', 'app_benefit_edit48'],
    ['search', 'app_benefit_unlimited'], ['filter', 'app_benefit_search_filters'],
    ['bolt', 'app_benefit_priority'], ['chat', 'app_benefit_invites'],
    ['eye', 'app_benefit_once'],
    ['mask', 'app_benefit_incognito'], ['star', 'app_benefit_avatars'],
    ['users', 'app_benefit_friends'],
    ['eye', 'app_benefit_hide_read'], ['edit', 'app_benefit_hide_typing'],
    ['globe', 'app_benefit_same_lang'], ['crown', 'app_benefit_badge'],
    ['flame', 'app_benefit_boost'], ['heart', 'app_benefit_likes'],
    ['filter', 'app_benefit_filters'], ['feather', 'app_benefit_posts'],
    ['sparkle', 'app_benefit_accent'], ['gift', 'app_benefit_points'],
    ['eye-off', 'app_benefit_noads'],
    // v5 Luxe
    ['crown', 'app_benefit_frames'], ['image', 'app_benefit_covers'], ['sparkle', 'app_benefit_glow'],
    ['eye', 'app_benefit_viewers'], ['gift', 'app_benefit_gifts'], ['edit', 'app_benefit_notes'],
    ['star', 'app_benefit_bursts'], ['image', 'app_benefit_walls'], ['list', 'app_benefit_phrases'],
    ['sparkle', 'app_benefit_spins'], ['bolt', 'app_benefit_boost_half'],
  ];

  function openPremium() {
    K.openPage(S('app_profile_premium'), async (body, page) => {
      page.el.classList.add('page--premium');
      body.appendChild(ui.skeleton(2));
      let data;
      try { data = await api('/api/premium'); } catch (err) { body.textContent = ''; ui.showError(err); return; }
      body.textContent = '';
      const hero = el('div', 'premium-hero');
      const crown = el('div', 'premium-hero__crown');
      crown.appendChild(icon('crown'));
      hero.appendChild(crown);
      hero.appendChild(el('h2', 'display-sm', 'KIUT ' + 'Premium'));
      hero.appendChild(el('p', 'muted', data.premium
        ? (data.premium_until ? S('app_premium_until', { date: K.fmtShortDate(data.premium_until) }) : S('app_premium_active'))
        : S('app_premium_hero_sub')));
      body.appendChild(hero);
      // v17: Plus ... VIP+ live in the shop
      if (K.shop) body.appendChild(K.shop.entry('tiers', () => page.close()));

      const list = el('div', 'benefits');
      BENEFITS.forEach(([ic, key]) => {
        const row = el('div', 'benefit');
        const i = el('span', 'benefit__icon');
        i.appendChild(icon(ic));
        const cfg = K.state.config || {};
        row.append(i, el('span', null, S(key, {
          n: data.post_limit || '', chats: cfg.premium_chats || 20, free_chats: cfg.free_chats || 5,
          minutes: Math.round((cfg.premium_voice_seconds || 300) / 60),
        })));
        list.appendChild(row);
      });
      body.appendChild(list);
      if (data.premium) {
        body.appendChild(ui.button(S('app_premium_open_settings'), 'btn--soft btn--block', () => { page.close(); K.settings.open(); }, 'gear'));
      }

      body.appendChild(sectionTitle(data.premium ? 'app_premium_extend' : 'app_premium_choose'));
      const plans = data.plans && data.plans.length ? data.plans
        : [{ plan: '1m', months: 1, days: data.days, discount: 0, prices: data.prices }];
      let selected = plans.find((p) => p.plan === '3m') || plans[0];

      const planRow = el('div', 'plans');
      const payBox = el('div', 'pay-box');
      const paintPay = () => {
        payBox.textContent = '';
        selected.prices.forEach((p) => {
          const label = p.method === 'stars' ? S('app_pay_stars') : S('app_pay_card', { provider: (data.provider || '').toUpperCase() });
          const b = el('button', 'price' + (p.method === 'stars' ? ' price--stars' : ''));
          b.type = 'button';
          const left = el('span', 'price__left');
          left.appendChild(icon(p.method === 'stars' ? 'star' : 'crown'));
          const t = el('span', 'price__text');
          t.appendChild(el('b', null, label));
          t.appendChild(el('small', null, S('app_days', { n: selected.days })));
          left.appendChild(t);
          b.append(left, el('span', 'price__amount', p.display));
          b.addEventListener('click', () => buy(p.method, b, selected.plan));
          payBox.appendChild(b);
        });
      };
      plans.forEach((plan) => {
        const card = el('button', 'plan' + (plan === selected ? ' is-active' : ''));
        card.type = 'button';
        if (plan.plan === '3m') card.appendChild(el('span', 'plan__tag', S('app_plan_popular')));
        else if (plan.plan === '1w') card.appendChild(el('span', 'plan__tag plan__tag--try', S('app_plan_try')));
        else if (plan.discount) card.appendChild(el('span', 'plan__tag plan__tag--save', '-' + plan.discount + '%'));
        if (!plan.months) {
          // v6 week plan: a cheap first step into Premium
          card.appendChild(el('b', 'plan__months', String(plan.days)));
          card.appendChild(el('small', 'plan__unit', S('app_plan_week')));
        } else {
          card.appendChild(el('b', 'plan__months', String(plan.months)));
          card.appendChild(el('small', 'plan__unit', S(plan.months === 1 ? 'app_plan_month' : 'app_plan_months')));
        }
        const stars = plan.prices.find((x) => x.method === 'stars');
        if (stars) card.appendChild(el('span', 'plan__price', stars.display));
        if (plan.discount) card.appendChild(el('small', 'plan__save', S('app_plan_save', { n: plan.discount })));
        card.addEventListener('click', () => {
          if (selected === plan) return;
          selected = plan;
          haptic('select');
          planRow.querySelectorAll('.plan').forEach((x) => x.classList.toggle('is-active', x === card));
          paintPay();
        });
        planRow.appendChild(card);
      });
      body.appendChild(planRow);
      body.appendChild(payBox);
      paintPay();

      body.appendChild(el('small', 'fine', S('app_premium_fine')));
      const pts = ui.button(S('app_premium_with_points'), 'btn--ghost btn--block', () => { page.close(); openRewards(); }, 'gift');
      body.appendChild(pts);
    });
  }
  async function buy(method, btn, plan) {
    await ui.busy(btn, async () => {
      const res = await api('/api/premium/invoice', { method, plan: plan || '1m' });
      const tg = K.tg;
      if (!tg || !tg.openInvoice) { ui.openLink(res.link); return; }
      tg.openInvoice(res.link, (status) => {
        if (status === 'paid') {
          haptic('success');
          burst(btn);
          toast(S('app_payment_ok'), 'success');
          // The bot activates Premium when Telegram confirms the payment.
          setTimeout(async () => { await K.refreshProfile(); if (K.pageDepth()) K.closePage(); }, 1500);
        } else if (status === 'failed') {
          toast(S('app_payment_failed'), 'error');
        }
      });
    });
  }

  /* ---------------------------------------------------- notifications */

  function openNotifications() {
    K.openPage(S('app_notifications'), async (body) => {
      body.appendChild(el('p', 'muted page-sub', S('app_notifications_sub')));
      const box = el('div', 'list');
      body.appendChild(box);
      try {
        const data = await api('/api/me/settings');
        [['notify_comments', 'app_notify_comments', 'app_notify_comments_sub'],
          ['notify_matches', 'app_notify_matches', 'app_notify_matches_sub'],
          ['notify_system', 'app_notify_system', 'app_notify_system_sub']].forEach(([key, label, sub]) => {
          box.appendChild(ui.toggleRow(S(label), S(sub), data[key], async (value, sw) => {
            try { await api('/api/me/settings', { [key]: value }); }
            catch (err) { sw.checked = !value; ui.showError(err); }
          }));
        });
      } catch (err) { ui.showError(err); }
    });
  }

  function init() {
    $('home-daily').hidden = true;
    $('home-daily').addEventListener('click', () => {
      if (!rewards) return;
      if (rewards.claimed_today) openRewards(); else claimDaily($('home-daily'));
    });
    $('premium-card').addEventListener('click', openPremium);
    $('open-rewards').addEventListener('click', openRewards);
  }

  K.hooks.main.push(loadRewards);
  K.hooks.lang.push(() => { if (rewards) paintHomeDaily(); });
  K.me = { openPremium, openRewards, loadRewards, openNotifications };
  document.addEventListener('DOMContentLoaded', init);
})();
