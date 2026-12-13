/* KIUT Anonymous — anonymous dating (18+). */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, icon, haptic, toast, api, ui } = K;

  const dating = {
    loaded: false,
    profile: null,
    faculties: [],
    likesReceived: 0,
    premium: false,
    view: 'discover',
    queue: [],
    filters: { min_age: null, max_age: null, faculty: '' },
    loadingCards: false,
  };

  const root = () => $('dating-root');

  async function load() {
    root().textContent = '';
    root().appendChild(ui.skeleton(2));
    try {
      const data = await api('/api/dating/profile');
      dating.profile = data.profile;
      dating.faculties = data.faculties;
      dating.facultyGroups = data.faculty_groups || [];
      dating.likesReceived = data.likes_received;
      dating.premium = data.premium;
      dating.loaded = true;
      render();
    } catch (err) {
      root().textContent = '';
      root().appendChild(ui.empty('heart', S('error_generic'), null, ui.button(S('app_retry'), 'btn--soft', load)));
    }
  }

  function render() {
    const box = root();
    box.textContent = '';
    $('dating-filter').hidden = !dating.profile;
    $('dating-settings').hidden = !dating.profile;
    if (!dating.profile) { box.appendChild(intro()); return; }
    if (dating.profile.hidden) {
      const warn = el('div', 'notice');
      warn.appendChild(icon('eye-off'));
      warn.appendChild(el('span', null, S('app_dating_hidden_note')));
      const show = el('button', 'notice__action', S('app_dating_show'));
      show.type = 'button';
      show.addEventListener('click', () => setHidden(false));
      warn.appendChild(show);
      box.appendChild(warn);
    }
    const likesLabel = S('app_dating_likes') + (dating.likesReceived ? ' · ' + dating.likesReceived : '');
    box.appendChild(ui.segmented([
      ['discover', S('app_dating_discover')], ['matches', S('app_dating_matches')], ['likes', likesLabel],
    ], dating.view, (v) => { dating.view = v; renderView(); }, 'segmented--dating'));
    const view = el('div', 'dating-view');
    view.id = 'dating-view';
    box.appendChild(view);
    renderView();
  }

  function renderView() {
    if (dating.view === 'matches') renderMatches();
    else if (dating.view === 'likes') renderLikes();
    else renderDiscover();
  }

  /* ------------------------------------------------------------ intro */

  function intro() {
    const box = el('div', 'dating-intro');
    const art = el('div', 'hearts-art');
    art.append(el('i'), el('i'), el('i'));
    const core = el('span', 'hearts-art__core');
    core.appendChild(icon('heart-fill'));
    art.appendChild(core);
    box.appendChild(art);
    box.appendChild(el('h2', 'title', S('app_dating_intro_title')));
    box.appendChild(el('p', 'muted center', S('app_dating_intro_sub')));
    const points = el('div', 'bullets');
    ['app_dating_point_anon', 'app_dating_point_mutual', 'app_dating_point_safe'].forEach((k) => {
      const row = el('div', 'bullets__row');
      row.appendChild(icon('check'));
      row.appendChild(el('span', null, S(k)));
      points.appendChild(row);
    });
    box.appendChild(points);
    box.appendChild(ui.button(S('app_dating_create'), 'btn--primary btn--block', () => openEditor(null), 'sparkle'));
    return box;
  }

  /* ----------------------------------------------------------- editor */

  function openEditor(profile) {
    K.openPage(S(profile ? 'app_dating_edit' : 'app_dating_create'), (body, page) => {
      const p = profile || { nickname: '', age: '', faculty: null, interests: '', bio: '' };
      body.appendChild(el('p', 'muted page-sub', S('app_dating_editor_sub')));
      const nick = ui.textInput(p.nickname, 32, S('app_dating_nick_ph'));
      body.appendChild(ui.field(S('app_dating_nick'), nick, S('app_dating_nick_hint')));
      const age = ui.textInput(p.age, 2, '18', 'number');
      age.inputMode = 'numeric';
      age.min = 18;
      age.max = 60;
      body.appendChild(ui.field(S('app_dating_age'), age));
      let faculty = p.faculty || '';
      body.appendChild(el('span', 'field__label', S('app_dating_faculty')));
      if (K.facultyField) body.appendChild(K.facultyField(faculty, (v) => { faculty = v || ''; }, { options: { faculties: dating.faculties, faculty_groups: dating.facultyGroups }, noneLabel: S('app_dating_faculty_none') }));
      else body.appendChild(ui.chips([['', S('app_dating_faculty_none')]].concat(dating.faculties.map((f) => [f, S('fac_' + f)])), faculty, (v) => { faculty = v; }));
      const interests = ui.textArea(p.interests, 200, S('app_dating_interests_ph'), 2);
      body.appendChild(ui.field(S('app_dating_interests'), interests));
      const bio = ui.textArea(p.bio, 300, S('app_dating_bio_ph'), 4);
      body.appendChild(ui.field(S('app_dating_bio'), bio));
      let confirmed = !!profile;
      body.appendChild(ui.toggleRow(S('app_dating_confirm18'), S('app_dating_confirm18_sub'), confirmed, (v) => { confirmed = v; }));
      const save = ui.button(S('app_save'), 'btn--primary btn--block', () => ui.busy(save, async () => {
        const ageNum = parseInt(age.value, 10);
        if (!confirmed) { toast(S('app_err_age_confirm'), 'error'); return; }
        if (!(ageNum >= 18 && ageNum <= 60)) { toast(S('app_err_age'), 'error'); return; }
        const res = await api('/api/dating/profile', {
          nickname: nick.value.trim(), age: ageNum, faculty: faculty || null,
          interests: interests.input.value.trim(), bio: bio.input.value.trim(), confirm_18: confirmed,
        }, 'PUT');
        dating.profile = res.profile;
        haptic('success');
        toast(S('app_saved'), 'success');
        page.close();
        dating.queue = [];
        render();
      }), 'check');
      body.appendChild(save);
    });
  }

  /* --------------------------------------------------------- discover */

  async function fetchCards() {
    if (dating.loadingCards) return;
    dating.loadingCards = true;
    try {
      const q = new URLSearchParams();
      if (dating.filters.min_age) q.set('min_age', dating.filters.min_age);
      if (dating.filters.max_age) q.set('max_age', dating.filters.max_age);
      if (dating.filters.faculty) q.set('faculty', dating.filters.faculty);
      const data = await api('/api/dating/candidates' + (q.toString() ? '?' + q : ''));
      const known = new Set(dating.queue.map((c) => c.id));
      data.items.forEach((c) => { if (!known.has(c.id)) dating.queue.push(c); });
    } finally { dating.loadingCards = false; }
  }

  async function renderDiscover() {
    const view = $('dating-view');
    if (!view) return;
    view.textContent = '';
    if (!dating.queue.length) {
      view.appendChild(ui.skeleton(1));
      try { await fetchCards(); } catch (err) { ui.showError(err); }
      if (dating.view !== 'discover' || !$('dating-view')) return;
      view.textContent = '';
    }
    if (!dating.queue.length) {
      view.appendChild(ui.empty('heart', S('app_dating_no_cards'), S('app_dating_no_cards_sub'),
        ui.button(S('app_retry'), 'btn--soft', () => renderDiscover(), 'sparkle')));
      return;
    }
    const deck = el('div', 'deck');
    view.appendChild(deck);
    // Render the top two cards; the second one peeks behind.
    dating.queue.slice(0, 2).reverse().forEach((c, i, arr) => deck.appendChild(profileCard(c, i === arr.length - 1)));
    const actions = el('div', 'deck-actions');
    const pass = el('button', 'deck-btn deck-btn--pass');
    pass.type = 'button';
    pass.appendChild(icon('close'));
    pass.addEventListener('click', () => decide(false));
    const like = el('button', 'deck-btn deck-btn--like');
    like.type = 'button';
    like.appendChild(icon('heart-fill'));
    like.addEventListener('click', () => decide(true));
    actions.append(pass, like);
    view.appendChild(actions);
  }

  function profileCard(c, top) {
    const card = el('div', 'pcard' + (top ? ' is-top' : ''));
    card.dataset.id = c.id;
    const glow = el('div', 'pcard__glow');
    const avatar = el('div', 'pcard__avatar', (c.nickname || '?').trim().charAt(0).toUpperCase());
    const name = el('div', 'pcard__name');
    name.appendChild(el('b', null, c.nickname));
    name.appendChild(el('span', null, String(c.age)));
    card.append(glow, avatar, name);
    if (c.faculty) {
      const fac = el('div', 'pcard__fac');
      fac.appendChild(icon('book'));
      fac.appendChild(el('span', null, S('fac_' + c.faculty)));
      card.appendChild(fac);
    }
    if (c.interests) {
      const tags = el('div', 'pcard__tags');
      c.interests.split(/[,;\n]/).map((x) => x.trim()).filter(Boolean).slice(0, 8)
        .forEach((t) => tags.appendChild(el('span', 'tag', t)));
      card.appendChild(tags);
    }
    if (c.bio) card.appendChild(el('p', 'pcard__bio', c.bio));
    const report = el('button', 'icon-btn pcard__more');
    report.type = 'button';
    report.appendChild(icon('dots'));
    report.addEventListener('click', (e) => { e.stopPropagation(); profileMenu(c, false); });
    card.appendChild(report);
    card.appendChild(el('span', 'stamp stamp--like', 'LIKE'));
    card.appendChild(el('span', 'stamp stamp--pass', 'PASS'));
    if (top) enableSwipe(card);
    return card;
  }

  function enableSwipe(card) {
    let startX = 0;
    let startY = 0;
    let dx = 0;
    let dragging = false;
    card.addEventListener('pointerdown', (e) => {
      if (e.target.closest('button')) return;
      dragging = true;
      startX = e.clientX;
      startY = e.clientY;
      dx = 0;
      card.setPointerCapture(e.pointerId);
      card.classList.add('is-dragging');
    });
    card.addEventListener('pointermove', (e) => {
      if (!dragging) return;
      dx = e.clientX - startX;
      const dy = (e.clientY - startY) * 0.2;
      card.style.transform = 'translate(' + dx + 'px,' + dy + 'px) rotate(' + dx / 18 + 'deg)';
      card.style.setProperty('--like', Math.max(0, Math.min(1, dx / 110)));
      card.style.setProperty('--pass', Math.max(0, Math.min(1, -dx / 110)));
    });
    const end = () => {
      if (!dragging) return;
      dragging = false;
      card.classList.remove('is-dragging');
      if (Math.abs(dx) > 110) { decide(dx > 0); return; }
      card.style.transform = '';
      card.style.setProperty('--like', 0);
      card.style.setProperty('--pass', 0);
    };
    card.addEventListener('pointerup', end);
    card.addEventListener('pointercancel', end);
  }

  async function decide(liked) {
    const current = dating.queue[0];
    const card = document.querySelector('.pcard.is-top');
    if (!current || !card || card.classList.contains('is-gone')) return;
    haptic(liked ? 'medium' : 'light');
    card.classList.add('is-gone', liked ? 'fly-right' : 'fly-left');
    dating.queue.shift();
    setTimeout(() => { if (dating.view === 'discover') renderDiscover(); }, 280);
    if (dating.queue.length < 3) fetchCards().catch(() => {});
    try {
      const res = await api('/api/dating/rate', { profile_id: current.id, liked });
      if (res.mutual) itsAMatch(res.match);
    } catch (err) {
      if (err.message !== 'already_rated') ui.showError(err);
    }
  }

  function itsAMatch(match) {
    haptic('success');
    K.openSheet('', (body) => {
      const box = el('div', 'match-pop');
      const hearts = el('div', 'match-pop__hearts');
      hearts.append(icon('heart-fill'), icon('heart-fill'));
      box.appendChild(hearts);
      box.appendChild(el('h2', 'display-sm grad-text', S('app_dating_its_match')));
      box.appendChild(el('p', 'muted', S('app_dating_its_match_sub', { name: match.nickname })));
      body.appendChild(box);
      body.appendChild(ui.button(S('app_dating_write'), 'btn--primary btn--block', () => { K.closeSheet(); K.startDirect(match.id, match.nickname); }, 'chat'));
      body.appendChild(ui.button(S('app_dating_keep'), 'btn--ghost btn--block', K.closeSheet));
    });
  }

  /* ---------------------------------------------------------- matches */

  async function renderMatches() {
    const view = $('dating-view');
    view.textContent = '';
    view.appendChild(ui.skeleton(3));
    try {
      const data = await api('/api/dating/matches');
      if (dating.view !== 'matches') return;
      view.textContent = '';
      if (!data.items.length) { view.appendChild(ui.empty('heart', S('app_dating_no_matches'), S('app_dating_no_matches_sub'))); return; }
      const list = el('div', 'people');
      data.items.forEach((m) => list.appendChild(personRow(m, true)));
      view.appendChild(list);
    } catch (err) { view.textContent = ''; ui.showError(err); }
  }

  function personRow(p, isMatch) {
    const row = el('button', 'person');
    row.type = 'button';
    const av = el('div', 'person__avatar', (p.nickname || '?').charAt(0).toUpperCase());
    if (p.online) av.appendChild(el('i', 'person__online'));
    const text = el('div', 'person__text');
    text.appendChild(el('b', null, p.nickname + ', ' + p.age));
    text.appendChild(el('small', null, p.faculty ? S('fac_' + p.faculty) : (p.interests || '').slice(0, 60)));
    row.append(av, text);
    if (isMatch) {
      const chat = el('span', 'person__chat');
      chat.appendChild(icon('chat'));
      row.appendChild(chat);
    }
    row.addEventListener('click', () => (isMatch ? profileMenu(p, true) : likedMenu(p)));
    return row;
  }

  function profileMenu(p, isMatch) {
    K.openSheet(p.nickname + ', ' + p.age, (body) => {
      if (p.bio) body.appendChild(el('p', 'sheet-sub', p.bio));
      if (isMatch) {
        body.appendChild(K.actionButton('chat', S('app_dating_write'), () => { K.closeSheet(); K.startDirect(p.id, p.nickname); }));
        body.appendChild(K.actionButton('close', S('app_dating_unmatch'), () => {
          K.closeSheet();
          K.confirmSheet(S('app_dating_unmatch'), S('app_dating_unmatch_confirm'), S('app_dating_unmatch'), true, async () => {
            try { await api('/api/dating/unmatch', { profile_id: p.id }); toast(S('app_done'), 'success'); renderMatches(); }
            catch (err) { ui.showError(err); }
          });
        }));
      }
      body.appendChild(K.actionButton('block', S('app_menu_block'), () => {
        K.closeSheet();
        K.confirmSheet(S('app_menu_block'), S('app_dating_block_confirm'), S('app_menu_block'), true, async () => {
          try { await api('/api/dating/block', { profile_id: p.id }); toast(S('app_done'), 'success'); dropCard(p.id); }
          catch (err) { ui.showError(err); }
        });
      }, 'action--danger'));
      body.appendChild(K.actionButton('flag', S('app_menu_report'), () => {
        K.closeSheet();
        ui.reportSheet(async (reason) => {
          try {
            const res = await api('/api/dating/report', { profile_id: p.id, reason });
            toast(S(res.status === 'duplicate' ? 'app_report_dup' : 'app_report_ok'), 'success');
            dropCard(p.id);
          } catch (err) { ui.showError(err); }
        });
      }, 'action--danger'));
    });
  }

  function dropCard(id) {
    dating.queue = dating.queue.filter((c) => c.id !== id);
    renderView();
  }

  /* ------------------------------------------------------------ likes */

  async function renderLikes() {
    const view = $('dating-view');
    view.textContent = '';
    if (!dating.premium) {
      const box = el('div', 'locked');
      const blur = el('div', 'locked__faces');
      for (let i = 0; i < Math.min(6, Math.max(3, dating.likesReceived)); i += 1) blur.appendChild(el('span'));
      box.appendChild(blur);
      box.appendChild(el('b', null, dating.likesReceived
        ? S('app_dating_likes_count', { n: dating.likesReceived }) : S('app_dating_likes_title')));
      box.appendChild(el('p', 'muted', S('app_dating_likes_premium')));
      box.appendChild(ui.button(S('app_premium_get'), 'btn--primary', () => K.me.openPremium(), 'crown'));
      view.appendChild(box);
      return;
    }
    view.appendChild(ui.skeleton(3));
    try {
      const data = await api('/api/dating/likes');
      if (dating.view !== 'likes') return;
      view.textContent = '';
      if (!data.items.length) { view.appendChild(ui.empty('heart', S('app_dating_no_likes'))); return; }
      const list = el('div', 'people');
      data.items.forEach((p) => list.appendChild(personRow(p, false)));
      view.appendChild(list);
    } catch (err) { view.textContent = ''; ui.showError(err); }
  }

  function likedMenu(p) {
    K.openSheet(p.nickname + ', ' + p.age, (body) => {
      if (p.bio) body.appendChild(el('p', 'sheet-sub', p.bio));
      const rate = async (liked) => {
        K.closeSheet();
        try {
          const res = await api('/api/dating/rate', { profile_id: p.id, liked });
          dating.likesReceived = Math.max(0, dating.likesReceived - 1);
          if (res.mutual) itsAMatch(res.match);
          renderLikes();
        } catch (err) { ui.showError(err); }
      };
      body.appendChild(K.actionButton('heart', S('app_dating_like_back'), () => rate(true)));
      body.appendChild(K.actionButton('close', S('app_dating_pass'), () => rate(false)));
    });
  }

  /* ---------------------------------------------------- filter / menu */

  function filterSheet() {
    if (!dating.premium) {
      K.confirmSheet(S('app_dating_filters'), S('app_dating_filters_premium'), S('app_premium_get'), false, () => K.me.openPremium());
      return;
    }
    K.openSheet(S('app_dating_filters'), (body) => {
      const f = Object.assign({}, dating.filters);
      const row = el('div', 'row');
      const minA = ui.textInput(f.min_age || '', 2, '18', 'number');
      const maxA = ui.textInput(f.max_age || '', 2, '60', 'number');
      row.append(ui.field(S('app_dating_age_from'), minA), ui.field(S('app_dating_age_to'), maxA));
      body.appendChild(row);
      body.appendChild(el('span', 'field__label', S('app_dating_faculty')));
      if (K.facultySelect) body.appendChild(K.facultySelect(f.faculty || '', (v) => { f.faculty = v || ''; }, { options: { faculties: dating.faculties, faculty_groups: dating.facultyGroups }, noneLabel: S('app_all') }));
      else body.appendChild(ui.chips([['', S('app_all')]].concat(dating.faculties.map((x) => [x, S('fac_' + x)])), f.faculty, (v) => { f.faculty = v; }));
      body.appendChild(ui.button(S('app_apply'), 'btn--primary btn--block', () => {
        dating.filters = {
          min_age: parseInt(minA.value, 10) || null,
          max_age: parseInt(maxA.value, 10) || null,
          faculty: f.faculty,
        };
        dating.queue = [];
        K.closeSheet();
        dating.view = 'discover';
        render();
      }));
      body.appendChild(ui.button(S('app_reset'), 'btn--ghost btn--block', () => {
        dating.filters = { min_age: null, max_age: null, faculty: '' };
        dating.queue = [];
        K.closeSheet();
        render();
      }));
    });
  }

  async function setHidden(hidden) {
    try {
      const res = await api('/api/dating/profile/hidden', { hidden });
      dating.profile = res.profile;
      toast(S(hidden ? 'app_dating_hidden_ok' : 'app_dating_shown_ok'), 'success');
      render();
    } catch (err) { ui.showError(err); }
  }

  function settingsSheet() {
    const p = dating.profile;
    if (!p) return;
    K.openSheet(S('app_dating_my_profile'), (body) => {
      const mine = el('div', 'mini-profile');
      mine.appendChild(el('div', 'person__avatar', p.nickname.charAt(0).toUpperCase()));
      const t = el('div');
      t.appendChild(el('b', null, p.nickname + ', ' + p.age));
      t.appendChild(el('small', null, p.faculty ? S('fac_' + p.faculty) : ''));
      mine.appendChild(t);
      body.appendChild(mine);
      body.appendChild(K.actionButton('edit', S('app_dating_edit'), () => { K.closeSheet(); openEditor(p); }));
      body.appendChild(K.actionButton(p.hidden ? 'eye' : 'eye-off', S(p.hidden ? 'app_dating_show' : 'app_dating_hide'), () => { K.closeSheet(); setHidden(!p.hidden); }));
      body.appendChild(K.actionButton('trash', S('app_dating_delete'), () => {
        K.closeSheet();
        K.confirmSheet(S('app_dating_delete'), S('app_dating_delete_confirm'), S('app_delete'), true, async () => {
          try {
            await api('/api/dating/profile', undefined, 'DELETE');
            dating.profile = null;
            dating.queue = [];
            toast(S('app_deleted_ok'), 'success');
            render();
          } catch (err) { ui.showError(err); }
        });
      }, 'action--danger'));
    });
  }

  function init() {
    $('dating-filter').addEventListener('click', filterSheet);
    $('dating-settings').addEventListener('click', settingsSheet);
  }

  K.tabs.dating = (changed) => {
    if (!dating.loaded) { load(); return; }
    if (changed && dating.view !== 'discover') renderView();
  };
  K.hooks.profile.push((u) => {
    if (dating.loaded && dating.premium !== !!u.premium) { dating.premium = !!u.premium; if (K.state.tab === 'dating') render(); }
  });
  K.hooks.lang.push(() => { if (dating.loaded) render(); });
  document.addEventListener('DOMContentLoaded', init);
})();
