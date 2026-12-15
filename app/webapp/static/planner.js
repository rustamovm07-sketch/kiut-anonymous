/* KIUT Anonymous v22 — student planner (Campus tab): today, weekly timetable, deadlines & exams,
 * GPA calculator, official KIUT links. The timetable and the deadlines are private (the server
 * checks the owner); the bot reminds before classes and deadlines. The GPA calculator runs on the
 * phone only. */
(() => {
  'use strict';

  const K = window.KIUT;
  const { S, el, icon, haptic, toast, api, ui } = K;
  const planner = { data: null };
  const GPA_KEY = 'kiut.gpa';

  /* ------------------------------------------------------------ helpers */

  const pad = (n) => String(n).padStart(2, '0');
  const dayShort = (d) => S('app_day_short_' + d);
  const dayLong = (d) => S('app_day_' + d);
  const todayIdx = () => (new Date().getDay() + 6) % 7; // Monday = 0

  function localInput(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + 'T' + pad(d.getHours()) + ':' + pad(d.getMinutes());
  }

  function dueText(iso) {
    const d = new Date(iso);
    const left = d.getTime() - Date.now();
    const at = pad(d.getDate()) + '.' + pad(d.getMonth() + 1) + ' · ' + pad(d.getHours()) + ':' + pad(d.getMinutes());
    if (left < 0) return { text: at + ' · ' + S('app_pl_overdue'), cls: 'bad' };
    const hours = left / 3600000;
    if (hours < 24) return { text: at + ' · ' + S('app_pl_left_hours', { n: Math.max(1, Math.round(hours)) }), cls: 'warn' };
    const days = Math.ceil(hours / 24);
    return { text: at + ' · ' + S('app_pl_left_days', { n: days }), cls: days <= 3 ? 'warn' : 'ok' };
  }

  function sectionTitle(text, action) {
    const t = el('div', 'section-title section-title--row');
    t.appendChild(el('span', null, text));
    if (action) t.appendChild(action);
    return t;
  }

  function iconButton(name, label, onClick) {
    const b = el('button', 'icon-btn icon-btn--soft');
    b.type = 'button';
    b.setAttribute('aria-label', label);
    b.appendChild(icon(name));
    b.addEventListener('click', () => { haptic('light'); onClick(); });
    return b;
  }
  const addButton = (label, onClick) => iconButton('plus', label, onClick);

  // Several-choice chips (ui.chips picks one): the days of a new class.
  function multiChips(options, selected, onChange) {
    const box = el('div', 'chips pl-multi');
    const paint = () => box.querySelectorAll('button').forEach((b) => b.classList.toggle('is-active', selected.has(b.dataset.v)));
    options.forEach(([value, label]) => {
      const b = el('button', 'chip', label);
      b.type = 'button';
      b.dataset.v = value;
      b.addEventListener('click', () => {
        haptic('select');
        if (selected.has(value)) { if (selected.size > 1) selected.delete(value); } else selected.add(value);
        paint();
        if (onChange) onChange(selected);
      });
      box.appendChild(b);
    });
    paint();
    return box;
  }

  const minutesOf = (hhmm) => (/^\d{1,2}:\d{2}$/.test(hhmm || '') ? parseInt(hhmm, 10) * 60 + parseInt(hhmm.slice(-2), 10) : null);
  const hhmmOf = (m) => pad(Math.floor(m / 60) % 24) + ':' + pad(m % 60);
  const PAIR_MINUTES = 80; // a usual university "pair"; the student can change the end time

  function dueAt(daysAhead, hour, minute) {
    const d = new Date();
    d.setDate(d.getDate() + daysAhead);
    d.setHours(hour, minute, 0, 0);
    return localInput(d.toISOString());
  }

  function shareLink(code) {
    const bot = K.state.config && K.state.config.bot_username;
    return bot ? 'https://t.me/' + bot.replace(/^@/, '') + '?start=tt_' + code : '';
  }

  async function refresh() {
    planner.data = await api('/api/planner');
    if (K.campus && K.campus.load) K.campus.load(true);
    return planner.data;
  }

  async function ensure() {
    if (!planner.data) await refresh();
    return planner.data;
  }

  /* ----------------------------------------------------- "today" card */

  function classRow(c, compact) {
    const row = el('div', 'pl-class pl-class--' + (c.state || 'later') + ' pl-kind--' + c.kind);
    const time = el('div', 'pl-class__time');
    time.append(el('b', null, c.starts), el('small', null, c.ends));
    const main = el('div', 'pl-class__main');
    main.appendChild(el('b', null, c.subject));
    const meta = [S('app_pl_kind_' + c.kind)];
    if (c.room) meta.push(c.room);
    if (!compact && c.teacher) meta.push(c.teacher);
    if (c.parity && c.parity !== 'all') meta.push(S('app_pl_parity_' + c.parity));
    main.appendChild(el('small', null, meta.join(' · ')));
    row.append(time, main);
    if (c.state === 'now' || c.state === 'next') row.appendChild(el('span', 'pl-badge pl-badge--' + c.state, S('app_pl_state_' + c.state)));
    return row;
  }

  function taskRow(t, onToggle) {
    const row = el('div', 'pl-task' + (t.done ? ' is-done' : ''));
    const box = el('button', 'pl-check' + (t.done ? ' is-on' : ''));
    box.type = 'button';
    box.setAttribute('aria-label', S('app_pl_mark_done'));
    box.appendChild(icon('check'));
    if (onToggle) box.addEventListener('click', (e) => { e.stopPropagation(); onToggle(t); });
    else box.disabled = true;
    const main = el('div', 'pl-task__main');
    main.appendChild(el('b', null, t.title));
    const due = dueText(t.due_at);
    const meta = el('small', null);
    meta.appendChild(el('span', 'pl-kindtag pl-kindtag--' + t.kind, S('app_pl_task_' + t.kind)));
    if (t.subject) meta.appendChild(document.createTextNode(' ' + t.subject + ' · '));
    else meta.appendChild(document.createTextNode(' '));
    meta.appendChild(el('span', t.done ? '' : 'pl-due pl-due--' + due.cls, due.text));
    main.appendChild(meta);
    if (t.note) main.appendChild(el('p', 'pl-task__note', t.note.length > 90 ? t.note.slice(0, 89) + '…' : t.note));
    row.append(box, main);
    return row;
  }

  // "Tomorrow · 08:30 Math (+2)" when today's classes are over or there are none today.
  function upcomingLine(up) {
    const line = el('div', 'pl-next');
    line.appendChild(icon('calendar'));
    const day = up.in_days === 1 ? S('app_pl_tomorrow') : dayLong(up.weekday);
    const txt = el('span', null);
    txt.append(el('b', null, day + ' · ' + up.first.starts), document.createTextNode(' ' + up.first.subject));
    line.appendChild(txt);
    if (up.count > 1) line.appendChild(el('small', null, S('app_pl_classes_n', { n: up.count })));
    return line;
  }

  // Shown at the top of the Campus tab (data from /api/campus -> today).
  function todayCard(today) {
    const card = el('button', 'pl-card pl-today');
    card.type = 'button';
    const head = el('div', 'pl-today__head');
    const date = new Date();
    const title = el('div', 'pl-today__title');
    title.append(el('small', null, S('app_pl_today')), el('b', null, dayLong(todayIdx()) + ', ' + date.getDate() + ' ' + S('app_month_' + date.getMonth())));
    head.appendChild(title);
    head.appendChild(el('span', 'pl-week', S('app_pl_week_' + (today && today.parity ? today.parity : 'odd'))));
    card.appendChild(head);
    const classes = (today && today.classes) || [];
    const tasks = (today && today.tasks) || [];
    if (classes.length) {
      const list = el('div', 'pl-today__list');
      classes.filter((c) => c.state !== 'done').slice(0, 4).forEach((c) => list.appendChild(classRow(c, true)));
      if (!list.children.length) list.appendChild(el('p', 'pl-today__empty', S('app_pl_today_finished')));
      card.appendChild(list);
    } else {
      card.appendChild(el('p', 'pl-today__empty', S(today && !today.has_classes ? 'app_pl_today_setup' : 'app_pl_today_free')));
    }
    if (today && today.upcoming) card.appendChild(upcomingLine(today.upcoming));
    if (tasks.length) {
      const t = tasks[0];
      const due = dueText(t.due_at);
      const line = el('div', 'pl-today__task');
      line.appendChild(icon('bell'));
      line.appendChild(el('span', null, t.title));
      line.appendChild(el('small', 'pl-due pl-due--' + due.cls, due.text));
      card.appendChild(line);
    }
    if (today && today.exam && (!tasks.length || tasks[0].id !== today.exam.id)) {
      const ex = today.exam;
      const line = el('div', 'pl-today__task');
      line.appendChild(icon('chart'));
      line.appendChild(el('span', null, ex.title));
      line.appendChild(el('small', 'pl-due pl-due--' + (ex.in_days <= 3 ? 'warn' : 'ok'),
        ex.in_days <= 0 ? S('app_pl_today') : S('app_exam_in', { n: ex.in_days })));
      card.appendChild(line);
    }
    card.addEventListener('click', () => { haptic('light'); open(); });
    return card;
  }

  /* ------------------------------------------------------- planner hub */

  function open() {
    K.openPage('🗓 ' + S('app_pl_title'), async (body) => {
      body.appendChild(ui.skeleton(2));
      let d;
      try { d = await ensure(); } catch (err) { body.textContent = ''; ui.showError(err); return; }
      body.textContent = '';
      body.appendChild(el('p', 'fine cp-note', S('app_pl_private_note')));
      body.appendChild(sectionTitle(S('app_pl_today')));
      const todayBox = el('div', 'pl-card pl-list');
      const classes = d.today.classes;
      classes.forEach((c) => {
        const row = classRow(c, false);
        // v23: a started class can be marked right here (was there / missed / with a reason)
        if (c.state === 'now' || c.state === 'done') {
          const place = () => {
            const btns = markButtons(c.mark || null, async (status) => {
              try {
                await markClass(c.id, d.today.date, status);
                c.mark = status;
                if (status) toast(S('app_att_saved_' + status), 'success');
                btns.replaceWith(place());
              } catch (err) { ui.showError(err); }
            });
            return btns;
          };
          row.classList.add('pl-class--markable');
          row.appendChild(place());
        }
        todayBox.appendChild(row);
      });
      if (!classes.length) todayBox.appendChild(el('p', 'pl-today__empty', S(d.classes.length ? 'app_pl_today_free' : 'app_pl_today_setup')));
      if (d.today.upcoming) todayBox.appendChild(upcomingLine(d.today.upcoming));
      if (!d.classes.length) {
        // first visit: two quick ways to fill the timetable
        const start = el('div', 'pl-start');
        start.append(ui.button(S('app_pl_add_class'), 'btn--primary btn--sm', () => classForm({}, null), 'plus'),
          ui.button(S('app_pl_import'), 'btn--soft btn--sm', () => importByCode(), 'download'));
        todayBox.appendChild(start);
      }
      body.appendChild(todayBox);
      if (d.today.exam) body.appendChild(examCard(d.today.exam));

      const att = d.attendance || {};
      const tools = el('div', 'pl-tools');
      [['calendar', 'app_pl_timetable', 'app_pl_timetable_sub', openTimetable, d.classes.length],
        ['bell', 'app_pl_tasks', 'app_pl_tasks_sub', openTasks, d.tasks.filter((t) => !t.done).length],
        ['check', 'app_att_title', att.warn ? 'app_att_tile_warn' : 'app_att_tile_sub', openAttendance, att.pending || null],
        ['chart', 'app_pl_gpa', 'app_pl_gpa_sub', openGpa, null],
        ['link', 'app_pl_links', 'app_pl_links_sub', openLinks, null]].forEach(([ic, title, sub, fn, n]) => {
        const b = el('button', 'pl-tool');
        b.type = 'button';
        const i = el('span', 'pl-tool__icon');
        i.appendChild(icon(ic));
        const txt = el('span', 'pl-tool__text');
        txt.append(el('b', null, S(title)), el('small', null, S(sub)));
        b.append(i, txt);
        if (n) b.appendChild(el('span', 'pl-count', String(n)));
        b.addEventListener('click', () => { haptic('light'); fn(); });
        tools.appendChild(b);
      });
      body.appendChild(tools);
      body.appendChild(reminderSettings(d.prefs));
    });
  }

  function reminderSettings(prefs) {
    const box = el('div', 'pl-card pl-remind');
    box.appendChild(el('b', null, S('app_pl_remind_title')));
    box.appendChild(el('small', 'muted', S('app_pl_remind_sub')));
    const choices = (prefs.choices || [0, 10, 15, 30, 60]).map((m) => [String(m), m ? S('app_pl_min', { n: m }) : S('app_pl_off')]);
    box.appendChild(ui.segmented(choices, String(prefs.class_reminder), async (v) => {
      try { await api('/api/planner/prefs', { class_reminder: parseInt(v, 10) }); prefs.class_reminder = parseInt(v, 10); toast(S('app_saved'), 'success'); }
      catch (err) { ui.showError(err); }
    }, 'pl-seg'));
    box.appendChild(ui.toggleRow(S('app_pl_remind_tasks'), S('app_pl_remind_tasks_sub'), prefs.task_reminders, async (on, sw) => {
      try { await api('/api/planner/prefs', { task_reminders: on }); prefs.task_reminders = on; }
      catch (err) { sw.checked = !on; ui.showError(err); }
    }));
    box.appendChild(ui.toggleRow(S('app_pl_morning'), S('app_pl_morning_sub'), prefs.morning_digest, async (on, sw) => {
      try { await api('/api/planner/prefs', { morning_digest: on }); prefs.morning_digest = on; }
      catch (err) { sw.checked = !on; ui.showError(err); }
    }));
    return box;
  }

  // The university counts study weeks from the semester start: the student says which week it is.
  function weekSetting(onChange) {
    const box = el('div', 'pl-card pl-remind');
    box.appendChild(el('b', null, S('app_pl_week_title')));
    box.appendChild(el('small', 'muted', S('app_pl_week_sub')));
    box.appendChild(ui.segmented([['odd', S('app_pl_week_odd')], ['even', S('app_pl_week_even')]], planner.data.today.parity, async (v) => {
      try {
        await api('/api/planner/prefs', { this_week: v });
        await refresh();
        toast(S('app_saved'), 'success');
        if (onChange) onChange();
      } catch (err) { ui.showError(err); }
    }, 'pl-seg'));
    return box;
  }

  /* ------------------------------------------------- share with classmates */

  function openShare() {
    K.openPage('🤝 ' + S('app_pl_share'), async (body) => {
      body.appendChild(el('p', 'fine cp-note', S('app_pl_share_sub')));
      const box = el('div', 'pl-card pl-share');
      body.appendChild(box);
      async function paint(renew) {
        box.textContent = '';
        box.appendChild(ui.skeleton(1));
        let code;
        try { code = (await api('/api/planner/share', { renew: !!renew })).code; }
        catch (err) { box.textContent = ''; ui.showError(err); return; }
        box.textContent = '';
        const link = shareLink(code);
        box.appendChild(el('small', 'muted', S('app_pl_share_code')));
        box.appendChild(el('b', 'pl-share__code', code.slice(0, 4) + '-' + code.slice(4)));
        if (link) {
          box.appendChild(ui.button(S('app_share_telegram'), 'btn--primary btn--block', () => {
            ui.openLink('https://t.me/share/url?url=' + encodeURIComponent(link) + '&text=' + encodeURIComponent(S('app_pl_share_text')));
          }, 'share'));
          box.appendChild(ui.button(S('app_copy'), 'btn--ghost btn--block', () => ui.copyText(link), 'copy'));
        } else {
          box.appendChild(ui.button(S('app_copy'), 'btn--ghost btn--block', () => ui.copyText(code), 'copy'));
        }
        const actions = el('div', 'pl-row2');
        actions.append(
          ui.button(S('app_pl_share_renew'), 'btn--soft btn--sm', () => paint(true), 'refresh'),
          ui.button(S('app_pl_share_stop'), 'btn--soft btn--sm', async () => {
            try { await api('/api/planner/share', { stop: true }); toast(S('app_pl_share_stopped'), 'success'); K.closePage(); }
            catch (err) { ui.showError(err); }
          }, 'close'));
        box.appendChild(actions);
      }
      paint(false);
      body.appendChild(el('p', 'fine cp-note', S('app_pl_share_note')));
    });
  }

  function importByCode(prefill) {
    K.openPage('📥 ' + S('app_pl_import'), (body) => {
      body.appendChild(el('p', 'fine cp-note', S('app_pl_import_sub')));
      const code = ui.textInput(prefill || '', 9, 'ABCD-2345');
      code.style.textTransform = 'uppercase';
      body.appendChild(ui.field(S('app_pl_share_code'), code));
      const preview = el('div', 'pl-card pl-list');
      preview.hidden = true;
      const look = ui.button(S('app_pl_import_look'), 'btn--primary btn--block', () => ui.busy(look, async () => {
        const clean = code.value.replace(/[\s-]/g, '').toUpperCase();
        const d = await api('/api/planner/shared/' + encodeURIComponent(clean));
        showPreview(d);
      }), 'search');
      body.append(look, preview);

      function showPreview(d) {
        look.hidden = true;
        preview.hidden = false;
        preview.textContent = '';
        preview.appendChild(el('div', 'pl-list__head', S('app_pl_import_found', { n: d.classes.length })));
        for (let i = 0; i < 7; i += 1) {
          const items = d.classes.filter((c) => c.weekday === i);
          if (!items.length) continue;
          preview.appendChild(el('div', 'pl-subhead', dayLong(i)));
          items.forEach((c) => preview.appendChild(classRow(c, true)));
        }
        const mine = planner.data ? planner.data.classes.length : 0;
        const run = async (replace, btn) => ui.busy(btn, async () => {
          const r = await api('/api/planner/shared/' + d.code + '/import', { replace });
          await refresh();
          haptic('success');
          toast(S('app_pl_import_done', { n: r.added }), 'success');
          K.closePage();
          openTimetable();
        });
        const add = ui.button(mine ? S('app_pl_import_replace') : S('app_pl_import_go'), 'btn--primary btn--block', () => {
          if (!mine) { run(false, add); return; }
          K.confirmSheet(S('app_pl_import_replace'), S('app_pl_import_replace_sub', { n: mine }), S('app_pl_import_replace'), true, () => run(true, add));
        }, 'download');
        preview.appendChild(add);
        if (mine) {
          const append = ui.button(S('app_pl_import_append'), 'btn--soft btn--block', () => run(false, append), 'plus');
          preview.appendChild(append);
        }
      }
      if (prefill) look.click();
    });
  }

  async function openImport(code) {
    try { await ensure(); } catch (_) { /* the import page shows errors itself */ }
    importByCode(code);
  }

  /* --------------------------------------------------------- timetable */

  function openTimetable() {
    let day = todayIdx();
    K.openPage('📚 ' + S('app_pl_timetable'), async (body, page) => {
      page.actions.appendChild(iconButton('share', S('app_pl_share'), () => {
        if (!planner.data || !planner.data.classes.length) { toast(S('app_err_share_empty'), 'error'); return; }
        openShare();
      }));
      page.actions.appendChild(addButton(S('app_pl_add_class'), () => classForm({ weekday: day }, paint)));
      const days = el('div', 'pl-days');
      const list = el('div', 'pl-card pl-list');
      const foot = el('div', 'pl-foot');
      body.append(days, list, foot);
      list.appendChild(ui.skeleton(2));
      try { await ensure(); } catch (err) { ui.showError(err); return; }

      function paintDays() {
        days.textContent = '';
        for (let i = 0; i < 7; i += 1) {
          const n = planner.data.classes.filter((c) => c.weekday === i).length;
          const b = el('button', 'pl-day' + (i === day ? ' is-active' : '') + (i === todayIdx() ? ' is-today' : ''));
          b.type = 'button';
          b.append(el('b', null, dayShort(i)), el('small', null, n ? String(n) : '·'));
          b.addEventListener('click', () => { haptic('select'); day = i; paint(); });
          days.appendChild(b);
        }
      }

      function paint() {
        paintDays();
        list.textContent = '';
        const items = planner.data.classes.filter((c) => c.weekday === day);
        list.appendChild(el('div', 'pl-list__head', dayLong(day)));
        if (!items.length) {
          list.appendChild(ui.empty('calendar', S('app_pl_no_classes'), S('app_pl_no_classes_sub'),
            ui.button(S('app_pl_add_class'), 'btn--primary btn--sm', () => classForm({ weekday: day }, paint), 'plus')));
        }
        // a free gap of 40+ minutes between two classes ("window")
        const sorted = items.slice().sort((a, b) => (a.starts < b.starts ? -1 : 1));
        sorted.forEach((c, idx) => {
          const prev = sorted[idx - 1];
          if (prev) {
            const gap = minutesOf(c.starts) - minutesOf(prev.ends);
            if (gap >= 40) list.appendChild(el('div', 'pl-gap', S('app_pl_gap', { time: gap >= 60 ? Math.floor(gap / 60) + ':' + pad(gap % 60) : S('app_pl_min', { n: gap }) })));
          }
          const row = classRow(c, false);
          row.classList.add('is-tappable');
          row.addEventListener('click', () => classForm(c, paint));
          list.appendChild(row);
        });
        foot.textContent = '';
        if (planner.data.classes.some((c) => c.parity !== 'all')) foot.appendChild(weekSetting(paint));
        else foot.appendChild(el('p', 'fine cp-note', S('app_pl_week_now', { week: S('app_pl_week_' + planner.data.today.parity) })));
        foot.appendChild(ui.button(S('app_pl_import'), 'btn--soft btn--block', () => importByCode(), 'download'));
        foot.appendChild(ui.button(S('app_pl_official_cabinet'), 'btn--ghost btn--block', () => openCabinet(), 'globe'));
      }
      paint();
    });
  }

  function classForm(initial, onSaved) {
    const v = Object.assign({ kind: 'lecture', parity: 'all', weekday: todayIdx(), starts: '', ends: '' }, initial || {});
    const editing = !!v.id;
    K.openPage(editing ? S('app_pl_edit_class') : S('app_pl_add_class'), (body, page) => {
      const subject = ui.textInput(v.subject || '', 80, S('app_pl_subject_ph'));
      body.appendChild(ui.field(S('app_pl_subject'), subject));
      const days = new Set([String(v.weekday)]);
      const dayOptions = [0, 1, 2, 3, 4, 5, 6].map((i) => [String(i), dayShort(i)]);
      if (editing) {
        body.appendChild(sectionTitle(S('app_pl_day')));
        body.appendChild(ui.chips(dayOptions, String(v.weekday), (x) => { v.weekday = parseInt(x, 10); }));
      } else {
        // a new class can repeat on several days at once (e.g. Monday and Thursday)
        body.appendChild(sectionTitle(S('app_pl_days')));
        body.appendChild(multiChips(dayOptions, days));
      }
      const times = el('div', 'pl-row2');
      const starts = ui.textInput(v.starts, 5, '08:30', 'time');
      const ends = ui.textInput(v.ends, 5, '09:50', 'time');
      let endsTouched = !!v.ends;
      ends.addEventListener('input', () => { endsTouched = true; });
      starts.addEventListener('change', () => {
        const m = minutesOf(starts.value);
        if (m != null && !endsTouched) ends.value = hhmmOf(Math.min(m + PAIR_MINUTES, 23 * 60 + 59));
      });
      times.append(ui.field(S('app_pl_starts'), starts), ui.field(S('app_pl_ends'), ends));
      body.appendChild(times);
      // subjects already in the timetable: one tap fills the name
      const known = Array.from(new Set((planner.data ? planner.data.classes : []).map((c) => c.subject))).slice(0, 8);
      if (!editing && known.length) {
        const sug = el('div', 'chips pl-suggest');
        known.forEach((name) => {
          const b = el('button', 'chip', name);
          b.type = 'button';
          b.addEventListener('click', () => {
            haptic('select');
            subject.value = name;
            const same = planner.data.classes.find((c) => c.subject === name);
            if (same) {
              if (!room.value) room.value = same.room || '';
              if (!teacher.value) teacher.value = same.teacher || '';
            }
          });
          sug.appendChild(b);
        });
        body.insertBefore(sug, body.children[1]);
      }
      body.appendChild(sectionTitle(S('app_pl_kind')));
      body.appendChild(ui.chips((planner.data.options.class_kinds).map((k) => [k, S('app_pl_kind_' + k)]), v.kind, (x) => { v.kind = x; }));
      const room = ui.textInput(v.room || '', 40, S('app_pl_room_ph'));
      body.appendChild(ui.field(S('app_pl_room'), room));
      const teacher = ui.textInput(v.teacher || '', 80, S('app_pl_teacher_ph'));
      body.appendChild(ui.field(S('app_pl_teacher'), teacher));
      body.appendChild(sectionTitle(S('app_pl_parity')));
      body.appendChild(ui.segmented([['all', S('app_pl_parity_all')], ['odd', S('app_pl_parity_odd')], ['even', S('app_pl_parity_even')]], v.parity, (x) => { v.parity = x; }));
      const save = ui.button(S('app_save'), 'btn--primary btn--block', () => {
        if (subject.value.trim().length < 2) { toast(S('app_err_class_subject'), 'error'); subject.focus(); return; }
        if (!starts.value || !ends.value || ends.value <= starts.value) { toast(S('app_err_class_time'), 'error'); return; }
        ui.busy(save, async () => {
          const payload = { subject: subject.value.trim(), weekday: v.weekday, starts: starts.value, ends: ends.value, kind: v.kind,
            room: room.value.trim(), teacher: teacher.value.trim(), parity: v.parity };
          if (editing) await api('/api/planner/classes/' + v.id, payload);
          else await api('/api/planner/classes/many', Object.assign(payload, { weekdays: Array.from(days).map((x) => parseInt(x, 10)) }));
          await refresh();
          haptic('success');
          toast(S('app_saved'), 'success');
          K.closePage();
          if (onSaved) onSaved();
        });
      }, 'check');
      body.appendChild(save);
      if (editing) {
        page.actions.appendChild(iconButton('trash', S('app_delete'), () => {
          K.confirmSheet(S('app_pl_delete_class'), v.subject, S('app_delete'), true, async () => {
            try { await api('/api/planner/classes/' + v.id + '/delete', {}); await refresh(); K.closePage(); if (onSaved) onSaved(); }
            catch (err) { ui.showError(err); }
          });
        }));
      }
    });
  }

  /* --------------------------------------------------------- v23 attendance */

  const ATT = [['present', 'check', 'app_att_present'], ['absent', 'close', 'app_att_absent'], ['excused', 'info', 'app_att_excused']];

  // Three small buttons: was there / missed / missed with a reason (tap the active one to clear).
  function markButtons(current, onPick) {
    const box = el('div', 'pl-att-btns');
    ATT.forEach(([status, ic, label]) => {
      const b = el('button', 'pl-att-btn pl-att-btn--' + status + (current === status ? ' is-on' : ''));
      b.type = 'button';
      b.setAttribute('aria-label', S(label));
      b.title = S(label);
      b.appendChild(icon(ic));
      b.addEventListener('click', (e) => { e.stopPropagation(); haptic('select'); onPick(current === status ? null : status); });
      box.appendChild(b);
    });
    return box;
  }

  async function markClass(entryId, day, status) {
    await api('/api/planner/attendance', { entry_id: entryId, day, status });
  }

  function attendanceBar(s) {
    const bar = el('div', 'pl-att-bar');
    // the missed share of the subject, coloured by the warning level (green / amber / red)
    const fill = el('span', 'pl-att-bar__fill pl-att-bar__fill--' + s.level);
    fill.style.width = (s.absent ? Math.max(4, s.absent_share) : 0) + '%';
    bar.appendChild(fill);
    return bar;
  }

  function openAttendance() {
    K.openPage('✅ ' + S('app_att_title'), async (body) => {
      body.appendChild(ui.skeleton(3));
      let d;
      async function load() {
        d = await api('/api/planner/attendance');
        paint();
      }
      function paint() {
        body.textContent = '';
        body.appendChild(el('p', 'fine cp-note', S('app_att_note')));
        if (!d.subjects.length) {
          body.appendChild(ui.empty('calendar', S('app_att_empty'), S('app_att_empty_sub'),
            ui.button(S('app_pl_add_class'), 'btn--primary btn--sm', () => classForm({}, load), 'plus')));
          return;
        }
        // totals
        const sum = d.summary;
        const counted = sum.present + sum.absent;
        const totals = el('div', 'pl-card pl-att-sum');
        [[sum.present, 'app_att_present'], [sum.absent, 'app_att_absent'], [sum.excused, 'app_att_excused'],
          [counted ? Math.round(sum.present * 100 / counted) + '%' : '—', 'app_att_rate']].forEach(([n, key]) => {
          const cell = el('div', 'pl-att-sum__cell');
          cell.append(el('b', null, String(n)), el('small', null, S(key)));
          totals.appendChild(cell);
        });
        body.appendChild(totals);

        // classes waiting for a mark
        if (d.pending.length) {
          body.appendChild(sectionTitle(S('app_att_pending') + ' · ' + d.pending_total));
          const list = el('div', 'pl-card pl-list');
          d.pending.forEach((c) => {
            const row = el('div', 'pl-att-row');
            const main = el('div', 'pl-att-row__main');
            main.appendChild(el('b', null, c.subject));
            main.appendChild(el('small', null, (c.today ? S('app_pl_today') : dayShort(c.weekday) + ' ' + c.day.slice(8, 10) + '.' + c.day.slice(5, 7))
              + ' · ' + c.starts + '–' + c.ends + ' · ' + S('app_pl_kind_' + c.kind)));
            row.append(main, markButtons(null, async (status) => {
              if (!status) return;
              try { await markClass(c.entry_id, c.day, status); toast(S('app_att_saved_' + status), 'success'); await load(); planner.data = null; }
              catch (err) { ui.showError(err); }
            }));
            list.appendChild(row);
          });
          body.appendChild(list);
        } else {
          body.appendChild(el('p', 'pl-att-done', S('app_att_all_marked')));
        }

        // per subject
        body.appendChild(sectionTitle(S('app_att_subjects')));
        const subjects = el('div', 'pl-card pl-list');
        d.subjects.forEach((s) => {
          const row = el('div', 'pl-att-subject pl-att-subject--' + s.level);
          const head = el('div', 'pl-att-subject__head');
          head.appendChild(el('b', null, s.subject));
          head.appendChild(el('span', 'pl-att-share pl-att-share--' + s.level,
            s.present + s.absent ? S('app_att_missed_share', { n: s.absent_share }) : S('app_att_no_marks')));
          row.appendChild(head);
          row.appendChild(attendanceBar(s));
          row.appendChild(el('small', 'muted', S('app_att_counts', { present: s.present, absent: s.absent, excused: s.excused })));
          if (s.level !== 'ok') row.appendChild(el('small', 'pl-att-warn', S('app_att_warn_' + s.level, { n: d.limit })));
          subjects.appendChild(row);
        });
        body.appendChild(subjects);

        // warning limit
        const box = el('div', 'pl-card pl-remind');
        box.appendChild(el('b', null, S('app_att_limit')));
        box.appendChild(el('small', 'muted', S('app_att_limit_sub')));
        box.appendChild(ui.segmented(d.limits.map((n) => [String(n), n ? n + '%' : S('app_pl_off')]), String(d.limit), async (v) => {
          try { await api('/api/planner/prefs', { absence_limit: parseInt(v, 10) }); toast(S('app_saved'), 'success'); await load(); }
          catch (err) { ui.showError(err); }
        }, 'pl-seg'));
        body.appendChild(box);
      }
      try { await load(); } catch (err) { body.textContent = ''; ui.showError(err); }
    });
  }

  // v23: "Exam in 5 days" - the nearest exam / midterm / final (from today.exam).
  function examCard(exam) {
    const card = el('div', 'pl-exam' + (exam.in_days <= 3 ? ' is-soon' : ''));
    const n = el('div', 'pl-exam__n');
    n.append(el('b', null, exam.in_days <= 0 ? '!' : String(exam.in_days)), el('small', null, exam.in_days <= 0 ? S('app_pl_today') : S('app_exam_days')));
    const txt = el('div', 'pl-exam__text');
    txt.append(el('small', null, S('app_pl_task_' + exam.kind)), el('b', null, exam.title));
    if (exam.subject) txt.appendChild(el('small', 'muted', exam.subject));
    card.append(n, txt);
    return card;
  }

  /* ---------------------------------------------------------- deadlines */

  function openTasks() {
    let view = 'open';
    K.openPage('⏰ ' + S('app_pl_tasks'), async (body, page) => {
      page.actions.appendChild(addButton(S('app_pl_add_task'), () => taskForm(null, paint)));
      body.appendChild(ui.segmented([['open', S('app_pl_tasks_open')], ['done', S('app_pl_tasks_done')]], view, (x) => { view = x; paint(); }));
      const list = el('div', 'pl-card pl-list');
      body.appendChild(list);
      list.appendChild(ui.skeleton(2));
      try { await ensure(); } catch (err) { ui.showError(err); return; }

      async function toggle(t) {
        haptic(t.done ? 'light' : 'success');
        try { await api('/api/planner/tasks/' + t.id + '/done', { done: !t.done }); await refresh(); paint(); }
        catch (err) { ui.showError(err); }
      }

      function paint() {
        list.textContent = '';
        const items = planner.data.tasks.filter((t) => (view === 'done') === t.done);
        if (!items.length) {
          list.appendChild(view === 'open'
            ? ui.empty('bell', S('app_pl_no_tasks'), S('app_pl_no_tasks_sub'), ui.button(S('app_pl_add_task'), 'btn--primary btn--sm', () => taskForm(null, paint), 'plus'))
            : ui.empty('check', S('app_pl_no_done'), ''));
        }
        const groupOf = (t) => {
          if (view === 'done') return '';
          const left = (new Date(t.due_at).getTime() - Date.now()) / 3600000;
          if (left < 0) return 'overdue';
          if (left < 48) return 'soon';
          if (left < 24 * 7) return 'week';
          return 'later';
        };
        let current = null;
        items.forEach((t) => {
          const g = groupOf(t);
          if (g && g !== current) {
            current = g;
            const n = items.filter((x) => groupOf(x) === g).length;
            list.appendChild(el('div', 'pl-subhead pl-subhead--' + g, S('app_pl_group_' + g) + ' · ' + n));
          }
          const row = taskRow(t, toggle);
          row.classList.add('is-tappable');
          row.addEventListener('click', () => taskForm(t, paint));
          list.appendChild(row);
        });
      }
      paint();
    });
  }

  function taskForm(initial, onSaved) {
    const v = Object.assign({ kind: 'assignment' }, initial || {});
    const editing = !!v.id;
    K.openPage(editing ? S('app_pl_edit_task') : S('app_pl_add_task'), (body, page) => {
      const title = ui.textInput(v.title || '', 120, S('app_pl_task_title_ph'));
      body.appendChild(ui.field(S('app_pl_task_title'), title));
      body.appendChild(sectionTitle(S('app_pl_kind')));
      body.appendChild(ui.chips((planner.data.options.task_kinds).map((k) => [k, S('app_pl_task_' + k)]), v.kind, (x) => { v.kind = x; }));
      const subject = ui.textInput(v.subject || '', 80, S('app_pl_subject_ph'));
      body.appendChild(ui.field(S('app_pl_subject'), subject));
      const subjects = Array.from(new Set((planner.data ? planner.data.classes : []).map((c) => c.subject))).slice(0, 10);
      if (subjects.length) {
        const sug = el('div', 'chips pl-suggest');
        subjects.forEach((name) => {
          const b = el('button', 'chip', name);
          b.type = 'button';
          b.addEventListener('click', () => { haptic('select'); subject.value = name; });
          sug.appendChild(b);
        });
        body.appendChild(sug);
      }
      const due = ui.textInput(localInput(v.due_at), 20, '', 'datetime-local');
      body.appendChild(ui.field(S('app_pl_due'), due, S('app_pl_due_hint')));
      // quick picks: tonight, tomorrow, in 3 days, in a week (23:59 / 09:00)
      const quick = el('div', 'chips pl-suggest');
      [['app_pl_due_tonight', 0, 23, 59], ['app_pl_due_tomorrow', 1, 9, 0], ['app_pl_due_3days', 3, 23, 59], ['app_pl_due_week', 7, 23, 59]]
        .forEach(([key, days, h, m]) => {
          const b = el('button', 'chip', S(key));
          b.type = 'button';
          b.addEventListener('click', () => { haptic('select'); due.value = dueAt(days, h, m); });
          quick.appendChild(b);
        });
      body.appendChild(quick);
      const note = ui.textArea(v.note || '', 1000, S('app_pl_note_ph'), 3);
      body.appendChild(note);
      const save = ui.button(S('app_save'), 'btn--primary btn--block', () => {
        if (title.value.trim().length < 2) { toast(S('app_err_task_title'), 'error'); title.focus(); return; }
        if (!due.value) { toast(S('app_err_task_bad_time'), 'error'); due.focus(); return; }
        ui.busy(save, async () => {
          const payload = { title: title.value.trim(), kind: v.kind, subject: subject.value.trim(), due_at: due.value, note: note.input.value.trim() };
          await api(editing ? '/api/planner/tasks/' + v.id : '/api/planner/tasks', payload);
          await refresh();
          haptic('success');
          toast(S('app_saved'), 'success');
          K.closePage();
          if (onSaved) onSaved();
        });
      }, 'check');
      body.appendChild(save);
      if (editing) {
        page.actions.appendChild(iconButton('trash', S('app_delete'), () => {
          K.confirmSheet(S('app_pl_delete_task'), v.title, S('app_delete'), true, async () => {
            try { await api('/api/planner/tasks/' + v.id + '/delete', {}); await refresh(); K.closePage(); if (onSaved) onSaved(); }
            catch (err) { ui.showError(err); }
          });
        }));
      }
    });
  }

  /* ------------------------------------------------------ GPA (on phone) */

  const LETTERS = [['A', 4.0], ['A-', 3.7], ['B+', 3.3], ['B', 3.0], ['B-', 2.7], ['C+', 2.3], ['C', 2.0], ['C-', 1.7], ['D+', 1.3], ['D', 1.0], ['F', 0]];
  const FIVE = [['5', 5], ['4', 4], ['3', 3], ['2', 2]];

  function loadGpa() {
    try {
      const v = JSON.parse(localStorage.getItem(GPA_KEY) || 'null');
      if (v && Array.isArray(v.rows)) return v;
    } catch (_) { /* private mode */ }
    return { scale: '4', rows: [{ name: '', credits: 6, grade: 'A' }, { name: '', credits: 6, grade: 'B+' }] };
  }

  function saveGpa(v) { try { localStorage.setItem(GPA_KEY, JSON.stringify(v)); } catch (_) { /* private mode */ } }

  function openGpa() {
    const v = loadGpa();
    K.openPage('🎓 ' + S('app_pl_gpa'), (body) => {
      const result = el('div', 'pl-card pl-gpa');
      const rows = el('div', 'pl-gpa__rows');
      body.appendChild(result);
      body.appendChild(ui.segmented([['4', S('app_pl_gpa_scale4')], ['5', S('app_pl_gpa_scale5')]], v.scale, (x) => {
        v.scale = x;
        const valid = (x === '4' ? LETTERS : FIVE).map((g) => g[0]);
        v.rows.forEach((r) => { if (!valid.includes(r.grade)) r.grade = valid[0]; });
        paint();
      }));
      body.appendChild(rows);
      body.appendChild(ui.button(S('app_pl_gpa_add'), 'btn--soft btn--block', () => { v.rows.push({ name: '', credits: 6, grade: v.scale === '4' ? 'A' : '5' }); paint(); }, 'plus'));
      body.appendChild(el('p', 'fine cp-note', S('app_pl_gpa_note')));

      function compute() {
        const table = Object.fromEntries(v.scale === '4' ? LETTERS : FIVE);
        let credits = 0;
        let points = 0;
        v.rows.forEach((r) => {
          const c = Number(r.credits) || 0;
          if (c > 0 && table[r.grade] != null) { credits += c; points += c * table[r.grade]; }
        });
        return { credits, avg: credits ? points / credits : 0 };
      }

      function paintResult() {
        const { credits, avg } = compute();
        result.textContent = '';
        result.appendChild(el('small', null, S(v.scale === '4' ? 'app_pl_gpa_result4' : 'app_pl_gpa_result5')));
        result.appendChild(el('b', 'pl-gpa__value', avg.toFixed(2)));
        result.appendChild(el('small', 'muted', S('app_pl_gpa_credits', { n: credits })));
        saveGpa(v);
      }

      function paint() {
        rows.textContent = '';
        const grades = v.scale === '4' ? LETTERS : FIVE;
        v.rows.forEach((r, idx) => {
          const row = el('div', 'pl-gpa__row');
          const name = ui.textInput(r.name, 60, S('app_pl_gpa_course', { n: idx + 1 }));
          name.addEventListener('input', () => { r.name = name.value; saveGpa(v); });
          const cr = ui.textInput(r.credits, 3, S('app_pl_gpa_cr'), 'number');
          cr.min = '0';
          cr.addEventListener('input', () => { r.credits = cr.value; paintResult(); });
          const sel = el('select', 'input pl-gpa__grade');
          grades.forEach(([g]) => { const o = el('option', null, g); o.value = g; if (g === r.grade) o.selected = true; sel.appendChild(o); });
          sel.addEventListener('change', () => { r.grade = sel.value; paintResult(); });
          const del = el('button', 'icon-btn icon-btn--soft');
          del.type = 'button';
          del.setAttribute('aria-label', S('app_delete'));
          del.appendChild(icon('trash'));
          del.addEventListener('click', () => { v.rows.splice(idx, 1); paint(); });
          row.append(name, cr, sel, del);
          rows.appendChild(row);
        });
        paintResult();
      }
      paint();
    });
  }

  /* ------------------------------------------------------ KIUT Cabinet (v24) */

  // The official "KIUT Cabinet" app (Android uz.newcabinet.kiut, iPhone) owns the links
  // cabinet.kiut.uz/app... (checked in its assetlinks.json / apple-app-site-association / manifest):
  // the phone opens such a link in the app when it is installed. Without the app that address is a
  // "page not found", and a Mini App cannot see which apps are installed - so the first tap asks
  // once ("do you have the app?") and this phone remembers the answer (it can be changed).
  const CABINET_SITE = 'https://cabinet.kiut.uz/';
  const CABINET_APP = 'https://cabinet.kiut.uz/app/';
  const CABINET_STORE = {
    android: 'https://play.google.com/store/apps/details?id=uz.newcabinet.kiut',
    ios: 'https://apps.apple.com/uz/app/kiut-cabinet/id6745605952',
  };
  const CABINET_KEY = 'kiut_cabinet_open';

  function cabinetPref() { try { return localStorage.getItem(CABINET_KEY); } catch (_) { return null; } }
  function setCabinetPref(value) {
    try { if (value) localStorage.setItem(CABINET_KEY, value); else localStorage.removeItem(CABINET_KEY); } catch (_) { /* private mode */ }
  }
  function phone() {
    const p = (K.tg && K.tg.platform) || '';
    if (p === 'ios') return 'ios';
    if (p.indexOf('android') === 0) return 'android';
    return null; // desktop / web: there is no phone app to open
  }

  function openCabinet(ask) {
    const os = phone();
    if (!os) { ui.openLink(CABINET_SITE); return; }
    const pref = cabinetPref();
    if (pref && !ask) { haptic('light'); ui.openLink(pref === 'app' ? CABINET_APP : CABINET_SITE); return; }
    K.openSheet('🎓 KIUT Cabinet', (body) => {
      body.appendChild(el('p', 'sheet-sub', S('app_cab_ask')));
      body.appendChild(K.actionButton('check', S('app_cab_have_app'), () => {
        setCabinetPref('app');
        K.closeSheet();
        ui.openLink(CABINET_APP);
      }));
      body.appendChild(K.actionButton('globe', S('app_cab_site'), () => {
        setCabinetPref('site');
        K.closeSheet();
        ui.openLink(CABINET_SITE);
      }));
      body.appendChild(K.actionButton('download', S('app_cab_get_app'), () => {
        K.closeSheet();
        ui.openLink(CABINET_STORE[os]);
      }));
      body.appendChild(el('p', 'fine', S('app_cab_note')));
    });
  }

  /* ------------------------------------------------------ official links */

  // Checked against kiut.uz (links in the site's own menu). Opening them leaves the app.
  const LINKS = [
    ['calendar', 'cabinet', 'https://cabinet.kiut.uz/'],
    ['book', 'intranet', 'https://intranet.kiut.uz/'],
    ['globe', 'lms', 'https://lms.kiut.uz/'],
    ['book', 'library', 'https://library.kiut.uz/'],
    ['user', 'admission', 'https://admission.kiut.uz/'],
    ['globe', 'site', 'https://kiut.uz/'],
    ['pin', 'sam', 'https://sam.kiut.uz/'],
    ['pin', 'nam', 'https://nam.kiut.uz/'],
  ];
  const SOCIAL = [
    ['send', 'telegram', 'https://t.me/kiut_official'],
    ['camera', 'instagram', 'https://www.instagram.com/kiut.uz_rasmiy/'],
    ['play', 'youtube', 'https://www.youtube.com/@kimyointernationaluniversity'],
  ];

  function openLinks() {
    K.openPage('🔗 ' + S('app_pl_links'), (body) => {
      const block = (title, items) => {
        body.appendChild(sectionTitle(title));
        const list = el('div', 'pl-card pl-links');
        items.forEach(([ic, key, url]) => {
          const b = el('button', 'pl-link');
          b.type = 'button';
          const i = el('span', 'pl-tool__icon');
          i.appendChild(icon(ic));
          const txt = el('span', 'pl-tool__text');
          txt.append(el('b', null, S('app_link_' + key)), el('small', null, S('app_link_' + key + '_sub') + ' · ' + url.replace(/^https:\/\/(www\.)?/, '').replace(/\/$/, '')));
          b.append(i, txt, icon('chevron'));
          b.addEventListener('click', () => { haptic('light'); if (key === 'cabinet') openCabinet(); else ui.openLink(url); });
          list.appendChild(b);
        });
        body.appendChild(list);
      };
      block(S('app_pl_links_study'), LINKS);
      block(S('app_pl_links_social'), SOCIAL);
      body.appendChild(sectionTitle(S('app_pl_contacts')));
      const contacts = el('div', 'pl-card pl-links');
      [['info', 'app_link_phone', '+998 78 129 40 40'], ['inbox', 'app_link_email', 'info@kiut.uz']].forEach(([ic, key, value]) => {
        const b = el('button', 'pl-link');
        b.type = 'button';
        const i = el('span', 'pl-tool__icon');
        i.appendChild(icon(ic));
        const txt = el('span', 'pl-tool__text');
        txt.append(el('b', null, value), el('small', null, S(key)));
        b.append(i, txt, icon('copy'));
        b.addEventListener('click', async () => {
          try { await navigator.clipboard.writeText(value); toast(S('app_copied'), 'success'); } catch (_) { toast(value); }
        });
        contacts.appendChild(b);
      });
      body.appendChild(contacts);
      if (phone() && cabinetPref()) {
        // the remembered Cabinet choice can be changed here
        body.appendChild(ui.button(S('app_cab_change'), 'btn--ghost btn--block', () => openCabinet(true), 'refresh'));
      }
      body.appendChild(el('p', 'fine cp-note', S('app_pl_links_note')));
    });
  }

  K.planner = { open, openTimetable, openTasks, openAttendance, openGpa, openLinks, openShare, openImport, openCabinet, todayCard, reset() { planner.data = null; } };
  K.hooks.lang.push(() => { planner.data = null; });
})();
