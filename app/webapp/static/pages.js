/* KIUT Anonymous — page stack and shared UI helpers used by every feature module. */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, icon, haptic, toast } = K;
  const stack = [];

  /* ------------------------------------------------------------ pages */

  // openPage(title, build(body, page), opts) -> page object { el, body, setTitle, close, onClose }
  function openPage(title, build, opts) {
    opts = opts || {};
    const root = el('div', 'page' + (opts.className ? ' ' + opts.className : ''));
    const head = el('header', 'page__head');
    const back = el('button', 'icon-btn page__back');
    back.type = 'button';
    back.setAttribute('aria-label', 'Back');
    back.appendChild(icon('back'));
    back.addEventListener('click', () => closePage());
    const titleEl = el('h2', 'page__title', title || '');
    const actions = el('div', 'page__actions');
    head.append(back, titleEl, actions);
    const body = el('div', 'page__body');
    root.append(head, body);
    $('pages').appendChild(root);

    const page = {
      el: root,
      body,
      actions,
      onClose: null,
      setTitle(t) { titleEl.textContent = t; },
      close: () => closePage(page),
    };
    stack.push(page);
    requestAnimationFrame(() => root.classList.add('is-on'));
    haptic('light');
    K.syncChrome();
    try { build(body, page); } catch (err) { console.error(err); }
    return page;
  }

  function closePage(page) {
    const target = page || stack[stack.length - 1];
    const index = stack.indexOf(target);
    if (index < 0) return;
    stack.splice(index, 1);
    target.el.classList.remove('is-on');
    target.el.classList.add('is-leaving');
    setTimeout(() => target.el.remove(), 380);
    if (target.onClose) try { target.onClose(); } catch (_) { /* ignore */ }
    K.syncChrome();
  }

  function closeAllPages() { while (stack.length) closePage(stack[stack.length - 1]); }

  /* ----------------------------------------------------- UI components */

  function button(label, cls, onClick, iconName) {
    const b = el('button', 'btn ' + (cls || 'btn--soft'));
    b.type = 'button';
    if (iconName) b.appendChild(icon(iconName));
    b.appendChild(el('span', null, label));
    if (onClick) b.addEventListener('click', onClick);
    return b;
  }

  // Run an async action with the button disabled; maps API errors to toasts.
  async function busy(btn, fn) {
    if (btn) btn.disabled = true;
    try { return await fn(); }
    catch (err) { showError(err); return undefined; }
    finally { if (btn) btn.disabled = false; }
  }

  function errorKey(err) {
    const code = err && err.message;
    if (err && err.status === 429 && code === 'throttled') return 'throttled';
    const known = 'app_err_' + code;
    return K.state.strings[known] ? known : 'error_generic';
  }

  function showError(err) {
    toast(S(errorKey(err)), 'error');
    haptic('error');
  }

  function segmented(options, value, onChange, cls) {
    const wrap = el('div', 'segmented' + (cls ? ' ' + cls : ''));
    options.forEach(([key, label]) => {
      const b = el('button', key === value ? 'is-active' : '', label);
      b.type = 'button';
      b.addEventListener('click', () => {
        if (wrap.dataset.value === key) return;
        wrap.dataset.value = key;
        wrap.querySelectorAll('button').forEach((x) => x.classList.toggle('is-active', x === b));
        haptic('select');
        onChange(key);
      });
      wrap.appendChild(b);
    });
    wrap.dataset.value = value;
    return wrap;
  }

  function chips(options, value, onChange, multi) {
    const wrap = el('div', 'chips');
    options.forEach(([key, label]) => {
      const c = el('button', 'chip' + (key === value ? ' is-active' : ''), label);
      c.type = 'button';
      c.addEventListener('click', () => {
        haptic('select');
        if (multi) { c.classList.toggle('is-active'); onChange(key, c.classList.contains('is-active')); return; }
        wrap.querySelectorAll('.chip').forEach((x) => x.classList.toggle('is-active', x === c));
        onChange(key);
      });
      wrap.appendChild(c);
    });
    return wrap;
  }

  function field(label, input, hint) {
    const wrap = el('label', 'field');
    if (label) wrap.appendChild(el('span', 'field__label', label));
    wrap.appendChild(input);
    if (hint) wrap.appendChild(el('span', 'field__hint', hint));
    return wrap;
  }

  function textInput(value, max, placeholder, type) {
    const i = el('input', 'input');
    i.type = type || 'text';
    if (max) i.maxLength = max;
    if (value != null) i.value = value;
    if (placeholder) i.placeholder = placeholder;
    return i;
  }

  // Textarea with a live character counter.
  function textArea(value, max, placeholder, rows) {
    const wrap = el('div', 'textarea');
    const t = el('textarea');
    t.rows = rows || 5;
    t.maxLength = max;
    if (placeholder) t.placeholder = placeholder;
    if (value) t.value = value;
    const counter = el('span', 'textarea__counter');
    const update = () => {
      counter.textContent = t.value.length + ' / ' + max;
      counter.classList.toggle('is-near', t.value.length > max * 0.9);
    };
    t.addEventListener('input', update);
    update();
    wrap.append(t, counter);
    wrap.input = t;
    return wrap;
  }

  function toggleRow(label, sub, checked, onChange) {
    const row = el('label', 'toggle-row');
    const text = el('span', 'toggle-row__text');
    text.appendChild(el('b', null, label));
    if (sub) text.appendChild(el('small', null, sub));
    const sw = el('input', 'switch');
    sw.type = 'checkbox';
    sw.checked = !!checked;
    sw.addEventListener('change', () => { haptic('select'); onChange(sw.checked, sw); });
    row.append(text, sw);
    return row;
  }

  function empty(iconName, title, sub, action) {
    const box = el('div', 'empty');
    const art = el('div', 'empty__icon');
    art.appendChild(icon(iconName));
    box.appendChild(art);
    box.appendChild(el('b', null, title));
    if (sub) box.appendChild(el('p', 'muted', sub));
    if (action) box.appendChild(action);
    return box;
  }

  function skeleton(count) {
    const frag = document.createDocumentFragment();
    for (let i = 0; i < (count || 3); i += 1) {
      const s = el('div', 'skeleton');
      s.append(el('i'), el('i'), el('i'));
      frag.appendChild(s);
    }
    return frag;
  }

  function timeAgo(iso) {
    if (!iso) return '';
    const diff = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
    if (diff < 60) return S('app_time_now');
    if (diff < 3600) return S('app_time_min', { n: Math.floor(diff / 60) });
    if (diff < 86400) return S('app_time_hour', { n: Math.floor(diff / 3600) });
    if (diff < 604800) return S('app_time_day', { n: Math.floor(diff / 86400) });
    return K.fmtShortDate(iso);
  }

  // Report sheet shared by posts, comments, polls and dating profiles.
  function reportSheet(onReason) {
    K.openSheet(S('app_report_title'), (body) => {
      body.appendChild(el('p', 'sheet-sub', S('app_report_content_sub')));
      (K.state.config.reasons || ['spam', 'abuse', 'sexual', 'personal_data', 'threat', 'other']).forEach((reason) => {
        body.appendChild(K.actionButton('flag', S('reason_' + reason), () => { K.closeSheet(); haptic('warning'); onReason(reason); }));
      });
    });
  }

  function copyText(text) {
    const done = () => { toast(S('app_copied'), 'success'); haptic('light'); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, () => toast(text));
    } else { toast(text); }
  }

  function openLink(url) {
    const tg = K.tg;
    if (tg && /^https:\/\/t\.me\//.test(url) && tg.openTelegramLink) { tg.openTelegramLink(url); return; }
    if (tg && tg.openLink) { tg.openLink(url); return; }
    window.open(url, '_blank', 'noopener');
  }

  Object.assign(K, {
    openPage, closePage, closeAllPages, pageDepth: () => stack.length,
    ui: { button, busy, showError, errorKey, segmented, chips, field, textInput, textArea, toggleRow, empty, skeleton, timeAgo, reportSheet, copyText, openLink },
  });
})();
