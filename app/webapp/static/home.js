/* KIUT Anonymous — home screen: greeting, live campus pulse, trending posts, staff badge. */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, icon, haptic, api } = K;
  const REFRESH_MS = 45000;
  let lastLoad = 0;

  /* --------------------------------------------------------- greeting */

  function greetingKey() {
    const h = new Date().getHours();
    if (h >= 5 && h < 12) return 'app_greet_morning';
    if (h >= 12 && h < 18) return 'app_greet_day';
    if (h >= 18 && h < 23) return 'app_greet_evening';
    return 'app_greet_night';
  }

  function paintGreeting() { $('home-greeting').textContent = S(greetingKey()); }

  /* ------------------------------------------------------------ pulse */

  // Animate a number from its current value to `to` (ease-out, ~0.7 s).
  function countTo(node, to) {
    const from = Number(node.dataset.value || 0);
    node.dataset.value = String(to);
    if (from === to || window.matchMedia('(prefers-reduced-motion: reduce)').matches) { node.textContent = fmt(to); return; }
    const start = performance.now();
    const step = (now) => {
      const t = Math.min(1, (now - start) / 700);
      const eased = 1 - Math.pow(1 - t, 3);
      node.textContent = fmt(Math.round(from + (to - from) * eased));
      if (t < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  function fmt(n) { return n >= 10000 ? (n / 1000).toFixed(n >= 100000 ? 0 : 1) + 'k' : String(n); }

  async function loadPulse() {
    try {
      const p = await api('/api/pulse');
      // The WebSocket keeps #online-count live; prefer it over this (possibly older) snapshot.
      const live = Number($('online-count').textContent);
      countTo($('pulse-online'), live > 0 ? live : p.online);
      countTo($('pulse-chats'), p.chats_today);
      countTo($('pulse-posts'), p.posts_today);
    } catch (_) { /* the pulse is decorative; keep old numbers */ }
  }

  /* --------------------------------------------------------- trending */

  const KIND_ICON = { confession: 'feather', community: 'users', question: 'question' };

  function trendCard(post, rank) {
    const card = el('button', 'trend');
    card.type = 'button';
    const head = el('div', 'trend__head');
    const badge = el('span', 'kind-badge kind-badge--' + post.kind);
    badge.appendChild(icon(KIND_ICON[post.kind] || 'feather'));
    badge.appendChild(el('span', null, post.section ? S('sec_' + post.section) : S('kind_' + post.kind)));
    head.append(badge, el('span', 'trend__rank', '#' + rank));
    const text = el('p', 'trend__text', post.text);
    const foot = el('div', 'trend__foot');
    const likes = el('span', null);
    likes.append(icon(post.liked ? 'heart-fill' : 'heart'), el('b', null, String(post.likes)));
    const comments = el('span', null);
    comments.append(icon('comment'), el('b', null, String(post.comments)));
    foot.append(likes, comments, el('small', null, K.ui.timeAgo(post.published || post.created)));
    card.append(head, text, foot);
    card.addEventListener('click', () => { haptic('light'); K.feed.openPost(post); });
    return card;
  }

  async function loadTrending() {
    try {
      const data = await api('/api/trending');
      const rail = $('home-trending');
      rail.textContent = '';
      data.items.forEach((p, i) => rail.appendChild(trendCard(p, i + 1)));
      const has = data.items.length > 0;
      rail.hidden = !has;
      $('trending-title').hidden = !has;
    } catch (_) { /* optional block */ }
  }

  /* ------------------------------------------------------ staff badge */

  async function loadAdminBadge() {
    const u = K.state.user;
    const badge = $('admin-badge');
    if (!u || !u.staff || !K.can('stats')) { badge.hidden = true; return; }
    try {
      const c = await api('/api/admin/counts');
      const n = (c.pending || 0) + (c.reports || 0) + (c.support || 0) + (c.voice || 0) + (c.events || 0) + (c.quests || 0);
      badge.textContent = n > 99 ? '99+' : String(n);
      badge.hidden = n === 0;
    } catch (_) { badge.hidden = true; }
  }

  /* ----------------------------------------------------- announcement */

  // Admin banner; closing it hides this version only (a new text shows again).
  async function loadAnnouncement() {
    const box = $('home-announce');
    try {
      const { announcement } = await api('/api/announcement');
      let closed = 0;
      try { closed = Number(localStorage.getItem('kiut.announce.closed') || 0); } catch (_) { /* private mode */ }
      if (!announcement || announcement.version <= closed) { box.hidden = true; return; }
      $('home-announce-text').textContent = announcement.text;
      box.dataset.version = String(announcement.version);
      box.hidden = false;
    } catch (_) { box.hidden = true; }
  }

  /* ------------------------------------------------------------ wiring */

  function refresh(force) {
    paintGreeting();
    // Not registered yet (rules screen, e.g. after changing the language there): the API answers 403.
    const user = K.state && K.state.user;
    if (!user || !user.registered) return;
    if (!force && Date.now() - lastLoad < REFRESH_MS) return;
    lastLoad = Date.now();
    loadPulse();
    loadTrending();
    loadAnnouncement();
  }

  K.tabs.home = () => refresh(false);
  // enterMain() opens the home tab first (which already loads), so this only fills gaps.
  K.hooks.main.push(() => refresh(false)); // the profile hook below loads the staff badge
  K.hooks.profile.push(() => loadAdminBadge());
  K.hooks.lang.push(() => { paintGreeting(); lastLoad = 0; refresh(true); });
  K.home = { refresh, loadAdminBadge };

  document.addEventListener('DOMContentLoaded', () => {
    $('trending-all').addEventListener('click', () => { haptic('light'); K.feed.open('confession', 'top'); });
    $('home-announce-close').addEventListener('click', () => {
      const box = $('home-announce');
      try { localStorage.setItem('kiut.announce.closed', box.dataset.version || '0'); } catch (_) { /* private mode */ }
      haptic('light');
      box.hidden = true;
    });
    // Mirror the live online counter (updated over the WebSocket) into the pulse strip.
    const online = $('online-count');
    new MutationObserver(() => {
      const n = Number(online.textContent);
      if (!Number.isNaN(n)) countTo($('pulse-online'), n);
    }).observe(online, { childList: true, characterData: true, subtree: true });
  });
})();
