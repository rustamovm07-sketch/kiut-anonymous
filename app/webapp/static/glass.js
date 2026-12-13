/* KIUT Anonymous — Liquid Glass motion layer.
 * Pure presentation: sliding thumbs for segmented controls, the tab bar lens, iOS-style
 * page parallax, edge swipe-back and a specular highlight that follows the finger.
 * It only reads/writes classes and CSS variables; no app state lives here. */
(() => {
  'use strict';

  const K = window.KIUT;
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const SEG = '.segmented, .sort-toggle';

  /* ------------------------------------------------ segmented thumbs */

  const resizer = 'ResizeObserver' in window ? new ResizeObserver((entries) => entries.forEach((e) => placeThumb(e.target))) : null;

  function ensureThumb(seg) {
    if (seg.__thumb) return seg.__thumb;
    const t = document.createElement('span');
    t.className = 'seg-thumb';
    t.setAttribute('aria-hidden', 'true');
    seg.insertBefore(t, seg.firstChild);
    seg.__thumb = t;
    seg.classList.add('has-thumb');
    if (resizer) resizer.observe(seg);
    return t;
  }

  function placeThumb(seg) {
    const thumb = ensureThumb(seg);
    const active = seg.querySelector('button.is-active');
    if (!active || !active.offsetWidth) { thumb.style.opacity = '0'; return; }
    const first = !thumb.style.width;
    if (first) thumb.style.transition = 'none';
    thumb.style.opacity = '1';
    thumb.style.width = active.offsetWidth + 'px';
    thumb.style.transform = 'translateX(' + active.offsetLeft + 'px)';
    if (first) requestAnimationFrame(() => { thumb.style.transition = ''; });
  }

  /* ------------------------------------------------------ tabbar lens */

  function placeLens() {
    const bar = document.getElementById('tabbar');
    if (!bar) return;
    const items = [...bar.querySelectorAll('.tabbar__item')];
    const i = items.findIndex((b) => b.classList.contains('is-active'));
    if (i < 0) return;
    const prev = Number(bar.style.getPropertyValue('--i') || i);
    bar.style.setProperty('--i', String(i));
    if (prev !== i && !reduced) {
      // A short horizontal stretch while the lens travels, like a drop of liquid.
      bar.classList.remove('is-moving');
      void bar.offsetWidth;
      bar.classList.add('is-moving');
      clearTimeout(placeLens.t);
      placeLens.t = setTimeout(() => bar.classList.remove('is-moving'), 420);
    }
  }

  /* ---------------------------------------------- page stack parallax */

  function syncPages() {
    const host = document.getElementById('pages');
    if (!host) return;
    const live = [...host.querySelectorAll(':scope > .page')].filter((p) => !p.classList.contains('is-leaving'));
    live.forEach((p, i) => p.classList.toggle('is-covered', i < live.length - 1));
    const main = document.getElementById('screen-main');
    if (main) main.classList.toggle('has-pages', live.length > 0);
  }

  /* ---------------------------------------------- one batched observer */

  let queued = false;
  const dirty = new Set();
  let lensDirty = false;
  let pagesDirty = false;

  function flush() {
    queued = false;
    dirty.forEach((seg) => { if (seg.isConnected) placeThumb(seg); });
    dirty.clear();
    if (lensDirty) { lensDirty = false; placeLens(); }
    if (pagesDirty) { pagesDirty = false; syncPages(); }
  }

  function schedule() { if (!queued) { queued = true; requestAnimationFrame(flush); } }

  function scan(node) {
    if (!(node instanceof Element)) return;
    if (node.matches(SEG)) dirty.add(node);
    node.querySelectorAll(SEG).forEach((s) => dirty.add(s));
  }

  const observer = new MutationObserver((mutations) => {
    for (const m of mutations) {
      const t = m.target;
      if (m.type === 'attributes') {
        if (t.classList.contains('tabbar__item')) lensDirty = true;
        else if (t.classList.contains('page')) pagesDirty = true;
        else if (t.parentElement && t.parentElement.matches(SEG)) dirty.add(t.parentElement);
        else if (t.matches && t.matches(SEG)) dirty.add(t);
      } else {
        if (t.id === 'pages') pagesDirty = true;
        m.addedNodes.forEach(scan);
      }
    }
    schedule();
  });

  /* ----------------------------------------------- edge swipe to back */

  function edgeSwipe() {
    const host = document.getElementById('pages');
    let page = null;
    let startX = 0;
    let startY = 0;
    let lastX = 0;
    let lastT = 0;
    let velocity = 0;
    let decided = false;

    host.addEventListener('touchstart', (e) => {
      const touch = e.touches[0];
      if (touch.clientX > 26 || !K.pageDepth || !K.pageDepth()) return;
      const pages = [...host.querySelectorAll(':scope > .page.is-on:not(.is-leaving)')];
      page = pages[pages.length - 1] || null;
      startX = lastX = touch.clientX;
      startY = touch.clientY;
      lastT = performance.now();
      velocity = 0;
      decided = false;
    }, { passive: true });

    host.addEventListener('touchmove', (e) => {
      if (!page) return;
      const touch = e.touches[0];
      const dx = touch.clientX - startX;
      if (!decided) {
        if (Math.abs(touch.clientY - startY) > Math.abs(dx)) { page = null; return; } // vertical scroll wins
        if (dx < 6) return;
        decided = true;
        page.classList.add('is-dragging');
      }
      const now = performance.now();
      velocity = (touch.clientX - lastX) / Math.max(1, now - lastT);
      lastX = touch.clientX;
      lastT = now;
      page.style.transform = 'translateX(' + Math.max(0, dx) + 'px)';
    }, { passive: true });

    const end = () => {
      if (!page) return;
      const p = page;
      page = null;
      if (!decided) return;
      p.classList.remove('is-dragging');
      const dx = lastX - startX;
      p.style.transform = '';
      if (dx > window.innerWidth * 0.33 || velocity > 0.55) K.closePage();
    };
    host.addEventListener('touchend', end);
    host.addEventListener('touchcancel', end);
  }

  /* --------------------------------------- specular light under finger */

  const LIT = '.cta, .tile, .trend, .price, .premium, .daily, .lang-option, .pcard';

  function specular() {
    if (reduced) return;
    document.addEventListener('pointerdown', (e) => {
      const target = e.target instanceof Element ? e.target.closest(LIT) : null;
      if (!target) return;
      const r = target.getBoundingClientRect();
      target.style.setProperty('--mx', ((e.clientX - r.left) / r.width * 100).toFixed(1) + '%');
      target.style.setProperty('--my', ((e.clientY - r.top) / r.height * 100).toFixed(1) + '%');
      target.classList.add('is-lit');
      const off = () => { target.classList.remove('is-lit'); window.removeEventListener('pointerup', off); window.removeEventListener('pointercancel', off); };
      window.addEventListener('pointerup', off);
      window.addEventListener('pointercancel', off);
    }, { passive: true });
  }

  /* ------------------------------------------------------------ start */

  document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll(SEG).forEach((s) => dirty.add(s));
    lensDirty = true;
    pagesDirty = true;
    schedule();
    observer.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['class'] });
    edgeSwipe();
    specular();
    // Fonts and the Telegram viewport settle after load; re-measure once.
    window.addEventListener('load', () => { document.querySelectorAll(SEG).forEach((s) => dirty.add(s)); lensDirty = true; schedule(); });
  });
})();
