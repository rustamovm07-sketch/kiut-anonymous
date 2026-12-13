/* KIUT Anonymous v10.5 — pick messages in a chat and delete them (for me / for everyone),
   clear a whole chat for me. The chat list picking lives in app.js, group chats in groups.js. */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, icon, haptic, toast, state, api } = K;
  const UNSEND_MS = 3600 * 1000;  // as the server: own messages can be taken back for an hour
  const pick = { on: false, set: new Set(), bar: null };

  const room = () => $('chat-room');

  function msgOf(node) {
    const wrap = node && node.closest ? node.closest('#messages .msg') : null;
    return wrap ? state.messages.find((m) => m.el === wrap) : null;
  }

  // Own message that the partner can still lose too ("unsend" window).
  function canUnsend(m) {
    return m.dir === 'out' && m.id != null && !m.gone && m.kind !== 'event' && Date.now() - (m.ts || 0) < UNSEND_MS;
  }

  function ensureBar() {
    if (pick.bar) return pick.bar;
    const bar = el('div', 'pick-bar pick-bar--room');
    bar.hidden = true;
    const cancel = el('button', 'icon-btn icon-btn--sm');
    cancel.type = 'button';
    cancel.setAttribute('aria-label', 'Cancel');
    cancel.appendChild(icon('close'));
    cancel.addEventListener('click', () => { haptic('light'); stopPick(); });
    const count = el('b', 'pick-bar__count');
    const del = el('button', 'pick-bar__delete');
    del.type = 'button';
    del.append(icon('trash'), el('span', null, S('app_delete')));
    del.addEventListener('click', deleteSheet);
    bar.append(cancel, count, del);
    $('reply-bar').before(bar);
    pick.bar = bar;
    return bar;
  }

  function paint() {
    const bar = ensureBar();
    bar.querySelector('.pick-bar__count').textContent = S('app_picked_n', { n: pick.set.size });
    bar.querySelector('.pick-bar__delete span').textContent = S('app_delete');
    bar.querySelector('.pick-bar__delete').disabled = !pick.set.size;
  }

  function startPick(first) {
    if (state.chat !== 'chat' || !state.matchId) return;
    pick.on = true;
    pick.set.clear();
    if (first && first.el) { pick.set.add(first); first.el.classList.add('is-picked'); }
    room().classList.add('is-picking');
    ensureBar().hidden = false;
    paint();
    haptic('medium');
    K.syncChrome();
  }

  function stopPick() {
    if (!pick.on) return;
    pick.on = false;
    pick.set.forEach((m) => { if (m.el) m.el.classList.remove('is-picked'); });
    pick.set.clear();
    room().classList.remove('is-picking');
    if (pick.bar) pick.bar.hidden = true;
    K.syncChrome();
  }

  function toggle(m) {
    if (pick.set.has(m)) { pick.set.delete(m); m.el.classList.remove('is-picked'); }
    else { pick.set.add(m); m.el.classList.add('is-picked'); }
    haptic('select');
    paint();
  }

  // Remove from this phone (and from the saved copy of the chat).
  function removeLocal(list) {
    list.forEach((m) => {
      const i = state.messages.indexOf(m);
      if (i >= 0) state.messages.splice(i, 1);
      if (m.el) m.el.remove();
    });
    K.persist();
  }

  async function deleteForMe(list) {
    const matchId = state.matchId;
    const ids = list.filter((m) => m.id != null && m.kind !== 'event').map((m) => m.id);
    removeLocal(list);
    stopPick();
    haptic('success');
    toast(S('app_deleted_n', { n: list.length }), 'success');
    if (!ids.length || !matchId) return;
    // The server copy too, or the next sync would bring them back (the partner keeps theirs).
    try { await api('/api/chats/' + matchId + '/messages/hide', { ids }); }
    catch (_) { toast(S('error_generic'), 'error'); }
  }

  function deleteForAll(list) {
    const mine = list.filter(canUnsend);
    const rest = list.filter((m) => !canUnsend(m));
    if (mine.length) K.send({ type: 'unsend', ids: mine.map((m) => m.id) });
    if (rest.length) deleteForMe(rest);
    else { stopPick(); haptic('success'); }
  }

  function deleteSheet() {
    const list = [...pick.set];
    if (!list.length) return;
    const mine = list.filter(canUnsend).length;
    K.openSheet(S('app_pick_delete_title', { n: list.length }), (body) => {
      if (mine) {
        const label = mine === list.length ? S('app_unsend_all_n', { n: mine }) : S('app_unsend_some', { n: mine, total: list.length });
        body.appendChild(K.actionButton('trash', label, () => { K.closeSheet(); deleteForAll(list); }, 'action--danger'));
      }
      body.appendChild(K.actionButton('eye-off', S('app_delete_for_me'), () => { K.closeSheet(); deleteForMe(list); }, 'action--danger'));
      body.appendChild(el('small', 'fine', S(mine ? 'app_pick_delete_hint' : 'app_pick_delete_hint_me')));
    });
  }

  function clearChat() {
    const matchId = state.matchId;
    if (!matchId) return;
    K.confirmSheet(S('app_clear_chat'), S('app_clear_chat_confirm'), S('app_clear'), true, async () => {
      try { await api('/api/chats/' + matchId + '/messages/hide', { all: true }); }
      catch (err) { K.ui.showError(err); return; }
      if (!K.isOpen(matchId)) return;
      stopPick();
      state.messages.splice(0).forEach((m) => { if (m.el) m.el.remove(); });
      document.querySelectorAll('#messages > .sys').forEach((n) => n.remove());
      K.persist();
      K.addSystem(S('app_chat_cleared'));
      haptic('success');
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    // While picking, a tap selects instead of opening photos, playing voice or the menu.
    $('messages').addEventListener('click', (e) => {
      if (!pick.on) return;
      e.preventDefault();
      e.stopPropagation();
      const m = msgOf(e.target);
      if (m && m.el) toggle(m);
    }, true);
  });

  K.hooks.leave.push(stopPick);
  K.hooks.open.push(stopPick);
  K.hooks.ended.push(stopPick);

  Object.assign(K, {
    startPick, stopPick, deleteForMe: (list) => deleteForMe(list), clearChat,
    pickActive: () => pick.on,
  });
})();
