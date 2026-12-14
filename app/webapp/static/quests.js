/* KIUT Anonymous v23 — bonus quests: "subscribe to the channel", "follow on Instagram",
 * "post a story"... with rewards (points / Premium days / a gift).
 * Students: home card + quests page. Admins: the "Quests" section of the admin panel
 * (create / edit, review screenshots, daily reminder). Every action is checked on the server. */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, icon, haptic, toast, api, ui } = K;
  const KIND_ICON = { telegram: 'send', instagram: 'camera', story: 'image', link: 'link', other: 'star' };
  let data = null;

  const fmt = (n) => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
  const giftEmoji = (code) => (K.luxe && K.luxe.GIFTS && K.luxe.GIFTS[code]) || '🎁';

  function rewardChips(r) {
    const box = el('div', 'qs-rewards');
    if (r.points) box.appendChild(el('span', 'qs-chip qs-chip--points', '+' + fmt(r.points) + ' ' + S('app_pts')));
    if (r.premium_days) box.appendChild(el('span', 'qs-chip qs-chip--premium', '👑 ' + S('app_qs_premium_days', { n: r.premium_days })));
    if (r.gift) box.appendChild(el('span', 'qs-chip qs-chip--gift', giftEmoji(r.gift) + ' ' + S('app_qs_gift')));
    return box;
  }

  function burst() {
    const layer = el('div', 'burst');
    layer.style.left = '50%';
    layer.style.top = '40%';
    for (let i = 0; i < 16; i += 1) {
      const p = el('i');
      const a = (Math.PI * 2 * i) / 16;
      p.style.setProperty('--x', Math.cos(a) * (70 + Math.random() * 50) + 'px');
      p.style.setProperty('--y', Math.sin(a) * (70 + Math.random() * 50) + 'px');
      layer.appendChild(p);
    }
    document.body.appendChild(layer);
    setTimeout(() => layer.remove(), 900);
  }

  async function load() {
    data = await api('/api/quests');
    paintHome();
    return data;
  }

  /* ------------------------------------------------------------ home card */

  function paintHome() {
    const card = $('home-quests');
    if (!card) return;
    if (!data || !data.todo) { card.hidden = true; return; }
    card.hidden = false;
    const parts = [];
    if (data.todo_points) parts.push('+' + fmt(data.todo_points) + ' ' + S('app_pts'));
    if (data.todo_premium_days) parts.push('👑 ' + S('app_qs_premium_days', { n: data.todo_premium_days }));
    $('home-quests-sub').textContent = S('app_qs_home_sub', { n: data.todo }) + (parts.length ? ' · ' + parts.join(' + ') : '');
    $('home-quests-action').textContent = String(data.todo);
  }

  /* ------------------------------------------------------------ quests page */

  function questCard(q, refresh) {
    const card = el('div', 'qs-card qs-card--' + (q.status || 'todo'));
    const head = el('div', 'qs-card__head');
    const ic = el('span', 'qs-card__icon qs-card__icon--' + q.kind);
    ic.appendChild(icon(KIND_ICON[q.kind] || 'star'));
    const txt = el('div', 'qs-card__text');
    txt.appendChild(el('b', null, q.title));
    if (q.description) txt.appendChild(el('p', null, q.description));
    head.append(ic, txt);
    card.appendChild(head);
    card.appendChild(rewardChips(q.rewards));

    const foot = el('div', 'qs-card__foot');
    if (q.status === 'approved') {
      foot.appendChild(el('span', 'qs-state qs-state--ok', '✅ ' + S('app_qs_done')));
    } else if (q.status === 'pending') {
      foot.appendChild(el('span', 'qs-state qs-state--wait', '⏳ ' + S('app_qs_pending')));
    } else {
      if (q.status === 'rejected') foot.appendChild(el('p', 'qs-rejected', S('app_qs_rejected', { note: q.note || '—' })));
      const btns = el('div', 'qs-btns');
      let opened = false;
      if (q.url) {
        btns.appendChild(ui.button(S(q.kind === 'telegram' ? 'app_qs_subscribe' : 'app_qs_open'), 'btn--soft btn--sm', () => {
          opened = true;
          ui.openLink(q.url);
        }, q.kind === 'telegram' ? 'send' : 'link'));
      }
      if (q.verify === 'proof') {
        const input = el('input');
        input.type = 'file';
        input.accept = 'image/*';
        input.hidden = true;
        const send = ui.button(S('app_qs_send_proof'), 'btn--primary btn--sm', () => input.click(), 'camera');
        input.addEventListener('change', async () => {
          const file = input.files && input.files[0];
          input.value = '';
          if (!file) return;
          let b64;
          try { b64 = await K.blobToBase64(await K.compressImage(file)); }
          catch (err) { toast(S(err && err.message === 'too_large' ? 'app_image_too_large' : 'app_image_failed'), 'error'); return; }
          await ui.busy(send, async () => {
            await api('/api/quests/' + q.id + '/claim', { image: b64 });
            haptic('success');
            toast(S('app_qs_sent'), 'success');
            refresh();
          });
        });
        btns.append(send, input);
        foot.appendChild(btns);
        foot.appendChild(el('p', 'fine', S('app_qs_proof_hint_' + (q.kind === 'story' ? 'story' : 'follow'))));
      } else {
        const check = ui.button(S(q.verify === 'auto' ? 'app_qs_check' : 'app_qs_did_it'), 'btn--primary btn--sm', () => {
          if (q.verify === 'click' && q.url && !opened) { toast(S('app_qs_open_first')); return; }
          ui.busy(check, async () => {
            const res = await api('/api/quests/' + q.id + '/claim', {});
            if (res.status === 'approved') {
              haptic('success');
              burst();
              toast(S('app_qs_won'), 'success');
              if (K.state.user && typeof res.points === 'number') K.state.user.points = res.points;
              const pts = $('stat-points');
              if (pts && typeof res.points === 'number') pts.textContent = res.points;
            }
            refresh();
          });
        }, 'check');
        btns.appendChild(check);
        foot.appendChild(btns);
        if (q.verify === 'auto') foot.appendChild(el('p', 'fine', S('app_qs_auto_hint')));
      }
    }
    card.appendChild(foot);
    return card;
  }

  function open() {
    K.openPage('🎁 ' + S('app_qs_title'), async (body) => {
      body.appendChild(ui.skeleton(3));
      async function paint() {
        try { await load(); } catch (err) { body.textContent = ''; ui.showError(err); return; }
        body.textContent = '';
        const hero = el('div', 'qs-hero');
        hero.append(el('b', null, S('app_qs_hero')), el('small', null, S('app_qs_hero_sub')));
        if (data.todo) {
          const sum = [];
          if (data.todo_points) sum.push('+' + fmt(data.todo_points) + ' ' + S('app_pts'));
          if (data.todo_premium_days) sum.push('👑 ' + S('app_qs_premium_days', { n: data.todo_premium_days }));
          if (sum.length) hero.appendChild(el('span', 'qs-hero__sum', S('app_qs_can_win') + ' ' + sum.join(' + ')));
        }
        body.appendChild(hero);
        if (!data.items.length) { body.appendChild(ui.empty('gift', S('app_qs_empty'), S('app_qs_empty_sub'))); return; }
        const todo = data.items.filter((q) => q.status !== 'approved');
        const done = data.items.filter((q) => q.status === 'approved');
        todo.forEach((q) => body.appendChild(questCard(q, paint)));
        if (done.length) {
          body.appendChild(el('div', 'section-title', S('app_qs_done_list') + ' · ' + done.length));
          done.forEach((q) => body.appendChild(questCard(q, paint)));
        }
        body.appendChild(ui.toggleRow(S('app_qs_remind'), S('app_qs_remind_sub'), data.reminders, async (on, sw) => {
          try { await api('/api/quests/reminders', { on }); data.reminders = on; }
          catch (err) { sw.checked = !on; ui.showError(err); }
        }));
        body.appendChild(el('p', 'fine cp-note', S('app_qs_fair')));
      }
      paint();
    });
  }

  /* ------------------------------------------------------------ admin */

  function pill(text, cls) { return el('span', 'cp-pill' + (cls ? ' cp-pill--' + cls : ''), text); }

  function questForm(initial, onSaved) {
    const v = Object.assign({ kind: 'telegram', reward_points: 5000, reward_premium_days: 0, reward_gift: '', active: true }, initial || {});
    const editing = !!v.id;
    K.openPage(editing ? S('app_qs_edit') : S('app_qs_new'), (body, page) => {
      body.appendChild(el('div', 'section-title', S('app_qs_kind')));
      const urlHint = el('span', 'field__hint');
      const chatField = el('div');
      const verifyBox = el('div');
      function kindChanged() {
        chatField.hidden = v.kind !== 'telegram';
        urlHint.textContent = S('app_qs_url_hint_' + (v.kind === 'telegram' ? 'telegram' : 'other'));
        verifyBox.textContent = '';
        if (v.kind === 'telegram') { v.verify = 'auto'; verifyBox.appendChild(el('p', 'fine cp-note', S('app_qs_auto_admin'))); return; }
        if (!v.verify || v.verify === 'auto') v.verify = 'proof';
        verifyBox.appendChild(el('div', 'section-title', S('app_qs_verify')));
        verifyBox.appendChild(ui.segmented([['proof', S('app_qs_verify_proof')], ['click', S('app_qs_verify_click')]], v.verify, (x) => { v.verify = x; }));
        verifyBox.appendChild(el('p', 'fine', S('app_qs_verify_note')));
      }
      body.appendChild(ui.chips(['telegram', 'instagram', 'story', 'link', 'other'].map((k) => [k, S('app_qs_kind_' + k)]), v.kind, (x) => { v.kind = x; kindChanged(); }));
      const title = ui.textInput(v.title || '', 120, S('app_qs_title_ph'));
      body.appendChild(ui.field(S('app_qs_title_label'), title));
      const desc = ui.textArea(v.description || '', 1000, S('app_qs_desc_ph'), 3);
      body.appendChild(ui.field(S('app_qs_desc_label'), desc));
      const url = ui.textInput(v.raw_url || '', 300, 'https://', 'url');
      const urlWrap = ui.field(S('app_qs_url'), url);
      urlWrap.appendChild(urlHint);
      body.appendChild(urlWrap);
      const chat = ui.textInput(v.chat || '', 64, '@kiut_channel');
      chatField.appendChild(ui.field(S('app_qs_chat'), chat, S('app_qs_chat_hint')));
      body.appendChild(chatField);
      body.appendChild(verifyBox);
      kindChanged();

      body.appendChild(el('div', 'section-title', S('app_qs_reward')));
      const pts = ui.textInput(String(v.reward_points || 0), 6, '0', 'number');
      pts.inputMode = 'numeric';
      body.appendChild(ui.field(S('app_qs_reward_points'), pts));
      body.appendChild(ui.chips([1000, 2000, 5000, 10000].map((n) => [String(n), fmt(n)]), String(v.reward_points), (x) => { pts.value = x; }));
      body.appendChild(el('div', 'section-title', S('app_qs_reward_premium')));
      body.appendChild(ui.chips([0, 1, 3, 7, 30].map((n) => [String(n), n ? S('app_qs_premium_days', { n }) : S('app_pl_off')]), String(v.reward_premium_days || 0), (x) => { v.reward_premium_days = parseInt(x, 10); }));
      body.appendChild(el('div', 'section-title', S('app_qs_reward_gift')));
      const gifts = Object.keys((K.luxe && K.luxe.GIFTS) || {}).slice(0, 12);
      body.appendChild(ui.chips([['', S('app_pl_off')]].concat(gifts.map((g) => [g, giftEmoji(g)])), v.reward_gift || '', (x) => { v.reward_gift = x; }));
      body.appendChild(ui.toggleRow(S('app_qs_active'), S('app_qs_active_sub'), v.active, (on) => { v.active = on; }));
      body.appendChild(el('p', 'fine cp-note', S('app_qs_economy_note')));

      const save = ui.button(S('app_save'), 'btn--primary btn--block', () => ui.busy(save, async () => {
        const payload = {
          kind: v.kind, verify: v.verify, title: title.value.trim(), description: desc.input.value.trim(), url: url.value.trim(),
          chat: chat.value.trim(), reward_points: parseInt(pts.value || '0', 10) || 0, reward_premium_days: v.reward_premium_days || 0,
          reward_gift: v.reward_gift || '', active: v.active,
        };
        const res = await api('/api/admin/quests' + (editing ? '/' + v.id : ''), payload);
        haptic('success');
        if (res.bot_admin === false) toast(S('app_qs_bot_not_admin'), 'error');
        else toast(S('app_saved'), 'success');
        page.close();
        if (onSaved) onSaved();
      }), 'check');
      body.appendChild(save);
      if (editing) {
        const del = ui.button(S('app_delete'), 'btn--ghost btn--block', () => {
          K.confirmSheet(S('app_qs_delete'), S('app_qs_delete_text'), S('app_delete'), true, () => ui.busy(del, async () => {
            await api('/api/admin/quests/' + v.id + '/delete', {});
            toast(S('app_saved'), 'success');
            page.close();
            if (onSaved) onSaved();
          }));
        }, 'trash');
        body.appendChild(del);
      }
    });
  }

  function adminView(view) {
    let tab = 'review';
    const top = el('div');
    const box = el('div', 'cp-list');
    view.append(top, box);
    top.appendChild(ui.segmented([['review', S('app_qs_tab_review')], ['quests', S('app_qs_tab_quests')], ['remind', S('app_qs_tab_remind')]],
      tab, (x) => { tab = x; paint(); }));

    async function review(offset, first) {
      if (first) { box.textContent = ''; box.appendChild(ui.skeleton(2)); }
      try {
        const res = await api('/api/admin/quests/pending?offset=' + offset);
        if (first) box.textContent = '';
        if (first && !res.items.length) { box.appendChild(ui.empty('check', S('app_qs_review_empty'))); return; }
        res.items.forEach((c) => {
          const card = el('div', 'cp-card qs-review');
          const head = el('div', 'cp-card__head');
          head.append(pill(S('app_qs_kind_' + c.quest.kind)), pill(ui.timeAgo(c.created), 'soft'));
          card.append(head, el('b', 'cp-card__title', c.quest.title));
          const who = ['#' + c.user.id];
          if (c.user.nickname) who.push(c.user.nickname);
          if (c.user.name) who.push(c.user.name);
          if (c.user.username) who.push('@' + c.user.username);
          card.appendChild(el('small', 'muted', who.join(' · ')));
          if (c.proof) {
            const img = el('img', 'qs-proof');
            img.src = c.proof;
            img.alt = '';
            img.loading = 'lazy';
            img.addEventListener('click', () => K.openViewer && K.openViewer(c.proof));
            card.appendChild(img);
          }
          if (c.quest.url) card.appendChild(ui.button(S('app_qs_open_target'), 'btn--soft btn--sm', () => ui.openLink(c.quest.url), 'link'));
          const note = ui.textInput('', 300, S('app_qs_reject_ph'));
          card.appendChild(note);
          const bar = el('div', 'cp-admin-bar');
          const decide = (approve, btn) => ui.busy(btn, async () => {
            await api('/api/admin/quests/claims/' + c.id, { approve, note: note.value.trim() });
            haptic(approve ? 'success' : 'light');
            toast(S(approve ? 'app_qs_approved' : 'app_qs_rejected_ok'), 'success');
            card.remove();
            if (!box.querySelector('.qs-review')) review(0, true);
          });
          const ok = ui.button(S('app_qs_approve'), 'btn--primary btn--sm', () => decide(true, ok), 'check');
          const no = ui.button(S('app_qs_reject'), 'btn--ghost btn--sm', () => decide(false, no), 'close');
          bar.append(ok, no);
          card.appendChild(bar);
          box.appendChild(card);
        });
        if (res.next != null) {
          const more = ui.button(S('app_load_more'), 'btn--ghost btn--block', () => { more.remove(); review(res.next, false); });
          box.appendChild(more);
        }
      } catch (err) { if (first) fail(box, err); else ui.showError(err); }
    }

    async function quests() {
      box.textContent = '';
      box.appendChild(ui.skeleton(2));
      try {
        const res = await api('/api/admin/quests');
        box.textContent = '';
        box.appendChild(ui.button(S('app_qs_new'), 'btn--primary btn--block', () => questForm(null, quests), 'plus'));
        if (!res.items.length) { box.appendChild(ui.empty('gift', S('app_qs_none'), S('app_qs_none_sub'))); return; }
        res.items.forEach((q) => {
          const b = el('button', 'cp-card');
          b.type = 'button';
          const head = el('div', 'cp-card__head');
          head.append(pill(S('app_qs_kind_' + q.kind)), pill(q.live ? S('app_qs_live') : S('app_qs_off'), q.live ? 'ok' : 'muted'));
          if (q.pending) head.append(pill('⏳ ' + q.pending, 'warn'));
          b.append(head, el('b', 'cp-card__title', q.title), rewardChips(q.rewards),
            el('small', 'muted', S('app_qs_stats', { done: q.approved, pending: q.pending, rejected: q.rejected })));
          b.addEventListener('click', () => questForm(q, quests));
          box.appendChild(b);
        });
      } catch (err) { fail(box, err); }
    }

    async function remind() {
      box.textContent = '';
      box.appendChild(ui.skeleton(1));
      try {
        const res = await api('/api/admin/quests');
        const r = res.reminder;
        box.textContent = '';
        const card = el('div', 'pl-card pl-remind');
        card.appendChild(ui.toggleRow(S('app_qs_remind_daily'), S('app_qs_remind_daily_sub'), r.on, async (on, sw) => {
          try { await api('/api/admin/quests/reminder', { on }); toast(S('app_saved'), 'success'); }
          catch (err) { sw.checked = !on; ui.showError(err); }
        }));
        card.appendChild(el('b', null, S('app_qs_remind_hour')));
        card.appendChild(ui.segmented(r.hours.map((h) => [String(h), (h < 10 ? '0' : '') + h + ':00']), String(r.hour), async (x) => {
          try { await api('/api/admin/quests/reminder', { hour: parseInt(x, 10) }); toast(S('app_saved'), 'success'); }
          catch (err) { ui.showError(err); }
        }, 'pl-seg'));
        card.appendChild(el('p', 'fine', S('app_qs_remind_rules')));
        box.appendChild(card);
      } catch (err) { fail(box, err); }
    }

    function paint() {
      if (tab === 'review') review(0, true);
      else if (tab === 'quests') quests();
      else remind();
    }
    paint();
  }

  function fail(view, err) { view.textContent = ''; ui.showError(err); }

  /* ------------------------------------------------------------ wiring */

  K.quests = { open, load, adminView };
  K.adminCampus = K.adminCampus || {};
  K.adminCampus.quests = adminView;
  K.hooks.main.push(() => { load().catch(() => {}); });
  if (K.tabs) {
    const prev = K.tabs.home;
    K.tabs.home = () => { if (prev) prev(); load().catch(() => {}); };
  }
  document.addEventListener('DOMContentLoaded', () => {
    const card = $('home-quests');
    if (card) card.addEventListener('click', () => { haptic('light'); open(); });
  });
})();
