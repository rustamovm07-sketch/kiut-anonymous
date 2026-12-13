/* KIUT Anonymous — Confessions, Community, Q&A and Polls. */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, icon, haptic, toast, api, ui } = K;

  const feed = { kind: 'confession', section: '', sort: 'new', items: 0, offset: 0, loading: false, done: false, token: 0, seen: new Set() };
  const KIND_ICON = { confession: 'feather', community: 'users', question: 'question', poll: 'poll' };
  const POST_MAX = 2000;

  /* ------------------------------------------------------------- feed */

  function setKind(kind) {
    feed.kind = kind;
    feed.section = '';
    document.querySelectorAll('#feed-kinds button').forEach((b) => b.classList.toggle('is-active', b.dataset.kind === kind));
    $('feed-sort').hidden = kind === 'poll';
    renderSections();
    reload();
  }

  function renderSections() {
    const box = $('feed-sections');
    box.textContent = '';
    box.hidden = feed.kind !== 'community';
    if (box.hidden) return;
    const all = [['', S('app_all')]].concat((K.state.config.sections || []).map((s) => [s, S('sec_' + s)]));
    all.forEach(([key, label]) => {
      const c = el('button', 'chip' + (key === feed.section ? ' is-active' : ''), label);
      c.type = 'button';
      c.addEventListener('click', () => {
        haptic('select');
        feed.section = key;
        box.querySelectorAll('.chip').forEach((x) => x.classList.toggle('is-active', x === c));
        reload();
      });
      box.appendChild(c);
    });
  }

  function reload() {
    feed.offset = 0;
    feed.done = false;
    feed.items = 0;
    feed.token += 1;
    // A request of the old tab may still be running: it is ignored (token), and must not
    // keep the new tab waiting - before, switching tabs quickly left the feed on skeletons.
    feed.loading = false;
    const list = $('feed-list');
    list.textContent = '';
    list.appendChild(ui.skeleton(3));
    loadMore(true);
  }

  async function loadMore(first) {
    if (feed.loading || feed.done) return;
    feed.loading = true;
    const token = feed.token;
    const list = $('feed-list');
    try {
      let data;
      if (feed.kind === 'poll') {
        data = await api('/api/polls?offset=' + feed.offset);
      } else {
        const q = '?kind=' + feed.kind + '&sort=' + feed.sort + '&offset=' + feed.offset + (feed.section ? '&section=' + feed.section : '');
        data = await api('/api/feed' + q);
      }
      if (token !== feed.token) return;
      if (first) { list.textContent = ''; feed.seen = new Set(); feed.loadedAt = Date.now(); }
      let shown = 0;
      data.items.forEach((item) => {
        // New posts appear at once now, which shifts the pages: skip one already on screen.
        if (feed.seen.has(item.id)) return;
        feed.seen.add(item.id);
        list.appendChild(feed.kind === 'poll' ? pollCard(item) : postCard(item));
        feed.items += 1;
        shown += 1;
        if (first && shown === 3 && data.ad) list.appendChild(adCard(data.ad));
      });
      if (first && data.ad && data.items.length < 3) list.appendChild(adCard(data.ad));
      feed.offset += data.items.length;
      if (data.items.length < (data.page || 20)) feed.done = true;
      if (first && !data.items.length) list.appendChild(emptyFeed());
    } catch (err) {
      if (token !== feed.token) return;
      if (first) {
        list.textContent = '';
        list.appendChild(ui.empty('inbox', S('error_generic'), null, ui.button(S('app_retry'), 'btn--soft', reload)));
      } else ui.showError(err);
    } finally {
      if (token === feed.token) feed.loading = false;
    }
  }

  function emptyFeed() {
    const action = ui.button(S('app_be_first'), 'btn--primary', openCompose, 'plus');
    return ui.empty(KIND_ICON[feed.kind], S('app_feed_empty'), S('app_feed_empty_sub'), action);
  }

  /* -------------------------------------------------------- post card */

  function kindBadge(post) {
    const b = el('span', 'kind-badge kind-badge--' + post.kind);
    b.appendChild(icon(KIND_ICON[post.kind]));
    b.appendChild(el('span', null, post.section ? S('sec_' + post.section) : S('kind_' + post.kind)));
    return b;
  }

  /* v9: the same post can be on screen twice (feed card + opened post): every change
     (like, comment, delete) is copied to all its cards. */
  function cardsOf(id) { return Array.from(document.querySelectorAll('[data-post-id="' + id + '"]')); }

  function syncPost(post) {
    cardsOf(post.id).forEach((c) => { if (c._sync) c._sync(post); });
  }

  function removePostCards(id) {
    cardsOf(id).forEach((c) => {
      if (c.classList.contains('post--detail')) return;
      c.classList.add('is-removed');
      setTimeout(() => c.remove(), 300);
    });
  }

  function likeButton(post) {
    const b = el('button', 'react' + (post.liked ? ' is-liked' : ''));
    b.type = 'button';
    const ic = icon(post.liked ? 'heart-fill' : 'heart');
    const count = el('span', null, String(post.likes));
    b.append(ic, count);
    let busy = false;
    b.addEventListener('click', async (e) => {
      e.stopPropagation();
      if (busy) return;  // a fast double tap sent two requests that undid each other
      busy = true;
      const before = { liked: post.liked, likes: post.likes };
      // Optimistic update, then reconcile with the server.
      post.liked = !post.liked;
      post.likes += post.liked ? 1 : -1;
      paint();
      haptic(post.liked ? 'medium' : 'light');
      if (post.liked) { b.classList.remove('pop'); void b.offsetWidth; b.classList.add('pop'); }
      try {
        const res = await api('/api/posts/' + post.id + '/like', {});
        post.liked = res.liked;
        post.likes = res.likes;
      } catch (err) {
        Object.assign(post, before);
        ui.showError(err);
      } finally {
        busy = false;
        paint();
        syncPost(post);
      }
    });
    function paint() {
      b.classList.toggle('is-liked', !!post.liked);
      b.replaceChild(icon(post.liked ? 'heart-fill' : 'heart'), b.firstChild);
      count.textContent = String(Math.max(0, post.likes));
    }
    b._paint = paint;
    return b;
  }

  function postCard(post, detail) {
    const card = el('article', 'post' + (detail ? ' post--detail' : ''));
    const head = el('div', 'post__head');
    head.appendChild(kindBadge(post));
    if (post.pinned) {
      const pin = el('span', 'pin-badge');
      pin.append(icon('pin'), el('span', null, S('app_pinned')));
      head.appendChild(pin);
      card.classList.add('post--pinned');
    }
    head.appendChild(el('span', 'post__time', ui.timeAgo(post.published || post.created)));
    const more = el('button', 'icon-btn post__more');
    more.type = 'button';
    more.appendChild(icon('dots'));
    more.addEventListener('click', (e) => { e.stopPropagation(); postMenu(post, card); });
    head.appendChild(more);
    card.appendChild(head);

    const text = el('div', 'post__text' + (detail ? '' : ' is-clamped'), post.text);
    card.appendChild(text);

    const foot = el('div', 'post__foot');
    const like = likeButton(post);
    foot.appendChild(like);
    const comments = el('button', 'react');
    comments.type = 'button';
    const commentCount = el('span', null, String(post.comments));
    comments.append(icon('comment'), commentCount);
    comments.addEventListener('click', (e) => { e.stopPropagation(); if (!detail) openPost(post); });
    foot.appendChild(comments);
    // v9: a clear "Reply" button - opens the post with the keyboard up
    const reply = el('button', 'react react--reply');
    reply.type = 'button';
    reply.append(icon('reply'), el('span', null, S(post.kind === 'question' ? 'app_answer_btn' : 'app_reply')));
    reply.addEventListener('click', (e) => {
      e.stopPropagation();
      haptic('light');
      if (detail) { if (card._write) card._write(); } else openPost(post, { write: true });
    });
    foot.appendChild(reply);
    if (post.mine) foot.appendChild(el('span', 'mine-badge', S('app_yours')));
    card.appendChild(foot);
    card.dataset.postId = String(post.id);
    card._sync = (p) => {
      if (p !== post) Object.assign(post, { liked: p.liked, likes: p.likes, comments: p.comments });
      like._paint();
      commentCount.textContent = String(Math.max(0, post.comments || 0));
    };

    if (!detail) {
      card.addEventListener('click', () => openPost(post));
      requestAnimationFrame(() => {
        if (text.scrollHeight > text.clientHeight + 4) card.classList.add('has-more');
      });
    }
    return card;
  }

  function postMenu(post, card) {
    K.openSheet(S('kind_' + post.kind), (body) => {
      body.appendChild(K.actionButton('copy', S('app_copy_text'), () => { K.closeSheet(); ui.copyText(post.text); }));
      if (post.mine) {
        body.appendChild(K.actionButton('trash', S('app_delete_post'), () => {
          K.closeSheet();
          K.confirmSheet(S('app_delete_post'), S('app_delete_post_confirm'), S('app_delete'), true, async () => {
            try {
              await api('/api/posts/' + post.id, undefined, 'DELETE');
              removePostCards(post.id);  // the feed card goes too, not only the opened post
              toast(S('app_deleted_ok'), 'success');
              if (K.pageDepth() && card.classList.contains('post--detail')) K.closePage();
            } catch (err) { ui.showError(err); }
          });
        }, 'action--danger'));
      } else {
        body.appendChild(K.actionButton('flag', S('app_menu_report'), () => reportContent('post', post.id, card), 'action--danger'));
      }
      // Staff can pin a published post to the top of its feed (max 3 per kind, checked on the server).
      if (K.can('moderate') && post.status === 'approved') {
        body.appendChild(K.actionButton('pin', S(post.pinned ? 'app_mod_unpin' : 'app_mod_pin'), async () => {
          K.closeSheet();
          try {
            const res = await api('/api/admin/posts/' + post.id + '/pin', { pinned: !post.pinned });
            post.pinned = res.pinned;
            haptic('success');
            toast(S(res.pinned ? 'app_mod_pinned' : 'app_mod_unpinned'), 'success');
            if (!K.pageDepth()) K.feed.reload();
          } catch (err) { ui.showError(err); }
        }));
      }
      // Moderators can take a post down straight from the feed (checked again on the server).
      if (!post.mine && K.can('moderate')) {
        body.appendChild(K.actionButton('shield', S('app_mod_remove_post'), () => {
          K.closeSheet();
          K.confirmSheet(S('app_mod_remove_post'), S('app_mod_remove_post_confirm'), S('app_delete'), true, async () => {
            try {
              await api('/api/admin/posts/' + post.id + '/remove', {});
              haptic('success');
              removePostCards(post.id);
              toast(S('app_deleted_ok'), 'success');
              if (K.pageDepth() && card.classList.contains('post--detail')) K.closePage();
            } catch (err) { ui.showError(err); }
          });
        }, 'action--danger'));
      }
    });
  }

  function reportContent(type, id, node) {
    ui.reportSheet(async (reason) => {
      try {
        const res = await api('/api/report', { target_type: type, target_id: id, reason });
        toast(S(res.status === 'duplicate' ? 'app_report_dup' : 'app_report_ok'), 'success');
        if (node && res.status === 'created') { node.classList.add('is-removed'); setTimeout(() => node.remove(), 300); }
      } catch (err) { ui.showError(err); }
    });
  }

  function adCard(ad) {
    const card = el('article', 'post post--ad');
    const head = el('div', 'post__head');
    const label = el('span', 'ad-label');
    label.appendChild(icon('megaphone'));
    label.appendChild(el('span', null, S('app_ad_label')));
    head.appendChild(label);
    card.appendChild(head);
    card.appendChild(el('b', 'post__title', ad.title));
    card.appendChild(el('div', 'post__text', ad.text));
    if (ad.has_url) {
      const go = ui.button(S('app_ad_open'), 'btn--soft btn--sm', async () => {
        try { const res = await api('/api/ads/' + ad.id + '/click', {}); ui.openLink(res.url); } catch (err) { ui.showError(err); }
      }, 'link');
      card.appendChild(go);
    }
    card.appendChild(el('small', 'ad-note', S('app_ad_note')));
    return card;
  }

  /* ------------------------------------------------------ post detail */

  // `opts.write`: open with the keyboard up (the "Reply" button on a feed card).
  function openPost(post, opts) {
    K.openPage(S('kind_' + post.kind), async (body, page) => {
      body.classList.add('page__body--composer');
      const holder = el('div', 'post-detail');
      const card = postCard(post, true);
      holder.appendChild(card);
      const title = el('div', 'section-title');
      title.appendChild(el('span', null, S(post.kind === 'question' ? 'app_answers' : 'app_comments')));
      holder.appendChild(title);
      const list = el('div', 'comments');
      list.appendChild(ui.skeleton(2));
      holder.appendChild(list);
      body.appendChild(holder);

      const form = el('form', 'composer composer--page');
      // v9: "replying to ..." bar above the field
      const replyBar = el('div', 'reply-bar');
      replyBar.hidden = true;
      const replyText = el('span', 'reply-bar__text');
      const replyClose = el('button', 'icon-btn icon-btn--sm');
      replyClose.type = 'button';
      replyClose.appendChild(icon('close'));
      replyBar.append(icon('reply'), replyText, replyClose);
      const fieldBox = el('div', 'composer__field');
      const input = el('textarea');
      input.rows = 1;
      input.maxLength = 500;
      const basePlaceholder = S(post.kind === 'question' ? 'app_answer_placeholder' : 'app_comment_placeholder');
      input.placeholder = basePlaceholder;
      fieldBox.appendChild(input);
      const send = el('button', 'send');
      send.type = 'submit';
      send.disabled = true;
      send.appendChild(icon('send'));
      form.append(fieldBox, send);
      page.el.append(replyBar, form);
      input.addEventListener('input', () => {
        input.style.height = 'auto';
        input.style.height = Math.min(110, input.scrollHeight) + 'px';
        send.disabled = !input.value.trim();
        form.classList.toggle('has-text', !send.disabled);
      });

      const ctx = {
        post, byId: new Map(), replyTo: null,
        reply(c) {  // answer a comment: quote bar + keyboard
          ctx.replyTo = c;
          replyText.textContent = '';
          replyText.append(el('b', null, S('app_reply_to', { name: whoOf(c) })), el('span', null, preview(c.text)));
          replyBar.hidden = false;
          input.placeholder = S('app_reply_ph');
          input.focus();
          haptic('light');
        },
        clearReply() {
          ctx.replyTo = null;
          replyBar.hidden = true;
          input.placeholder = basePlaceholder;
        },
        jump(id) {  // tap on a quote: show the answered comment
          const target = list.querySelector('[data-comment-id="' + id + '"]');
          if (!target) return;
          target.scrollIntoView({ block: 'center', behavior: 'smooth' });
          target.classList.remove('is-flash');
          void target.offsetWidth;
          target.classList.add('is-flash');
        },
      };
      replyClose.addEventListener('click', () => ctx.clearReply());
      // The reply button of the opened post itself: write a comment.
      card._write = () => { ctx.clearReply(); input.focus(); };

      form.addEventListener('submit', async (e) => {
        e.preventDefault();
        const text = input.value.trim();
        if (!text) return;
        await ui.busy(send, async () => {
          const payload = { text };
          if (ctx.replyTo) payload.reply_to = ctx.replyTo.id;
          let res;
          try {
            res = await api('/api/posts/' + post.id + '/comments', payload);
          } catch (err) {
            if (err.message === 'reply_gone') { ctx.clearReply(); toast(S('app_reply_gone'), 'error'); return; }
            throw err;
          }
          input.value = '';
          input.style.height = 'auto';
          send.disabled = true;
          form.classList.remove('has-text');
          ctx.clearReply();
          const emptyNode = list.querySelector('.empty');
          if (emptyNode) emptyNode.remove();
          ctx.byId.set(res.comment.id, res.comment);
          const row = commentRow(res.comment, ctx);
          list.appendChild(row);
          post.comments = res.comments;
          syncPost(post);
          haptic('success');
          row.scrollIntoView({ block: 'end', behavior: 'smooth' });
        });
      });

      if (opts && opts.write) setTimeout(() => input.focus(), 400);

      try {
        const data = await api('/api/posts/' + post.id);
        Object.assign(post, data.post);
        syncPost(post);  // fresh likes / comments on the opened card and the feed card
        list.textContent = '';
        if (!data.comments.length) list.appendChild(ui.empty('comment', S(post.kind === 'question' ? 'app_no_answers' : 'app_no_comments')));
        data.comments.forEach((c) => ctx.byId.set(c.id, c));
        data.comments.forEach((c) => list.appendChild(commentRow(c, ctx)));
      } catch (err) {
        list.textContent = '';
        if (err.status === 404) {
          // deleted or hidden after reports since the feed was loaded
          list.appendChild(ui.empty('inbox', S('app_post_gone')));
          form.remove();
          removePostCards(post.id);
        } else ui.showError(err);
      }
    });
  }

  function whoOf(c) {
    if (c.mine) return S('app_you');
    return c.by_author ? S('app_author') : S('app_anonymous');
  }

  function preview(text) {
    const t = String(text || '').replace(/\s+/g, ' ').trim();
    return t.length > 90 ? t.slice(0, 88) + '…' : t;
  }

  function commentRow(c, ctx) {
    const post = ctx.post;
    const row = el('div', 'comment' + (c.by_author ? ' comment--author' : '') + (c.reply_to ? ' comment--reply' : ''));
    row.dataset.commentId = String(c.id);
    const av = el('div', 'comment__avatar');
    av.appendChild(icon('mask'));
    const main = el('div', 'comment__main');
    const meta = el('div', 'comment__meta');
    meta.appendChild(el('b', null, c.by_author ? S('app_author') : S('app_anonymous')));
    if (c.mine) meta.appendChild(el('span', 'mine-badge', S('app_yours')));
    meta.appendChild(el('span', 'comment__time', ui.timeAgo(c.created)));
    main.appendChild(meta);
    if (c.reply_to) {
      // v9: the comment this one answers (or "deleted" when it is gone)
      const target = ctx.byId.get(c.reply_to);
      const quote = el('button', 'comment__quote' + (target ? '' : ' is-gone'));
      quote.type = 'button';
      if (target) quote.append(el('b', null, whoOf(target)), el('span', null, preview(target.text)));
      else quote.appendChild(el('span', null, S('app_reply_deleted')));
      quote.addEventListener('click', () => { if (target) ctx.jump(target.id); });
      main.appendChild(quote);
    }
    main.appendChild(el('div', 'comment__text', c.text));
    const actions = el('div', 'comment__actions');
    const replyBtn = el('button', 'comment__reply');
    replyBtn.type = 'button';
    replyBtn.append(icon('reply'), el('span', null, S('app_reply')));
    replyBtn.addEventListener('click', () => ctx.reply(c));
    actions.appendChild(replyBtn);
    main.appendChild(actions);
    const more = el('button', 'icon-btn icon-btn--sm');
    more.type = 'button';
    more.appendChild(icon('dots'));
    more.addEventListener('click', () => {
      K.openSheet(S('app_comment'), (body) => {
        body.appendChild(K.actionButton('reply', S('app_reply'), () => { K.closeSheet(); ctx.reply(c); }));
        body.appendChild(K.actionButton('copy', S('app_copy_text'), () => { K.closeSheet(); ui.copyText(c.text); }));
        if (c.mine) {
          body.appendChild(K.actionButton('trash', S('app_delete'), async () => {
            K.closeSheet();
            try {
              await api('/api/comments/' + c.id, undefined, 'DELETE');
              ctx.byId.delete(c.id);
              if (ctx.replyTo && ctx.replyTo.id === c.id) ctx.clearReply();
              row.classList.add('is-removed');
              setTimeout(() => row.remove(), 300);
              post.comments = Math.max(0, post.comments - 1);
              syncPost(post);
            } catch (err) { ui.showError(err); }
          }, 'action--danger'));
        } else {
          body.appendChild(K.actionButton('flag', S('app_menu_report'), () => reportContent('comment', c.id, row), 'action--danger'));
        }
      });
    });
    row.append(av, main, more);
    return row;
  }

  /* ------------------------------------------------------------ polls */

  function pollCard(poll) {
    const card = el('article', 'post poll');
    const head = el('div', 'post__head');
    head.appendChild(kindBadge({ kind: 'poll' }));
    const status = poll.open
      ? (poll.closes ? S('app_poll_until', { date: K.fmtShortDate(poll.closes) }) : ui.timeAgo(poll.created))
      : S('app_poll_closed');
    head.appendChild(el('span', 'post__time', status));
    const more = el('button', 'icon-btn post__more');
    more.type = 'button';
    more.appendChild(icon('dots'));
    more.addEventListener('click', () => {
      K.openSheet(S('kind_poll'), (body) => {
        if (poll.mine) {
          body.appendChild(K.actionButton('trash', S('app_delete'), () => {
            K.closeSheet();
            K.confirmSheet(S('app_delete'), S('app_delete_post_confirm'), S('app_delete'), true, async () => {
              try { await api('/api/polls/' + poll.id, undefined, 'DELETE'); card.remove(); toast(S('app_deleted_ok'), 'success'); }
              catch (err) { ui.showError(err); }
            });
          }, 'action--danger'));
        } else {
          body.appendChild(K.actionButton('flag', S('app_menu_report'), () => reportContent('poll', poll.id, card), 'action--danger'));
        }
      });
    });
    head.appendChild(more);
    card.appendChild(head);
    card.appendChild(el('b', 'poll__q', poll.question));
    const options = el('div', 'poll__options');
    card.appendChild(options);
    const foot = el('div', 'poll__foot');
    card.appendChild(foot);
    paintPoll(poll, options, foot, card);
    return card;
  }

  function paintPoll(poll, options, foot, card) {
    options.textContent = '';
    const results = poll.total != null;
    const total = poll.total || 0;
    poll.options.forEach((o) => {
      const b = el('button', 'poll-opt' + (poll.voted === o.id ? ' is-voted' : '') + (results ? ' has-results' : ''));
      b.type = 'button';
      const bar = el('span', 'poll-opt__bar');
      const label = el('span', 'poll-opt__label', o.text);
      b.append(bar, label);
      if (results) {
        const pct = total ? Math.round((o.votes / total) * 100) : 0;
        b.appendChild(el('span', 'poll-opt__pct', pct + '%'));
        requestAnimationFrame(() => { bar.style.width = pct + '%'; });
        if (poll.voted === o.id) label.prepend(icon('check'));
      }
      const canVote = poll.open && poll.voted == null && !poll.mine;
      b.disabled = !canVote;
      if (canVote) {
        b.addEventListener('click', async () => {
          if (options.classList.contains('is-busy')) return;  // one vote at a time (fast taps)
          haptic('medium');
          options.classList.add('is-busy');
          options.querySelectorAll('button').forEach((x) => { x.disabled = true; });
          try {
            const res = await api('/api/polls/' + poll.id + '/vote', { option_id: o.id });
            Object.assign(poll, res.poll);
            haptic('success');
          } catch (err) { ui.showError(err); }
          finally {
            options.classList.remove('is-busy');
            paintPoll(poll, options, foot, card);  // after an error the buttons work again
          }
        });
      }
      options.appendChild(b);
    });
    foot.textContent = results ? S('app_poll_votes', { n: total }) : S('app_poll_vote_hint');
  }

  /* ---------------------------------------------------------- compose */

  function openCompose() {
    if (feed.kind === 'poll') { openPollCompose(); return; }
    const kind = feed.kind;
    K.openPage(S('app_new_' + kind), (body, page) => {
      body.appendChild(composeIntro(kind));
      let section = kind === 'community' ? (feed.section || '') : '';
      if (kind === 'community') {
        body.appendChild(el('span', 'field__label', S('app_section')));
        const opts = (K.state.config.sections || []).map((s) => [s, S('sec_' + s)]);
        body.appendChild(ui.chips(opts, section, (key) => { section = key; }));
      }
      const area = ui.textArea('', POST_MAX, S('app_placeholder_' + kind), 8);
      body.appendChild(area);
      const submit = ui.button(S('app_submit'), 'btn--primary btn--block', () => ui.busy(submit, async () => {
        const text = area.input.value.trim();
        if (text.length < 5) { toast(S('app_err_too_short'), 'error'); return; }
        if (kind === 'community' && !section) { toast(S('app_choose_section'), 'error'); return; }
        const res = await api('/api/posts', { kind, text, section: section || null });
        haptic('success');
        page.close();
        submitted(res && res.published);
      }), 'send');
      body.appendChild(submit);
      setTimeout(() => area.input.focus(), 350);
    });
  }

  function composeIntro(kind) {
    const box = el('div', 'compose-intro');
    const ic = el('div', 'compose-intro__icon');
    ic.appendChild(icon(KIND_ICON[kind]));
    const text = el('div');
    text.appendChild(el('b', null, S('app_compose_anon')));
    const premod = (K.state.config || {}).premoderation;
    text.appendChild(el('small', null, S(premod ? 'app_compose_moderation' : 'app_compose_instant')));
    box.append(ic, text);
    return box;
  }

  function submitted(published) {
    // v8: without pre-moderation the post is already in the feed.
    if (published) reload();
    K.openSheet(S(published ? 'app_published_title' : 'app_submitted_title'), (body) => {
      const art = el('div', 'success-art');
      art.appendChild(icon('check'));
      body.appendChild(art);
      body.appendChild(el('p', 'sheet-sub center-text', S(published ? 'app_published_sub' : 'app_submitted_sub')));
      body.appendChild(ui.button(S('app_my_posts'), 'btn--soft btn--block', () => { K.closeSheet(); openMine(); }, 'list'));
      body.appendChild(ui.button(S('app_close'), 'btn--ghost btn--block', K.closeSheet));
    });
  }

  function openPollCompose() {
    K.openPage(S('app_new_poll'), (body, page) => {
      body.appendChild(composeIntro('poll'));
      const q = ui.textArea('', 300, S('app_poll_question'), 3);
      body.appendChild(q);
      body.appendChild(el('span', 'field__label', S('app_poll_options')));
      const list = el('div', 'poll-edit');
      body.appendChild(list);
      const add = ui.button(S('app_poll_add'), 'btn--ghost btn--block', () => addOption(''), 'plus');
      function addOption(value) {
        if (list.children.length >= 6) return;
        const row = el('div', 'poll-edit__row');
        const input = ui.textInput(value, 100, S('app_poll_option_n', { n: list.children.length + 1 }));
        const rm = el('button', 'icon-btn icon-btn--sm');
        rm.type = 'button';
        rm.appendChild(icon('close'));
        rm.addEventListener('click', () => {
          if (list.children.length <= 2) return;
          row.remove();
          renumber();
        });
        row.append(input, rm);
        list.appendChild(row);
        add.hidden = list.children.length >= 6;
      }
      function renumber() {
        [...list.children].forEach((r, i) => { r.querySelector('input').placeholder = S('app_poll_option_n', { n: i + 1 }); });
        add.hidden = list.children.length >= 6;
      }
      addOption('');
      addOption('');
      body.appendChild(add);
      body.appendChild(el('span', 'field__label', S('app_poll_duration')));
      let days = 1;
      body.appendChild(ui.chips([[1, S('app_days', { n: 1 })], [3, S('app_days', { n: 3 })], [7, S('app_days', { n: 7 })], [0, S('app_poll_no_end')]], days, (v) => { days = v; }));
      const submit = ui.button(S('app_submit'), 'btn--primary btn--block', () => ui.busy(submit, async () => {
        const question = q.input.value.trim();
        const options = [...list.querySelectorAll('input')].map((i) => i.value.trim()).filter(Boolean);
        if (question.length < 5) { toast(S('app_err_too_short'), 'error'); return; }
        if (options.length < 2) { toast(S('app_err_poll_options'), 'error'); return; }
        const res = await api('/api/polls', { question, options, days });
        haptic('success');
        page.close();
        submitted(res && res.published);
      }), 'send');
      body.appendChild(submit);
    });
  }

  /* --------------------------------------------------------- my posts */

  const STATUS_CLASS = { pending: 'warn', approved: 'ok', rejected: 'bad', hidden: 'bad' };

  function openMine() {
    K.openPage(S('app_my_posts'), async (body) => {
      body.appendChild(el('p', 'muted page-sub', S('app_my_posts_sub')));
      const list = el('div', 'feed');
      list.appendChild(ui.skeleton(3));
      body.appendChild(list);
      try {
        const data = await api('/api/my/content');
        list.textContent = '';
        const all = data.posts.map((p) => ({ type: 'post', item: p, at: p.created }))
          .concat(data.polls.map((p) => ({ type: 'poll', item: p, at: p.created })))
          .sort((a, b) => (a.at < b.at ? 1 : -1));
        if (!all.length) {
          list.appendChild(ui.empty('feather', S('app_my_posts_empty'), null, ui.button(S('app_be_first'), 'btn--primary', () => { K.closePage(); K.setTab('feed'); }, 'plus')));
          return;
        }
        all.forEach(({ type, item }) => {
          const card = type === 'poll' ? pollCard(item) : postCard(item);
          const st = el('div', 'status-row status-row--' + (STATUS_CLASS[item.status] || 'warn'));
          st.appendChild(el('span', 'status-dot'));
          st.appendChild(el('span', null, S('app_status_' + item.status)));
          if (item.reject_reason) st.appendChild(el('small', null, '— ' + item.reject_reason));
          card.prepend(st);
          list.appendChild(card);
        });
      } catch (err) { list.textContent = ''; ui.showError(err); }
    });
  }

  /* ------------------------------------------------------------ wiring */

  function init() {
    document.querySelectorAll('#feed-kinds button').forEach((b) => b.addEventListener('click', () => {
      if (b.dataset.kind === feed.kind) return;
      haptic('select');
      setKind(b.dataset.kind);
    }));
    document.querySelectorAll('#feed-sort button').forEach((b) => b.addEventListener('click', () => {
      if (b.dataset.sort === feed.sort) return;
      haptic('select');
      feed.sort = b.dataset.sort;
      document.querySelectorAll('#feed-sort button').forEach((x) => x.classList.toggle('is-active', x === b));
      reload();
    }));
    $('feed-compose').addEventListener('click', () => { haptic('medium'); openCompose(); });
    $('feed-mine').addEventListener('click', openMine);
    $('open-my-posts').addEventListener('click', openMine);
    document.querySelectorAll('[data-go]').forEach((b) => b.addEventListener('click', () => {
      haptic('light');
      const [tab, kind] = b.dataset.go.split(':');
      if (tab === 'feed' && kind) { K.setTab('feed'); if (kind !== feed.kind) setKind(kind); }
      else K.setTab(tab);
    }));
    $('tab-feed').addEventListener('scroll', () => {
      const tab = $('tab-feed');
      if (tab.scrollTop + tab.clientHeight > tab.scrollHeight - 600) loadMore(false);
    }, { passive: true });
  }

  let loadedOnce = false;
  const STALE_MS = 2 * 60 * 1000;
  K.tabs.feed = (changed) => {
    if (!loadedOnce) { loadedOnce = true; setKind(feed.kind); return; }
    // v9: posts are published at once - coming back to the tab after a while shows the new ones.
    if (changed && !K.pageDepth() && Date.now() - (feed.loadedAt || 0) > STALE_MS) reload();
  };
  K.hooks.lang.push(() => { if (loadedOnce) { renderSections(); reload(); } });
  // Open the feed tab on a given kind and sort (used by "Trending → See all").
  function open(kind, sort) {
    loadedOnce = true; // before setTab, so the tab hook does not load a second time
    K.setTab('feed');
    feed.sort = sort || feed.sort;
    document.querySelectorAll('#feed-sort button').forEach((x) => x.classList.toggle('is-active', x.dataset.sort === feed.sort));
    setKind(kind || feed.kind);
  }

  K.feed = { openMine, openPost, postCard, open, reload };

  document.addEventListener('DOMContentLoaded', init);
})();
