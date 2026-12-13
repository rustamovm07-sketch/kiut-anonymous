/* KIUT Anonymous v10.5 — group chats: 2-4 friends together.
   Only Premium people create a group (from their friends); the friends they add can be free.
   The list sits in the chat lobby under "My chats"; a group opens as a page with its own composer
   (text, photos, voice). Messages go over the WebSocket, everything else through /api/groups. */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, icon, haptic, toast, state, api } = K;
  const EMOJIS = ['👥', '🔥', '🎮', '📚', '🎧', '⚽', '💜', '🍕', '🌙', '🚀', '🎓', '😂'];
  const UNSEND_MS = 3600 * 1000;
  const TYPING_GAP = 2500;
  const MAX_PHOTOS = 10;

  const g = {
    items: [], canCreate: false, limit: 0, owned: 0, maxMembers: 4, loaded: false,
    open: null,      // the open group: { id, page, feed, people: Map, messages: [], group, ... }
    typing: {},      // group_id -> { user_id: until }
  };

  const me = () => (state.user ? state.user.id : 0);
  const uid = () => 'g' + Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
  const ERRORS = {
    throttled: 'throttled', links_blocked: 'links_blocked', too_long: 'app_message_too_long',
    image_too_large: 'app_image_too_large', image_failed: 'app_image_failed', voice_too_long: 'app_err_voice_too_long',
    voice_failed: 'app_err_voice_failed', not_found: 'app_err_group_gone', sticker_locked: 'app_err_sticker_locked',
  };

  /* ------------------------------------------------------------ names */

  function personName(gid, userId) {
    const o = g.open && g.open.id === gid ? g.open : null;
    if (userId === me()) return S('app_you');
    const p = o && o.people.get(userId);
    if (!p) return '🎭';
    return p.incognito ? S('app_incognito_user') : (p.nickname || S('app_anonymous'));
  }

  function systemText(ev) {
    ev = ev || {};
    const key = { created: 'app_group_sys_created', added: 'app_group_sys_added', left: 'app_group_sys_left',
      removed: 'app_group_sys_removed', renamed: 'app_group_sys_renamed' }[ev.e];
    return key ? S(key, { name: ev.name || '🎭', by: ev.by || '🎭' }) : '';
  }

  function preview(gid, m) {
    if (!m) return S('app_group_empty_chat');
    if (m.kind === 'system' || m.dir === 'system') return systemText(m.event);
    const body = m.kind === 'image' ? '📷 ' + (m.text || S('app_photo')) : m.kind === 'voice' ? '🎤 ' + S('app_voice')
      : m.kind === 'sticker' ? (K.stickerEmoji ? K.stickerEmoji(m.text) : '🙂') + ' ' + S('app_sticker') : m.text;
    const who = m.sender_id === me() ? S('app_you') : personName(gid, m.sender_id);
    return who === '🎭' ? body : who + ': ' + body;
  }

  /* ------------------------------------------------------- lobby list */

  K.groupUnread = () => g.items.reduce((n, x) => n + (x.unread || 0), 0);

  function section() {
    let wrap = $('group-wrap');
    if (wrap) return wrap;
    const lobby = $('chat-idle');
    const anchor = $('chat-list-wrap');
    if (!lobby || !anchor) return null;
    wrap = el('section', 'group-wrap');
    wrap.id = 'group-wrap';
    const head = el('div', 'rail-head');
    head.appendChild(el('b', null, S('app_groups')));
    const add = el('button', 'link-btn group-new');
    add.type = 'button';
    add.id = 'group-new';
    add.addEventListener('click', () => { haptic('select'); createGroup(); });
    head.appendChild(add);
    const list = el('div', 'chat-list');
    list.id = 'group-list';
    wrap.append(head, list);
    anchor.after(wrap);
    return wrap;
  }

  function groupAvatar(x, size) {
    const a = el('span', 'p-avatar p-avatar--' + (size || 'md') + ' group-av');
    a.appendChild(el('span', 'group-av__emoji', x.emoji || '👥'));
    a.appendChild(el('i', 'group-av__n', String(x.size || 0)));
    return a;
  }

  function renderList() {
    const wrap = section();
    if (!wrap) return;
    wrap.querySelector('.rail-head b').textContent = S('app_groups');
    const add = $('group-new');
    add.textContent = '';
    if (!g.canCreate) add.appendChild(icon('crown'));
    add.appendChild(el('span', null, S('app_group_new')));
    const box = $('group-list');
    box.textContent = '';
    if (!g.items.length) {
      const tip = el('button', 'group-tip');
      tip.type = 'button';
      tip.append(el('span', 'group-tip__emoji', '👥'),
        el('span', 'group-tip__text', S(g.canCreate ? 'app_group_tip' : 'app_group_tip_premium')));
      tip.addEventListener('click', () => { haptic('select'); createGroup(); });
      box.appendChild(tip);
      return;
    }
    const now = Date.now();
    g.items.forEach((x) => {
      const row = el('button', 'chat-row' + (x.unread ? ' is-unread' : ''));
      row.type = 'button';
      const meta = el('span', 'chat-row__meta');
      const top = el('span', 'chat-row__top');
      top.appendChild(el('b', 'chat-row__name', x.title));
      top.appendChild(el('small', 'chat-row__time', K.fmtTime(x.last_ts || now)));
      const bottom = el('span', 'chat-row__bottom');
      const typers = Object.entries(g.typing[x.id] || {}).filter(([, until]) => until > now);
      const text = typers.length ? S('app_status_typing') + '…' : preview(x.id, x.last);
      bottom.appendChild(el('span', 'chat-row__last' + (typers.length ? ' is-typing' : ''), text));
      if (x.unread) bottom.appendChild(el('i', 'chat-row__badge', x.unread > 99 ? '99+' : String(x.unread)));
      meta.append(top, bottom);
      row.append(groupAvatar(x), meta);
      row.addEventListener('click', () => { haptic('select'); openGroup(x.id); });
      box.appendChild(row);
    });
  }

  async function load() {
    let data;
    try { data = await api('/api/groups'); } catch (_) { return; }
    Object.assign(g, {
      items: data.items || [], canCreate: !!data.can_create, limit: data.limit || 0, owned: data.owned || 0,
      maxMembers: data.max_members || 4, loaded: true,
    });
    if (g.open) {
      const mine = g.items.find((x) => x.id === g.open.id);
      if (mine) mine.unread = 0;
    }
    renderList();
    if (K.renderChatList) K.renderChatList();  // the tab badge counts group messages too
  }

  /* ------------------------------------------------------ create / edit */

  function premiumSheet() {
    K.confirmSheet(S('app_group_new'), S('app_group_premium'), S('app_premium_get'), false, () => K.me && K.me.openPremium());
  }

  function emojiRow(value, onPick) {
    const row = el('div', 'group-emojis');
    EMOJIS.forEach((e) => {
      const b = el('button', 'group-emoji' + (e === value ? ' is-active' : ''), e);
      b.type = 'button';
      b.addEventListener('click', () => {
        haptic('select');
        row.querySelectorAll('.group-emoji').forEach((x) => x.classList.toggle('is-active', x === b));
        onPick(e);
      });
      row.appendChild(b);
    });
    return row;
  }

  // Friends to pick (max `room` people); `skip`: ids already in the group.
  async function friendPicker(body, room, skip, onChange) {
    const list = el('div', 'group-friends');
    list.appendChild(K.ui.skeleton(2));
    body.appendChild(list);
    let data;
    try { data = await api('/api/friends'); } catch (err) { list.textContent = ''; K.ui.showError(err); return; }
    list.textContent = '';
    const friends = (data.items || []).filter((f) => !skip.has(f.id));
    if (!friends.length) {
      list.appendChild(K.ui.empty('users', S('app_group_no_friends'), S('app_group_no_friends_sub')));
      return;
    }
    const picked = new Set();
    friends.forEach((f) => {
      const row = el('button', 'group-friend');
      row.type = 'button';
      const check = el('span', 'pick-check');
      check.appendChild(icon('check'));
      row.append(K.social.avatar(f, 'sm'), el('b', null, K.social.displayName(f)), check);
      row.addEventListener('click', () => {
        if (picked.has(f.id)) picked.delete(f.id);
        else if (picked.size >= room) { toast(S('app_group_full', { n: g.maxMembers }), 'error'); haptic('error'); return; }
        else picked.add(f.id);
        row.classList.toggle('is-picked', picked.has(f.id));
        haptic('select');
        onChange([...picked]);
      });
      list.appendChild(row);
    });
  }

  function createGroup() {
    if (!g.canCreate) { premiumSheet(); return; }
    if (g.owned >= g.limit) { toast(S('app_group_limit', { n: g.limit }), 'error'); haptic('error'); return; }
    K.openPage(S('app_group_new'), (body, page) => {
      page.el.classList.add('page--group-new');
      let emoji = EMOJIS[0];
      let members = [];
      const title = K.ui.textInput('', 40, S('app_group_title_ph'));
      body.appendChild(K.ui.field(S('app_group_title'), title));
      body.appendChild(emojiRow(emoji, (e) => { emoji = e; }));
      const counter = el('p', 'group-counter');
      const paintCounter = () => { counter.textContent = S('app_group_pick_friends', { n: members.length, max: g.maxMembers - 1 }); };
      paintCounter();
      body.appendChild(counter);
      const go = K.ui.button(S('app_group_create'), 'btn--primary btn--block', null, 'users');
      const sync = () => { go.disabled = !title.value.trim() || !members.length; };
      title.addEventListener('input', sync);
      friendPicker(body, g.maxMembers - 1, new Set(), (ids) => { members = ids; paintCounter(); sync(); }).then(() => body.appendChild(go));
      sync();
      go.addEventListener('click', () => K.ui.busy(go, async () => {
        const data = await api('/api/groups', { title: title.value.trim(), emoji, members });
        haptic('success');
        K.closePage(page);
        await load();
        openGroup(data.group.id);
      }));
    });
  }

  /* ------------------------------------------------------- group page */

  function scrollDown(o, force) {
    const f = o.feed;
    if (force || f.scrollHeight - f.scrollTop - f.clientHeight < 160) f.scrollTop = f.scrollHeight;
  }

  function statusIcon(meta, status) {
    meta.querySelectorAll('svg').forEach((s) => s.remove());
    if (status === 'sending') meta.appendChild(icon('clock'));
    else if (status === 'sent') meta.appendChild(icon('check'));
  }

  function render(o, m) {
    const box = o.feed;
    if (m.dir === 'system' || m.kind === 'system') {
      const line = el('div', 'sys', systemText(m.event));
      m.el = line;
      box.insertBefore(line, o.typing);
      return;
    }
    const prev = o.messages[o.messages.indexOf(m) - 1];
    const first = !prev || prev.sender_id !== m.sender_id || prev.dir === 'system';
    const wrap = el('div', 'msg msg--' + m.dir + (first ? ' msg--first' : ''));
    const bubble = el('div', 'bubble' + (m.kind === 'image' ? ' bubble--image' : ''));
    if (m.dir === 'in' && first) {
      const p = o.people.get(m.sender_id);
      const name = el('b', 'bubble__name', personName(o.id, m.sender_id));
      if (p && p.color) name.dataset.color = p.color;
      bubble.appendChild(name);
    }
    const meta = el('span', 'bubble__meta', K.fmtTime(m.ts || Date.now()));
    if (m.reply) {
      const q = el('div', 'bubble__reply');
      q.append(el('b', null, personName(o.id, m.reply.sender_id)), el('span', null, m.reply.text || S('app_photo')));
      bubble.appendChild(q);
    }
    if (m.kind === 'voice') {
      K.voiceBubble(m, bubble, meta);
    } else if (m.kind === 'image' && m.image) {
      const img = el('img');
      img.alt = S('app_photo');
      img.src = m.image;
      img.decoding = 'async';
      img.addEventListener('load', () => scrollDown(o, false));
      img.addEventListener('click', () => { if (!o.picking) K.openViewer(m.image); });
      bubble.appendChild(img);
      const cap = el('div', 'caption');
      if (m.text) cap.appendChild(document.createTextNode(m.text));
      cap.appendChild(meta);
      bubble.appendChild(cap);
    } else if (m.kind === 'sticker' && K.stickerNode) {
      bubble.classList.add('bubble--sticker');  // v17
      bubble.append(K.stickerNode(m.text), meta);
    } else {
      bubble.appendChild(document.createTextNode(m.text || ''));
      bubble.appendChild(meta);
    }
    if (m.dir === 'out') statusIcon(meta, m.status);
    if (m.status === 'failed') wrap.classList.add('is-failed');
    wrap.appendChild(bubble);
    m.el = wrap;
    m.meta = meta;
    // long press: reply / copy / delete
    let timer = null;
    bubble.addEventListener('pointerdown', (e) => {
      if (e.button && e.button !== 0) return;
      timer = setTimeout(() => { timer = null; haptic('medium'); messageMenu(o, m); }, 430);
    });
    const cancel = () => { if (timer) { clearTimeout(timer); timer = null; } };
    ['pointerup', 'pointerleave', 'pointermove', 'pointercancel'].forEach((ev) => bubble.addEventListener(ev, cancel));
    bubble.addEventListener('contextmenu', (e) => { e.preventDefault(); cancel(); messageMenu(o, m); });
    // v20: swipe left to reply
    if (K.swipeReply) K.swipeReply(wrap, () => m.id != null && !o.picking, () => { haptic('light'); setReply(o, m); });
    box.insertBefore(wrap, o.typing);
  }

  function add(o, m) {
    if (m.id != null && o.messages.some((x) => x.id === m.id)) return;
    o.messages.push(m);
    render(o, m);
    scrollDown(o, m.dir === 'out');
  }

  function canDelete(o, m) {
    if (m.id == null || m.kind === 'system') return false;
    return (m.sender_id === me() && Date.now() - (m.ts || 0) < UNSEND_MS) || (o.group && o.group.is_owner);
  }

  function messageMenu(o, m) {
    if (m.status === 'failed') {
      K.confirmSheet(S('app_msg_failed_title'), S('app_msg_failed_sub'), S('app_msg_delete_local'), true, () => removeLocal(o, [m]));
      return;
    }
    K.openSheet('', (body) => {
      if (m.id != null) body.appendChild(K.actionButton('reply', S('app_reply'), () => { K.closeSheet(); setReply(o, m); }));
      if (m.text) body.appendChild(K.actionButton('copy', S('app_copy'), () => { K.closeSheet(); K.ui.copyText(m.text); }));
      if (canDelete(o, m)) {
        body.appendChild(K.actionButton('trash', S('app_unsend'), () => { K.closeSheet(); unsend(o, [m.id]); }, 'action--danger'));
      }
    });
  }

  function removeLocal(o, list) {
    list.forEach((m) => {
      const i = o.messages.indexOf(m);
      if (i >= 0) o.messages.splice(i, 1);
      if (m.el) m.el.remove();
    });
  }

  async function unsend(o, ids) {
    try { await api('/api/groups/' + o.id + '/messages/delete', { ids }); haptic('success'); }
    catch (err) { K.ui.showError(err); }
  }

  function setReply(o, m) {
    o.reply = m;
    o.replyText.textContent = personName(o.id, m.sender_id) + ': ' + (m.kind === 'image' ? S('app_photo') : m.kind === 'voice' ? S('app_voice')
      : m.kind === 'sticker' ? (K.stickerEmoji ? K.stickerEmoji(m.text) : '🙂') : m.text);
    o.replyBar.hidden = false;
    o.input.focus();
  }

  function clearReply(o) {
    o.reply = null;
    o.replyBar.hidden = true;
  }

  function markRead(o) {
    const last = [...o.messages].reverse().find((m) => m.id != null);
    if (!last || last.id <= (o.readId || 0) || document.hidden) return;
    o.readId = last.id;
    api('/api/groups/' + o.id + '/read', { id: last.id }).catch(() => {});
    const x = g.items.find((i) => i.id === o.id);
    if (x && x.unread) { x.unread = 0; renderList(); if (K.renderChatList) K.renderChatList(); }
  }

  function deliver(o, m, payload) {
    m.clientId = payload.client_id;
    if (!K.send(payload)) { fail(o, m.clientId, 'network'); return; }
    m.payload = payload;
  }

  function fail(o, clientId, code) {
    const m = o.messages.find((x) => x.clientId === clientId);
    if (m) { m.status = 'failed'; if (m.el) m.el.classList.add('is-failed'); if (m.meta) statusIcon(m.meta, 'failed'); }
    toast(S(ERRORS[code] || 'app_msg_failed_title'), 'error');
    haptic('error');
  }

  function sendText(o) {
    const text = o.input.value.trim();
    if (!text) return;
    const m = { dir: 'out', kind: 'text', text, ts: Date.now(), status: 'sending', sender_id: me() };
    const payload = { type: 'group_message', group_id: o.id, kind: 'text', text, client_id: uid() };
    if (o.reply) {
      payload.reply_id = o.reply.id;
      m.reply = { id: o.reply.id, text: (o.reply.text || '').slice(0, 120), sender_id: o.reply.sender_id };
    }
    o.input.value = '';
    o.input.style.height = 'auto';
    o.form.classList.remove('has-text');
    clearReply(o);
    add(o, m);
    deliver(o, m, payload);
    haptic('light');
  }

  function sendSticker(o, code) {  // v17
    const m = { dir: 'out', kind: 'sticker', text: code, ts: Date.now(), status: 'sending', sender_id: me() };
    add(o, m);
    deliver(o, m, { type: 'group_message', group_id: o.id, kind: 'sticker', text: code, client_id: uid() });
    haptic('light');
  }

  async function sendPhotos(o, files) {
    const list = Array.from(files || []).slice(0, MAX_PHOTOS);
    for (const file of list) {
      let b64;
      try { b64 = await K.blobToBase64(await K.compressImage(file)); }  // eslint-disable-line no-await-in-loop
      catch (err) { toast(S(err.message === 'too_large' ? 'app_image_too_large' : 'app_image_failed'), 'error'); continue; }
      if (g.open !== o) return;
      const m = { dir: 'out', kind: 'image', text: '', image: 'data:image/jpeg;base64,' + b64, ts: Date.now(), status: 'sending', sender_id: me() };
      add(o, m);
      deliver(o, m, { type: 'group_message', group_id: o.id, kind: 'image', image: b64, client_id: uid() });
    }
  }

  /* voice: the microphone is shared with pair chats (asked for once, see K.mic) */
  async function startVoice(o) {
    if (o.rec) return;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder) { toast(S('app_voice_unsupported'), 'error'); return; }
    let stream;
    try { stream = await K.mic.get(); } catch (_) { toast(S('app_voice_denied'), 'error'); haptic('error'); return; }
    if (g.open !== o) { K.mic.park(); return; }
    const mr = K.mic.recorder(stream);
    if (!mr) { K.mic.park(); toast(S('app_voice_unsupported'), 'error'); return; }
    const rec = { mr, chunks: [], start: Date.now(), send: false };
    o.rec = rec;
    mr.ondataavailable = (e) => { if (e.data && e.data.size) rec.chunks.push(e.data); };
    mr.onstop = () => finishVoice(o, rec);
    mr.start(250);
    o.form.classList.add('is-recording');
    haptic('medium');
    const limit = K.mic.limit();
    const tick = () => {
      const sec = (Date.now() - rec.start) / 1000;
      o.recTime.textContent = K.fmtClock(sec) + ' / ' + K.fmtClock(limit);
      if (sec >= limit) stopVoice(o, true);
    };
    tick();
    rec.timer = setInterval(tick, 250);
  }

  function stopVoice(o, sendIt) {
    const rec = o.rec;
    if (!rec) return;
    o.rec = null;
    rec.send = !!sendIt;
    clearInterval(rec.timer);
    o.form.classList.remove('is-recording');
    try { if (rec.mr.state !== 'inactive') rec.mr.stop(); else finishVoice(o, rec); } catch (_) { finishVoice(o, rec); }
  }

  async function finishVoice(o, rec) {
    K.mic.park();
    if (!rec.send) return;
    const duration = Math.min(K.mic.limit(), (Date.now() - rec.start) / 1000);
    if (duration < 0.8 || !rec.chunks.length) { toast(S('app_voice_too_short')); return; }
    if (g.open !== o) return;
    const type = rec.mr.mimeType || rec.chunks[0].type || 'audio/webm';
    let b64;
    try { b64 = await K.blobToBase64(new Blob(rec.chunks, { type })); } catch (_) { toast(S('app_err_voice_failed'), 'error'); return; }
    const m = { dir: 'out', kind: 'voice', text: '', audio: 'data:' + type.split(';')[0] + ';base64,' + b64,
      duration: Math.round(duration * 10) / 10, ts: Date.now(), status: 'sending', sender_id: me() };
    add(o, m);
    deliver(o, m, { type: 'group_message', group_id: o.id, kind: 'voice', audio: b64, duration: m.duration, client_id: uid() });
    haptic('light');
  }

  function composer(o) {
    const replyBar = el('div', 'reply-bar');
    replyBar.hidden = true;
    const replyText = el('span', 'reply-bar__text');
    const replyClose = el('button', 'icon-btn icon-btn--sm');
    replyClose.type = 'button';
    replyClose.appendChild(icon('close'));
    replyClose.addEventListener('click', () => clearReply(o));
    replyBar.append(icon('reply'), replyText, replyClose);

    const form = el('form', 'composer composer--page composer--group');
    form.autocomplete = 'off';
    const attach = el('button', 'icon-btn composer__attach');
    attach.type = 'button';
    attach.setAttribute('aria-label', S('app_photo'));
    attach.appendChild(icon('image'));
    const file = el('input');
    file.type = 'file';
    file.accept = 'image/*';
    file.multiple = true;
    file.hidden = true;
    attach.addEventListener('click', () => file.click());
    file.addEventListener('change', () => { const files = Array.from(file.files || []); file.value = ''; sendPhotos(o, files); });
    const field = el('div', 'composer__field');
    const input = el('textarea');
    input.rows = 1;
    input.maxLength = 2000;
    input.placeholder = S('app_group_placeholder');
    field.appendChild(input);
    if (K.stickerButton) field.appendChild(K.stickerButton((code) => sendSticker(o, code)));  // v17
    const micBtn = el('button', 'icon-btn composer__mic');
    micBtn.type = 'button';
    micBtn.setAttribute('aria-label', S('app_voice'));
    micBtn.appendChild(icon('mic'));
    micBtn.addEventListener('click', () => startVoice(o));
    const send = el('button', 'send');
    send.type = 'submit';
    send.appendChild(icon('send'));
    // recording bar (shown instead of the field while recording)
    const recBar = el('div', 'rec-bar group-rec');
    const recCancel = el('button', 'icon-btn icon-btn--sm');
    recCancel.type = 'button';
    recCancel.appendChild(icon('trash'));
    recCancel.addEventListener('click', () => { haptic('light'); stopVoice(o, false); });
    recCancel.classList.add('group-rec__cancel');
    const recDot = el('span', 'rec-bar__dot');
    const recTime = el('span', 'rec-bar__time', '0:00');
    const recHint = el('span', 'rec-bar__hint', S('app_voice_recording'));
    const recSend = el('button', 'send rec-send');
    recSend.type = 'button';
    recSend.appendChild(icon('send'));
    recSend.addEventListener('click', () => stopVoice(o, true));
    recBar.append(recCancel, recDot, recTime, recHint, recSend);
    form.append(attach, file, field, micBtn, send, recBar);

    input.addEventListener('input', () => {
      input.style.height = 'auto';
      input.style.height = Math.min(120, input.scrollHeight) + 'px';
      form.classList.toggle('has-text', !!input.value.trim());
      const now = Date.now();
      if (input.value.trim() && now - (o.typingSent || 0) > TYPING_GAP) {
        o.typingSent = now;
        K.send({ type: 'group_typing', group_id: o.id });
      }
    });
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey && !('ontouchstart' in window)) { e.preventDefault(); sendText(o); }
    });
    form.addEventListener('submit', (e) => { e.preventDefault(); sendText(o); input.focus(); });
    Object.assign(o, { form, input, replyBar, replyText, recTime });
    return [replyBar, form];
  }

  function paintHead(o) {
    const x = o.group;
    o.page.setTitle((x.emoji || '👥') + ' ' + x.title);
    const online = [...o.people.values()].filter((p) => !p.me && p.presence && p.presence !== 'offline').length;
    o.sub.textContent = S('app_group_members_n', { n: x.size }) + (online ? ' · ' + S('app_group_online_n', { n: online }) : '');
  }

  function paintTyping(o) {
    const now = Date.now();
    const who = Object.entries(g.typing[o.id] || {}).filter(([, until]) => until > now).map(([id]) => personName(o.id, Number(id)));
    o.typing.hidden = !who.length;
    o.typing.textContent = who.length ? S('app_group_typing', { names: who.join(', ') }) : '';
  }

  async function refreshDetail(o) {
    const data = await api('/api/groups/' + o.id);
    if (g.open !== o) return;
    o.group = data.group;
    o.people = new Map((data.people || []).map((p) => [p.id, p]));
    paintHead(o);
  }

  async function syncMessages(o) {
    const after = [...o.messages].reverse().find((m) => m.id != null && m.status !== 'sending');
    let data;
    try { data = await api('/api/groups/' + o.id + '/messages' + (after ? '?after=' + after.id : '')); } catch (_) { return; }
    if (g.open !== o) return;
    (data.items || []).forEach((m) => add(o, m));
    markRead(o);
  }

  function openGroup(id) {
    if (g.open && g.open.id === id) return;
    K.openPage('', async (body, page) => {
      page.el.classList.add('page--group');
      body.classList.add('messages', 'group-feed');
      const sub = el('small', 'page__sub');
      const titleEl = page.el.querySelector('.page__title');
      const titles = el('div', 'page__titles');
      titleEl.before(titles);
      titles.append(titleEl, sub);
      const more = el('button', 'icon-btn');
      more.type = 'button';
      more.setAttribute('aria-label', 'Members');
      more.appendChild(icon('users'));
      page.actions.appendChild(more);
      const typing = el('div', 'sys group-typing');
      typing.hidden = true;
      body.appendChild(typing);
      const o = { id, page, feed: body, sub, typing, people: new Map(), messages: [], group: null, readId: 0 };
      g.open = o;
      page.el.append(...composer(o));
      more.addEventListener('click', () => { haptic('select'); membersSheet(o); });
      page.onClose = () => {
        if (o.rec) stopVoice(o, false);
        if (g.open === o) g.open = null;
      };
      try { await refreshDetail(o); }
      catch (err) { K.ui.showError(err); K.closePage(page); load(); return; }
      if (g.open !== o) return;
      const cfg = state.config || {};
      body.insertBefore(el('div', 'sys', S('app_group_history_note', { free: cfg.history_hours || 24,
        premium_days: Math.round((cfg.history_hours_premium || 120) / 24) })), typing);
      await syncMessages(o);
      scrollDown(o, true);
      const x = g.items.find((i) => i.id === id);
      if (x) { x.unread = 0; renderList(); if (K.renderChatList) K.renderChatList(); }
    });
  }

  /* ------------------------------------------------------ members sheet */

  function membersSheet(o) {
    const x = o.group;
    if (!x) return;
    K.openSheet((x.emoji || '👥') + ' ' + x.title, (body) => {
      body.appendChild(el('p', 'sheet-sub', S('app_group_members_n', { n: x.size }) + ' · ' + S('app_group_max', { n: x.max_members || g.maxMembers })));
      const list = el('div', 'group-people');
      [...o.people.values()].forEach((p) => {
        const row = el('div', 'group-person');
        const name = el('b', null, p.me ? S('app_you') : K.social.displayName(p));
        const meta = el('small', null, p.id === x.owner_id ? '👑 ' + S('app_group_owner')
          : (p.presence && p.presence !== 'offline' ? S('app_presence_' + p.presence) : ''));
        const text = el('span', 'group-person__text');
        text.append(name, meta);
        row.append(K.social.avatar(p, 'sm'), text);
        if (!p.me) {
          row.addEventListener('click', () => { if (K.social.openPerson) { K.closeSheet(); K.social.openPerson(p); } });
          if (x.is_owner) {
            const kick = el('button', 'icon-btn icon-btn--sm');
            kick.type = 'button';
            kick.setAttribute('aria-label', S('app_group_remove'));
            kick.appendChild(icon('close'));
            kick.addEventListener('click', (e) => {
              e.stopPropagation();
              K.confirmSheet(S('app_group_remove'), S('app_group_remove_confirm', { name: K.social.displayName(p) }), S('app_group_remove'), true, async () => {
                try { await api('/api/groups/' + o.id + '/members/' + p.id + '/remove', {}); haptic('success'); }
                catch (err) { K.ui.showError(err); }
              });
            });
            row.appendChild(kick);
          }
        }
        list.appendChild(row);
      });
      body.appendChild(list);
      if (x.is_owner && x.size < (x.max_members || g.maxMembers)) {
        body.appendChild(K.actionButton('plus', S('app_group_add'), () => { K.closeSheet(); addPeople(o); }));
      }
      if (x.is_owner) body.appendChild(K.actionButton('edit', S('app_group_rename'), () => { K.closeSheet(); renameSheet(o); }));
      body.appendChild(K.actionButton('back', S('app_group_leave'), () => {
        K.confirmSheet(S('app_group_leave'), S(x.is_owner && x.size > 1 ? 'app_group_leave_owner' : 'app_group_leave_confirm'), S('app_group_leave'), true, async () => {
          try { await api('/api/groups/' + o.id + '/leave', {}); } catch (err) { K.ui.showError(err); return; }
          haptic('success');
          K.closePage(o.page);
          load();
        });
      }, 'action--danger'));
      if (x.is_owner) {
        body.appendChild(K.actionButton('trash', S('app_group_delete'), () => {
          K.confirmSheet(S('app_group_delete'), S('app_group_delete_confirm'), S('app_delete'), true, async () => {
            try { await api('/api/groups/' + o.id + '/delete', {}); } catch (err) { K.ui.showError(err); return; }
            haptic('success');
            K.closePage(o.page);
            load();
          });
        }, 'action--danger'));
      }
    });
  }

  function addPeople(o) {
    const x = o.group;
    const room = (x.max_members || g.maxMembers) - x.size;
    K.openPage(S('app_group_add'), (body, page) => {
      let ids = [];
      const go = K.ui.button(S('app_group_add'), 'btn--primary btn--block', null, 'plus');
      go.disabled = true;
      body.appendChild(el('p', 'group-counter', S('app_group_room', { n: room })));
      friendPicker(body, room, new Set(x.members || []), (list) => { ids = list; go.disabled = !ids.length; }).then(() => body.appendChild(go));
      go.addEventListener('click', () => K.ui.busy(go, async () => {
        await api('/api/groups/' + o.id + '/members', { ids });
        haptic('success');
        K.closePage(page);
      }));
    });
  }

  function renameSheet(o) {
    const x = o.group;
    let emoji = x.emoji;
    K.openSheet(S('app_group_rename'), (body) => {
      const title = K.ui.textInput(x.title, 40, S('app_group_title_ph'));
      body.appendChild(title);
      body.appendChild(emojiRow(emoji, (e) => { emoji = e; }));
      const go = K.ui.button(S('app_save'), 'btn--primary btn--block');
      go.addEventListener('click', () => K.ui.busy(go, async () => {
        await api('/api/groups/' + o.id + '/rename', { title: title.value.trim(), emoji });
        K.closeSheet();
        haptic('success');
      }));
      body.appendChild(go);
    });
  }

  /* ------------------------------------------------------------ socket */

  function onMessage(msg) {
    const o = g.open && g.open.id === msg.group_id ? g.open : null;
    const m = Object.assign({}, msg, { dir: msg.kind === 'system' ? 'system' : (msg.sender_id === me() ? 'out' : 'in') });
    delete m.type;
    if (m.kind === 'system' && !m.event) m.event = msg.event || {};
    const x = g.items.find((i) => i.id === msg.group_id);
    if (o) {
      if (m.dir === 'out' && o.messages.some((y) => y.id === m.id)) return;
      add(o, m);
      if (g.typing[o.id]) { delete g.typing[o.id][msg.sender_id]; paintTyping(o); }
      markRead(o);
      if (m.dir === 'in' && !state.replaying) haptic('light');
    }
    if (!x) { load(); return; }
    x.last = m;
    x.last_ts = m.ts || Date.now();
    if (!o && m.dir === 'in') {
      x.unread = (x.unread || 0) + 1;
      haptic('light');
      if (state.tab !== 'chat' || state.chat !== 'idle') toast(S('app_group_new_message', { title: x.title }));
    }
    if (g.typing[x.id]) delete g.typing[x.id][msg.sender_id];
    g.items.sort((a, b) => (b.last_ts || 0) - (a.last_ts || 0));
    renderList();
    if (K.renderChatList) K.renderChatList();
  }

  function onAck(msg) {
    const o = g.open && g.open.id === msg.group_id ? g.open : null;
    if (!o) return;
    const m = o.messages.find((x) => x.clientId === msg.client_id);
    if (!m) return;
    m.id = msg.id;
    m.ts = msg.ts;
    m.status = 'sent';
    if (msg.image) m.image = msg.image;
    if (msg.audio) m.audio = msg.audio;
    if (m.meta) statusIcon(m.meta, 'sent');
    const x = g.items.find((i) => i.id === o.id);
    if (x) { x.last = m; x.last_ts = m.ts; renderList(); }
    o.readId = Math.max(o.readId || 0, m.id);
  }

  function onTyping(msg) {
    const t = g.typing[msg.group_id] = g.typing[msg.group_id] || {};
    t[msg.user_id] = Date.now() + 3500;
    const o = g.open && g.open.id === msg.group_id ? g.open : null;
    if (o) paintTyping(o);
    renderList();
    setTimeout(() => { if (g.open && g.open.id === msg.group_id) paintTyping(g.open); renderList(); }, 3600);
  }

  function onUnsend(msg) {
    const o = g.open && g.open.id === msg.group_id ? g.open : null;
    if (o) removeLocal(o, o.messages.filter((m) => (msg.ids || []).includes(m.id)));
    load();
  }

  function onRemoved(msg) {
    g.items = g.items.filter((x) => x.id !== msg.group_id);
    const o = g.open && g.open.id === msg.group_id ? g.open : null;
    if (o) K.closePage(o.page);
    const key = { owner: 'app_group_removed', deleted: 'app_group_deleted', admin: 'app_group_closed_admin' }[msg.by];
    if (key) { toast(S(key)); haptic('warning'); }
    renderList();
    if (K.renderChatList) K.renderChatList();
  }

  K.hooks.ws.push((msg) => {
    switch (msg.type) {
      case 'ready': load(); if (g.open) syncMessages(g.open); break;
      case 'group_message': onMessage(msg); break;
      case 'group_ack': onAck(msg); break;
      case 'group_error': if (g.open && g.open.id === msg.group_id) fail(g.open, msg.client_id, msg.code); break;
      case 'group_typing': onTyping(msg); break;
      case 'group_unsend': onUnsend(msg); break;
      case 'group_update':
        load();
        if (g.open && g.open.id === msg.group_id) refreshDetail(g.open).catch(() => {});
        break;
      case 'group_removed': onRemoved(msg); break;
      default: break;
    }
  });
  K.hooks.lang.push(renderList);
  document.addEventListener('visibilitychange', () => { if (!document.hidden && g.open) { syncMessages(g.open); } });

  K.groups = { load, open: openGroup, create: createGroup };
})();
