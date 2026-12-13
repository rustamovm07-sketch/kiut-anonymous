/* KIUT Anonymous v20 — swipe a message to the left to reply (as in Telegram), in pair chats
   and groups. A vertical scroll is never taken over: the swipe starts only when the finger
   clearly moves sideways. */
(() => {
  'use strict';

  const K = window.KIUT;
  const { el, icon, haptic } = K;
  const START = 10;      // px before we decide "sideways or scroll"
  const TRIGGER = 58;    // px to the left that replies
  const MAX = 90;        // the bubble stops here

  // wrap: the .msg row; canReply(): may this message be answered now; onReply(): open the reply bar.
  function swipeReply(wrap, canReply, onReply) {
    if (!wrap || wrap.dataset.swipe) return;
    wrap.dataset.swipe = '1';
    let x0 = 0;
    let y0 = 0;
    let dx = 0;
    let mode = null;  // null = undecided, 'swipe', 'scroll'
    let armed = false;
    let hint = null;

    const target = () => wrap.querySelector('.bubble') || wrap;

    function reset() {
      const b = target();
      b.style.transition = 'transform .22s cubic-bezier(.22, 1, .36, 1)';
      b.style.transform = '';
      if (hint) {
        hint.style.transition = 'opacity .2s, transform .2s';
        hint.style.opacity = '0';
        hint.style.transform = 'translateY(-50%) scale(.6)';
      }
      wrap.classList.remove('is-swiping');
      mode = null;
      armed = false;
      dx = 0;
    }

    wrap.addEventListener('touchstart', (e) => {
      if (e.touches.length !== 1 || !canReply()) { mode = 'scroll'; return; }
      x0 = e.touches[0].clientX;
      y0 = e.touches[0].clientY;
      dx = 0;
      mode = null;
      armed = false;
    }, { passive: true });

    wrap.addEventListener('touchmove', (e) => {
      if (mode === 'scroll' || e.touches.length !== 1) return;
      const mx = e.touches[0].clientX - x0;
      const my = e.touches[0].clientY - y0;
      if (mode === null) {
        if (Math.abs(mx) < START && Math.abs(my) < START) return;
        // only a leftward, mostly horizontal move is a swipe
        if (mx < 0 && Math.abs(mx) > Math.abs(my) * 1.4) {
          mode = 'swipe';
          wrap.classList.add('is-swiping');
          if (!hint) {
            hint = el('span', 'swipe-reply');
            hint.appendChild(icon('reply'));
            wrap.appendChild(hint);
          }
          hint.style.transition = 'none';
        } else { mode = 'scroll'; return; }
      }
      e.preventDefault();  // keep the list still while the bubble moves
      dx = Math.max(-MAX, Math.min(0, mx + START));
      const b = target();
      b.style.transition = 'none';
      b.style.transform = 'translateX(' + dx + 'px)';
      const p = Math.min(1, -dx / TRIGGER);
      hint.style.opacity = String(p);
      hint.style.transform = 'translateY(-50%) scale(' + (0.6 + 0.4 * p) + ')';
      if (!armed && -dx >= TRIGGER) { armed = true; haptic('light'); hint.classList.add('is-armed'); }
      else if (armed && -dx < TRIGGER) { armed = false; hint.classList.remove('is-armed'); }
    }, { passive: false });

    const end = () => {
      if (mode === 'swipe') {
        const go = armed;
        reset();
        if (hint) hint.classList.remove('is-armed');
        if (go) onReply();
      } else mode = null;
    };
    wrap.addEventListener('touchend', end);
    wrap.addEventListener('touchcancel', () => { if (mode === 'swipe') reset(); mode = null; });
  }

  K.swipeReply = swipeReply;
})();
