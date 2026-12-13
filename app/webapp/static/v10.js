/* KIUT Anonymous v10 — battery saver, designs pushed by the server, admin notes in chats.
   Loaded last: it wraps K.renderEvent after games.js. */
(() => {
  'use strict';

  const K = window.KIUT;
  const { S, el, toast } = K;
  const root = document.documentElement;

  /* -------------------------------------------- battery: stop when hidden */
  // A Mini App in the background (or behind another app) keeps running its CSS animations on
  // some phones. Everything decorative pauses under html.is-bg (v10.css).
  function syncVisibility() { root.classList.toggle('is-bg', document.hidden); }
  document.addEventListener('visibilitychange', syncVisibility);
  syncVisibility();

  /* ------------------------------------------------- server pushes */
  K.hooks.ws.push((msg) => {
    if (msg.type === 'design') {
      const was = K.state.design && K.state.design.design;
      K.applyDesign(msg);
      if (msg.design_locked && was && was !== msg.design) toast(S('app_design_locked_toast'));
    } else if (msg.type === 'design_reset') {
      K.refreshProfile();
    }
  });

  /* --------------------------------------------- admin note card */
  // Always marked as the administration: a note never looks like a message from the partner.
  const baseRender = K.renderEvent;
  K.renderEvent = (m) => {
    const x = m.extra || {};
    if (x.type !== 'admin') return baseRender(m);
    const card = el('div', 'event-card event-card--admin');
    card.appendChild(el('small', 'event-card__label', '🛡 ' + S('app_admin_note_label')));
    card.appendChild(el('p', 'event-card__text', x.text || ''));
    return card;
  };
})();
