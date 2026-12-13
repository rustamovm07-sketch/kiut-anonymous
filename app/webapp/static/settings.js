/* KIUT Anonymous — Settings: Premium privacy, accent colour, app preferences,
   notifications, blocked people, language, account. */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, icon, haptic, toast, api, ui } = K;
  const root = document.documentElement;
  const VERSION = 'v9';

  // Accent palettes: [primary, primary-2 (deeper), accent (lighter)].
  // v22: "kiut" (the official KIUT blue, from kiut.uz) is the default for everyone.
  const DEFAULT_ACCENT = 'kiut';
  const ACCENTS = {
    kiut: ['#0096DB', '#0987C2', '#35AFF6'],
    violet: ['#8B5CF6', '#7C3AED', '#A78BFA'],
    blue: ['#3B82F6', '#2563EB', '#60A5FA'],
    pink: ['#EC4899', '#DB2777', '#F472B6'],
    emerald: ['#10B981', '#059669', '#34D399'],
    cyan: ['#06B6D4', '#0891B2', '#22D3EE'],
    amber: ['#F59E0B', '#D97706', '#FBBF24'],
  };

  /* ------------------------------------------------- local preferences */

  const store = {
    get(key, fallback) { try { return localStorage.getItem('kiut.' + key) || fallback; } catch (_) { return fallback; } },
    set(key, value) { try { localStorage.setItem('kiut.' + key, value); } catch (_) { /* private mode */ } },
  };

  function rgb(hex) {
    const n = parseInt(hex.slice(1), 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255].join(', ');
  }

  function applyAccent(name) {
    const palette = ACCENTS[name];
    if (!palette || name === DEFAULT_ACCENT) {
      ['--primary', '--primary-rgb', '--primary-2', '--primary-2-rgb', '--accent', '--accent-rgb'].forEach((v) => root.style.removeProperty(v));
      return;
    }
    const [p, p2, a] = palette;
    root.style.setProperty('--primary', p);
    root.style.setProperty('--primary-rgb', rgb(p));
    root.style.setProperty('--primary-2', p2);
    root.style.setProperty('--primary-2-rgb', rgb(p2));
    root.style.setProperty('--accent', a);
    root.style.setProperty('--accent-rgb', rgb(a));
  }

  function applyLocal() {
    root.dataset.haptics = store.get('haptics', 'on');
    root.classList.toggle('reduce-motion', store.get('motion', 'full') === 'reduced');
    applyAccent(store.get('accent', DEFAULT_ACCENT));
  }

  // The accent is a Premium perk: re-check whenever the profile is known.
  function enforceAccent() {
    const u = K.state.user;
    if (u && !u.premium) applyAccent(DEFAULT_ACCENT);
    else applyAccent(store.get('accent', DEFAULT_ACCENT));
  }

  applyLocal(); // early, to avoid a flash of the default colour

  /* --------------------------------------------------------- helpers */

  function group(titleKey, cls) {
    const wrap = el('div', 'set-group' + (cls ? ' ' + cls : ''));
    if (titleKey) {
      const t = el('div', 'section-title');
      t.appendChild(el('span', null, S(titleKey)));
      wrap.appendChild(t);
    }
    const list = el('div', 'list');
    wrap.appendChild(list);
    wrap.list = list;
    return wrap;
  }

  function row(iconName, labelKey, onClick, opts) {
    opts = opts || {};
    const b = el('button', 'list__item' + (opts.danger ? ' list__item--danger' : ''));
    b.type = 'button';
    const ic = el('span', 'list__icon' + (opts.iconCls ? ' ' + opts.iconCls : ''));
    ic.appendChild(icon(iconName));
    b.append(ic, el('span', 'list__label', S(labelKey)));
    if (opts.value != null) b.appendChild(el('span', 'list__value', opts.value));
    const chev = icon('chevron');
    chev.setAttribute('class', 'list__chev');
    b.appendChild(chev);
    b.addEventListener('click', onClick);
    return b;
  }

  function lockBadge() {
    const s = el('span', 'lock-badge');
    s.appendChild(icon('crown'));
    s.appendChild(el('span', null, 'Premium'));
    return s;
  }

  function askPremium() {
    haptic('warning');
    toast(S('app_err_premium_required'));
    K.me.openPremium();
  }

  /* ------------------------------------------------------------ page */

  function openSettings() {
    K.openPage(S('app_settings'), async (body, page) => {
      page.el.classList.add('page--settings');
      body.appendChild(ui.skeleton(3));
      let data;
      try { data = await api('/api/me/settings'); } catch (err) { body.textContent = ''; ui.showError(err); return; }
      body.textContent = '';
      const premium = !!data.premium;
      const u = K.state.user || {};

      // Account card
      const head = el('div', 'set-hero');
      const av = el('div', 'avatar avatar--lg');
      av.appendChild(icon('mask'));
      const meta = el('div', 'set-hero__meta');
      meta.appendChild(el('b', null, $('profile-id').textContent));
      meta.appendChild(el('small', null, premium
        ? (u.premium_until ? S('app_premium_until', { date: K.fmtShortDate(u.premium_until) }) : S('app_premium_active'))
        : S('app_settings_free')));
      head.append(av, meta);
      if (premium) head.appendChild(lockBadge());
      else head.appendChild(ui.button(S('app_get_premium'), 'btn--primary btn--sm', () => K.me.openPremium(), 'crown'));
      body.appendChild(head);

      // Premium privacy
      const priv = group('app_set_premium_privacy', 'set-group--premium');
      [['hide_read', 'app_set_hide_read', 'app_set_hide_read_sub'],
        ['hide_typing', 'app_set_hide_typing', 'app_set_hide_typing_sub'],
        ['same_language', 'app_set_same_language', 'app_set_same_language_sub'],
        ['show_premium_badge', 'app_set_badge', 'app_set_badge_sub']].forEach(([key, label, sub]) => {
        const r = ui.toggleRow(S(label), S(sub), premium && data[key], async (value, sw) => {
          if (!premium) { sw.checked = false; askPremium(); return; }
          try { Object.assign(data, await api('/api/me/settings', { [key]: value })); }
          catch (err) { sw.checked = !value; ui.showError(err); }
        });
        if (!premium) { r.classList.add('is-locked'); r.querySelector('.toggle-row__text b').appendChild(lockBadge()); }
        priv.list.appendChild(r);
      });
      body.appendChild(priv);

      // v10: design. "Minimal" (light on the phone) for everyone, the others with Premium.
      const look = group('app_set_appearance');
      // v22: light / dark / follow Telegram (for everyone; the Premium designs stay dark).
      const modeRow = el('div', 'design-row mode-row');
      const modeLabel = el('div', 'toggle-row__text');
      modeLabel.appendChild(el('b', null, S('app_set_theme')));
      modeLabel.appendChild(el('small', null, S(data.design && data.design !== 'minimal' ? 'app_set_theme_dark_only' : 'app_set_theme_sub')));
      modeRow.append(modeLabel, ui.segmented([['auto', S('app_theme_auto')], ['light', S('app_theme_light')], ['dark', S('app_theme_dark')]],
        K.getMode(), (m) => { haptic('select'); K.setMode(m); }));
      look.list.appendChild(modeRow);
      const designRow = el('div', 'design-row');
      const designLabel = el('div', 'toggle-row__text');
      designLabel.appendChild(el('b', null, S('app_set_design')));
      designLabel.appendChild(el('small', null, S(data.design_locked ? 'app_set_design_locked' : 'app_set_design_sub')));
      if (!premium) designLabel.querySelector('b').appendChild(lockBadge());
      const designs = el('div', 'designs');
      (data.designs || ['minimal', 'glass', 'amoled']).forEach((name) => {
        const closed = name !== 'minimal' && (!premium || data.design_locked);
        const opt = el('button', 'design-opt' + (name === data.design ? ' is-active' : '') + (closed ? ' is-locked' : ''));
        opt.type = 'button';
        const art = el('span', 'design-opt__art design-opt__art--' + name);
        art.append(el('i'), el('i'), el('i'));
        opt.append(art, el('span', null, S('app_design_' + name)));
        if (closed) {
          const lock = el('span', 'design-opt__lock');
          lock.appendChild(icon('lock'));
          opt.appendChild(lock);
        }
        opt.addEventListener('click', async () => {
          if (name === data.design) return;
          if (name !== 'minimal' && data.design_locked) { haptic('error'); toast(S('app_err_design_locked'), 'error'); return; }
          if (name !== 'minimal' && !premium) { askPremium(); return; }
          haptic('select');
          try {
            Object.assign(data, await api('/api/me/design', { design: name }));
            K.applyDesign(data);
            designs.querySelectorAll('.design-opt').forEach((x) => x.classList.toggle('is-active', x === opt));
          } catch (err) { ui.showError(err); }
        });
        designs.appendChild(opt);
      });
      designRow.append(designLabel, designs);
      if (!premium) designRow.appendChild(el('p', 'design-note', S('app_set_design_premium')));
      look.list.appendChild(designRow);

      // Accent colour
      const accentRow = el('div', 'accent-row');
      const label = el('div', 'toggle-row__text');
      label.appendChild(el('b', null, S('app_set_accent')));
      label.appendChild(el('small', null, S('app_set_accent_sub')));
      if (!premium) label.querySelector('b').appendChild(lockBadge());
      const swatches = el('div', 'swatches');
      const current = premium ? store.get('accent', DEFAULT_ACCENT) : DEFAULT_ACCENT;
      Object.entries(ACCENTS).forEach(([name, [p, , a]]) => {
        const sw = el('button', 'swatch' + (name === current ? ' is-active' : ''));
        sw.type = 'button';
        sw.style.background = 'linear-gradient(135deg, ' + p + ', ' + a + ')';
        sw.setAttribute('aria-label', name);
        sw.appendChild(icon('check'));
        sw.addEventListener('click', () => {
          if (!premium && name !== DEFAULT_ACCENT) { askPremium(); return; }
          haptic('select');
          store.set('accent', name);
          applyAccent(name);
          swatches.querySelectorAll('.swatch').forEach((x) => x.classList.toggle('is-active', x === sw));
        });
        swatches.appendChild(sw);
      });
      accentRow.append(label, swatches);
      look.list.appendChild(accentRow);
      look.list.appendChild(ui.toggleRow(S('app_set_haptics'), S('app_set_haptics_sub'), store.get('haptics', 'on') === 'on', (v) => {
        store.set('haptics', v ? 'on' : 'off');
        root.dataset.haptics = v ? 'on' : 'off';
        haptic('light');
      }));
      look.list.appendChild(ui.toggleRow(S('app_set_motion'), S('app_set_motion_sub'), store.get('motion', 'full') === 'reduced', (v) => {
        store.set('motion', v ? 'reduced' : 'full');
        root.classList.toggle('reduce-motion', v);
      }));
      body.appendChild(look);

      // Notifications
      const notif = group('app_notifications');
      [['notify_comments', 'app_notify_comments', 'app_notify_comments_sub'],
        ['notify_matches', 'app_notify_matches', 'app_notify_matches_sub'],
        ['notify_system', 'app_notify_system', 'app_notify_system_sub']].forEach(([key, lbl, sub]) => {
        notif.list.appendChild(ui.toggleRow(S(lbl), S(sub), data[key], async (value, sw) => {
          try { await api('/api/me/settings', { [key]: value }); }
          catch (err) { sw.checked = !value; ui.showError(err); }
        }));
      });
      body.appendChild(notif);

      // Privacy & safety
      const safety = group('app_set_safety');
      safety.list.appendChild(row('block', 'app_set_blocked', openBlocked));
      safety.list.appendChild(row('book', 'app_rules', () => K.richSheet('app_rules', 'rules')));
      safety.list.appendChild(row('shield', 'app_privacy', () => K.richSheet('app_privacy', 'privacy')));
      safety.list.appendChild(row('send', 'app_support', () => K.support && K.support.open()));
      safety.list.appendChild(row('info', 'app_about', () => K.about && K.about.open(), { value: 'v' + ((K.state.config && K.state.config.version) || '7.0') }));
      body.appendChild(safety);

      // General
      const general = group('app_set_general');
      general.list.appendChild(row('globe', 'app_language', () => K.languageSheet(), { value: $('current-lang').textContent }));
      general.list.appendChild(row('copy', 'app_set_copy_id', () => ui.copyText($('profile-id').textContent), { value: $('profile-id').textContent }));
      general.list.appendChild(row('trash', 'app_delete_data', () => K.deleteSheet(), { danger: true }));
      body.appendChild(general);

      const ver = el('button', 'footer-note footer-note--btn', 'KIUT Anonymous · v' + ((K.state.config && K.state.config.version) || VERSION.slice(1)));
      ver.type = 'button';
      ver.addEventListener('click', () => K.about && K.about.open());
      body.appendChild(ver);
    });
  }

  /* --------------------------------------------------- blocked people */

  function openBlocked() {
    K.openPage(S('app_set_blocked'), async (body) => {
      body.appendChild(el('p', 'muted page-sub', S('app_set_blocked_sub')));
      const box = el('div', 'list');
      body.appendChild(box);
      const paint = (items) => {
        box.textContent = '';
        if (!items.length) { box.replaceWith(ui.empty('block', S('app_set_blocked_empty'))); return; }
        items.forEach((b, i) => {
          const r = el('div', 'list__item list__item--static');
          const ic = el('span', 'list__icon');
          ic.appendChild(icon('mask'));
          const txt = el('span', 'list__label');
          txt.appendChild(el('b', null, S('app_set_blocked_item', { n: items.length - i })));
          txt.appendChild(el('small', 'muted', K.fmtShortDate(b.created)));
          const un = ui.button(S('app_set_unblock'), 'btn--soft btn--sm', () => {
            K.confirmSheet(S('app_set_unblock'), S('app_set_unblock_confirm'), S('app_set_unblock'), false, () => ui.busy(un, async () => {
              await api('/api/me/blocked/' + b.id + '/remove', {});
              haptic('success');
              toast(S('app_set_unblocked'), 'success');
              paint(items.filter((x) => x.id !== b.id));
            }));
          });
          r.append(ic, txt, un);
          box.appendChild(r);
        });
      };
      try { paint((await api('/api/me/blocked')).items); } catch (err) { ui.showError(err); }
    });
  }

  K.hooks.profile.push(enforceAccent);
  K.settings = { open: openSettings, openBlocked, applyAccent };
  document.addEventListener('DOMContentLoaded', () => {
    $('open-settings').addEventListener('click', openSettings);
  });
})();
