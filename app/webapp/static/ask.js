/* KIUT Anonymous v24.1 — "Anonymous questions": a personal link people put in their stories;
 * friends open it in the bot and write anonymously; the owner answers here or in the bot.
 * Home card + the inbox page (share / copy / story, answer, hide, block, report). */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, icon, haptic, toast, api, ui } = K;
  let data = null;

  async function load() {
    data = await api('/api/ask');
    paintHome();
    return data;
  }

  function shareUrl(link) {
    return 'https://t.me/share/url?url=' + encodeURIComponent(link) + '&text=' + encodeURIComponent(S('app_ask_share_text'));
  }

  function paintHome() {
    const card = $('home-ask');
    if (!card || !data) return;
    card.hidden = false;
    $('home-ask-sub').textContent = data.new ? S('app_ask_home_new', { n: data.new }) : S('app_ask_home_sub');
    $('home-ask-action').textContent = data.new ? String(data.new) : '📤';
    card.classList.toggle('has-new', !!data.new);
  }

  function shareToStory(link) {
    const tg = K.tg;
    if (!tg || typeof tg.shareToStory !== 'function') return false;
    try {
      tg.shareToStory(location.origin + '/static/ask_story.jpg?v=1', { text: S('app_ask_story_text') + ' ' + link });
      return true;
    } catch (_) { return false; }
  }

  function linkCard() {
    const card = el('div', 'ask-link');
    card.appendChild(el('b', 'ask-link__title', S('app_ask_your_link')));
    const box = el('button', 'ask-link__url', data.link || '—');
    box.type = 'button';
    box.addEventListener('click', () => ui.copyText(data.link));
    card.appendChild(box);
    const row = el('div', 'ask-link__btns');
    row.appendChild(ui.button(S('app_ask_share'), 'btn--primary', () => { haptic('light'); ui.openLink(shareUrl(data.link)); }, 'share'));
    row.appendChild(ui.button(S('app_copy'), 'btn--soft', () => ui.copyText(data.link), 'copy'));
    card.appendChild(row);
    if (K.tg && typeof K.tg.shareToStory === 'function') {
      card.appendChild(ui.button('📸 ' + S('app_ask_story'), 'btn--soft btn--block', () => {
        if (!shareToStory(data.link)) toast(S('app_ask_story_fail'), 'error');
      }));
    }
    card.appendChild(el('p', 'fine', S('app_ask_tip')));
    const stats = el('div', 'ask-stats');
    stats.append(el('span', null, '📩 ' + S('app_ask_received', { n: data.received })),
      el('span', null, '👥 ' + S('app_ask_joined', { n: data.joined })));
    card.appendChild(stats);
    return card;
  }

  function questionCard(q, refresh) {
    const card = el('div', 'ask-q' + (q.status === 'new' ? ' is-new' : ''));
    card.appendChild(el('p', 'ask-q__text', q.text));
    card.appendChild(el('small', 'muted', ui.timeAgo(q.created)));
    if (q.answer) {
      const a = el('div', 'ask-q__answer');
      a.append(el('b', null, S('app_ask_your_answer')), el('span', null, q.answer));
      card.appendChild(a);
    }
    const bar = el('div', 'ask-q__bar');
    if (!q.answer) {
      const reply = ui.button(S('app_ask_reply'), 'btn--primary btn--sm', () => {
        reply.remove();
        const input = ui.textArea('', 500, S('app_ask_reply_ph'), 2);
        const send = ui.button(S('app_ask_send'), 'btn--primary btn--sm', () => ui.busy(send, async () => {
          const text = input.input.value.trim();
          if (!text) { toast(S('app_err_too_short'), 'error'); return; }
          await api('/api/ask/' + q.id + '/answer', { text });
          haptic('success');
          toast(S('app_ask_answered'), 'success');
          refresh();
        }), 'send');
        card.insertBefore(input, bar);
        bar.prepend(send);
        input.input.focus();
      }, 'chat');
      bar.appendChild(reply);
    }
    bar.appendChild(ui.button('⋯', 'btn--ghost btn--sm', () => {
      K.openSheet(S('app_ask_actions'), (body) => {
        const act = (path, okKey) => async () => {
          K.closeSheet();
          try { await api('/api/ask/' + q.id + '/' + path, {}); toast(S(okKey), 'success'); refresh(); }
          catch (err) { ui.showError(err); }
        };
        body.appendChild(K.actionButton('eye-off', S('app_ask_hide'), act('hide', 'app_ask_hidden')));
        body.appendChild(K.actionButton('close', S('app_ask_block'), act('block', 'app_ask_blocked')));
        body.appendChild(K.actionButton('flag', S('app_ask_report'), act('report', 'app_ask_reported'), 'action--danger'));
        body.appendChild(el('p', 'fine', S('app_ask_block_note')));
      });
    }));
    card.appendChild(bar);
    return card;
  }

  function open() {
    K.openPage('📩 ' + S('app_ask_title'), (body) => {
      body.appendChild(ui.skeleton(3));
      async function paint() {
        try { await load(); } catch (err) { body.textContent = ''; ui.showError(err); return; }
        body.textContent = '';
        const hero = el('div', 'ask-hero');
        hero.append(el('b', null, S('app_ask_hero')), el('small', null, S('app_ask_hero_sub')));
        body.appendChild(hero);
        body.appendChild(linkCard());
        body.appendChild(ui.toggleRow(S('app_ask_enabled'), S('app_ask_enabled_sub'), data.enabled, async (on, sw) => {
          try { await api('/api/ask/toggle', { on }); data.enabled = on; } catch (err) { sw.checked = !on; ui.showError(err); }
        }));
        body.appendChild(el('div', 'section-title', S('app_ask_inbox') + (data.items.length ? ' · ' + data.received : '')));
        if (!data.items.length) body.appendChild(ui.empty('inbox', S('app_ask_empty'), S('app_ask_empty_sub')));
        data.items.forEach((q) => body.appendChild(questionCard(q, paint)));
        if (data.new) api('/api/ask/read', {}).then(() => { data.new = 0; paintHome(); }).catch(() => {});
        body.appendChild(el('p', 'fine cp-note', S('app_ask_rules')));
      }
      paint();
    });
  }

  K.ask = { open, load };
  K.hooks.main.push(() => { load().catch(() => {}); });
  if (K.tabs) {
    const prev = K.tabs.home;
    K.tabs.home = () => { if (prev) prev(); load().catch(() => {}); };
  }
  document.addEventListener('DOMContentLoaded', () => {
    const card = $('home-ask');
    if (card) card.addEventListener('click', () => { haptic('light'); open(); });
  });
})();
