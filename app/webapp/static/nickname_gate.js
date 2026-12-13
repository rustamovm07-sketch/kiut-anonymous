/* KIUT Anonymous v21 — a nickname is required (owner's decision): everyone without one sees this
 * screen before using the app. Only the nickname is required; every other profile field stays optional.
 * The server also refuses to clear a nickname once it is set. */
(() => {
  'use strict';

  const K = window.KIUT;
  const { S, el, icon, haptic, toast, api, ui, state } = K;
  const NICK_MIN = 2;
  const NICK_MAX = 24;
  let gate = null;

  function needsNickname() {
    return !!(state.user && state.user.registered && !(state.profile && state.profile.nickname));
  }

  function open() {
    if (gate || !needsNickname()) return;
    gate = el('div', 'nick-gate');
    gate.setAttribute('role', 'dialog');
    gate.setAttribute('aria-modal', 'true');
    const card = el('div', 'nick-gate__card');
    const art = el('div', 'nick-gate__icon');
    art.appendChild(icon('mask'));
    card.appendChild(art);
    card.appendChild(el('h2', 'nick-gate__title', S('app_nick_gate_title')));
    card.appendChild(el('p', 'nick-gate__text', S('app_nick_gate_text')));
    const input = ui.textInput('', NICK_MAX, S('app_nickname_ph'));
    input.autocomplete = 'off';
    input.setAttribute('enterkeyhint', 'done');
    card.appendChild(ui.field(S('app_nickname'), input, S('app_nickname_hint')));
    const save = ui.button(S('app_nick_gate_save'), 'btn--primary btn--block', submit, 'check');
    card.appendChild(save);
    card.appendChild(el('p', 'fine nick-gate__fine', S('app_nick_gate_optional')));
    gate.appendChild(card);
    document.body.appendChild(gate);
    input.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); submit(); } });
    setTimeout(() => input.focus(), 300);

    function submit() {
      const nick = input.value.replace(/\s+/g, ' ').trim();
      if (nick.length < NICK_MIN) { toast(S('app_err_nickname'), 'error'); haptic('error'); input.focus(); return; }
      ui.busy(save, async () => {
        const res = await api('/api/me/profile', { nickname: nick }, 'PUT');
        state.profile = Object.assign(state.profile || {}, res.profile || { nickname: nick });
        haptic('success');
        toast(S('app_nick_gate_done', { name: nick }), 'success');
        gate.remove();
        gate = null;
        K.hooks.profile.forEach((fn) => { try { fn(state.user); } catch (_) { /* ignore */ } });
      });
    }
  }

  K.hooks.main.push(open);
  K.nicknameGate = { open, needsNickname };
})();
