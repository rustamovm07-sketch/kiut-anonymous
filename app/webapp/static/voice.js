/* KIUT Anonymous v24.2 — the live voice room ("Ovozli chat").
 * Everyone can come in and listen; up to 6 people talk at once (a place on the stage).
 * The sound: 16 kHz mono, 20 ms pieces, µ-law, sent over /ws/voice only while the person
 * speaks (a simple voice detector); every speaker has a small play-out buffer here.
 * Nothing is recorded. The room is left when the page is closed. */
(() => {
  'use strict';

  const K = window.KIUT;
  const { $, S, el, icon, haptic, toast, api, ui } = K;
  const VAD_LEVEL = 0.012; // RMS above this = speaking
  const VAD_HANG = 450; // ms the microphone stays "open" after the last loud piece
  const LEAD = 0.12; // s of buffer before a speaker's sound starts

  let ws = null;
  let closedByUs = false;
  let ctx = null;
  let st = null; // the last room state
  let view = null;
  let mic = null; // { stream, source, node, sink }
  let muted = false;
  let wantMic = false; // asked for a place, the server did not answer yet
  let lastLoud = 0;
  let selfTalking = false;
  const play = {}; // slot -> { next: audio time, last: ms }
  let ticker = null;

  /* ------------------------------------------------------------ µ-law (G.711) */

  function encodeSample(x) {
    let s = Math.max(-1, Math.min(1, x)) * 32767;
    const sign = s < 0 ? 0x80 : 0;
    if (sign) s = -s;
    s = Math.min(32635, s + 132);
    let exp = 7;
    for (let mask = 0x4000; (s & mask) === 0 && exp > 0; mask >>= 1) exp -= 1;
    const mant = (s >> (exp + 3)) & 0x0f;
    return ~(sign | (exp << 4) | mant) & 0xff;
  }

  const DECODE = new Float32Array(256);
  for (let i = 0; i < 256; i += 1) {
    const u = ~i & 0xff;
    const exp = (u >> 4) & 7;
    const mant = u & 0x0f;
    let s = ((mant << 3) + 132) << exp;
    s -= 132;
    DECODE[i] = ((u & 0x80) ? -s : s) / 32768;
  }

  /* ------------------------------------------------------------ connection */

  function connect() {
    if (ws && (ws.readyState === 0 || ws.readyState === 1)) return;
    closedByUs = false;
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    ws = new WebSocket(proto + '//' + location.host + '/ws/voice');
    ws.binaryType = 'arraybuffer';
    ws.onopen = () => ws.send(JSON.stringify({ type: 'auth', auth: K.state.auth }));
    ws.onmessage = (ev) => {
      if (typeof ev.data !== 'string') { hear(ev.data); return; }
      let msg;
      try { msg = JSON.parse(ev.data); } catch (_) { return; }
      if (msg.type === 'v_state') {
        st = msg;
        if (st.me && st.me.slot != null) wantMic = false; // the place is ours
        if ((!st.me || st.me.slot == null) && !wantMic) stopMic(); // taken off the stage
        render();
      }
      if (msg.type === 'error' && msg.code === 'v_stage_full') { wantMic = false; stopMic(); }
      if (msg.type === 'error') {
        const key = 'app_err_' + msg.code;
        toast(K.state.strings && K.state.strings[key] ? S(key) : S('error_generic'), 'error');
        if (msg.code === 'v_kicked' || msg.code === 'v_full' || msg.code === 'auth' || msg.code === 'banned') closedByUs = true;
      }
    };
    ws.onclose = (ev) => {
      ws = null;
      st = null;
      stopMic();
      render();
      if (!closedByUs && view && ev.code !== 4001 && ev.code !== 4003 && ev.code !== 4004) setTimeout(() => { if (view) connect(); }, 1500);
    };
  }

  function leave() {
    closedByUs = true;
    wantMic = false;
    stopMic();
    if (ws) try { ws.close(); } catch (_) { /* ignore */ }
    ws = null;
    st = null;
  }

  function sendJson(payload) {
    if (ws && ws.readyState === 1) ws.send(JSON.stringify(payload));
  }

  /* ------------------------------------------------------------ hearing */

  function audio() {
    if (!ctx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      ctx = new AC();
    }
    if (ctx.state === 'suspended') ctx.resume().catch(() => {});
    return ctx;
  }

  function hear(buf) {
    if (!ctx) return;
    const u8 = new Uint8Array(buf);
    if (u8.length < 2) return;
    const slot = u8[0];
    const n = u8.length - 1;
    const pcm = new Float32Array(n);
    for (let i = 0; i < n; i += 1) pcm[i] = DECODE[u8[i + 1]];
    const b = ctx.createBuffer(1, n, 16000);
    b.getChannelData(0).set(pcm);
    const src = ctx.createBufferSource();
    src.buffer = b;
    src.connect(ctx.destination);
    const p = play[slot] || (play[slot] = { next: 0, last: 0 });
    const now = ctx.currentTime;
    if (p.next < now + 0.03 || p.next > now + 1.2) p.next = now + LEAD; // start / resync after a gap
    src.start(p.next);
    p.next += n / 16000;
    p.last = Date.now();
  }

  /* ------------------------------------------------------------ the microphone */

  async function startMic() {
    if (mic) return;
    const c = audio();
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
    } catch (_) { toast(S('app_voice_denied'), 'error'); haptic('error'); return; }
    const source = c.createMediaStreamSource(stream);
    const sink = c.createGain();
    sink.gain.value = 0; // the processing must be pulled by the graph, but we never play ourselves
    sink.connect(c.destination);
    let node;
    if (c.audioWorklet && window.AudioWorkletNode) {
      try {
        await c.audioWorklet.addModule('/static/voice-worklet.js?v=30');
        node = new AudioWorkletNode(c, 'kiut-capture');
        node.port.onmessage = (e) => onFrame(e.data);
      } catch (_) { node = null; }
    }
    if (!node) {
      // older phones: the old ScriptProcessor, resampled here
      node = c.createScriptProcessor(4096, 1, 1);
      const step = c.sampleRate / 16000;
      let pos = 0; let acc = 0; let accN = 0; let fill = 0;
      const frame = new Float32Array(320);
      node.onaudioprocess = (e) => {
        const input = e.inputBuffer.getChannelData(0);
        for (let i = 0; i < input.length; i += 1) {
          acc += input[i]; accN += 1; pos += 1;
          if (pos >= step) {
            pos -= step;
            frame[fill] = acc / accN; fill += 1; acc = 0; accN = 0;
            if (fill === 320) { onFrame(frame.slice(0)); fill = 0; }
          }
        }
      };
    }
    source.connect(node);
    node.connect(sink);
    mic = { stream, source, node, sink };
  }

  function stopMic() {
    if (!mic) return;
    try { mic.source.disconnect(); mic.node.disconnect(); mic.sink.disconnect(); } catch (_) { /* ignore */ }
    mic.stream.getTracks().forEach((t) => t.stop());
    mic = null;
    selfTalking = false;
  }

  function onFrame(f32) {
    if (!ws || ws.readyState !== 1 || muted || !st || !st.me || st.me.slot == null) return;
    let sum = 0;
    for (let i = 0; i < f32.length; i += 1) sum += f32[i] * f32[i];
    const rms = Math.sqrt(sum / f32.length);
    const now = Date.now();
    if (rms > VAD_LEVEL) lastLoud = now;
    selfTalking = now - lastLoud < VAD_HANG;
    if (!selfTalking) return; // silence is not sent
    const out = new Uint8Array(f32.length);
    for (let i = 0; i < f32.length; i += 1) out[i] = encodeSample(f32[i]);
    ws.send(out.buffer);
  }

  /* ------------------------------------------------------------ the page */

  function speaking(slot, mine) {
    if (mine) return selfTalking && !muted;
    const p = play[slot];
    return !!p && Date.now() - p.last < 350;
  }

  function tile(person, slot) {
    const me = st && st.me && person && person.cid === st.me.cid;
    const t = el('button', 'vc-seat' + (person ? '' : ' is-empty') + (me ? ' is-me' : '') + (person && person.muted ? ' is-muted' : ''));
    t.type = 'button';
    t.dataset.slot = slot;
    const face = el('span', 'vc-seat__face', person ? (person.name || '🎭').slice(0, 1).toUpperCase() : '+');
    const name = el('span', 'vc-seat__name', person ? (person.name || S('app_vc_guest')) + (me ? ' · ' + S('app_you') : '') : S('app_vc_free_seat'));
    t.append(face, name);
    if (person && person.muted) t.appendChild(el('span', 'vc-seat__mic', '🔇'));
    if (person && person.staff) t.appendChild(el('span', 'vc-seat__badge', '🛡'));
    t.addEventListener('click', () => {
      if (!person && st && st.me && st.me.slot == null) { takeMic(); return; }
      if (person && !me && st && st.me && st.me.staff) staffSheet(person);
    });
    return t;
  }

  function staffSheet(person) {
    K.openSheet(person.name || S('app_vc_guest'), (body) => {
      if (person.slot != null) body.appendChild(K.actionButton('close', S('app_vc_unstage'), () => { K.closeSheet(); sendJson({ type: 'unstage', cid: person.cid }); }));
      body.appendChild(K.actionButton('flag', S('app_vc_kick'), () => { K.closeSheet(); sendJson({ type: 'kick', cid: person.cid }); }, 'action--danger'));
    });
  }

  async function takeMic() {
    audio();
    wantMic = true;
    await startMic();
    if (!mic) { wantMic = false; return; }
    muted = false;
    sendJson({ type: 'mic', on: true });
    haptic('success');
  }

  function render() {
    paintHome();
    if (!view) return;
    const { hero, main } = view;
    hero.textContent = '';
    main.textContent = '';
    const inRoom = !!(st && st.me);
    hero.className = 'vc-hero' + (inRoom ? ' is-live' : '');
    hero.append(el('span', 'vc-hero__icon', '🎙'), el('b', null, S('app_vc_title')),
      el('small', null, inRoom ? S('app_vc_in_room', { n: st.count }) : S('app_vc_sub')));
    if (!inRoom) {
      const join = ui.button('🎧 ' + S('app_vc_join'), 'btn--primary btn--block vc-join', () => { audio(); connect(); haptic('light'); });
      main.append(join, el('p', 'fine cp-note', S('app_vc_rules')));
      return;
    }
    const stage = el('div', 'vc-stage');
    for (let s = 1; s <= st.max_speakers; s += 1) stage.appendChild(tile(st.speakers.find((p) => p.slot === s), s));
    main.appendChild(el('div', 'section-title', '🎙 ' + S('app_vc_stage')));
    main.appendChild(stage);
    const bar = el('div', 'vc-bar');
    if (st.me.slot == null) {
      bar.appendChild(ui.button('🎙 ' + S('app_vc_speak'), 'btn--primary', () => takeMic()));
    } else {
      bar.appendChild(ui.button(muted ? '🎙 ' + S('app_vc_unmute') : '🔇 ' + S('app_vc_mute'), muted ? 'btn--primary' : 'btn--soft', () => {
        muted = !muted;
        sendJson({ type: 'mute', on: muted });
        haptic('light');
      }));
      bar.appendChild(ui.button(S('app_vc_leave_stage'), 'btn--soft', () => { sendJson({ type: 'mic', on: false }); stopMic(); }));
    }
    bar.appendChild(ui.button(S('app_vc_leave'), 'btn--ghost', () => { leave(); render(); }, 'close'));
    main.appendChild(bar);
    main.appendChild(el('div', 'section-title', '🎧 ' + S('app_vc_listeners', { n: Math.max(0, st.count - st.speakers.length) })));
    const list = el('div', 'vc-listeners');
    st.listeners.forEach((p) => {
      const chip = el('button', 'vc-chip' + (p.cid === st.me.cid ? ' is-me' : ''), (p.name || S('app_vc_guest')));
      chip.type = 'button';
      if (st.me.staff && p.cid !== st.me.cid) chip.addEventListener('click', () => staffSheet(p));
      list.appendChild(chip);
    });
    main.appendChild(list);
    main.appendChild(el('p', 'fine cp-note', S('app_vc_tip')));
  }

  function tickSpeaking() {
    if (!view || !st || !st.me) return;
    view.main.querySelectorAll('.vc-seat').forEach((t) => {
      const slot = +t.dataset.slot;
      const person = st.speakers.find((p) => p.slot === slot);
      const mine = person && person.cid === st.me.cid;
      t.classList.toggle('is-talking', !!person && !person.muted && speaking(slot, mine));
    });
  }

  function open() {
    if (view) return;
    K.openPage('🎙 ' + S('app_vc_title'), (body, page) => {
      page.el.classList.add('page--voice');
      const hero = el('div', 'vc-hero');
      const main = el('div', 'vc-main');
      body.append(hero, main);
      view = { page, hero, main };
      page.onClose = () => { view = null; clearInterval(ticker); ticker = null; leave(); loadHome(); };
      clearInterval(ticker);
      ticker = setInterval(tickSpeaking, 150);
      render();
    });
  }

  /* ------------------------------------------------------------ home card */

  let summary = null;

  async function loadHome() {
    try { summary = await api('/api/voiceroom'); } catch (_) { return; }
    paintHome();
  }

  function paintHome() {
    const card = $('home-voice');
    if (!card) return;
    card.hidden = false;
    const n = st ? st.count : summary ? summary.count : 0;
    $('home-voice-sub').textContent = n ? S('app_vc_home_live', { n }) : S('app_vc_home_empty');
    $('home-voice-action').textContent = n ? String(n) : '🎧';
    card.classList.toggle('is-live', n > 0);
  }

  K.voiceRoom = { open, loadHome };
  K.hooks.main.push(() => { loadHome(); });
  if (K.tabs) {
    const prev = K.tabs.home;
    K.tabs.home = () => { if (prev) prev(); loadHome(); };
  }
  document.addEventListener('DOMContentLoaded', () => {
    const card = $('home-voice');
    if (card) card.addEventListener('click', () => { haptic('light'); open(); });
  });
})();
