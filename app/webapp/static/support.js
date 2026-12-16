/* KIUT Anonymous — v7 "Contact the team": complaints, suggestions, questions, bug reports.
 * Staff answer in the admin panel or in the bot; the answer shows here and arrives as a bot message. */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, icon, haptic, toast, api, ui } = K;
  const KINDS = ['complaint', 'suggestion', 'question', 'bug', 'other'];
  const SEEN_KEY = 'kiut.support.seen';

  const support = { kind: 'question', items: null };

  function seenAt() { try { return Number(localStorage.getItem(SEEN_KEY) || 0); } catch (_) { return 0; } }
  function markSeen() { try { localStorage.setItem(SEEN_KEY, String(Date.now())); } catch (_) { /* private mode */ } }

  function statusPill(status) {
    return el('span', 'sup-status sup-status--' + status, S('app_support_status_' + status));
  }

  function ticketCard(t) {
    const card = el('div', 'sup-ticket');
    const head = el('div', 'sup-ticket__head');
    head.append(el('span', 'sup-kind', S('app_support_kind_' + t.kind)), statusPill(t.status));
    card.appendChild(head);
    card.appendChild(el('p', 'sup-ticket__text', t.text));
    card.appendChild(el('small', 'sup-ticket__time', '#' + t.id + ' · ' + ui.timeAgo(t.created)));
    if (t.answer) {
      const ans = el('div', 'sup-answer');
      const who = el('b', 'sup-answer__who');
      who.append(icon('shield'), el('span', null, S('app_support_team')));
      ans.append(who, el('p', null, t.answer));
      if (t.answered) ans.appendChild(el('small', null, ui.timeAgo(t.answered)));
      card.appendChild(ans);
    }
    return card;
  }

  function paintList(box) {
    box.textContent = '';
    const items = support.items || [];
    if (!items.length) {
      box.appendChild(el('p', 'muted sup-empty', S('app_support_none')));
      return;
    }
    items.forEach((t) => box.appendChild(ticketCard(t)));
  }

  function open(kind) {
    if (typeof kind === 'string' && KINDS.includes(kind)) support.kind = kind;
    K.openPage(S('app_support'), async (body, page) => {
      page.el.classList.add('page--support');
      const hero = el('div', 'sup-hero');
      const art = el('div', 'sup-hero__icon');
      art.appendChild(icon('send'));
      const txt = el('div', 'sup-hero__text');
      txt.append(el('b', null, S('app_support_title')), el('small', null, S('app_support_lead')));
      hero.append(art, txt);
      body.appendChild(hero);
      // v9: most questions already have an answer - one tap away, before writing to the team.
      if (K.faq) {
        const faq = el('button', 'faq-cta');
        faq.type = 'button';
        const fi = el('span', 'faq-cta__icon');
        fi.appendChild(icon('question'));
        const ft = el('span', 'faq-cta__text');
        ft.append(el('b', null, S('app_faq_cta')), el('small', null, S('app_faq_cta_sub')));
        faq.append(fi, ft, icon('chevron'));
        faq.addEventListener('click', () => K.faq.open());
        body.appendChild(faq);
      }

      const t1 = el('div', 'section-title');
      t1.appendChild(el('span', null, S('app_support_topic')));
      body.appendChild(t1);
      body.appendChild(ui.chips(KINDS.map((k) => [k, S('app_support_kind_' + k)]), support.kind, (v) => { support.kind = v; }));

      const area = ui.textArea('', 2000, S('app_support_ph'), 6);
      body.appendChild(area);
      body.appendChild(el('p', 'fine sup-privacy', S('app_support_privacy')));
      const send = ui.button(S('app_support_send'), 'btn--primary btn--block', () => {
        const text = area.input.value.trim();
        if (text.length < 5) { toast(S('app_err_support_too_short'), 'error'); area.input.focus(); return; }
        ui.busy(send, async () => {
          const res = await api('/api/support', { kind: support.kind, text });
          area.input.value = '';
          area.input.dispatchEvent(new Event('input'));
          haptic('success');
          toast(S('app_support_sent'), 'success');
          support.items = [res.ticket].concat(support.items || []);
          paintList(list);
        });
      }, 'send');
      body.appendChild(send);

      const t2 = el('div', 'section-title');
      t2.appendChild(el('span', null, S('app_support_mine')));
      body.appendChild(t2);
      const list = el('div', 'sup-list');
      list.appendChild(ui.skeleton(2));
      body.appendChild(list);
      try {
        support.items = (await api('/api/support')).items;
        paintList(list);
        markSeen();
        badge(0);
      } catch (err) { list.textContent = ''; ui.showError(err); }
    });
  }

  function badge(n) {
    const b = $('support-badge');
    if (!b) return;
    b.hidden = !n;
    b.textContent = n ? String(n) : '';
  }

  // Red badge on the profile tab row when the team answered since the page was last opened.
  async function checkAnswers() {
    if (!K.state.user || !K.state.user.registered) return;
    try {
      const items = (await api('/api/support')).items;
      support.items = items;
      const since = seenAt();
      badge(items.filter((t) => t.answered && new Date(t.answered).getTime() > since).length);
    } catch (_) { /* a hint only */ }
  }

  // Bot buttons open a part of the app: ?go=support | premium | settings | profile.
  let routed = false;
  function routeFromLink() {
    if (routed) return;
    routed = true;
    let go = null;
    try { go = new URLSearchParams(location.search).get('go'); } catch (_) { go = null; }
    const actions = {
      support: () => open(),
      about: () => K.about && K.about.open(),
      premium: () => K.me && K.me.openPremium && K.me.openPremium(),
      settings: () => K.settings && K.settings.open(),
      profile: () => K.social && K.social.openProfileEditor && K.social.openProfileEditor(),
      faq: () => K.faq && K.faq.open(),  // v9
      // v22: tabs and the student planner (bot buttons "Today", "Timetable"...)
      feed: () => K.setTab('feed'),
      chat: () => K.setTab('chat'),
      campus: () => K.setTab('campus'),
      me: () => K.setTab('profile'),
      planner: () => { K.setTab('campus'); if (K.planner) K.planner.open(); },
      timetable: () => { K.setTab('campus'); if (K.planner) K.planner.openTimetable(); },
      deadlines: () => { K.setTab('campus'); if (K.planner) K.planner.openTasks(); },
      quests: () => { if (K.quests) K.quests.open(); },
      mafia: () => { if (K.mafia) K.mafia.open(); },  // v24
      ask: () => { if (K.ask) K.ask.open(); },  // v24.1 anonymous questions
      voiceroom: () => { if (K.voiceRoom) K.voiceRoom.open(); },  // v24.2 the live voice room
      attendance: () => { K.setTab('campus'); if (K.planner) K.planner.openAttendance(); },
      gpa: () => { K.setTab('campus'); if (K.planner) K.planner.openGpa(); },
      links: () => { K.setTab('campus'); if (K.planner) K.planner.openLinks(); },
      news: () => { K.setTab('campus'); if (K.campus) K.campus.openNews(); },
      events: () => { K.setTab('campus'); if (K.campus) K.campus.openEvents(); },
      voice: () => { K.setTab('campus'); if (K.campus) K.campus.openVoice(); },
      lost: () => { K.setTab('campus'); if (K.campus) K.campus.openLost(); },  // v22.1 lost & found
      market: () => { K.setTab('campus'); if (K.campus) K.campus.openMarket(); },
      // v22: the bot's staff panel opens the web admin panel (the server checks the role)
      admin: () => { if (K.state.user && K.state.user.staff && K.adminTools) K.adminTools.openAdmin(); },
    };
    if (go && actions[go]) setTimeout(actions[go], 350);
    // v22.1: a classmate's timetable link (bot /start tt_CODE -> ?tt=CODE)
    let tt = null;
    try { tt = new URLSearchParams(location.search).get('tt'); } catch (_) { tt = null; }
    if (tt && /^[A-Za-z0-9-]{8,9}$/.test(tt) && K.planner) setTimeout(() => { K.setTab('campus'); K.planner.openImport(tt); }, 350);
  }

  K.hooks.main.push(() => { checkAnswers(); routeFromLink(); });
  K.support = { open };
  document.addEventListener('DOMContentLoaded', () => {
    const btn = $('open-support');
    if (btn) btn.addEventListener('click', () => open());
  });
})();
