/* KIUT Anonymous v6 — profile photo, 24-hour stories, welcome Premium gift,
   "open chats" switch, home chat banner and Premium nudges. */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, icon, haptic, toast, api, ui, state } = K;
  const STORY_MS = 6000;      // how long one story stays on screen
  const REFRESH_MS = 120000;  // stories feed refresh while the app is visible

  const v6 = { feed: null, loading: false, loadedAt: 0, viewer: null };
  const premium = () => !!(state.user && state.user.premium);

  function needPremium(title, text) {
    K.confirmSheet(title, text, S('app_premium_get'), false, () => K.me.openPremium());
  }

  // v9: the input lives in the page while the picker is open - some Telegram WebViews
  // (iOS, older Android) never fire "change" on an input that is not in the document.
  function pickFile(accept) {
    return new Promise((resolve) => {
      const input = el('input');
      input.type = 'file';
      input.accept = accept || 'image/*';
      input.style.cssText = 'position:fixed;left:-9999px;width:1px;height:1px;opacity:0';
      document.body.appendChild(input);
      const done = (file) => { input.remove(); resolve(file); };
      input.addEventListener('change', () => done(input.files && input.files[0] ? input.files[0] : null), { once: true });
      input.addEventListener('cancel', () => done(null), { once: true });
      input.click();
    });
  }

  async function imageBase64(file) {
    return K.blobToBase64(await K.compressImage(file));
  }

  /* ------------------------------------------------------ profile photo */

  function photoSection(body, refresh) {
    const head = el('div', 'section-title');  // same markup as the other editor sections (styled span)
    head.appendChild(el('span', null, S('app_photo_title')));
    body.appendChild(head);
    const box = el('div', 'photo-edit');
    const thumb = el('div', 'photo-edit__thumb');
    const actions = el('div', 'photo-edit__actions');
    const hint = el('small', 'photo-edit__hint', S('app_photo_hint'));
    box.append(thumb, actions);
    body.append(box, hint);

    function paint() {
      const photo = state.profile && state.profile.photo;
      thumb.textContent = '';
      if (photo) {
        const img = el('img');
        img.src = photo;
        img.alt = '';
        thumb.appendChild(img);
      } else thumb.appendChild(icon('camera'));
      actions.textContent = '';
      const up = ui.button(S(photo ? 'app_photo_change' : 'app_photo_upload'), 'btn--primary btn--sm', () => upload(up), 'camera');
      actions.appendChild(up);
      if (photo) actions.appendChild(ui.button(S('app_photo_remove'), 'btn--ghost btn--sm', () => remove(), 'trash'));
    }

    async function upload(btn) {
      const file = await pickFile();
      if (!file) return;
      await ui.busy(btn, async () => {
        let b64;
        try { b64 = await imageBase64(file); }
        catch (err) { toast(S(err.message === 'too_large' ? 'app_err_image_too_large' : 'app_err_image_failed'), 'error'); return; }
        const r = await api('/api/me/photo', { image: b64 });
        state.profile = Object.assign(state.profile || {}, { photo: r.photo });
        toast(S('app_photo_saved'), 'success');
        haptic('success');
        paint();
        refresh();
        K.social.loadMe();
      });
    }

    function remove() {
      K.confirmSheet(S('app_photo_remove'), S('app_photo_remove_confirm'), S('app_photo_remove'), true, async () => {
        try {
          await api('/api/me/photo/delete', {});
          state.profile = Object.assign(state.profile || {}, { photo: null });
          paint();
          refresh();
          K.social.loadMe();
        } catch (err) { ui.showError(err); }
      });
    }

    paint();
  }

  /* ------------------------------------------------------------ stories */

  async function loadStories(force) {
    if (v6.loading || !state.user || !state.user.registered) return;
    if (!force && Date.now() - v6.loadedAt < 15000) return;
    v6.loading = true;
    try {
      v6.feed = await api('/api/stories');
      v6.loadedAt = Date.now();
      renderBars();
    } catch (_) { /* offline: keep the old bar */ }
    finally { v6.loading = false; }
  }

  function ring(card, unseen, size) {
    const wrap = el('span', 'story-ring' + (unseen ? ' is-unseen' : ''));
    wrap.appendChild(K.social.avatar(Object.assign({}, card || {}, { presence: null }), size || 'md'));
    return wrap;
  }

  function renderBars() {
    ['home-stories', 'lobby-stories'].forEach((id) => {
      const slot = $(id);
      if (slot) renderBar(slot);
    });
  }

  function renderBar(slot) {
    const f = v6.feed;
    slot.textContent = '';
    if (!f) return;
    const bar = el('div', 'stories-bar');
    // mine: add / watch
    const me = f.me || Object.assign({}, state.profile || {}, { premium: premium() });
    const mine = el('button', 'story-item story-item--me');
    mine.type = 'button';
    const r = ring(me, false, 'md');
    if (f.mine.length) r.classList.add('is-mine');
    const plus = el('i', 'story-item__plus');
    plus.appendChild(icon('plus'));
    r.appendChild(plus);
    mine.append(r, el('small', null, S(f.mine.length ? 'app_story_mine' : 'app_story_add')));
    mine.addEventListener('click', (e) => {
      if (f.mine.length && !e.target.closest('.story-item__plus')) openViewer([{ user: me, stories: f.mine, own: true }], 0);
      else composeStory();
    });
    bar.appendChild(mine);
    f.feed.forEach((group, i) => {
      const b = el('button', 'story-item');
      b.type = 'button';
      b.append(ring(group.user, group.unseen, 'md'), el('small', null, K.social.displayName(group.user)));
      if (group.friend) b.classList.add('is-friend');
      b.addEventListener('click', () => openViewer(f.feed, i));
      bar.appendChild(b);
    });
    if (!f.feed.length) {
      const hint = el('button', 'story-hint');
      hint.type = 'button';
      hint.append(el('b', null, S('app_story_empty_title')), el('small', null, S('app_story_empty_sub')));
      hint.addEventListener('click', composeStory);
      bar.appendChild(hint);
    }
    slot.appendChild(bar);
  }

  async function composeStory() {
    const f = v6.feed;
    if (f && f.left_today <= 0) {
      if (premium()) toast(S('app_story_limit_premium', { n: f.per_day }), 'error');
      else needPremium(S('app_story_add'), S('app_story_limit', { n: f.per_day, premium: (state.config && state.config.premium_stories) || 15 }));
      return;
    }
    const file = await pickFile();
    if (!file) return;
    let b64;
    try { b64 = await imageBase64(file); }
    catch (err) { toast(S(err.message === 'too_large' ? 'app_err_image_too_large' : 'app_err_image_failed'), 'error'); return; }
    K.openSheet(S('app_story_new'), (body) => {
      const prev = el('div', 'story-preview');
      const img = el('img');
      img.src = 'data:image/jpeg;base64,' + b64;
      img.alt = '';
      prev.appendChild(img);
      body.appendChild(prev);
      const cap = ui.textInput('', 200, S('app_story_caption_ph'));
      body.appendChild(cap);
      body.appendChild(el('small', 'fine', S('app_story_rules')));
      const post = ui.button(S('app_story_post'), 'btn--primary btn--block', () => ui.busy(post, async () => {
        await api('/api/stories', { image: b64, caption: cap.value.trim() });
        K.closeSheet();
        toast(S('app_story_posted'), 'success');
        haptic('success');
        if (K.luxe && K.luxe.fx) K.luxe.fx(['✨', '📸'], 16);
        loadStories(true);
      }), 'send');
      body.appendChild(post);
    });
  }

  /* story viewer */

  function closeStoryViewer() {
    const v = v6.viewer;
    if (!v) return;
    clearTimeout(v.timer);
    v.root.classList.remove('is-on');
    setTimeout(() => v.root.remove(), 250);
    v6.viewer = null;
    document.body.classList.remove('story-open');
    document.removeEventListener('keydown', v.onKey);
    loadStories(true);
    K.syncChrome();
  }

  function openViewer(groups, groupIndex) {
    if (!groups.length) return;
    closeStoryViewer();
    const root = el('div', 'story-viewer');
    const bars = el('div', 'story-viewer__bars');
    const head = el('div', 'story-viewer__head');
    const stage = el('div', 'story-viewer__stage');
    const caption = el('div', 'story-viewer__caption');
    const foot = el('div', 'story-viewer__foot');
    root.append(stage, bars, head, caption, foot);
    document.body.appendChild(root);
    // v9: sheets (delete / report / viewers) and toasts must show above the story.
    document.body.classList.add('story-open');
    requestAnimationFrame(() => root.classList.add('is-on'));
    const v = { root, groups, g: groupIndex, s: 0, timer: null, paused: false, started: 0, left: STORY_MS };
    v6.viewer = v;
    // start at the first unseen story of the person
    const first = groups[groupIndex].stories.findIndex((s) => !s.seen);
    v.s = first > 0 ? first : 0;

    v.onKey = (e) => { if (e.key === 'Escape') closeStoryViewer(); if (e.key === 'ArrowRight') next(); if (e.key === 'ArrowLeft') prev(); };
    document.addEventListener('keydown', v.onKey);

    function current() { return v.groups[v.g].stories[v.s]; }

    function schedule(ms) {
      clearTimeout(v.timer);
      v.started = Date.now();
      v.left = ms;
      v.timer = setTimeout(next, ms);
    }

    function pause() {
      if (v.paused) return;
      v.paused = true;
      clearTimeout(v.timer);
      v.left = Math.max(300, v.left - (Date.now() - v.started));
      root.classList.add('is-paused');
    }
    function resume() {
      if (!v.paused) return;
      v.paused = false;
      root.classList.remove('is-paused');
      schedule(v.left);
      const fill = bars.querySelector('.is-current i');
      if (fill) { fill.style.transition = 'width ' + v.left + 'ms linear'; fill.style.width = '100%'; }
    }

    function show() {
      const group = v.groups[v.g];
      const story = current();
      const own = !!group.own;
      bars.textContent = '';
      group.stories.forEach((s, i) => {
        const b = el('span', i < v.s ? 'is-done' : (i === v.s ? 'is-current' : ''));
        b.appendChild(el('i'));
        bars.appendChild(b);
      });
      head.textContent = '';
      const who = el('div', 'story-viewer__who');
      who.appendChild(K.social.avatar(Object.assign({}, group.user || {}, { presence: null }), 'sm'));
      const meta = el('div');
      meta.append(el('b', null, own ? S('app_story_mine') : K.social.displayName(group.user)), el('small', null, ui.timeAgo(story.created)));
      who.appendChild(meta);
      if (!own && group.user && group.user.id) who.addEventListener('click', () => { pause(); K.social.openPerson(group.user); });
      const close = el('button', 'icon-btn story-viewer__close');
      close.type = 'button';
      close.appendChild(icon('close'));
      close.addEventListener('click', (e) => { e.stopPropagation(); closeStoryViewer(); });
      head.append(who, close);

      stage.textContent = '';
      const img = el('img');
      img.alt = '';
      img.src = story.url;
      img.addEventListener('error', () => { stage.classList.add('is-broken'); });
      stage.appendChild(img);
      caption.textContent = story.caption || '';
      caption.hidden = !story.caption;
      foot.textContent = '';
      if (own) ownFooter(story, group);
      else otherFooter(story, group);

      requestAnimationFrame(() => {
        const fill = bars.querySelector('.is-current i');
        if (fill) { fill.style.transition = 'width ' + STORY_MS + 'ms linear'; fill.style.width = '100%'; }
      });
      v.paused = false;
      root.classList.remove('is-paused');
      schedule(STORY_MS);
      if (!own && !story.seen) {
        story.seen = true;
        api('/api/stories/' + story.id + '/view', {}).catch(() => {});
        group.unseen = group.stories.some((s) => !s.seen);
      }
    }

    function ownFooter(story, group) {
      const stats = el('button', 'story-stat');
      stats.type = 'button';
      stats.append(icon('eye'), el('b', null, String(story.views || 0)), el('span', null, '❤️'), el('b', null, String(story.likes || 0)));
      stats.addEventListener('click', (e) => { e.stopPropagation(); pause(); openViewers(story, resume); });
      const del = el('button', 'icon-btn story-viewer__act');
      del.type = 'button';
      del.appendChild(icon('trash'));
      del.addEventListener('click', (e) => {
        e.stopPropagation();
        pause();
        K.confirmSheet(S('app_story_delete'), S('app_story_delete_confirm'), S('app_story_delete'), true, async () => {
          try {
            await api('/api/stories/' + story.id + '/delete', {});
          } catch (err) {
            // already gone (deleted on another phone / expired): treat as deleted
            if (err.status !== 404) { ui.showError(err); resume(); return; }
          }
          const i = group.stories.indexOf(story);
          if (i >= 0) group.stories.splice(i, 1);
          if (v6.feed && Array.isArray(v6.feed.mine)) v6.feed.mine = v6.feed.mine.filter((s) => s.id !== story.id);
          toast(S('app_story_deleted'), 'success');
          haptic('success');
          if (!group.stories.length) { closeStoryViewer(); return; }
          v.s = Math.min(v.s, group.stories.length - 1);
          show();
        }, resume);
      });
      const add = el('button', 'icon-btn story-viewer__act');
      add.type = 'button';
      add.appendChild(icon('plus'));
      add.addEventListener('click', (e) => { e.stopPropagation(); closeStoryViewer(); composeStory(); });
      foot.append(stats, add, del);
    }

    function otherFooter(story, group) {
      const chat = el('button', 'story-chat');
      chat.type = 'button';
      chat.append(icon('chat'), el('span', null, S('app_story_write')));
      chat.addEventListener('click', (e) => {
        e.stopPropagation();
        if (!group.user || !group.user.id) return;
        closeStoryViewer();
        K.sendOrQueue({ type: 'invite', user_id: group.user.id });
        haptic('medium');
      });
      const like = el('button', 'icon-btn story-viewer__act story-like' + (story.liked ? ' is-on' : ''));
      like.type = 'button';
      like.appendChild(el('span', null, story.liked ? '❤️' : '🤍'));
      like.addEventListener('click', async (e) => {
        e.stopPropagation();
        if (story.liked) return;
        story.liked = true;
        like.classList.add('is-on', 'is-pop');
        like.firstChild.textContent = '❤️';
        haptic('success');
        try { await api('/api/stories/' + story.id + '/like', {}); } catch (_) { /* keep the heart */ }
      });
      const more = el('button', 'icon-btn story-viewer__act');
      more.type = 'button';
      more.appendChild(icon('flag'));
      more.addEventListener('click', (e) => {
        e.stopPropagation();
        pause();
        K.confirmSheet(S('app_story_report'), S('app_story_report_confirm'), S('app_menu_report'), true, async () => {
          try { await api('/api/stories/' + story.id + '/report', {}); toast(S('report_sent'), 'success'); } catch (err) { ui.showError(err); }
          next();
        }, resume);
      });
      foot.append(chat, like, more);
    }

    function next() {
      const group = v.groups[v.g];
      if (v.s < group.stories.length - 1) { v.s += 1; show(); return; }
      if (v.g < v.groups.length - 1) {
        v.g += 1;
        const first = v.groups[v.g].stories.findIndex((s) => !s.seen);
        v.s = first > 0 ? first : 0;
        show();
        return;
      }
      closeStoryViewer();
    }
    function prev() {
      if (v.s > 0) { v.s -= 1; show(); return; }
      if (v.g > 0) { v.g -= 1; v.s = 0; show(); return; }
      show();
    }

    // tap left / right, hold to pause
    let down = 0;
    stage.addEventListener('pointerdown', () => { down = Date.now(); pause(); });
    stage.addEventListener('pointerup', (e) => {
      const long = Date.now() - down > 350;
      resume();
      if (long) return;
      const r = stage.getBoundingClientRect();
      if (e.clientX - r.left < r.width * 0.32) prev(); else next();
    });
    stage.addEventListener('pointercancel', resume);
    show();
    K.syncChrome();
  }

  function openViewers(story, onDone) {
    if (!premium()) {
      K.confirmSheet(S('app_story_viewers'), S('app_story_viewers_premium', { n: story.views || 0 }), S('app_premium_get'), false, () => {
        closeStoryViewer();
        K.me.openPremium();
      }, () => { if (v6.viewer && onDone) onDone(); });
      return;
    }
    K.openSheet(S('app_story_viewers'), async (body) => {
      body.appendChild(ui.skeleton(2));
      try {
        const d = await api('/api/stories/' + story.id + '/viewers');
        body.textContent = '';
        body.appendChild(el('p', 'sheet-sub', S('app_story_viewers_sub', { n: d.views, likes: d.likes })));
        if (!d.items.length) body.appendChild(el('p', 'sheet-sub center', S('app_story_no_viewers')));
        d.items.forEach((p) => {
          const row = K.social.personRow ? K.social.personRow(p) : el('div', null, K.social.displayName(p));
          if (p.liked) row.appendChild(el('span', 'story-viewer-like', '❤️'));
          body.appendChild(row);
        });
      } catch (err) { body.textContent = ''; ui.showError(err); }
    }, () => { if (v6.viewer && onDone) onDone(); });  // the story goes on when the sheet closes
  }

  /* -------------------------------------------------- welcome Premium */

  K.welcomeGift = (days) => {
    setTimeout(() => {
      K.openSheet('', (body) => {
        const box = el('div', 'welcome-gift');
        const gift = el('div', 'welcome-gift__icon', '🎁');
        box.appendChild(gift);
        box.appendChild(el('h2', 'display-sm', S('app_welcome_gift_title', { days })));
        box.appendChild(el('p', 'muted', S('app_welcome_gift_sub', { days })));
        const list = el('div', 'welcome-gift__list');
        [['chat', 'app_benefit_chats'], ['mic', 'app_benefit_voice'], ['camera', 'app_benefit_stories'], ['search', 'app_benefit_unlimited'], ['filter', 'app_benefit_search_filters']]
          .forEach(([ic, key]) => {
            const row = el('div', 'benefit');
            const i = el('span', 'benefit__icon');
            i.appendChild(icon(ic));
            const cfg = state.config || {};
            row.append(i, el('span', null, S(key, { chats: cfg.premium_chats || 20, free_chats: cfg.free_chats || 5, minutes: Math.round((cfg.premium_voice_seconds || 300) / 60), n: '' })));
            list.appendChild(row);
          });
        box.appendChild(list);
        box.appendChild(ui.button(S('app_welcome_gift_go'), 'btn--primary btn--block btn--xl', () => { K.closeSheet(); K.startSearch(); }, 'sparkle'));
        body.appendChild(box);
      });
      if (K.luxe && K.luxe.fx) K.luxe.fx(['🎁', '👑', '✨', '🎉'], 36);
      haptic('success');
      K.refreshProfile();
    }, 500);
  };

  /* --------------------------------------------- lobby: open chats */

  function renderOpenToggle() {
    const anchor = $('notify-searches');
    if (!anchor || $('open-chats-row')) {
      const sw = $('open-chats');
      if (sw) sw.checked = !(state.profile && state.profile.open_chats === false);
      return;
    }
    const list = anchor.closest('.list');
    const row = el('label', 'toggle-row');
    row.id = 'open-chats-row';
    const ic = el('span', 'list__icon');
    ic.appendChild(icon('chat'));
    const text = el('span', 'toggle-row__text');
    text.append(el('b', null, S('app_open_chats')), el('small', null, S('app_open_chats_sub')));
    const sw = el('input', 'switch');
    sw.type = 'checkbox';
    sw.id = 'open-chats';
    sw.checked = !(state.profile && state.profile.open_chats === false);
    sw.addEventListener('change', async () => {
      haptic('select');
      try {
        const d = await api('/api/me/profile', { open_chats: sw.checked }, 'PUT');
        state.profile = d.profile;
      } catch (err) { sw.checked = !sw.checked; ui.showError(err); }
    });
    row.append(ic, text, sw);
    list.appendChild(row);
  }

  /* --------------------------------------------- home: chats + Premium */

  function renderHomeBanner(chats) {
    const b = $('home-chats');
    if (!b) return;
    const list = chats || Object.values(state.chats);
    const unread = list.reduce((n, c) => n + (c.unread || 0) + (c.incoming ? 1 : 0), 0);
    const u = state.user || {};
    b.textContent = '';
    b.className = 'v6-banner';
    // Premium ends within 2 days: the cheapest way to keep it.
    const until = u.premium_until ? new Date(u.premium_until).getTime() : 0;
    const endsSoon = u.premium && until && until - Date.now() < 2 * 86400000;
    if (list.length) {
      b.hidden = false;
      const ic = el('span', 'v6-banner__icon');
      ic.appendChild(icon('chat'));
      const t = el('span', 'v6-banner__text');
      t.append(el('b', null, S('app_home_chats', { n: list.length })),
        el('small', null, unread ? S('app_home_unread', { n: unread }) : S('app_home_chats_sub')));
      b.append(ic, t);
      if (unread) b.appendChild(el('i', 'chat-row__badge', unread > 99 ? '99+' : String(unread)));
      b.onclick = () => { haptic('select'); K.setTab('chat'); if (state.chat !== 'chat') K.toLobby(); };
    } else if (endsSoon) {
      b.hidden = false;
      b.classList.add('v6-banner--premium');
      const ic = el('span', 'v6-banner__icon');
      ic.appendChild(icon('crown'));
      const t = el('span', 'v6-banner__text');
      t.append(el('b', null, S('app_premium_ends_soon')), el('small', null, S('app_premium_keep_sub')));
      b.append(ic, t);
      b.onclick = () => K.me.openPremium();
    } else b.hidden = true;
  }

  /* -------------------------------------------------------------- hooks */

  K.hooks.ws.push((msg) => {
    if (msg.type === 'story_like') {
      toast(S('app_story_liked'), 'success');
      haptic('light');
    }
  });
  K.hooks.chats.push((chats) => renderHomeBanner(chats));
  K.hooks.main.push(() => { loadStories(true); renderOpenToggle(); renderHomeBanner(); });
  K.hooks.profile.push(() => { renderOpenToggle(); renderHomeBanner(); });
  K.hooks.lang.push(() => { renderBars(); renderHomeBanner(); const row = $('open-chats-row'); if (row) { row.remove(); renderOpenToggle(); } });

  const baseHome = K.tabs.home;
  K.tabs.home = (changed) => { if (baseHome) baseHome(changed); loadStories(false); };
  const baseChat = K.tabs.chat;
  K.tabs.chat = (changed) => { if (baseChat) baseChat(changed); if (state.chat === 'idle') loadStories(false); };

  setInterval(() => {
    if (document.visibilityState === 'visible' && !v6.viewer && (state.tab === 'home' || (state.tab === 'chat' && state.chat === 'idle'))) loadStories(true);
  }, REFRESH_MS);

  K.v6 = { photoSection, loadStories, composeStory, openViewer, closeStoryViewer: () => closeStoryViewer() };
})();
