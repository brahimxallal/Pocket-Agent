/* LocalKVM Agent console (/agent): a page built for AI browser agents (browser-use, Claude in
   Chrome, Playwright agents) and for people watching them. Every control is a labelled native
   element; the picture is a plain <img> whose percent coordinates map 1:1 to the remote screen.
   All actions go through the agent REST API (tech_doc §3, §5) with space:'percent'. */
'use strict';

(() => {
  const $ = (id) => document.getElementById(id);
  const metaContent = (name) => {
    const el = document.querySelector(`meta[name="${name}"]`);
    return el ? el.content : '';
  };
  const TOKEN = metaContent('kvm-token');
  const VERSION = metaContent('kvm-version');
  const API = '/api/agent/v1';
  const FRAME = window.LKVM_FRAME || null;

  const LOG_MAX = 30;
  const PICTURE_MS = 333;      // about 3 pictures per second while the page is visible
  const STATUS_MS = 2000;
  const STALE_MS = 3000;       // independent watchdog disables clicks on stale pictures
  const SCREENSHOT_TIMEOUT_MS = 3000; // total fetch, body and image-decode budget
  const DRAG_PX = 6;
  const ZOOM_SPAN = 25;        // the zoom shows 25 % x 25 % of the screen
  const SCREENSHOT_QUERY = 'format=jpeg&quality=0.8&max_width=1600';
  const NO_SCREEN_TEXT = 'No picture yet: open the LocalKVM Agent window (it owns the capture card), or start the capture here.';
  const BUTTONS = ['left', 'right', 'middle'];

  // ---------------------------------------------------------------- small helpers --
  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
  const round2 = (v) => Math.round(v * 100) / 100;
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  function fmtNum(v) {
    const r = round2(v);
    return Math.abs(r * 10 - Math.round(r * 10)) < 1e-6 ? r.toFixed(1) : r.toFixed(2);
  }
  const fmtPct = (v) => `${fmtNum(v)} %`;
  const describePoint = (p) => `${fmtPct(p.x)}, ${fmtPct(p.y)}`;
  const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
  const charCount = (text) => [...text].length;
  function oneLine(text, max) {
    return String(text == null ? '' : text).replace(/\s+/g, ' ').trim().slice(0, max || 300);
  }
  function preview(text) {
    const flat = String(text).replace(/\r?\n/g, '\\n');
    return flat.length > 60 ? `${flat.slice(0, 57)}...` : flat;
  }
  function setText(el, text) {
    if (el && el.textContent !== text) el.textContent = text;
  }
  function timeStamp() {
    const d = new Date();
    const p = (n) => String(n).padStart(2, '0');
    return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
  }

  // ---------------------------------------------------------------- result + log --
  const resultEl = $('lastResult');
  function setResult(level, text) {
    resultEl.dataset.level = level;
    setText(resultEl, text);
  }
  function log(level, text) {
    const list = $('actionLog');
    const li = document.createElement('li');
    li.dataset.level = level;
    const time = document.createElement('time');
    time.textContent = timeStamp();
    li.append(time, document.createTextNode(` ${text}`));
    list.prepend(li);
    while (list.children.length > LOG_MAX) list.lastElementChild.remove();
  }
  function finish(level, text) {
    setResult(level, text);
    log(level, text);
  }
  function notSent(reason) {
    finish('error', `Not sent: ${reason}.`);
  }

  // ---------------------------------------------------------------- REST --
  /** Never throws: {ok, http, data, ms}; http 0 when the server did not answer. */
  async function request(method, path, body) {
    const started = performance.now();
    const headers = { 'X-KVM-Token': TOKEN };
    const init = { method, headers, cache: 'no-store' };
    if (method !== 'GET') {
      headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(body || {});
    }
    let res;
    try {
      res = await fetch(path, init);
    } catch {
      return {
        ok: false, http: 0, ms: performance.now() - started,
        data: { ok: false, code: 'no_server', error: 'the LocalKVM Agent server did not answer' },
      };
    }
    let data = null;
    try { data = await res.json(); } catch { data = null; }
    if (!data || typeof data !== 'object' || Array.isArray(data)) {
      data = res.ok ? { ok: true } : { ok: false, code: `http_${res.status}`, error: `the server answered HTTP ${res.status}` };
    }
    return { ok: res.ok && data.ok !== false, http: res.status, data, ms: performance.now() - started };
  }

  // ---------------------------------------------------------------- header status --
  const view = {
    link: null, notice: '', agent: null, limits: {}, serverDown: false, authError: '',
    layoutTouched: false, layoutDefaulted: false,
  };

  function setStatus(el, state, text, title) {
    el.dataset.state = state;
    setText(el, text);
    if (title !== undefined && el.title !== title) el.title = title;
  }

  function renderLink() {
    const el = $('stLink');
    if (view.authError) { setStatus(el, 'bad', `Link: ${view.authError}`, ''); return; }
    if (view.serverDown) { setStatus(el, 'bad', 'Link: the LocalKVM Agent server is not answering', ''); return; }
    const l = view.link;
    if (!l) { setStatus(el, 'unknown', 'Link: checking', ''); return; }
    const st = String(l.state || '');
    const rtt = Number(l.rtt);
    const title = Number.isFinite(rtt) && rtt > 0 ? `The ESP32 replies in about ${Math.round(rtt)} ms` : '';
    if (l.killed || st === 'killed') {
      setStatus(el, 'bad', 'Link: the ESP32 kill switch is on (a person must reset the ESP32)', title);
    } else if (st === 'up') {
      setStatus(el, 'good', 'Link: connected to the ESP32', title);
    } else {
      const text = oneLine(l.text, 160) || st || 'unknown';
      setStatus(el, st === 'waiting' || st === 'off' ? 'warn' : 'bad', `Link: ${text}`, title);
    }
  }

  function renderHid() {
    const el = $('stHid');
    const l = view.link;
    if (!l || view.serverDown || view.authError) { setStatus(el, 'unknown', 'Keyboard/mouse: unknown'); return; }
    if (l.hid && !l.killed) {
      setStatus(el, l.state === 'up' ? 'good' : 'warn', 'Keyboard/mouse: on');
    } else if (l.killed) {
      setStatus(el, 'bad', 'Keyboard/mouse: off (kill switch on)');
    } else {
      setStatus(el, 'bad', `Keyboard/mouse: off${view.notice ? ` (${view.notice})` : ''}`);
    }
  }

  function renderAgent() {
    const el = $('stAgent');
    const a = view.agent;
    const pause = $('pauseBtn');
    const resume = $('resumeBtn');
    if (!a) {
      setStatus(el, 'unknown', 'Agent: unknown');
      pause.disabled = false;
      resume.disabled = false;
      return;
    }
    if (!a.enabled) {
      setStatus(el, 'bad', 'Agent: off (the agent API is turned off in the LocalKVM Agent settings)');
    } else if (a.paused) {
      setStatus(el, 'warn', `Agent: paused (${oneLine(a.reason, 160) || 'no reason given'}). Wait until a person resumes it.`);
    } else if (a.busy) {
      setStatus(el, 'good', 'Agent: working');
    } else {
      setStatus(el, 'good', 'Agent: idle (ready)');
    }
    pause.disabled = !!(a.enabled && a.paused);
    resume.disabled = !!(a.enabled && !a.paused);
  }

  function renderHeader() {
    renderLink();
    renderHid();
    renderAgent();
  }

  function applyRestStatus(st) {
    if (!st || typeof st !== 'object') return;
    view.serverDown = false;
    view.authError = '';
    if (st.link && typeof st.link === 'object') {
      view.link = {
        state: st.link.state, text: st.link.text, hid: !!st.link.hid, killed: !!st.link.killed, rtt: st.link.rtt_ms,
      };
    }
    if (st.agent && typeof st.agent === 'object') view.agent = st.agent;
    if (st.limits && typeof st.limits === 'object') view.limits = st.limits;
    if (st.typing && !view.layoutTouched && !view.layoutDefaulted) {
      const sel = $('typeLayout');
      const want = st.typing.default_layout;
      if (want && [...sel.options].some((o) => o.value === want)) sel.value = want;
      view.layoutDefaulted = true;
    }
    renderHeader();
  }

  function applyWsStatus(msg) {
    view.serverDown = false;
    view.link = {
      state: msg.state, text: msg.text, hid: !!msg.hid, killed: !!msg.killed,
      rtt: msg.rtt && typeof msg.rtt === 'object' ? msg.rtt.avg : null,
    };
    view.notice = oneLine(msg.notice, 200);
    if (msg.agent && typeof msg.agent === 'object') view.agent = msg.agent;
    renderHeader();
  }

  let statusBusy = false;
  async function pollStatus() {
    if (statusBusy) return;
    statusBusy = true;
    try {
      const r = await request('GET', `${API}/status`);
      if (r.ok) {
        applyRestStatus(r.data);
      } else if (r.http === 0) {
        view.serverDown = true;
        renderHeader();
      } else if (r.http === 401) {
        view.authError = "this page's access token was refused; reload the page";
        renderHeader();
      } else if (r.data && r.data.code === 'disabled') {
        view.agent = { enabled: false };
        renderHeader();
      }
    } finally {
      statusBusy = false;
    }
  }

  // ---------------------------------------------------------------- WebSocket --
  const ws = { sock: null, open: false, attempts: 0 };

  function wsSend(obj) {
    if (!ws.open || !ws.sock || ws.sock.readyState !== 1) return false;
    try { ws.sock.send(JSON.stringify(obj)); return true; } catch { return false; }
  }
  function wsSendBinary(buf) {
    if (!ws.open || !ws.sock || ws.sock.readyState !== 1) return false;
    try { ws.sock.send(buf); return true; } catch { return false; }
  }

  // This page becomes a frame source only after "Start the capture here" (caps ['frames']).
  const frameLink = FRAME ? FRAME.createLink({
    role: 'console',
    caps: [],
    getVideo: () => (local.stream ? $('localVideo') : null),
    label: () => local.label,
    sendText: wsSend,
    sendBinary: wsSendBinary,
  }) : null;

  function wsConnect() {
    let sock;
    try {
      const wsProto = location.protocol === 'https:' ? 'wss:' : 'ws:';
      sock = new WebSocket(`${wsProto}//${location.host}/ws?token=${encodeURIComponent(TOKEN)}`);
    } catch {
      wsRetry();
      return;
    }
    sock.binaryType = 'arraybuffer';
    ws.sock = sock;
    sock.onopen = () => {
      ws.open = true;
      ws.attempts = 0;
      if (frameLink) frameLink.onOpen();
      else wsSend({ t: 'hello', role: 'console', caps: [] });
    };
    sock.onmessage = (ev) => {
      if (typeof ev.data !== 'string') return;
      let msg;
      try { msg = JSON.parse(ev.data); } catch { return; }
      if (msg && typeof msg.t === 'string') onWsMessage(msg);
    };
    sock.onclose = () => {
      const was = ws.open;
      ws.open = false;
      ws.sock = null;
      if (frameLink) frameLink.onClose();
      if (was) log('error', 'The live link to the LocalKVM Agent server closed; reconnecting.');
      wsRetry();
    };
    sock.onerror = () => { /* onclose follows */ };
  }
  function wsRetry() {
    const delay = Math.min(5000, 300 * 2 ** ws.attempts);
    ws.attempts += 1;
    setTimeout(wsConnect, delay);
  }

  function onWsMessage(msg) {
    switch (msg.t) {
      case 'status':
        applyWsStatus(msg);
        break;
      case 'agent_event':
        onAgentEvent(msg);
        break;
      case 'frame_req':
        if (frameLink) frameLink.handleRequest(msg);
        else wsSend({ t: 'frame_err', id: msg.id, error: 'frame.js did not load on the agent console' });
        break;
      case 'notice':
        if (msg.text && (msg.level === 'warn' || msg.level === 'error')) {
          log(msg.level === 'error' ? 'error' : 'info', `Notice: ${oneLine(msg.text, 240)}`);
        }
        break;
      default:
        break;
    }
  }

  // Our own tickets are logged from the REST result; skip their agent_event broadcast.
  const myTickets = new Set();
  function rememberTicket(id) {
    if (id === null || id === undefined) return;
    myTickets.add(id);
    if (myTickets.size > 200) myTickets.delete(myTickets.values().next().value);
  }

  function onAgentEvent(msg) {
    const kind = String(msg.kind || '');
    const text = oneLine(msg.text, 240);
    const handle = () => {
      if (kind === 'action' && msg.ticket != null && myTickets.has(msg.ticket)) return;
      if (kind === 'paused') log('info', `Agent paused: ${text || 'no reason given'}`);
      else if (kind === 'resumed') log('info', `Agent resumed${text ? `: ${text}` : ''}`);
      else log(msg.ok === false ? 'error' : 'info', `Agent event: ${text || kind || 'action'}`);
    };
    if (kind === 'action') setTimeout(handle, 500); // our REST answer usually lands first
    else { handle(); pollStatus(); }
  }

  // ---------------------------------------------------------------- picture --
  const pic = {
    inflight: false, url: '', shown: false, lastOkAt: 0, fetchedAt: 0, failAt: 0,
    fullW: 0, fullH: 0, ageMs: 0, error: null,
    sourceAgeMs: null, freshness: 'unknown', observationId: '', controlEpoch: null,
    sourceGeneration: null, urgent: false, actionRevision: 0, observedRevision: 0,
    lastAction: null, timing: null,
  };

  function showPicture(ok) {
    pic.shown = ok;
    $('screenFrame').hidden = !ok;
    $('noScreen').hidden = ok;
    if (!ok) renderNoScreen();
  }

  function renderNoScreen() {
    const err = pic.error;
    const code = err ? err.code : 'no_screen';
    let text = NO_SCREEN_TEXT;
    let canStart = true;
    if (local.stream || local.starting) {
      text = 'Starting the capture on this page. The first picture follows in a moment.';
      canStart = false;
    } else if (code === 'timeout') {
      text = 'The picture source did not answer in time (timeout). Retrying every second. If this continues, open the LocalKVM Agent window or start the capture here.';
    } else if (code === 'unauthorized') {
      text = "This page's access token was refused (unauthorized). Reload the page.";
      canStart = false;
    } else if (code === 'disabled') {
      text = 'The agent API is turned off in the LocalKVM Agent settings (disabled).';
      canStart = false;
    } else if (code === 'no_server') {
      text = 'The LocalKVM Agent server is not answering (no_server). Start LocalKVM Agent, then reload this page.';
      canStart = false;
    } else if (code !== 'no_screen') {
      text = `The picture could not be loaded: ${oneLine(err && err.error, 200) || 'unknown error'} (${code}). ${NO_SCREEN_TEXT}`;
    }
    setText($('noScreenText'), text);
    $('startLocalCapture').hidden = !canStart;
  }

  function renderScreen() {
    const el = $('stScreen');
    if (pic.shown && pic.fetchedAt) {
      const age = (pic.ageMs + (performance.now() - pic.fetchedAt)) / 1000;
      const stale = pictureStale();
      const live = $('liveToggle').checked;
      const mode = !live
        ? (stale ? 'Frozen snapshot (refresh off) — clicks disabled' : 'Frozen snapshot (refresh off)')
        : stale ? 'Stale live picture — clicks disabled' : 'Live picture';
      const freshness = pic.freshness === 'unknown' ? 'source freshness unknown' : stale ? 'source stale' : 'source progressing';
      const pending = pic.observedRevision < pic.actionRevision ? '; awaiting post-action picture' : '';
      setStatus(el, stale ? 'bad' : pic.freshness === 'unknown' ? 'warn' : 'good',
        `${mode}: ${pic.fullW}×${pic.fullH}, received ${age.toFixed(1)} s ago; ${freshness}${pending}`);
      $('screen').setAttribute('aria-disabled', String(stale));
      $('screenWrap').dataset.stale = String(stale);
      $('screen').alt = `${mode} of the remote PC. ${stale ? 'Refresh before clicking.' : 'Clicking it clicks the remote PC at that spot.'}`;
      setText($('pictureNotice'), !live
        ? (stale ? 'Frozen snapshot is stale — clicks disabled until you refresh the picture.' : 'Frozen snapshot — refresh to see changes.')
        : stale ? 'Stale picture — clicks disabled until a current picture arrives.' : '');
      $('pictureNotice').hidden = live && !stale;
      if (pic.timing) {
        const n = (v) => v === null ? 'unknown' : `${Math.round(v)} ms`;
        setText($('pictureTiming'), `Picture: acquire ${n(pic.timing.capture)}, encode ${n(pic.timing.encode)}, delivery/body ${n(pic.timing.delivery)}, decode ${n(pic.timing.decode)}, client total ${n(pic.timing.total)}.`);
      }
    } else if (local.stream || local.starting) {
      setStatus(el, 'warn', 'Picture: starting the capture on this page');
    } else if (!pic.failAt) {
      setStatus(el, 'unknown', 'Picture: checking');
    } else {
      setStatus(el, 'bad', 'Picture: no picture');
    }
  }

  function pictureFailed(err) {
    pic.failAt = performance.now();
    pic.error = err;
    if (!pic.shown) showPicture(false);
  }

  function pictureStale() {
    const elapsed = performance.now() - pic.fetchedAt;
    return !pic.shown || pic.freshness === 'stale' || elapsed + pic.ageMs >= STALE_MS ||
      (pic.sourceAgeMs !== null && elapsed + pic.sourceAgeMs >= STALE_MS);
  }

  function observationTtlMs() {
    const v = Number(view.limits.observation_ttl_s);
    return Number.isFinite(v) && v > 0 ? v * 1000 : 30000;
  }

  function currentObservation() {
    return { observation_id: pic.observationId || undefined, control_epoch: pic.controlEpoch ?? undefined };
  }

  function canUsePicture(what) {
    if (pictureStale()) {
      notSent(`the displayed picture is stale; refresh it before ${what}`);
      return false;
    }
    if (!pic.observationId) {
      notSent(`the displayed picture has no valid observation; refresh it before ${what}`);
      return false;
    }
    return true;
  }

  function canClickPicture() {
    return canUsePicture('clicking');
  }

  // The deadline covers headers, body and image decoding, including implementations that do
  // not promptly reject fetch/body promises after abort. Late results never change the picture.
  async function loadScreenshot(query) {
    const started = performance.now();
    const controller = new AbortController();
    let url = '';
    let image = null;
    let timer;
    const timeout = Object.assign(new Error('the picture did not load within 3 seconds'), { code: 'timeout' });
    const guard = new Promise((resolve, reject) => {
      timer = setTimeout(() => { controller.abort(); reject(timeout); }, SCREENSHOT_TIMEOUT_MS);
    });
    const work = async () => {
      const res = await fetch(`${API}/screenshot?${query}`, {
        headers: { 'X-KVM-Token': TOKEN }, cache: 'no-store', signal: controller.signal,
      });
      const headersAt = performance.now();
      if (controller.signal.aborted) throw timeout;
      if (!res.ok) {
        let data;
        try { data = await res.json(); } catch { data = null; }
        throw Object.assign(new Error((data && data.error) || `HTTP ${res.status}`), { code: (data && data.code) || `http_${res.status}` });
      }
      const blob = await res.blob();
      if (controller.signal.aborted) throw timeout;
      const bodyAt = performance.now();
      url = URL.createObjectURL(blob);
      image = new Image();
      image.src = url;
      await image.decode();
      if (controller.signal.aborted) throw timeout;
      const num = (name) => {
        const raw = res.headers.get(name);
        const value = raw === null ? NaN : Number(raw);
        return Number.isFinite(value) ? value : null;
      };
      const capture = num('X-Capture-Ms');
      const encode = num('X-Encode-Ms');
      return { res, image, url, num, deliveryAge: performance.now() - headersAt, timing: { capture, encode,
        delivery: capture === null || encode === null ? null : Math.max(0, bodyAt - started - capture - encode),
        decode: performance.now() - bodyAt, total: performance.now() - started } };
    };
    try { return await Promise.race([work(), guard]); }
    catch (err) {
      controller.abort();
      if (image) image.src = '';
      if (url) URL.revokeObjectURL(url);
      throw err;
    } finally { clearTimeout(timer); }
  }

  async function refreshPicture(force, urgent) {
    if (urgent === true) pic.urgent = true;
    if (pic.inflight) return;
    if (force !== true && !pic.urgent) {
      if (document.hidden || !$('liveToggle').checked) return;
      if (pic.failAt && performance.now() - pic.failAt < 1000) return; // back off after a failure
    }
    pic.inflight = true;
    const fresh = force === true || pic.urgent || pic.observedRevision < pic.actionRevision;
    const actionRevision = pic.actionRevision;
    pic.urgent = false;
    try {
      const { res, image: probe, url, num, timing, deliveryAge } = await loadScreenshot(`${SCREENSHOT_QUERY}${fresh ? '&fresh=1' : ''}`);
      const old = pic.url;
      pic.url = url;
      $('screen').src = url;
      if (old) setTimeout(() => URL.revokeObjectURL(old), 2000);
      pic.fullW = num('X-Screen-Width') || probe.naturalWidth;
      pic.fullH = num('X-Screen-Height') || probe.naturalHeight;
      $('screenSection').style.setProperty('--screen-aspect', String(pic.fullW / pic.fullH));
      pic.ageMs = (num('X-Frame-Age-Ms') || 0) + deliveryAge;
      const sourceAge = num('X-Source-Age-Ms');
      pic.sourceAgeMs = sourceAge === null ? null : sourceAge + deliveryAge;
      const freshness = res.headers.get('X-Frame-Freshness');
      pic.freshness = ['fresh', 'stale'].includes(freshness) ? freshness : 'unknown';
      pic.observationId = res.headers.get('X-Observation-Id') || '';
      pic.controlEpoch = res.headers.get('X-Control-Epoch');
      pic.sourceGeneration = res.headers.get('X-Source-Generation');
      pic.timing = timing;
      pic.fetchedAt = performance.now();
      pic.lastOkAt = pic.fetchedAt;
      pic.failAt = 0;
      pic.error = null;
      showPicture(true);
      if (fresh && actionRevision === pic.actionRevision) {
        const afterAction = actionRevision > pic.observedRevision;
        pic.observedRevision = actionRevision;
        if (afterAction && $('autoDetail').checked && pic.lastAction) openZoom(pic.lastAction, true).catch(() => {});
      }
    } catch (err) {
      pictureFailed({ code: err.code || 'client_error', error: oneLine(err && err.message) });
    } finally {
      pic.inflight = false;
      renderScreen();
      if (pic.urgent) refreshPicture(true).catch(() => {});
    }
  }

  // percent of an element's box; img is width 100 %, height auto, so there is no letterbox
  function pointIn(e, el) {
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) return null;
    const x = ((e.clientX - r.left) / r.width) * 100;
    const y = ((e.clientY - r.top) / r.height) * 100;
    return {
      x: round2(clamp(x, 0, 100)), y: round2(clamp(y, 0, 100)),
      inside: x >= 0 && x <= 100 && y >= 0 && y <= 100,
    };
  }

  function showMarker(p) {
    const m = $('clickMarker');
    m.style.left = `${p.x}%`;
    m.style.top = `${p.y}%`;
    m.hidden = false;
  }
  function fillClick(p) {
    $('clickX').value = String(p.x);
    $('clickY').value = String(p.y);
  }
  function fillDrag(a, b) {
    $('dragX1').value = String(a.x);
    $('dragY1').value = String(a.y);
    $('dragX2').value = String(b.x);
    $('dragY2').value = String(b.y);
  }

  const readout = () => $('pointerReadout');
  function clearReadout() { setText(readout(), 'Pointer: not over the picture'); }

  let press = null;
  const wheel = { acc: 0, timer: 0, p: null, observation: null };

  function onPictureWheel(e) {
    e.preventDefault();
    if (!canClickPicture()) return;
    const p = pointIn(e, $('screen'));
    if (!p) return;
    const unit = e.deltaMode === 1 ? 1 / 3 : e.deltaMode === 2 ? 5 : 1 / 100; // to wheel notches
    wheel.acc += e.deltaY * unit;
    wheel.p = p;
    if (!wheel.timer) { wheel.observation = currentObservation(); wheel.timer = setTimeout(flushWheel, 150); }
  }
  function flushWheel() {
    wheel.timer = 0;
    const acc = wheel.acc;
    wheel.acc = 0;
    if (!acc || !wheel.p) return;
    const amount = clamp(Math.round(Math.abs(acc)) || 1, 1, 5);
    if (canClickPicture()) scrollAt(wheel.p, acc > 0 ? 'down' : 'up', amount, wheel.observation);
  }

  function bindPicture() {
    const img = $('screen');
    img.addEventListener('pointerdown', (e) => {
      if (![0, 1, 2].includes(e.button) || !canClickPicture()) return;
      e.preventDefault();
      const p = pointIn(e, img);
      if (!p || !p.inside) return;
      press = { id: e.pointerId, button: e.button, cx: e.clientX, cy: e.clientY, p, observation: currentObservation() };
      try { img.setPointerCapture(e.pointerId); } catch { /* not capturable */ }
    });
    img.addEventListener('pointerup', (e) => {
      if (!press || e.pointerId !== press.id || e.button !== 0) return;
      const start = press;
      press = null;
      if (!canClickPicture()) return;
      const end = pointIn(e, img);
      if (!end) return;
      if (Math.hypot(e.clientX - start.cx, e.clientY - start.cy) > DRAG_PX) {
        fillDrag(start.p, end);
        dragBetween(start.p, end, start.observation);
      } else {
        fillClick(start.p);
        clickAt(start.p, 'left', false, start.observation);
      }
    });
    img.addEventListener('pointercancel', () => { press = null; });
    img.addEventListener('pointermove', (e) => {
      const p = pointIn(e, img);
      if (!p || !p.inside) { clearReadout(); return; }
      setText(readout(), `x ${p.x.toFixed(1)} %, y ${p.y.toFixed(1)} %`);
    });
    img.addEventListener('pointerleave', clearReadout);
    img.addEventListener('contextmenu', (e) => {
      e.preventDefault();
      if (!canClickPicture()) return;
      const p = pointIn(e, img);
      if (!p || !p.inside) return;
      fillClick(p);
      clickAt(p, 'right', false, press && press.button === 2 ? press.observation : currentObservation());
      press = null;
    });
    img.addEventListener('mousedown', (e) => { if (e.button === 1) e.preventDefault(); }); // no autoscroll
    img.addEventListener('auxclick', (e) => {
      if (e.button !== 1) return;
      e.preventDefault();
      if (!canClickPicture()) return;
      const p = pointIn(e, img);
      if (!p || !p.inside) return;
      fillClick(p);
      clickAt(p, 'middle', false, press && press.button === 1 ? press.observation : currentObservation());
      press = null;
    });
    // A double click arrives as two clicks, which the remote PC sees as a double click.
    img.addEventListener('dblclick', (e) => e.preventDefault());
    img.addEventListener('dragstart', (e) => e.preventDefault());
    img.addEventListener('wheel', onPictureWheel, { passive: false });
  }

  // ---------------------------------------------------------------- action queue --
  // Actions run one at a time in order (two quick clicks stay a double click; text typed before
  // Enter arrives first). Release, Pause and Emergency stop skip the queue and drop what waits.
  const queue = { tail: Promise.resolve(), size: 0, gen: 0 };

  function act(label, path, body, opts) {
    const o = opts || {};
    const observation = o.observation || currentObservation(); // freeze when intent is queued
    const requestId = crypto.randomUUID();
    const gen = queue.gen;
    queue.size += 1;
    const run = async () => {
      try {
        if (gen !== queue.gen) {
          finish('info', `Cancelled: ${label} (Release, Pause or Emergency stop was pressed first).`);
          return null;
        }
        setResult('busy', `Working: ${label}...`);
        const payload = Object.assign({}, body, observation, { space: 'percent', request_id: requestId });
        if (o.timeoutMs) payload.timeout_ms = Math.round(o.timeoutMs);
        let r = await request('POST', API + path, payload);
        r = await followTicket(r, label);
        report(label, r);
        if (r.ok) {
          pic.actionRevision += 1;
          if (Number.isFinite(body.x) && Number.isFinite(body.y)) pic.lastAction = { x: body.x, y: body.y };
          else if (Number.isFinite(body.x2) && Number.isFinite(body.y2)) pic.lastAction = { x: body.x2, y: body.y2 };
          refreshPicture(true, true).catch(() => {});
        }
        return r;
      } catch (err) {
        finish('error', `Failed: ${oneLine(err && err.message) || 'unexpected error'} (client_error). Action: ${label}.`);
        return null;
      }
    };
    const p = queue.tail.then(run, run);
    queue.tail = p.then(() => { queue.size -= 1; }, () => { queue.size -= 1; });
    return p;
  }

  /** A 504 with status "pending" carries a ticket: poll it until it ends. */
  async function followTicket(r, label) {
    const d = r.data || {};
    if (r.ok || d.status !== 'pending' || d.ticket === undefined || d.ticket === null) return r;
    const id = d.ticket;
    rememberTicket(id);
    const started = performance.now() - r.ms;
    for (let i = 0; i < 600; i++) {
      setResult('busy', `Still working: ${label} (ticket ${id}, ${Math.round((performance.now() - started) / 1000)} s)...`);
      await sleep(1000);
      const t = await request('GET', `${API}/tickets/${encodeURIComponent(id)}`);
      const td = t.data || {};
      if (td.status === 'pending' || t.http === 0) continue;
      t.ms = performance.now() - started;
      return t;
    }
    return r;
  }

  function resultDetails(d) {
    if (!Array.isArray(d.results)) return '';
    return d.results.map((x) => (x && x.detail ? oneLine(x.detail, 120) : '')).filter(Boolean).join('; ');
  }
  function failedDetail(d) {
    if (!Array.isArray(d.results)) return '';
    const bad = d.results.find((x) => x && x.ok === false && x.detail);
    return bad ? bad.detail : '';
  }

  function report(label, r) {
    const d = r.data || {};
    rememberTicket(d.ticket);
    const ack = typeof d.elapsed_ms === 'number' && Number.isFinite(d.elapsed_ms) ? `${Math.round(d.elapsed_ms)} ms` : 'unknown';
    if (r.ok) {
      const details = resultDetails(d);
      finish('ok', `Done: ${label}${details ? ` (${details})` : ''} (server acknowledgement ${ack}; client total ${Math.round(r.ms)} ms)`);
    } else {
      const code = d.code || (d.status && d.status !== 'done' ? d.status : '') || (r.http ? `http_${r.http}` : 'no_server');
      const error = oneLine(d.error || failedDetail(d), 300) || 'unknown error';
      finish('error', `Failed: ${error} (${code}). Action: ${label}.`);
    }
  }

  /** Pause, resume, release, emergency stop: immediate, answered with a Status object. */
  async function control(label, path, body, dropQueued) {
    try {
      if (dropQueued) {
        queue.gen += 1;
        pass.text = '';
        clearTimeout(pass.timer);
        pass.timer = 0;
      }
      setResult('busy', `Working: ${label}...`);
      const r = await request('POST', API + path, body || {});
      if (r.ok && r.data && (r.data.agent || r.data.link)) applyRestStatus(r.data);
      report(label, r);
      return r;
    } catch (err) {
      finish('error', `Failed: ${oneLine(err && err.message) || 'unexpected error'} (client_error). Action: ${label}.`);
      return null;
    }
  }

  // ---------------------------------------------------------------- actions --
  function clickAt(p, button, double, observation) {
    const b = BUTTONS.includes(button) ? button : 'left';
    showMarker(p);
    if (double) {
      return act(`${b === 'left' ? '' : `${b} `}double-click at ${describePoint(p)}`, '/double_click', { x: p.x, y: p.y, button: b }, { observation });
    }
    return act(`${b} click at ${describePoint(p)}`, '/click', { x: p.x, y: p.y, button: b }, { observation });
  }

  function scrollAt(p, direction, amount, observation) {
    const body = { direction, amount };
    if (p) { body.x = p.x; body.y = p.y; }
    const notches = `${amount} notch${amount === 1 ? '' : 'es'}`;
    return act(`scroll ${direction} ${notches}${p ? ` at ${describePoint(p)}` : ''}`, '/scroll', body, { observation });
  }

  function dragBetween(a, b, observation) {
    showMarker(b);
    return act(`drag from ${describePoint(a)} to ${describePoint(b)}`, '/drag', { x1: a.x, y1: a.y, x2: b.x, y2: b.y, button: 'left' }, { observation });
  }

  function readNumber(id) {
    const el = $(id);
    if (el.validity && el.validity.badInput) return NaN;
    const s = el.value.trim();
    return s === '' ? NaN : Number(s);
  }
  function isPercent(v) { return Number.isFinite(v) && v >= 0 && v <= 100; }

  /** {x, y} from two percent fields, or null after explaining what is wrong. */
  function readPoint(xId, yId, what) {
    const x = readNumber(xId);
    const y = readNumber(yId);
    if (!isPercent(x) || !isPercent(y)) {
      notSent(`fill ${what} with numbers from 0 to 100 (percent of the remote screen), or click the picture`);
      return null;
    }
    return { x: round2(x), y: round2(y) };
  }
  const fieldEmpty = (id) => $(id).value.trim() === '' && !($(id).validity && $(id).validity.badInput);

  function clickFromForm(kind) {
    const p = readPoint('clickX', 'clickY', 'X and Y');
    if (!p) return;
    if (!canUsePicture(kind === 'move' ? 'moving the pointer' : 'clicking')) return;
    if (kind === 'move') {
      showMarker(p);
      act(`pointer move to ${describePoint(p)}`, '/move', { x: p.x, y: p.y });
      return;
    }
    const button = kind === 'right' ? 'right' : $('clickButton').value;
    clickAt(p, button, kind === 'double');
  }

  function maxTimeout() {
    const v = Number(view.limits.max_timeout_ms);
    return Number.isFinite(v) && v > 0 ? v : 120000;
  }
  function maxChars() {
    const v = Number(view.limits.max_text_chars);
    return Number.isFinite(v) && v > 0 ? v : 5000;
  }
  const typingTimeout = (text) => Math.min(maxTimeout(), 30000 + charCount(text) * 150);

  function doType() {
    const box = $('typeText');
    const text = box.value;
    if (!text) { notSent('write the text in "Text to type" first'); box.focus(); return; }
    const n = charCount(text);
    if (n > maxChars()) { notSent(`the text has ${n} characters; the limit is ${maxChars()}`); return; }
    const enter = $('typeEnter').checked;
    const actions = [{ type: 'type', text, layout: $('typeLayout').value, speed: $('typeSpeed').value }];
    if (enter) actions.push({ type: 'key', keys: 'enter' });
    const label = `typing ${plural(n, 'character')}${enter ? ' then Enter' : ''}`;
    act(label, '/actions', { actions }, { timeoutMs: typingTimeout(text) }).then((r) => {
      if (r && r.ok && box.value === text) box.value = ''; // typed: do not type it twice by accident
    });
  }

  /** "ctrl+c, win+r" -> ["ctrl+c", "win+r"]; a comma right after "+" (or alone) is the comma key. */
  function splitCombos(text) {
    const out = [];
    let cur = '';
    for (const ch of String(text)) {
      if (ch === ',') {
        const t = cur.trim();
        if (t === '' || t.endsWith('+')) { cur += ch; continue; }
        out.push(t);
        cur = '';
        continue;
      }
      cur += ch;
    }
    if (cur.trim()) out.push(cur.trim());
    return out;
  }

  function pressKeys(text) {
    const combos = splitCombos(text);
    if (!combos.length) { notSent('write the keys to press, for example ctrl+c or enter'); return null; }
    return act(`key press ${combos.join(', ')}`, '/key', { keys: combos.length === 1 ? combos[0] : combos });
  }

  function doScroll(direction) {
    const amount = readNumber('scrollAmount');
    if (!Number.isInteger(amount) || amount < 1 || amount > 50) {
      notSent('"Notches" must be a whole number from 1 to 50');
      return;
    }
    let p = null;
    if (!fieldEmpty('clickX') && !fieldEmpty('clickY')) {
      p = readPoint('clickX', 'clickY', 'X and Y (or empty both to scroll where the pointer is)');
      if (!p) return;
    }
    if (!canUsePicture('scrolling')) return;
    scrollAt(p, direction, amount);
  }

  function doDrag() {
    const a = readPoint('dragX1', 'dragY1', 'From X and From Y');
    if (!a) return;
    const b = readPoint('dragX2', 'dragY2', 'To X and To Y');
    if (!b) return;
    if (!canUsePicture('dragging')) return;
    dragBetween(a, b);
  }

  // ---------------------------------------------------------------- zoom --
  const zoom = { open: false, busy: false, cx: 50, cy: 50, x0: 37.5, y0: 37.5, src: null, at: '', live: false, raf: 0,
    observation: null, fetchedAt: 0, ageMs: 0, freshness: 'unknown', sourceAgeMs: null };
  const zoomOrigin = (c) => clamp(c - ZOOM_SPAN / 2, 0, 100 - ZOOM_SPAN);
  const zoomSpan = (axis) => zoom.src && zoom.src.roi
    ? (axis === 'x' ? zoom.src.roi.width / zoom.src.fullW : zoom.src.roi.height / zoom.src.fullH) * 100 : ZOOM_SPAN;

  async function bitmapFrom(source) {
    if (typeof createImageBitmap === 'function') {
      try {
        const b = await createImageBitmap(source);
        return { image: b, w: b.width, h: b.height };
      } catch { /* fall through */ }
    }
    if (source instanceof Blob) {
      const url = URL.createObjectURL(source);
      const im = new Image();
      im.src = url;
      try {
        await im.decode();
        return { image: im, w: im.naturalWidth, h: im.naturalHeight, url };
      } catch {
        URL.revokeObjectURL(url);
        return null;
      }
    }
    if (source instanceof HTMLImageElement && source.naturalWidth) {
      // copy it, so the next picture refresh does not change the snapshot
      const c = document.createElement('canvas');
      c.width = source.naturalWidth;
      c.height = source.naturalHeight;
      const ctx = c.getContext('2d');
      if (!ctx) return null;
      ctx.drawImage(source, 0, 0);
      return { image: c, w: c.width, h: c.height };
    }
    return null;
  }

  async function fullFrame(center) {
    try {
      let roi = null;
      if (center && pic.fullW && pic.fullH) {
        const width = Math.max(1, Math.round(pic.fullW * ZOOM_SPAN / 100));
        const height = Math.max(1, Math.round(pic.fullH * ZOOM_SPAN / 100));
        roi = { x: Math.min(pic.fullW - width, Math.round(zoomOrigin(center.x) * pic.fullW / 100)),
          y: Math.min(pic.fullH - height, Math.round(zoomOrigin(center.y) * pic.fullH / 100)), width, height };
      }
      const query = `format=png&fresh=1${roi ? `&roi=${roi.x},${roi.y},${roi.width},${roi.height}` : ''}`;
      const { res, image, url, num, deliveryAge } = await loadScreenshot(query);
      const cropWidth = num('X-Crop-Width');
      roi = cropWidth !== null ? { x: num('X-Crop-X'), y: num('X-Crop-Y'), width: cropWidth, height: num('X-Crop-Height') } : null;
      const ageMs = (num('X-Frame-Age-Ms') || 0) + deliveryAge;
      const sourceAge = num('X-Source-Age-Ms');
      const freshness = res.headers.get('X-Frame-Freshness');
      return { image, url, w: image.naturalWidth, h: image.naturalHeight, roi,
        fullW: num('X-Screen-Width') || pic.fullW, fullH: num('X-Screen-Height') || pic.fullH,
        observation: { observation_id: res.headers.get('X-Observation-Id') || undefined, control_epoch: res.headers.get('X-Control-Epoch') || undefined },
        fetchedAt: performance.now(), ageMs, freshness: ['fresh', 'stale'].includes(freshness) ? freshness : 'unknown',
        sourceAgeMs: sourceAge === null ? null : sourceAge + deliveryAge };
    } catch {
      return null;
    }
  }

  function releaseZoomSource() {
    const s = zoom.src;
    zoom.src = null;
    if (!s) return;
    try { if (s.image && typeof s.image.close === 'function') s.image.close(); } catch { /* closed */ }
    if (s.url) URL.revokeObjectURL(s.url);
  }

  async function openZoom(center, automatic) {
    let cx = center ? center.x : 50;
    let cy = center ? center.y : 50;
    let note = '';
    if (!center && (!fieldEmpty('clickX') || !fieldEmpty('clickY'))) {
      const p = readPoint('clickX', 'clickY', 'X and Y');
      if (!p) return;
      cx = p.x;
      cy = p.y;
    } else if (!center) {
      note = '; X and Y were empty, so it shows the centre';
    }
    if (zoom.busy) return;
    zoom.busy = true;
    const where = describePoint({ x: cx, y: cy });
    if (!automatic) setResult('busy', `Working: zoom around ${where}...`);
    try {
      let src = await fullFrame({ x: cx, y: cy });
      let live = false;
      if (!src && pic.shown) {
        const observation = currentObservation();
        const fetchedAt = pic.fetchedAt;
        const ageMs = pic.ageMs;
        const freshness = pic.freshness;
        const sourceAgeMs = pic.sourceAgeMs;
        src = await bitmapFrom($('screen'));
        if (src && observation.observation_id !== (pic.observationId || undefined)) {
          if (typeof src.image.close === 'function') src.image.close();
          if (src.url) URL.revokeObjectURL(src.url);
          src = null; // the fallback changed while copying; never bind it to another observation
        }
        live = !!src;
        if (src) Object.assign(src, { observation, fetchedAt, ageMs, freshness, sourceAgeMs });
      }
      if (!src || !src.w || !src.h) {
        finish('error', `Failed: there is no picture to zoom into (no_screen). Action: zoom around ${where}.`);
        return;
      }
      releaseZoomSource();
      Object.assign(zoom, { src, live, cx, cy,
        x0: src.roi ? src.roi.x / src.fullW * 100 : zoomOrigin(cx),
        y0: src.roi ? src.roi.y / src.fullH * 100 : zoomOrigin(cy), at: timeStamp(), open: true,
        observation: src.observation, fetchedAt: src.fetchedAt, ageMs: src.ageMs || 0,
        freshness: src.freshness, sourceAgeMs: src.sourceAgeMs });
      $('zoomPanel').hidden = false;
      placeZoomBox();
      captionZoom();
      drawZoom();
      if (live) note += '; the full-size picture failed, so the live picture is magnified';
      if (!automatic) {
        finish('ok', `Done: zoom around ${where}${note}`);
        $('zoomPanel').scrollIntoView({ block: 'nearest' });
      }
    } finally {
      zoom.busy = false;
    }
  }

  function closeZoom() {
    zoom.open = false;
    $('zoomPanel').hidden = true;
    $('zoomBox').hidden = true;
    releaseZoomSource();
  }

  function placeZoomBox() {
    const box = $('zoomBox');
    box.style.left = `${zoom.x0}%`;
    box.style.top = `${zoom.y0}%`;
    box.style.width = `${zoomSpan('x')}%`;
    box.style.height = `${zoomSpan('y')}%`;
    box.hidden = false;
  }

  function captionZoom() {
    const x1 = zoom.x0 + zoomSpan('x');
    const y1 = zoom.y0 + zoomSpan('y');
    setText($('zoomCaption'),
      `Frozen detail snapshot taken at ${zoom.at}, showing X ${fmtNum(zoom.x0)} to ${fmtNum(x1)} % and Y ${fmtNum(zoom.y0)} to ${fmtNum(y1)} % ` +
      '(rulers in percent of the full screen, the ring marks X/Y). It does not refresh: press "Zoom around X/Y" again to update it. ' +
      'Clicking it clicks the remote PC at that spot; right-clicking it right-clicks.');
  }

  function forEachStep(origin, step, fn, span) {
    const first = Math.ceil(origin / step - 1e-9);
    const last = Math.floor((origin + span) / step + 1e-9);
    for (let k = first; k <= last; k++) fn(Math.round(k * step * 100) / 100);
  }
  const isMultiple = (v, step) => Math.abs(v / step - Math.round(v / step)) < 1e-6;
  const tickText = (v) => (Number.isInteger(v) ? String(v) : v.toFixed(1));

  function drawZoom() {
    if (!zoom.open || !zoom.src) return;
    const canvas = $('zoomView');
    const cssW = Math.max(160, Math.floor(canvas.getBoundingClientRect().width || canvas.parentElement.clientWidth || 600));
    const dpr = clamp(window.devicePixelRatio || 1, 1, 3);
    const { image, w, h } = zoom.src;
    const cw = Math.max(1, Math.round(cssW * dpr));
    const ch = Math.max(1, Math.round(cssW * (h / w) * dpr));
    if (canvas.width !== cw) canvas.width = cw;
    if (canvas.height !== ch) canvas.height = ch;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.save();
    ctx.imageSmoothingEnabled = false; // show real pixels for precise aiming
    ctx.fillStyle = '#000';
    ctx.fillRect(0, 0, cw, ch);
    if (zoom.src.roi) ctx.drawImage(image, 0, 0, w, h, 0, 0, cw, ch);
    else ctx.drawImage(image, (zoom.x0 / 100) * w, (zoom.y0 / 100) * h, (w * ZOOM_SPAN) / 100, (h * ZOOM_SPAN) / 100, 0, 0, cw, ch);

    const spanX = zoomSpan('x');
    const spanY = zoomSpan('y');
    const ppx = cw / spanX; // canvas pixels per percent of the full source
    const ppy = ch / spanY;
    const cssStep = Math.min(ppx, ppy) / dpr;
    const labelStep = cssStep >= 32 ? 1 : cssStep >= 14 ? 2.5 : 5;
    const top = Math.round(18 * dpr);
    const left = Math.round(36 * dpr);
    const lw = Math.max(1, Math.round(dpr));
    const xAt = (v) => Math.round((v - zoom.x0) * ppx) + 0.5;
    const yAt = (v) => Math.round((v - zoom.y0) * ppy) + 0.5;

    // faint guide lines at each labelled value: a dark line beside a light one, visible on any picture
    ctx.lineWidth = lw;
    const line = (color, x1, y1, x2, y2) => {
      ctx.strokeStyle = color;
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x2, y2);
      ctx.stroke();
    };
    forEachStep(zoom.x0, labelStep, (v) => {
      const x = xAt(v);
      line('rgba(0, 0, 0, 0.35)', x + lw, top, x + lw, ch);
      line('rgba(255, 255, 255, 0.4)', x, top, x, ch);
    }, spanX);
    forEachStep(zoom.y0, labelStep, (v) => {
      const y = yAt(v);
      line('rgba(0, 0, 0, 0.35)', left, y + lw, cw, y + lw);
      line('rgba(255, 255, 255, 0.4)', left, y, cw, y);
    }, spanY);

    // ruler bands (full-screen percent)
    ctx.fillStyle = 'rgba(0, 0, 0, 0.8)';
    ctx.fillRect(0, 0, cw, top);
    ctx.fillRect(0, top, left, ch - top);
    ctx.strokeStyle = '#ffffff';
    ctx.fillStyle = '#ffffff';
    ctx.font = `600 ${Math.round(11 * dpr)}px "Segoe UI", system-ui, sans-serif`;
    ctx.textBaseline = 'top';
    forEachStep(zoom.x0, 0.5, (v) => {
      const x = xAt(v);
      if (x < left) return;
      const major = isMultiple(v, labelStep);
      ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x, top - (major ? top * 0.5 : top * 0.25)); ctx.stroke();
      if (major) ctx.fillText(tickText(v), x + 2 * dpr, 2 * dpr);
    }, spanX);
    ctx.textAlign = 'right';
    forEachStep(zoom.y0, 0.5, (v) => {
      const y = yAt(v);
      if (y < top) return;
      const major = isMultiple(v, labelStep);
      ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(left - (major ? 8 * dpr : 4 * dpr), y); ctx.stroke();
      if (major) ctx.fillText(tickText(v), left - 3 * dpr, y + 2 * dpr);
    }, spanY);
    ctx.textAlign = 'center';
    ctx.fillText('%', left / 2, 2 * dpr);

    // ring at X/Y
    const tx = (zoom.cx - zoom.x0) * ppx;
    const ty = (zoom.cy - zoom.y0) * ppy;
    const r = 7 * dpr;
    [['#000000', 4 * dpr], ['#ffffff', 1.5 * dpr]].forEach(([color, width]) => {
      ctx.strokeStyle = color;
      ctx.lineWidth = width;
      ctx.beginPath();
      ctx.arc(tx, ty, r, 0, Math.PI * 2);
      ctx.moveTo(tx - r * 2, ty); ctx.lineTo(tx - r, ty);
      ctx.moveTo(tx + r, ty); ctx.lineTo(tx + r * 2, ty);
      ctx.moveTo(tx, ty - r * 2); ctx.lineTo(tx, ty - r);
      ctx.moveTo(tx, ty + r); ctx.lineTo(tx, ty + r * 2);
      ctx.stroke();
    });
    ctx.restore();
  }

  function scheduleZoomDraw() {
    if (!zoom.open || zoom.raf) return;
    zoom.raf = requestAnimationFrame(() => { zoom.raf = 0; drawZoom(); });
  }

  function zoomPoint(e) {
    const r = $('zoomView').getBoundingClientRect();
    if (!r.width || !r.height) return null;
    const fx = (e.clientX - r.left) / r.width;
    const fy = (e.clientY - r.top) / r.height;
    if (fx < 0 || fx > 1 || fy < 0 || fy > 1) return null;
    return { x: round2(clamp(zoom.x0 + fx * zoomSpan('x'), 0, 100)), y: round2(clamp(zoom.y0 + fy * zoomSpan('y'), 0, 100)) };
  }

  function bindZoom() {
    const canvas = $('zoomView');
    let gesture = null;
    canvas.addEventListener('pointerdown', (e) => {
      const p = zoom.open ? zoomPoint(e) : null;
      gesture = p ? { p, button: e.button, observation: zoom.observation,
        fetchedAt: zoom.fetchedAt, ageMs: zoom.ageMs, freshness: zoom.freshness, sourceAgeMs: zoom.sourceAgeMs } : null;
    });
    canvas.addEventListener('pointercancel', () => { gesture = null; });
    const clickZoom = (e, button) => {
      if (!zoom.open) return;
      const seen = gesture && gesture.button === e.button ? gesture : zoom;
      gesture = null;
      const zoomAge = Math.max(0, performance.now() - seen.fetchedAt) + (seen.ageMs || 0);
      const sourceStale = seen.freshness === 'stale' ||
        (seen.sourceAgeMs !== null && seen.sourceAgeMs !== undefined && seen.sourceAgeMs >= STALE_MS);
      if (sourceStale || zoomAge >= observationTtlMs()) {
        notSent('the detail snapshot is stale; update the zoom before clicking');
        return;
      }
      if (!seen.observation || !seen.observation.observation_id) {
        notSent('the detail snapshot has no valid observation; update the zoom before clicking');
        return;
      }
      const p = seen.p || zoomPoint(e);
      if (!p) return;
      fillClick(p);
      zoom.cx = p.x;
      zoom.cy = p.y;
      drawZoom();
      clickAt(p, button, false, seen.observation);
    };
    canvas.addEventListener('click', (e) => { if (e.button === 0) clickZoom(e, 'left'); });
    canvas.addEventListener('contextmenu', (e) => { e.preventDefault(); clickZoom(e, 'right'); });
    canvas.addEventListener('dblclick', (e) => e.preventDefault());
    canvas.addEventListener('pointermove', (e) => {
      const p = zoom.open ? zoomPoint(e) : null;
      if (!p) { clearReadout(); return; }
      setText(readout(), `zoom: x ${p.x.toFixed(2)} %, y ${p.y.toFixed(2)} %`);
    });
    canvas.addEventListener('pointerleave', clearReadout);
    $('zoomClose').addEventListener('click', closeZoom);
    if (typeof ResizeObserver === 'function') new ResizeObserver(scheduleZoomDraw).observe($('zoomPanel'));
    else window.addEventListener('resize', scheduleZoomDraw);
  }

  // ---------------------------------------------------------------- passthrough --
  const PASS_KEYS = {
    Enter: 'enter', Escape: 'esc', Esc: 'esc', Tab: 'tab', Backspace: 'backspace', Delete: 'delete',
    Insert: 'insert', Home: 'home', End: 'end', PageUp: 'pageup', PageDown: 'pagedown',
    ArrowUp: 'arrowup', ArrowDown: 'arrowdown', ArrowLeft: 'arrowleft', ArrowRight: 'arrowright',
    Up: 'arrowup', Down: 'arrowdown', Left: 'arrowleft', Right: 'arrowright',
    ' ': 'space', Spacebar: 'space', CapsLock: 'capslock', PrintScreen: 'printscreen',
    ScrollLock: 'scrolllock', Pause: 'pause', NumLock: 'numlock', ContextMenu: 'menu', Apps: 'menu',
  };
  const PUNCT_NAMES = {
    '-': 'minus', '=': 'equal', '[': 'bracketleft', ']': 'bracketright', '\\': 'backslash',
    ';': 'semicolon', "'": 'quote', '`': 'backquote', ',': 'comma', '.': 'period', '/': 'slash',
  };
  const CODE_NAMES = {
    Minus: 'minus', Equal: 'equal', BracketLeft: 'bracketleft', BracketRight: 'bracketright',
    Backslash: 'backslash', Semicolon: 'semicolon', Quote: 'quote', Backquote: 'backquote',
    Comma: 'comma', Period: 'period', Slash: 'slash', IntlBackslash: 'intlbackslash', Space: 'space',
    NumpadEnter: 'numenter', NumpadAdd: 'numadd', NumpadSubtract: 'numsubtract',
    NumpadMultiply: 'nummultiply', NumpadDivide: 'numdivide', NumpadDecimal: 'numdecimal',
  };
  const MODIFIER_ONLY = new Set(['Control', 'Shift', 'Alt', 'Meta', 'AltGraph', 'OS', 'Hyper', 'Super', 'Fn', 'FnLock', 'Symbol', 'SymbolLock']);
  const pass = { text: '', timer: 0 };

  function codeName(code) {
    let m = /^Key([A-Z])$/.exec(code || '');
    if (m) return m[1].toLowerCase();
    m = /^Digit(\d)$/.exec(code || '');
    if (m) return m[1];
    m = /^Numpad(\d)$/.exec(code || '');
    if (m) return `num${m[1]}`;
    return CODE_NAMES[code] || '';
  }

  /** tech_doc §5 key name for a keydown, or '' when there is none. */
  function passKeyName(e) {
    const key = e.key || '';
    if (/^F([1-9]|1\d|2[0-4])$/.test(key)) return key.toLowerCase();
    if (PASS_KEYS[key]) return PASS_KEYS[key];
    if ([...key].length === 1) {
      const lower = key.toLowerCase();
      if (/^[a-z0-9]$/.test(lower)) return lower;
      if (PUNCT_NAMES[key]) return PUNCT_NAMES[key];
    }
    return codeName(e.code); // shifted symbols and other layouts: the physical key
  }

  function passCombo(e, name, altGr) {
    const parts = [];
    if (e.ctrlKey && !altGr) parts.push('ctrl');
    if (e.shiftKey) parts.push('shift');
    if (e.altKey && !altGr) parts.push('alt');
    if (altGr) parts.push('altgr');
    if (e.metaKey) parts.push('win');
    parts.push(name);
    return parts.join('+');
  }

  function passSent(text) { setText($('passthroughSent'), text); }

  function flushPassText() {
    clearTimeout(pass.timer);
    pass.timer = 0;
    const text = pass.text;
    pass.text = '';
    if (!text) return;
    const chars = [...text];
    const max = maxChars();
    const layout = $('typeLayout').value;
    const speed = $('typeSpeed').value;
    for (let i = 0; i < chars.length; i += max) {
      const chunk = chars.slice(i, i + max).join('');
      act(`typing ${plural(charCount(chunk), 'character')} from the passthrough`, '/type',
        { text: chunk, layout, speed }, { timeoutMs: typingTimeout(chunk) });
    }
    passSent(`Last sent: text "${preview(text)}"`);
  }

  function queuePassText(text) {
    if (!text) return;
    pass.text += text;
    clearTimeout(pass.timer);
    pass.timer = setTimeout(flushPassText, 80); // one /type call for a burst of characters
  }

  function passKey(combo, repeat) {
    if (repeat && queue.size > 8) return; // a held key must not flood the queue
    flushPassText(); // text typed before this key goes first
    passSent(`Last sent: key press ${combo}`);
    act(`key press ${combo} from the passthrough`, '/key', { keys: combo });
  }

  function onPassKeyDown(e) {
    if (e.isComposing || e.keyCode === 229) return;
    const key = e.key || '';
    if (MODIFIER_ONLY.has(key) || key === 'Dead' || key === 'Process') return;
    if (key === 'Tab' && e.shiftKey && !e.ctrlKey && !e.altKey && !e.metaKey) return; // leaves the box
    const altGr = typeof e.getModifierState === 'function' && e.getModifierState('AltGraph');
    if ([...key].length === 1 && (altGr || !(e.ctrlKey || e.altKey || e.metaKey))) return; // text: beforeinput sends it
    e.preventDefault();
    const name = passKeyName(e);
    if (!name) {
      passSent(`Not sent: the key "${oneLine(key || e.code || 'unknown', 30)}" has no name LocalKVM Agent knows.`);
      return;
    }
    passKey(passCombo(e, name, altGr), e.repeat);
  }

  function onPassBeforeInput(e) {
    const type = e.inputType || '';
    if (type === 'insertCompositionText') return; // IME: sent when the composition ends
    if (!e.cancelable) return;                    // the input handler picks the text up
    e.preventDefault();                           // the box stays empty
    if (type === 'insertLineBreak' || type === 'insertParagraph') { passKey('enter', false); return; }
    if (!type.startsWith('insert')) return;       // deletions etc.: keys were sent from keydown
    let text = typeof e.data === 'string' ? e.data : '';
    if (!text && e.dataTransfer) {
      try { text = e.dataTransfer.getData('text/plain'); } catch { text = ''; }
    }
    queuePassText(text);
  }

  function takePassValue() {
    const box = $('passthrough');
    if (box.value) {
      queuePassText(box.value);
      box.value = '';
    }
  }

  function bindPassthrough() {
    const box = $('passthrough');
    box.addEventListener('keydown', onPassKeyDown);
    box.addEventListener('beforeinput', onPassBeforeInput);
    box.addEventListener('input', (e) => { if (!e.isComposing) takePassValue(); });
    box.addEventListener('compositionend', () => setTimeout(takePassValue, 0));
    box.addEventListener('paste', (e) => {
      e.preventDefault();
      let text = '';
      try { text = e.clipboardData ? e.clipboardData.getData('text/plain') : ''; } catch { text = ''; }
      queuePassText(text);
    });
    box.addEventListener('drop', (e) => {
      e.preventDefault();
      let text = '';
      try { text = e.dataTransfer ? e.dataTransfer.getData('text/plain') : ''; } catch { text = ''; }
      queuePassText(text);
    });
    box.addEventListener('blur', flushPassText);
  }

  // ---------------------------------------------------------------- local capture --
  // Fallback when no LocalKVM Agent window provides frames: this page opens the capture card and
  // answers frame requests itself (frame.js).
  const CAPTURE_HINT = /capture|hdmi|usb video|uvc|cam ?link|elgato|ms21\d\d|macrosilicon|grabber|usb3|avermedia|magewell|ezcap|video capture|game capture|av to usb/i;
  const WEBCAM_HINT = /integrated|webcam|facetime|front|rear|ir camera|user facing|virtual|obs|droidcam|snap camera|nvidia broadcast/i;
  const local = { stream: null, track: null, label: '', starting: false };

  async function listCameras() {
    try {
      return (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === 'videoinput');
    } catch {
      return [];
    }
  }
  function pickCapture(devices) {
    const named = devices.filter((d) => d.deviceId && d.label);
    const best = named.find((d) => CAPTURE_HINT.test(d.label) && !WEBCAM_HINT.test(d.label))
      || named.find((d) => !WEBCAM_HINT.test(d.label));
    return best ? best.deviceId : '';
  }
  function trackDeviceId(stream) {
    const t = stream && stream.getVideoTracks()[0];
    try { return (t && t.getSettings && t.getSettings().deviceId) || ''; } catch { return ''; }
  }
  function openCamera(deviceId) {
    const v = { width: { ideal: 1920 }, height: { ideal: 1080 }, frameRate: { ideal: 30 } };
    if (deviceId) v.deviceId = { exact: deviceId };
    return navigator.mediaDevices.getUserMedia({ video: v, audio: false });
  }
  function describeMediaError(err) {
    const name = err && err.name;
    if (name === 'NotAllowedError' || name === 'SecurityError') return 'camera access is blocked for this page; allow the camera in the address bar, then try again';
    if (name === 'NotFoundError') return 'no capture card was found on this PC';
    if (name === 'NotReadableError' || name === 'AbortError') return 'the capture card is in use, probably by the LocalKVM Agent window or another app; use that window, or close it and try again';
    if (name === 'OverconstrainedError') return 'the capture card does not offer a usable format';
    return oneLine((err && err.message) || 'the capture card could not start', 200);
  }

  async function fillCaptureDevices() {
    const sel = $('captureDevice');
    const devices = await listCameras();
    sel.textContent = '';
    devices.forEach((d, i) => sel.append(new Option(d.label || `Camera ${i + 1}`, d.deviceId)));
    const current = trackDeviceId(local.stream);
    if (current) sel.value = current;
  }

  function renderLocalCapture() {
    let size = '';
    try {
      const s = local.track && local.track.getSettings ? local.track.getSettings() : {};
      if (s.width && s.height) size = `, ${s.width}×${s.height}`;
    } catch { size = ''; }
    setText($('localCaptureText'),
      `This page is the picture source: "${local.label || 'camera'}"${size}. Keep this tab open; closing it or pressing Stop ends the picture.`);
  }

  async function startLocalCapture(deviceId) {
    if (local.starting) return;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      finish('error', 'Failed: this browser cannot open a capture card on this page (no_media_devices). Action: start the capture here.');
      return;
    }
    local.starting = true;
    setResult('busy', 'Working: starting the capture card on this page...');
    if (!pic.shown) renderNoScreen();
    try {
      stopLocalCapture(true);
      let stream = await openCamera(deviceId);
      if (!deviceId) {
        // Labels are readable once access is granted: switch to the capture card by name.
        const best = pickCapture(await listCameras());
        if (best && best !== trackDeviceId(stream)) {
          try {
            const better = await openCamera(best);
            stream.getTracks().forEach((t) => t.stop());
            stream = better;
          } catch { /* keep the first device */ }
        }
      }
      local.stream = stream;
      local.track = stream.getVideoTracks()[0] || null;
      local.label = local.track ? local.track.label : '';
      if (local.track) local.track.addEventListener('ended', onLocalEnded);
      const vid = $('localVideo');
      vid.srcObject = stream;
      try { await vid.play(); } catch { /* ImageCapture still reads the track */ }
      await fillCaptureDevices();
      $('localCaptureBar').hidden = false;
      renderLocalCapture();
      if (frameLink) frameLink.setCaps(['frames']); // hello caps ['frames'] + video state
      finish('ok', `Done: the capture card "${local.label || 'camera'}" runs on this page, which now provides the picture.`);
      setTimeout(() => refreshPicture(true), 600);
    } catch (err) {
      stopLocalCapture(true);
      finish('error', `Failed: ${describeMediaError(err)} (${(err && err.name) || 'error'}). Action: start the capture here.`);
    } finally {
      local.starting = false;
      if (!pic.shown) renderNoScreen();
      renderScreen();
    }
  }

  function stopLocalCapture(quiet) {
    const had = !!local.stream;
    if (local.stream) local.stream.getTracks().forEach((t) => { try { t.stop(); } catch { /* stopped */ } });
    local.stream = null;
    local.track = null;
    local.label = '';
    const vid = $('localVideo');
    if (vid.srcObject) vid.srcObject = null;
    $('localCaptureBar').hidden = true;
    if (had && frameLink) frameLink.setCaps([]);
    if (had && !quiet) finish('info', 'Done: the capture on this page stopped.');
    if (!pic.shown) renderNoScreen();
  }

  function onLocalEnded() {
    if (!local.track || local.track.readyState !== 'ended') return;
    stopLocalCapture(true);
    finish('error', 'Failed: the capture card on this page stopped (ended). Check its USB cable, then start it again.');
  }

  // ---------------------------------------------------------------- wiring --
  function bindControls() {
    $('gridToggle').addEventListener('change', () => { $('gridOverlay').hidden = !$('gridToggle').checked; });
    $('liveToggle').addEventListener('change', () => { if ($('liveToggle').checked) refreshPicture(true); renderScreen(); });
    $('refreshNow').addEventListener('click', () => refreshPicture(true));
    $('fullScreenPicture').addEventListener('click', async () => {
      try {
        if (document.fullscreenElement) await document.exitFullscreen();
        else await $('screenSection').requestFullscreen();
      } catch { notSent('this browser could not enter full-screen mode'); }
    });
    document.addEventListener('fullscreenchange', () => {
      setText($('fullScreenPicture'), document.fullscreenElement ? 'Exit full screen' : 'Full screen');
    });

    $('doClick').addEventListener('click', () => clickFromForm('click'));
    $('doDoubleClick').addEventListener('click', () => clickFromForm('double'));
    $('doRightClick').addEventListener('click', () => clickFromForm('right'));
    $('doMove').addEventListener('click', () => clickFromForm('move'));
    $('doZoom').addEventListener('click', () => { openZoom().catch(() => {}); });

    $('doType').addEventListener('click', doType);
    $('typeLayout').addEventListener('change', () => { view.layoutTouched = true; });

    $('doKey').addEventListener('click', () => pressKeys($('keyCombo').value));
    $('keyCombo').addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); pressKeys($('keyCombo').value); }
    });
    document.querySelectorAll('button[data-keys]').forEach((b) => {
      b.addEventListener('click', () => pressKeys(b.dataset.keys));
    });

    $('doScrollUp').addEventListener('click', () => doScroll('up'));
    $('doScrollDown').addEventListener('click', () => doScroll('down'));
    $('doDrag').addEventListener('click', doDrag);

    $('doRelease').addEventListener('click', () => control('release all keys and buttons', '/release', {}, true));
    $('pauseBtn').addEventListener('click', () => control('pause the agent', '/pause', { reason: 'Paused from the agent console' }, true));
    $('resumeBtn').addEventListener('click', () => control('resume the agent', '/resume', {}, false));
    $('stopArm').addEventListener('change', () => { $('doStop').disabled = !$('stopArm').checked; });
    $('doStop').addEventListener('click', () => {
      if (!$('stopArm').checked) { notSent('tick "I understand: the ESP32 locks until someone resets it" first'); return; }
      $('stopArm').checked = false;
      $('doStop').disabled = true;
      control('emergency stop', '/emergency_stop', { confirm: true }, true);
    });

    $('startLocalCapture').addEventListener('click', () => startLocalCapture(''));
    $('stopLocalCapture').addEventListener('click', () => stopLocalCapture(false));
    $('captureDevice').addEventListener('change', () => startLocalCapture($('captureDevice').value));
  }

  function init() {
    setText($('versionText'), /^\{\{/.test(VERSION) ? '' : VERSION);
    $('gridOverlay').hidden = !$('gridToggle').checked;
    $('doStop').disabled = !$('stopArm').checked;
    // never leave an uncaught rejection: show it where agents look
    window.addEventListener('unhandledrejection', (e) => {
      e.preventDefault();
      setResult('error', `Failed: ${oneLine(e.reason && e.reason.message ? e.reason.message : e.reason, 200) || 'unexpected error'} (client_error).`);
    });
    bindPicture();
    bindZoom();
    bindPassthrough();
    bindControls();
    renderHeader();
    renderScreen();
    wsConnect();
    pollStatus();
    setInterval(pollStatus, STATUS_MS);
    setInterval(refreshPicture, PICTURE_MS);
    setInterval(renderScreen, 250); // stale watchdog runs even if a fetch or decode is stuck
    refreshPicture(true);
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) { refreshPicture(true); pollStatus(); }
    });
    window.addEventListener('pagehide', () => {
      stopLocalCapture(true);
      if (pic.url) URL.revokeObjectURL(pic.url);
    });
  }

  init();
})();
