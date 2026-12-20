/* LocalKVM viewer: capture-card video, keyboard and mouse capture, session controls. */
'use strict';

(() => {
  const HID = window.LKVM_HID;
  const $ = (id) => document.getElementById(id);
  const TOKEN = document.querySelector('meta[name="kvm-token"]').content;
  const VERSION = document.querySelector('meta[name="kvm-version"]').content;

  // ------------------------------------------------------------------ preferences --
  // Per-viewer conveniences only; the app works the same when browser storage is unavailable.
  const store = {
    get(key, fallback) {
      try {
        const raw = localStorage.getItem('lkvm.' + key);
        return raw === null ? fallback : JSON.parse(raw);
      } catch { return fallback; }
    },
    set(key, value) {
      try { localStorage.setItem('lkvm.' + key, JSON.stringify(value)); } catch { /* storage off */ }
    },
  };
  const DEFAULT_PREFS = {
    scale: 'fit', mouse: 'abs', cursor: 'dot', sharp: false, scroll: 100, invert: false, altgr: true,
    winKey: 'fullscreen', typeLayout: 'us', typeSpeed: 'normal', calib: [0, 0, 100, 100],
    videoDevice: '', videoLabel: '', videoFormat: '1920x1080@60', sound: false, details: false,
  };
  const prefs = Object.assign({}, DEFAULT_PREFS, store.get('prefs', {}));
  if (!Array.isArray(prefs.calib) || prefs.calib.length !== 4) prefs.calib = [0, 0, 100, 100];
  const savePrefs = () => store.set('prefs', prefs);

  // ------------------------------------------------------------------ helpers -------
  const fmtMs = (v) => (v == null ? '' : v < 10 ? v.toFixed(1) + ' ms' : Math.round(v) + ' ms');
  const stamp = () => {
    const d = new Date();
    const p = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}-${p(d.getMinutes())}-${p(d.getSeconds())}`;
  };
  function download(blob, name) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = name;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }
  function setState(el, state, text) {
    el.dataset.state = state;
    const label = el.querySelector('span:last-child');
    if (label) label.textContent = text;
  }

  const recentToasts = new Map();
  function toast(text, level = 'info', opts = {}) {
    const now = Date.now();
    if (recentToasts.get(text) > now - 3000) return null;
    recentToasts.set(text, now);
    const box = $('toasts');
    const el = document.createElement('div');
    el.className = 'toast';
    el.dataset.level = level;
    const span = document.createElement('span');
    span.textContent = text;
    el.append(span);
    if (opts.action) {
      const b = document.createElement('button');
      b.type = 'button';
      b.textContent = opts.action.label;
      b.addEventListener('click', () => { opts.action.run(); el.remove(); });
      el.append(b);
    }
    box.append(el);
    const ms = opts.ms ?? (level === 'error' ? 7000 : 4500);
    if (ms > 0) setTimeout(() => el.remove(), ms);
    while (box.children.length > 4) box.firstElementChild.remove();
    return el;
  }

  // ------------------------------------------------------------------ helper bridge --
  const bridge = {
    ws: null, open: false, attempts: 0, handlers: new Map(),
    on(type, fn) {
      if (!this.handlers.has(type)) this.handlers.set(type, []);
      this.handlers.get(type).push(fn);
    },
    emit(type, msg) { (this.handlers.get(type) || []).forEach((fn) => fn(msg)); },
    connect() {
      let ws;
      try {
        const wsProto = location.protocol === 'https:' ? 'wss:' : 'ws:';
        ws = new WebSocket(`${wsProto}//${location.host}/ws?token=${encodeURIComponent(TOKEN)}`);
      } catch { setTimeout(() => this.connect(), 1000); return; }
      this.ws = ws;
      ws.onopen = () => { this.open = true; this.attempts = 0; this.emit('open'); };
      ws.onmessage = (ev) => {
        let msg;
        try { msg = JSON.parse(ev.data); } catch { return; }
        if (msg && typeof msg.t === 'string') this.emit(msg.t, msg);
      };
      ws.onclose = () => {
        const was = this.open;
        this.open = false;
        this.ws = null;
        this.emit('close', { was });
        const delay = Math.min(4000, 250 * 2 ** this.attempts++);
        setTimeout(() => this.connect(), delay);
      };
      ws.onerror = () => { /* onclose follows */ };
    },
    send(msg) {
      if (this.open && this.ws && this.ws.readyState === 1) {
        this.ws.send(JSON.stringify(msg));
        return true;
      }
      return false;
    },
    sendBinary(buf) {
      if (this.open && this.ws && this.ws.readyState === 1) {
        this.ws.send(buf);
        return true;
      }
      return false;
    },
    async api(path, body) {
      const res = await fetch(path, {
        method: body === undefined ? 'GET' : 'POST',
        headers: { 'X-KVM-Token': TOKEN, 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body),
        cache: 'no-store',
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `The helper answered ${res.status}`);
      return data;
    },
  };

  let serverState = null;
  let linkStatus = { state: 'off', text: 'Not set up', hid: false, rtt: null, counters: {} };

  // ------------------------------------------------------------------ video ----------
  const PRESETS = [
    [3840, 2160, 30], [2560, 1440, 60], [2560, 1440, 30], [1920, 1080, 60], [1920, 1080, 30],
    [1600, 900, 60], [1280, 720, 60], [1280, 720, 30], [1024, 768, 60], [800, 600, 60],
  ];
  const fmtKey = (w, h, f) => `${w}x${h}@${f}`;
  function parseFormat(key) {
    const m = /^(\d{3,5})x(\d{3,5})@(\d{1,3})$/.exec(key || '');
    return m ? [Number(m[1]), Number(m[2]), Number(m[3])] : [1920, 1080, 60];
  }
  const CAPTURE_HINT = /capture|hdmi|usb video|uvc|cam ?link|elgato|ms21\d\d|macrosilicon|grabber|usb3|avermedia|magewell|ezcap|video capture|game capture|av to usb/i;
  const WEBCAM_HINT = /integrated|webcam|facetime|front|rear|ir camera|user facing|virtual|obs|droidcam|snap camera|nvidia broadcast/i;

  const preview = $('preview');
  const screen = $('screen');
  const video = {
    stream: null, track: null, devices: [], deviceId: '', error: '', opening: null, fps: 0,
    async enumerate() {
      try {
        const all = await navigator.mediaDevices.enumerateDevices();
        this.devices = all.filter((d) => d.kind === 'videoinput');
      } catch { this.devices = []; }
      return this.devices;
    },
    choose() {
      const devs = this.devices.filter((d) => d.deviceId);
      if (!devs.length) return '';
      const byId = devs.find((d) => d.deviceId === prefs.videoDevice);
      if (byId) return byId.deviceId;
      const byLabel = prefs.videoLabel && devs.find((d) => d.label === prefs.videoLabel);
      if (byLabel) return byLabel.deviceId;
      const capture = devs.find((d) => CAPTURE_HINT.test(d.label) && !WEBCAM_HINT.test(d.label))
        || devs.find((d) => !WEBCAM_HINT.test(d.label));
      return (capture || devs[0]).deviceId;
    },
    async open(deviceId, formatKey) {
      this.stop();
      const [w, h, fps] = parseFormat(formatKey);
      const v = { width: { ideal: w }, height: { ideal: h }, frameRate: { ideal: fps }, resizeMode: 'none' };
      if (deviceId) v.deviceId = { exact: deviceId };
      try {
        this.stream = await navigator.mediaDevices.getUserMedia({ video: v, audio: false });
      } catch (err) {
        if (err && err.name === 'OverconstrainedError' && deviceId) {
          delete v.deviceId;
          this.stream = await navigator.mediaDevices.getUserMedia({ video: v, audio: false });
        } else {
          throw err;
        }
      }
      this.track = this.stream.getVideoTracks()[0];
      this.deviceId = (this.track.getSettings && this.track.getSettings().deviceId) || deviceId;
      this.track.addEventListener('ended', onVideoEnded);
      this.error = '';
      return this.stream;
    },
    stop() {
      if (this.stream) this.stream.getTracks().forEach((t) => t.stop());
      this.stream = null;
      this.track = null;
    },
    settings() { try { return this.track ? this.track.getSettings() : {}; } catch { return {}; } },
    capabilities() {
      try { return this.track && this.track.getCapabilities ? this.track.getCapabilities() : {}; } catch { return {}; }
    },
    label(id) {
      const d = this.devices.find((x) => x.deviceId === (id || this.deviceId));
      return d ? d.label : '';
    },
  };

  function describeMediaError(err) {
    const name = err && err.name;
    if (name === 'NotAllowedError' || name === 'SecurityError') {
      return 'Camera access is blocked for LocalKVM. Allow the camera from the icon at the top of this window, then select Try again.';
    }
    if (name === 'NotFoundError' || name === 'DevicesNotFoundError') return 'No capture card found. Plug it in, then select Try again.';
    if (name === 'NotReadableError' || name === 'TrackStartError' || name === 'AbortError') {
      return 'The capture card is in use by another app, such as OBS, Camera or another capture tool. Close it, then select Try again.';
    }
    if (name === 'OverconstrainedError') return 'The capture card does not offer that format. Choose another format.';
    return 'The capture card could not start: ' + ((err && err.message) || 'unknown error') + '.';
  }

  function activeVideoEl() { return session.active ? screen : preview; }

  function attachStream() {
    const target = activeVideoEl();
    const other = target === screen ? preview : screen;
    if (other.srcObject) other.srcObject = null;
    if (target.srcObject !== video.stream) target.srcObject = video.stream;
    if (video.stream) target.play().catch(() => {});
    startFpsMeter(target);
    reportVideo();
  }

  let fpsToken = 0;
  function startFpsMeter(el) {
    const token = ++fpsToken;
    if (!('requestVideoFrameCallback' in HTMLVideoElement.prototype)) return;
    let count = 0;
    let last = performance.now();
    const tick = (now) => {
      if (token !== fpsToken) return;
      count++;
      if (now - last >= 1000) {
        video.fps = (count * 1000) / (now - last);
        count = 0;
        last = now;
      }
      el.requestVideoFrameCallback(tick);
    };
    el.requestVideoFrameCallback(tick);
  }

  function setPreview(state, text) {
    $('previewBox').dataset.state = state;
    $('previewText').textContent = text || '';
    $('previewRetry').hidden = state !== 'error';
    const stageMsg = $('stageMsg');
    if (state === 'error' || state === 'empty') {
      $('stageMsgText').textContent = text || 'No picture from the capture card.';
      $('stageRetry').hidden = state !== 'error';
      stageMsg.hidden = false;
    } else {
      stageMsg.hidden = true;
    }
  }

  async function openVideo(deviceId, formatKey) {
    setPreview('busy', 'Starting the capture card');
    const job = (async () => {
      await video.open(deviceId, formatKey);
      prefs.videoDevice = video.deviceId;
      await video.enumerate();
      prefs.videoLabel = video.label();
      savePrefs();
      attachStream();
      setPreview('live');
    })();
    video.opening = job;
    try {
      await job;
    } catch (err) {
      video.error = describeMediaError(err);
      setPreview('error', video.error);
    } finally {
      if (video.opening === job) video.opening = null;
      fillDeviceSelect();
      fillFormatSelect();
      renderVideoReadout();
      reportVideo();
    }
  }

  async function initVideo() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setPreview('error', 'This browser cannot read a capture card. Start LocalKVM with Microsoft Edge or Google Chrome.');
      return;
    }
    setPreview('busy', 'Looking for a capture card');
    await video.enumerate();
    const hasLabels = video.devices.some((d) => d.label);
    if (!video.devices.length) {
      setPreview('error', 'No capture card found. Plug it in, then select Try again.');
      fillDeviceSelect();
      return;
    }
    // Without labels the browser has not granted access yet: open any device to ask once,
    // then switch to the capture card by name.
    await openVideo(hasLabels ? video.choose() : '', prefs.videoFormat);
    if (!hasLabels && video.stream) {
      const best = video.choose();
      if (best && best !== video.deviceId) await openVideo(best, prefs.videoFormat);
    }
  }

  function onVideoEnded() {
    if (!video.track || video.track.readyState === 'ended') {
      video.stop();
      setPreview('error', 'The capture card stopped. Check its USB cable, then select Try again.');
      renderVideoReadout();
      reportVideo();
    }
  }

  function fillDeviceSelect() {
    const sel = $('videoDevice');
    sel.textContent = '';
    if (!video.devices.length) {
      sel.append(new Option('No capture device', ''));
      sel.disabled = true;
      return;
    }
    sel.disabled = false;
    video.devices.forEach((d, i) => {
      const opt = new Option(d.label || `Camera ${i + 1}`, d.deviceId);
      sel.append(opt);
    });
    sel.value = video.deviceId || video.choose();
  }

  function fillFormatSelect() {
    const sel = $('videoFormat');
    const caps = video.capabilities();
    const maxW = caps.width && caps.width.max ? caps.width.max : 4096;
    const maxH = caps.height && caps.height.max ? caps.height.max : 2160;
    const maxF = caps.frameRate && caps.frameRate.max ? caps.frameRate.max : 60;
    sel.textContent = '';
    const s = video.settings();
    const options = PRESETS.filter(([w, h, f]) => w <= maxW && h <= maxH && f <= maxF + 1)
      .map(([w, h, f]) => [fmtKey(w, h, f), `${w} × ${h} at ${f} fps`]);
    if (s.width) {
      const fps = Math.round(s.frameRate || 0);
      const now = fmtKey(s.width, s.height, fps);
      if (!options.some((o) => o[0] === now)) options.unshift([now, `${s.width} × ${s.height} at ${fps} fps (current)`]);
    }
    if (!options.length) options.push(['1920x1080@60', '1920 × 1080 at 60 fps']);
    options.forEach(([key, label]) => sel.append(new Option(label, key)));
    sel.value = options.some((o) => o[0] === prefs.videoFormat) ? prefs.videoFormat : options[0][0];
  }

  function renderVideoReadout() {
    const s = video.settings();
    let text = '';
    if (video.stream && s.width) {
      const fps = s.frameRate ? Math.round(s.frameRate) : '';
      text = `Receiving ${s.width} × ${s.height}${fps ? ` at ${fps} fps` : ''}`;
    }
    $('videoReadout').textContent = text;
  }

  // ------------------------------------------------------------------ session --------
  const session = { active: false };
  const stage = $('stage');
  const tally = $('tally');
  const toolbar = $('toolbar');

  const input = {
    mods: 0, keys: [], phantomCtrl: false, ctrlTimer: 0, ctrlAt: -1e9,
    buttons: 0, x: 0.5, y: 0.5, sentX: -1, sentY: -1, raf: 0, relDx: 0, relDy: 0,
    wheelV: 0, wheelH: 0, focused: false, locked: false, kbLocked: false, winHintAt: 0,
    synth: new Map(), synthModBits: 0, synthTimer: 0, // synthetic keys (usage -> modifier bits from event flags)
  };

  // ---- frame relay (system_design §4): this window owns the capture card, so the helper asks
  // it for screenshots on behalf of AI agents. frame.js does the grabbing and the binary reply.
  const frames = window.LKVM_FRAME ? window.LKVM_FRAME.createLink({
    role: 'viewer',
    caps: ['frames'],
    getVideo: () => (video.stream ? activeVideoEl() : null),
    label: () => video.label(),
    sendText: (msg) => bridge.send(msg),
    sendBinary: (buf) => bridge.sendBinary(buf),
  }) : null;
  const reportVideo = () => { if (frames) frames.reportVideo(false); };
  if (frames) { frames.watch(preview); frames.watch(screen); }

  function enterSession() {
    session.active = true;
    $('home').hidden = true;
    $('session').hidden = false;
    document.title = 'LocalKVM Agent session';
    attachStream();
    applyViewPrefs();
    if (prefs.details) toggleDetails(true);
    stage.focus({ preventScroll: true });
    requestAnimationFrame(updateTally);
  }

  function endSession() {
    releaseAllLocal(true);
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    if (document.pointerLockElement) document.exitPointerLock();
    stopRecording();
    closeMenus();
    session.active = false;
    $('session').hidden = true;
    $('home').hidden = false;
    document.title = 'LocalKVM Agent';
    attachStream();
    $('connectBtn').focus();
  }

  // video content rectangle in viewport coordinates (letterboxing removed)
  function contentRect() {
    const r = screen.getBoundingClientRect();
    const vw = screen.videoWidth;
    const vh = screen.videoHeight;
    if (!vw || !vh || prefs.scale === 'stretch') return { left: r.left, top: r.top, width: r.width, height: r.height };
    const s = Math.min(r.width / vw, r.height / vh);
    const w = vw * s;
    const h = vh * s;
    return { left: r.left + (r.width - w) / 2, top: r.top + (r.height - h) / 2, width: w, height: h };
  }

  function mapPoint(e) {
    const r = contentRect();
    const rx = r.width ? (e.clientX - r.left) / r.width : 0.5;
    const ry = r.height ? (e.clientY - r.top) / r.height : 0.5;
    const inside = rx >= 0 && rx <= 1 && ry >= 0 && ry <= 1;
    const cx = Math.min(1, Math.max(0, rx));
    const cy = Math.min(1, Math.max(0, ry));
    const [x0, y0, x1, y1] = prefs.calib.map((v) => v / 100);
    return { x: x0 + cx * (x1 - x0), y: y0 + cy * (y1 - y0), inside };
  }

  function hidOn() { return !!linkStatus.hid && bridge.open; }

  function updateTally() {
    const live = session.active && input.focused && document.hasFocus();
    // 2 px outside the picture, clamped to the visible stage: the line sits on the black bars
    // when there are any, and covers at most 2 px of the picture where there are none.
    const r = contentRect();
    const s = stage.getBoundingClientRect();
    const left = Math.max(r.left - 2, s.left);
    const top = Math.max(r.top - 2, s.top);
    const right = Math.min(r.left + r.width + 2, s.left + stage.clientWidth);
    const bottom = Math.min(r.top + r.height + 2, s.top + stage.clientHeight);
    tally.style.left = `${left - s.left + stage.scrollLeft}px`;
    tally.style.top = `${top - s.top + stage.scrollTop}px`;
    tally.style.width = `${Math.max(0, right - left)}px`;
    tally.style.height = `${Math.max(0, bottom - top)}px`;
    const flowing = live && hidOn() && !linkStatus.killed;
    tally.dataset.live = String(flowing);
    const sb = $('sbInput');
    sb.dataset.live = String(flowing);
    if (!bridge.open) sb.textContent = 'The LocalKVM helper is not running: start LocalKVM again';
    else if (linkStatus.killed) sb.textContent = 'The ESP32\'s kill switch is on: reset the ESP32 to use keyboard and mouse again';
    else if (!live) sb.textContent = 'Click the screen to control the other PC';
    else if (!hidOn()) sb.textContent = linkStatus.notice || 'Keyboard and mouse are not connected yet';
    else if (prefs.mouse === 'rel' && !input.locked) sb.textContent = 'Keyboard goes to the other PC. Click to capture the mouse';
    else if (prefs.mouse === 'rel') sb.textContent = 'Keyboard and mouse go to the other PC. Press Esc to free the mouse';
    else sb.textContent = 'Keyboard and mouse go to the other PC';
  }

  // ---- keyboard ----
  const MOD = HID.MOD;
  const M = HID.M;
  function synthMods() {
    let m = input.synthModBits;
    for (const bits of input.synth.values()) m |= bits;
    return m;
  }
  function kbSend() {
    clearTimeout(input.ctrlTimer);
    input.ctrlTimer = 0;
    bridge.send({ t: 'kb', m: input.mods | synthMods(), k: input.keys.slice(0, 6) });
  }

  // ---- synthetic keys (S1) ----
  // AI agents and automation tools often send key events with an empty or unknown `code`, and
  // with modifier flags (ctrlKey...) but no modifier key events. Physical keys always carry a
  // mapped `code`, so this fallback never changes what a real keyboard does.
  const KEY_ALIASES = {
    Esc: 'Escape', Spacebar: 'Space', Up: 'ArrowUp', Down: 'ArrowDown', Left: 'ArrowLeft',
    Right: 'ArrowRight', Del: 'Delete', Apps: 'ContextMenu',
  };
  const MODIFIER_KEYS = {
    Control: 'ControlLeft', Shift: 'ShiftLeft', Alt: 'AltLeft', Meta: 'MetaLeft', OS: 'MetaLeft',
    Win: 'MetaLeft', AltGraph: 'AltRight',
  };
  const US_CHARS = HID.LAYOUTS.us;

  /** {code, synthetic, shift, altgr} for a keyboard event, or null when it cannot be mapped. */
  function keyFromEvent(e) {
    const code = HID.normalizeCode(e.code || '');
    if (MOD[code] || HID.USAGE[code]) return { code, synthetic: false, shift: 0, altgr: 0 };
    const key = e.key || '';
    const mod = MODIFIER_KEYS[key];
    if (mod) {
      const right = e.location === 2 && key !== 'AltGraph';
      return { code: right ? mod.replace('Left', 'Right') : mod, synthetic: true, shift: 0, altgr: 0 };
    }
    if (key.length > 1) {
      const named = KEY_ALIASES[key] || key;
      return HID.USAGE[named] ? { code: named, synthetic: true, shift: 0, altgr: 0 } : null;
    }
    const entry = US_CHARS[key];
    if (Array.isArray(entry) && HID.USAGE[entry[0]]) {
      return { code: entry[0], synthetic: true, shift: entry[1], altgr: entry[2] };
    }
    return null;
  }

  /** Modifier bits a synthetic key needs from its event flags (when no modifier key is down). */
  function flagMods(e, k) {
    const has = (bits) => ((input.mods | input.synthModBits) & bits) !== 0;
    let extra = 0;
    if (e.ctrlKey && !has(M.LCTRL | M.RCTRL)) extra |= M.LCTRL;
    if ((e.shiftKey || k.shift) && !has(M.LSHIFT | M.RSHIFT)) extra |= M.LSHIFT;
    if (e.altKey && !has(M.LALT | M.RALT)) extra |= M.LALT;
    if (e.metaKey && !has(M.LGUI | M.RGUI)) extra |= M.LGUI;
    if (k.altgr && !has(M.RALT)) extra |= M.RALT;
    return extra;
  }

  // A synthetic key whose keyup never comes must not stay held (the other PC would auto-repeat
  // it): release it after 1 s without a repeat event.
  function armSynthRelease() {
    clearTimeout(input.synthTimer);
    input.synthTimer = setTimeout(() => {
      input.synthTimer = 0;
      if (!input.synth.size && !input.synthModBits) return;
      input.keys = input.keys.filter((u) => !input.synth.has(u));
      input.synth.clear();
      input.synthModBits = 0;
      kbSend();
    }, 1000);
  }
  function winKeyAllowed() { return prefs.winKey === 'always' || input.kbLocked; }
  function hintWinKey() {
    const now = Date.now();
    if (now - input.winHintAt < 20000) return;
    input.winHintAt = now;
    toast('The Windows key opens this PC\'s Start menu while LocalKVM is in a window. Use Full screen, or the Keys menu.', 'info', { ms: 6000 });
  }

  function onKeyDown(e) {
    if (!session.active) return;
    e.preventDefault();
    e.stopPropagation();
    const k = keyFromEvent(e);
    if (e.repeat) { // the other PC repeats held keys itself
      if (k && k.synthetic && (input.synth.has(HID.USAGE[k.code]) || (MOD[k.code] && (input.synthModBits & MOD[k.code])))) {
        armSynthRelease();
      }
      return;
    }
    if (!k) return;
    const code = k.code;
    const bit = MOD[code];
    if (bit) {
      // A synthetic Windows key cannot open this PC's Start menu, so it is always forwarded.
      if ((code === 'MetaLeft' || code === 'MetaRight') && !k.synthetic && !winKeyAllowed()) { hintWinKey(); return; }
      if (code === 'ControlLeft') input.phantomCtrl = false;
      if (k.synthetic) {
        input.synthModBits |= bit;
        armSynthRelease();
        kbSend();
        return;
      }
      if (code === 'AltRight' && prefs.altgr && (input.mods & MOD.ControlLeft) && e.timeStamp - input.ctrlAt < 30) {
        // Windows reports AltGr as a fake left Ctrl plus right Alt: drop the fake Ctrl.
        input.mods &= ~MOD.ControlLeft;
        input.phantomCtrl = true;
      }
      input.mods |= bit;
      if (code === 'ControlLeft' && prefs.altgr) {
        input.ctrlAt = e.timeStamp;
        clearTimeout(input.ctrlTimer);
        input.ctrlTimer = setTimeout(kbSend, 15); // wait a moment to see whether AltGr follows
        return;
      }
      kbSend();
      return;
    }
    const usage = HID.USAGE[code];
    if (!usage) return;
    if (!input.keys.includes(usage)) {
      if (input.keys.length >= 6) return;
      input.keys.push(usage);
    }
    if (k.synthetic) {
      input.synth.set(usage, flagMods(e, k));
      armSynthRelease();
    }
    kbSend();
  }

  function onKeyUp(e) {
    if (!session.active) return;
    e.preventDefault();
    e.stopPropagation();
    const k = keyFromEvent(e);
    if (!k) return;
    const code = k.code;
    const bit = MOD[code];
    if (bit) {
      if (code === 'ControlLeft' && input.phantomCtrl) { input.phantomCtrl = false; return; }
      if (!((input.mods | input.synthModBits) & bit)) return;
      input.mods &= ~bit;
      input.synthModBits &= ~bit;
      kbSend();
      return;
    }
    const usage = HID.USAGE[code];
    if (!usage || !input.keys.includes(usage)) return;
    input.keys = input.keys.filter((u) => u !== usage);
    input.synth.delete(usage);
    kbSend();
  }

  function releaseAllLocal(send) {
    const had = input.mods || input.synthModBits || input.synth.size || input.keys.length || input.buttons;
    clearTimeout(input.ctrlTimer);
    input.ctrlTimer = 0;
    clearTimeout(input.synthTimer);
    input.synthTimer = 0;
    input.synth.clear();
    input.synthModBits = 0;
    input.mods = 0;
    input.keys = [];
    input.phantomCtrl = false;
    input.buttons = 0;
    if (had && send) bridge.send({ t: 'rel' });
  }

  // ---- mouse ----
  const round5 = (v) => Math.round(v * 100000) / 100000;
  function sendAbs() {
    if (input.raf) { cancelAnimationFrame(input.raf); input.raf = 0; }
    input.sentX = input.x;
    input.sentY = input.y;
    bridge.send({ t: 'ma', x: round5(input.x), y: round5(input.y), b: input.buttons });
  }
  function scheduleAbs() {
    if (input.raf) return;
    input.raf = requestAnimationFrame(() => {
      input.raf = 0;
      if (input.x !== input.sentX || input.y !== input.sentY) sendAbs();
    });
  }
  function sendRel(force) {
    if (input.raf) { cancelAnimationFrame(input.raf); input.raf = 0; }
    const dx = Math.round(input.relDx);
    const dy = Math.round(input.relDy);
    if (!dx && !dy && !force) return;
    input.relDx -= dx;
    input.relDy -= dy;
    bridge.send({ t: 'mr', dx, dy, b: input.buttons });
  }
  function scheduleRel() {
    if (input.raf) return;
    input.raf = requestAnimationFrame(() => { input.raf = 0; sendRel(false); });
  }
  function requestLock() {
    try {
      const p = stage.requestPointerLock({ unadjustedMovement: true });
      if (p && p.catch) p.catch(() => { try { stage.requestPointerLock(); } catch { /* not allowed */ } });
    } catch {
      try { stage.requestPointerLock(); } catch { /* not allowed */ }
    }
  }

  // e.button (0 left, 1 middle, 2 right, 3 back, 4 forward) -> e.buttons bit. Synthetic pointer
  // events (automation tools) can carry a stale e.buttons, so the changed button is applied too.
  const BUTTON_BITS = [1, 4, 2, 8, 16];
  const buttonBit = (e) => BUTTON_BITS[e.button] || 0;

  function onPointerDown(e) {
    if (!session.active || e.pointerType === 'touch') return;
    closeMenus();
    if (document.activeElement !== stage) stage.focus({ preventScroll: true });
    if (prefs.mouse === 'rel') {
      e.preventDefault();
      if (!input.locked) { requestLock(); return; }
      input.buttons = (e.buttons & 31) | buttonBit(e);
      sendRel(true);
      return;
    }
    const p = mapPoint(e);
    if (!p.inside && !input.buttons) return; // a click on the black bars only focuses
    e.preventDefault();
    try { stage.setPointerCapture(e.pointerId); } catch { /* ignore */ }
    input.x = p.x;
    input.y = p.y;
    input.buttons = (e.buttons & 31) | buttonBit(e);
    sendAbs();
  }
  function onPointerMove(e) {
    if (!session.active || e.pointerType === 'touch') return;
    if (!input.focused || !document.hasFocus()) return;
    const buttons = e.buttons & 31;
    if (prefs.mouse === 'rel') {
      if (!input.locked) return;
      input.relDx += e.movementX;
      input.relDy += e.movementY;
      if (buttons !== input.buttons) { input.buttons = buttons; sendRel(true); } else scheduleRel();
      return;
    }
    const p = mapPoint(e);
    if (!p.inside && !input.buttons) return;
    input.x = p.x;
    input.y = p.y;
    if (buttons !== input.buttons) { input.buttons = buttons; sendAbs(); } else scheduleAbs();
  }
  function onPointerUp(e) {
    if (!session.active || e.pointerType === 'touch') return;
    const buttons = (e.buttons & 31) & ~buttonBit(e); // the released button is up, whatever e.buttons says
    if (buttons === input.buttons) return;
    input.buttons = buttons;
    if (prefs.mouse === 'rel') { sendRel(true); return; }
    const p = mapPoint(e);
    input.x = p.x;
    input.y = p.y;
    sendAbs();
  }
  function onPointerCancel() {
    if (!input.buttons) return;
    input.buttons = 0;
    if (prefs.mouse === 'rel') sendRel(true); else sendAbs();
  }
  function onWheel(e) {
    if (!session.active) return;
    e.preventDefault();
    const unit = e.deltaMode === 1 ? 33 : e.deltaMode === 2 ? 600 : 1;
    input.wheelV += (e.deltaY * unit) / prefs.scroll;
    input.wheelH += (e.deltaX * unit) / prefs.scroll;
    const v = Math.max(-127, Math.min(127, Math.trunc(input.wheelV)));
    const h = Math.max(-127, Math.min(127, Math.trunc(input.wheelH)));
    if (!v && !h) return;
    input.wheelV -= v;
    input.wheelH -= h;
    bridge.send({ t: 'wh', v: prefs.invert ? v : -v, h, b: input.buttons });
  }

  // ---- shortcuts and typing ----
  function sendSteps(steps) {
    if (!hidOn()) {
      toast(linkStatus.notice || 'Keyboard and mouse are not connected yet.', 'warn');
      return false;
    }
    return bridge.send({ t: 'steps', s: steps });
  }

  let stopAt = 0;
  function emergencyStop() {
    releaseAllLocal(false);
    if (!bridge.send({ t: 'stop' })) {
      toast('The helper is not running, so the stop could not be sent. Press the ESP32\'s BOOT button.', 'error');
      return;
    }
    stopAt = Date.now(); // the helper confirms it with a notice
  }

  // ---- view ----
  function applyViewPrefs() {
    stage.dataset.scale = prefs.scale;
    stage.dataset.cursor = prefs.cursor;
    stage.dataset.sharp = String(!!prefs.sharp);
    if (prefs.scale === 'native' && screen.videoWidth) {
      const dpr = window.devicePixelRatio || 1;
      screen.style.width = `${screen.videoWidth / dpr}px`;
      screen.style.height = `${screen.videoHeight / dpr}px`;
    } else {
      screen.style.width = '';
      screen.style.height = '';
    }
    document.querySelectorAll('#viewMenu [data-pref]').forEach((b) => {
      const key = b.dataset.pref;
      const checked = b.dataset.value !== undefined ? String(prefs[key]) === b.dataset.value : !!prefs[key];
      b.setAttribute('aria-checked', String(checked));
    });
    if (prefs.mouse !== 'rel' && document.pointerLockElement) document.exitPointerLock();
    requestAnimationFrame(updateTally);
  }

  // ---- menus ----
  const MENUS = [['keysBtn', 'keysMenu'], ['viewBtn', 'viewMenu']];
  function closeMenus() {
    MENUS.forEach(([b, m]) => { $(m).hidden = true; $(b).setAttribute('aria-expanded', 'false'); });
  }
  function toggleMenu(btnId, menuId) {
    const menu = $(menuId);
    const open = menu.hidden;
    closeMenus();
    if (!open) { stage.focus({ preventScroll: true }); return; }
    menu.hidden = false;
    $(btnId).setAttribute('aria-expanded', 'true');
    const first = menu.querySelector('button');
    if (first) first.focus();
  }
  function menuKeys(e) {
    const menu = e.currentTarget;
    const items = [...menu.querySelectorAll('button')];
    const i = items.indexOf(document.activeElement);
    if (e.key === 'ArrowDown') { e.preventDefault(); items[(i + 1) % items.length].focus(); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
    else if (e.key === 'Escape') { e.preventDefault(); closeMenus(); stage.focus({ preventScroll: true }); }
  }

  function buildKeysMenu() {
    const menu = $('keysMenu');
    for (const sc of Object.values(HID.SHORTCUTS)) {
      const b = document.createElement('button');
      b.type = 'button';
      b.setAttribute('role', 'menuitem');
      b.textContent = sc.label;
      b.addEventListener('click', () => { closeMenus(); sendSteps(sc.steps); stage.focus({ preventScroll: true }); });
      menu.append(b);
    }
    menu.append(document.createElement('hr'));
    const rel = document.createElement('button');
    rel.type = 'button';
    rel.setAttribute('role', 'menuitem');
    rel.textContent = 'Release all keys and buttons';
    rel.addEventListener('click', () => {
      closeMenus();
      releaseAllLocal(false);
      bridge.send({ t: 'rel' });
      stage.focus({ preventScroll: true });
    });
    menu.append(rel);
  }

  // ---- full screen ----
  let tuckTimer = 0;
  async function toggleFullscreen() {
    if (document.fullscreenElement) {
      await document.exitFullscreen().catch(() => {});
      return;
    }
    try {
      await $('session').requestFullscreen({ navigationUI: 'hide' });
    } catch {
      toast('The browser blocked full screen.', 'error');
      return;
    }
    if (navigator.keyboard && navigator.keyboard.lock) {
      try { await navigator.keyboard.lock(); input.kbLocked = true; } catch { input.kbLocked = false; }
    }
    stage.focus({ preventScroll: true });
  }
  function onFullscreenChange() {
    const fs = !!document.fullscreenElement;
    if (!fs) {
      input.kbLocked = false;
      try { if (navigator.keyboard && navigator.keyboard.unlock) navigator.keyboard.unlock(); } catch { /* ignore */ }
      toolbar.dataset.tucked = 'false';
    } else {
      showToolbar();
    }
    const btn = $('fullBtn');
    btn.querySelector('use').setAttribute('href', fs ? '#i-unfull' : '#i-full');
    btn.querySelector('span').textContent = fs ? 'Exit full screen' : 'Full screen';
    btn.title = fs ? 'Exit full screen (or hold Esc)' : 'Full screen: also captures the Windows key and Alt+Tab';
    requestAnimationFrame(() => { applyViewPrefs(); updateTally(); });
  }
  function showToolbar() {
    toolbar.dataset.tucked = 'false';
    clearTimeout(tuckTimer);
    tuckTimer = setTimeout(maybeTuck, 2200);
  }
  function maybeTuck() {
    if (!document.fullscreenElement) return;
    const menuOpen = MENUS.some(([, m]) => !$(m).hidden);
    if (toolbar.matches(':hover') || toolbar.contains(document.activeElement) || menuOpen) {
      tuckTimer = setTimeout(maybeTuck, 900);
      return;
    }
    toolbar.dataset.tucked = 'true';
  }

  // ---- screenshot, recording, sound, details ----
  async function screenshot() {
    const el = activeVideoEl();
    if (!el.videoWidth) { toast('There is no picture to capture yet.', 'warn'); return; }
    const canvas = document.createElement('canvas');
    canvas.width = el.videoWidth;
    canvas.height = el.videoHeight;
    canvas.getContext('2d').drawImage(el, 0, 0);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
    if (!blob) { toast('The screenshot could not be created.', 'error'); return; }
    download(blob, `LocalKVM ${stamp()}.png`);
    let copied = false;
    try {
      if (window.ClipboardItem && navigator.clipboard && navigator.clipboard.write) {
        await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })]);
        copied = true;
      }
    } catch { /* clipboard blocked */ }
    toast(copied ? 'Screenshot saved to Downloads and copied.' : 'Screenshot saved to Downloads.', 'ok');
    stage.focus({ preventScroll: true });
  }

  const rec = { recorder: null, chunks: [], started: 0, timer: 0 };
  function startRecording() {
    if (!video.stream) { toast('Start the capture card before recording.', 'warn'); return; }
    if (!window.MediaRecorder) { toast('This browser cannot record.', 'error'); return; }
    const tracks = [...video.stream.getVideoTracks()];
    if (sound.stream) tracks.push(...sound.stream.getAudioTracks());
    const types = ['video/webm;codecs=vp9,opus', 'video/webm;codecs=vp8,opus', 'video/webm;codecs=vp9', 'video/webm'];
    const mimeType = types.find((t) => MediaRecorder.isTypeSupported(t)) || '';
    let recorder;
    try {
      recorder = new MediaRecorder(new MediaStream(tracks), mimeType ? { mimeType, videoBitsPerSecond: 12e6 } : {});
    } catch (err) {
      toast('Recording could not start: ' + err.message, 'error');
      return;
    }
    rec.recorder = recorder;
    rec.chunks = [];
    recorder.ondataavailable = (e) => { if (e.data && e.data.size) rec.chunks.push(e.data); };
    recorder.onstop = () => {
      const blob = new Blob(rec.chunks, { type: 'video/webm' });
      rec.chunks = [];
      if (blob.size) {
        download(blob, `LocalKVM ${stamp()}.webm`);
        toast('Recording saved to Downloads.', 'ok');
      }
    };
    recorder.start(1000);
    rec.started = Date.now();
    $('recBadge').hidden = false;
    $('recBtn').setAttribute('aria-pressed', 'true');
    $('recBtn').querySelector('span').textContent = 'Stop recording';
    const tick = () => {
      const s = Math.floor((Date.now() - rec.started) / 1000);
      $('recTime').textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
    };
    tick();
    rec.timer = setInterval(tick, 500);
  }
  function stopRecording() {
    if (!rec.recorder) return;
    if (rec.recorder.state !== 'inactive') rec.recorder.stop();
    rec.recorder = null;
    clearInterval(rec.timer);
    $('recBadge').hidden = true;
    $('recBtn').setAttribute('aria-pressed', 'false');
    $('recBtn').querySelector('span').textContent = 'Record';
  }

  const sound = { stream: null, el: new Audio() };
  sound.el.autoplay = true;
  async function startSound() {
    let devices = [];
    try { devices = await navigator.mediaDevices.enumerateDevices(); } catch { /* ignore */ }
    const vdev = devices.find((d) => d.kind === 'videoinput' && d.deviceId === video.deviceId);
    let adev = devices.find((d) => d.kind === 'audioinput' && vdev && vdev.groupId && d.groupId === vdev.groupId);
    if (!adev) adev = devices.find((d) => d.kind === 'audioinput' && CAPTURE_HINT.test(d.label));
    const constraints = { echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: { ideal: 2 } };
    if (adev && adev.deviceId) constraints.deviceId = { exact: adev.deviceId };
    if (!adev && devices.some((d) => d.kind === 'audioinput' && d.label)) {
      toast('This capture card has no sound input that LocalKVM can find.', 'warn');
      return false;
    }
    try {
      sound.stream = await navigator.mediaDevices.getUserMedia({ audio: constraints, video: false });
    } catch (err) {
      toast(err.name === 'NotAllowedError' ? 'Microphone access is blocked, so the capture card\'s sound cannot play.' : 'Sound could not start: ' + err.message, 'error');
      return false;
    }
    sound.el.srcObject = sound.stream;
    sound.el.play().catch(() => {});
    return true;
  }
  function stopSound() {
    if (sound.stream) sound.stream.getTracks().forEach((t) => t.stop());
    sound.stream = null;
    sound.el.srcObject = null;
  }
  async function toggleSound() {
    if (sound.stream) {
      stopSound();
      prefs.sound = false;
    } else {
      prefs.sound = await startSound();
    }
    savePrefs();
    const on = !!sound.stream;
    $('soundBtn').setAttribute('aria-pressed', String(on));
    $('soundBtn').querySelector('use').setAttribute('href', on ? '#i-sound' : '#i-mute');
    stage.focus({ preventScroll: true });
  }

  let detailsTimer = 0;
  function toggleDetails(force) {
    const show = typeof force === 'boolean' ? force : $('details').hidden;
    $('details').hidden = !show;
    $('statsBtn').setAttribute('aria-pressed', String(show));
    prefs.details = show;
    savePrefs();
    clearInterval(detailsTimer);
    if (show) { renderDetails(); detailsTimer = setInterval(renderDetails, 1000); }
  }
  function renderDetails() {
    const s = video.settings();
    const q = screen.getVideoPlaybackQuality ? screen.getVideoPlaybackQuality() : null;
    const st = linkStatus;
    const c = st.counters || {};
    const rows = [
      ['group', 'Screen'],
      ['Device', video.label() || 'None'],
      ['Size', s.width ? `${s.width} × ${s.height}` : 'No picture'],
      ['Frame rate', video.fps ? `${video.fps.toFixed(1)} fps` : 'Waiting'],
      ['Dropped frames', q ? String(q.droppedVideoFrames) : 'Not reported'],
      ['group', 'ESP32'],
      ['State', st.text || ''],
      ['Link', st.detail || 'Not set up'],
      ['Protocol', st.protocol_label || ''],
      ['Reply time', st.rtt ? `${fmtMs(st.rtt.last)} now, ${fmtMs(st.rtt.p95)} worst 5%` : 'No replies yet'],
      ['Frames sent', `${c.sent || 0} sent, ${c.acked || 0} confirmed`],
      ['Problems', `${c.retransmits || 0} resent, ${c.lost || 0} lost, ${c.rejected || 0} rejected`],
      ['Last reply', st.last_status || 'None'],
      ['Keyboard and mouse', st.hid ? 'On' : 'Off'],
    ];
    const box = $('details');
    box.textContent = '';
    for (const [k, v] of rows) {
      if (k === 'group') {
        const g = document.createElement('div');
        g.className = 'group';
        g.textContent = v;
        box.append(g);
        continue;
      }
      const dt = document.createElement('dt');
      dt.textContent = k;
      const dd = document.createElement('dd');
      dd.textContent = v;
      box.append(dt, dd);
    }
  }

  // ------------------------------------------------------------------ link status ----
  const SHORT = {
    off: 'Not set up', waiting: 'Waiting for ESP32', no_reply: 'ESP32 not replying', error: 'Link problem',
    killed: 'Kill switch on', down: 'Helper stopped',
  };
  let killedShown = false;
  function onStatus(st) {
    linkStatus = st;
    const shortText = st.state === 'up' ? `ESP32 ${st.rtt ? fmtMs(st.rtt.avg) : 'connected'}` : (SHORT[st.state] || st.text);
    setState($('homeLink'), st.state, st.state === 'up' ? `Connected${st.rtt ? `, replies in ${fmtMs(st.rtt.avg)}` : ''}` : st.text);
    setState($('tbLink'), st.state, shortText);
    $('sbLink').textContent = st.detail ? `${st.detail}${st.state === 'up' && st.rtt ? `, ${fmtMs(st.rtt.last)}` : ''}` : '';
    const note = $('homeNote');
    if (!st.hid && st.notice) {
      $('homeNoteText').textContent = st.notice;
      note.hidden = false;
    } else {
      note.hidden = true;
    }
    if (st.killed && !killedShown) {
      killedShown = true;
      // Right after our own Stop, the helper's confirmation already says this.
      if (Date.now() - stopAt > 10000) {
        toast('The ESP32\'s kill switch is on: it ignores keyboard and mouse until you reset it.', 'error', { ms: 9000 });
      }
    } else if (!st.killed) {
      killedShown = false;
    }
    if (Object.prototype.hasOwnProperty.call(st, 'agent')) renderAgent(st.agent);
    updateTally();
    renderStatusVideo();
  }

  // ---- AI agent: state chip, human override (pause/resume) and event line (tech_doc §4, §7) ----
  let agentState = null;
  function renderAgent(a) {
    agentState = a && typeof a === 'object' ? a : null;
    const on = !!(agentState && agentState.enabled);
    const paused = on && !!agentState.paused;
    let state = 'off';
    let text = 'Agent: off';
    if (paused) {
      state = 'paused';
      text = `Agent: paused${agentState.reason ? ` (${agentState.reason})` : ''}`;
    } else if (on && agentState.busy) {
      state = 'working';
      text = 'Agent: working';
    } else if (on) {
      state = 'idle';
      text = 'Agent: idle';
    }
    const chip = $('tbAgent');
    chip.dataset.state = 'agent-' + state;
    chip.title = text;
    $('tbAgentText').textContent = text;
    toolbar.dataset.agent = on ? 'on' : 'off';
    const btn = $('agentPauseBtn');
    btn.hidden = !on;
    const label = paused ? 'Resume agent' : 'Pause agent';
    btn.querySelector('span').textContent = label;
    btn.title = paused ? 'Let the AI agent act again' : 'Stop the AI agent from acting until you resume it';
    btn.querySelector('use').setAttribute('href', paused ? '#i-play' : '#i-pause');
    btn.setAttribute('aria-pressed', String(paused));
  }

  function toggleAgentPause() {
    const paused = !!(agentState && agentState.paused);
    const msg = paused
      ? { t: 'agent', action: 'resume', reason: 'Resumed by the operator' }
      : { t: 'agent', action: 'pause', reason: 'Paused by the operator' };
    if (!bridge.send(msg)) toast('The LocalKVM Agent helper is not running.', 'error');
    if (session.active) stage.focus({ preventScroll: true });
  }

  let agentEventTimer = 0;
  function onAgentEvent(msg) {
    const text = String((msg && msg.text) || '').replace(/\s+/g, ' ').trim().slice(0, 160);
    if (!text) return;
    const el = $('sbAgent');
    el.textContent = `Agent: ${text}`;
    el.dataset.ok = String(msg.ok !== false);
    el.title = el.textContent;
    clearTimeout(agentEventTimer);
    agentEventTimer = setTimeout(() => { el.textContent = ''; el.title = ''; }, 20000);
  }

  function renderStatusVideo() {
    const s = video.settings();
    $('sbVideo').textContent = s.width ? `${s.width} × ${s.height}, ${video.fps ? Math.round(video.fps) : Math.round(s.frameRate || 0)} fps` : 'No picture';
  }

  function onBridgeOpen() {
    setState($('helperChip'), 'ok', 'Helper running');
    if (frames) frames.onOpen(); // hello {role:'viewer', caps:['frames']} + current video state
    refreshState().catch(() => {});
    updateTally();
  }
  function onBridgeClose(info) {
    if (frames) frames.onClose();
    setState($('helperChip'), 'down', 'Helper stopped');
    onStatus({ state: 'down', text: 'Helper stopped', detail: '', hid: false, notice: '', counters: {}, agent: null });
    if (info && info.was) toast('The LocalKVM helper stopped. Start LocalKVM again to use the keyboard and mouse.', 'error', { ms: 9000 });
  }

  // ------------------------------------------------------------------ home: link form --
  let transport = 'udp';
  function setTransport(value) {
    transport = value;
    document.querySelectorAll('.segmented [data-transport]').forEach((b) => b.setAttribute('aria-checked', String(b.dataset.transport === value)));
    $('udpFields').hidden = value !== 'udp';
    $('serialFields').hidden = value !== 'serial';
    renderSuggestion();
  }

  const BAUDS = [9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600, 1000000, 2000000];
  function renderLinkForm() {
    if (!serverState) return;
    const link = serverState.config.link;
    setTransport(link.transport);
    if (document.activeElement !== $('udpHost')) $('udpHost').value = link.udp_host || '';
    if (document.activeElement !== $('udpPort')) $('udpPort').value = link.udp_port ? String(link.udp_port) : '';
    $('protocol').value = link.protocol;
    const portSel = $('serialPort');
    portSel.textContent = '';
    const ports = serverState.ports || [];
    if (!ports.length) portSel.append(new Option('No COM ports found', ''));
    for (const p of ports) {
      const label = `${p.device}  ${p.description && p.description !== p.device ? p.description : ''}${p.hint ? ` (${p.hint})` : ''}`;
      portSel.append(new Option(label.trim(), p.device));
    }
    if (link.serial_port && !ports.some((p) => p.device === link.serial_port)) {
      portSel.append(new Option(`${link.serial_port} (not plugged in)`, link.serial_port));
    }
    portSel.value = link.serial_port || (ports[0] ? '' : '');
    if (!link.serial_port && ports.length) portSel.selectedIndex = -1;
    const baudSel = $('serialBaud');
    if (!baudSel.options.length) BAUDS.forEach((b) => baudSel.append(new Option(String(b), String(b))));
    baudSel.value = String(link.serial_baud);
    renderSuggestion();
    autoLink();
  }

  // The helper fills an empty link on start (kvm/autosetup.py). Here: say what it chose, and take
  // the ESP32's port when exactly one is plugged in later. A saved port is never replaced.
  let autoNotesShown = false;
  let autoPortTried = '';
  function autoLink() {
    const link = serverState.config.link;
    if (!autoNotesShown && (serverState.autosetup_notes || []).length) {
      autoNotesShown = true;
      toast(serverState.autosetup_notes.join(' '), 'info', { ms: 9000 });
    }
    const port = serverState.auto_port || '';
    if (link.transport === 'serial' && !link.serial_port && port && port !== autoPortTried) {
      autoPortTried = port;
      saveLink({ serial_port: port }, true).then((ok) => { if (ok) toast(`Using ${port}, the one ESP32 serial port found.`, 'ok'); });
    }
  }

  function renderSuggestion() {
    const box = $('fwSuggest');
    if (!serverState || transport !== 'udp') { box.hidden = true; return; }
    const fw = serverState.firmware || {};
    const link = serverState.config.link;
    const ip = (fw.ip_candidates || [])[0];
    const host = (fw.host_candidates || [])[0];
    const port = (fw.port_candidates || [])[0];
    const addr = ip ? ip.value : host ? (host.value.includes('.') ? host.value : `${host.value}.local`) : '';
    const want = addr && addr !== link.udp_host ? addr : '';
    const wantPort = port && port.value !== link.udp_port ? port.value : 0;
    if (!want && !wantPort) { box.hidden = true; return; }
    const parts = [];
    if (want) parts.push(`address ${want} (${ip ? ip.name : host.name})`);
    if (wantPort) parts.push(`UDP port ${wantPort} (${port.name})`);
    $('fwSuggestText').textContent = `Your firmware sets ${parts.join(' and ')}.`;
    box.hidden = false;
    $('fwUse').onclick = () => {
      const update = {};
      if (want) update.udp_host = want;
      if (wantPort) update.udp_port = wantPort;
      saveLink(update);
    };
  }

  async function refreshState() {
    serverState = await bridge.api('/api/state');
    renderLinkForm();
    if (serverState.status) onStatus(serverState.status);
    if ($('settingsDialog').open) renderSettings();
    return serverState;
  }

  async function saveLink(partial, quiet) {
    try {
      serverState = await bridge.api('/api/config', { link: partial });
      renderLinkForm();
      if (serverState.status) onStatus(serverState.status);
      return true;
    } catch (err) {
      if (!quiet) toast(err.message, 'error');
      return false;
    }
  }

  let hostTimer = 0;
  function onAddressInput() {
    clearTimeout(hostTimer);
    hostTimer = setTimeout(commitAddress, 700);
  }
  function commitAddress() {
    clearTimeout(hostTimer);
    const host = $('udpHost').value.trim();
    const portText = $('udpPort').value.trim();
    const port = portText ? Number(portText) : 0;
    if (portText && (!Number.isInteger(port) || port < 1 || port > 65535)) {
      setState($('homeLink'), 'error', 'The UDP port is a number from 1 to 65535');
      return;
    }
    const link = serverState && serverState.config.link;
    if (link && link.udp_host === host && link.udp_port === port) return;
    saveLink({ udp_host: host, udp_port: port });
  }

  let pingPending = false;
  function testLink() {
    if (!bridge.send({ t: 'ping' })) { toast('The LocalKVM helper is not running.', 'error'); return; }
    pingPending = true;
    setState($('homeLink'), 'waiting', 'Testing');
  }
  function onPing(msg) {
    if (!pingPending) return;
    pingPending = false;
    if (msg.ok) {
      const plain = !msg.status || /^(OK|PONG|ACK|ALIVE|READY)$/i.test(msg.status);
      setState($('homeLink'), 'up', `Replied in ${fmtMs(msg.rtt)}${plain ? '' : ` (${msg.status})`}`);
    } else {
      setState($('homeLink'), 'error', msg.status || 'No reply');
      toast(`No reply from the ESP32: ${msg.status || 'timed out'}.`, 'error');
    }
  }
  function onNotice(msg) { toast(msg.text, msg.level === 'error' ? 'error' : msg.level === 'warn' ? 'warn' : 'info'); }

  // ------------------------------------------------------------------ settings --------
  function renderSettings() {
    $('setScroll').value = String(prefs.scroll);
    $('setScrollOut').textContent = `${prefs.scroll} px`;
    $('setInvert').checked = !!prefs.invert;
    $('setAltGr').checked = !!prefs.altgr;
    $('setWinKey').value = prefs.winKey;
    ['calX0', 'calY0', 'calX1', 'calY1'].forEach((id, i) => { $(id).value = String(prefs.calib[i]); });
    if (!serverState) return;
    const t = serverState.config.timing;
    $('tAck').value = t.ack_timeout_ms;
    $('tRetries').value = t.max_retries;
    $('tKeep').value = t.keepalive_ms;
    $('tPing').value = t.ping_ms;
    $('fwDir').value = serverState.config.link.firmware_dir || '';
    const fw = serverState.firmware || {};
    const found = (fw.found || []).map((p) => p.split(/[\\/]/).pop());
    $('fwFound').textContent = found.length
      ? `Read ${found.join(' and ')}${(fw.missing || []).length ? `; not found: ${fw.missing.join(', ')}` : ''}.`
      : `No firmware headers found in this folder${fw.error ? ` (${fw.error})` : ''}. Command names in the map cannot be looked up.`;
    const drv = serverState.driver;
    const table = $('mapTable');
    table.textContent = '';
    if (serverState.config.link.protocol === 'ch9329') {
      $('mapSummary').textContent = 'The CH9329 protocol is fixed, so there is no map to check.';
      $('mapVerified').closest('label').hidden = true;
      return;
    }
    $('mapVerified').closest('label').hidden = false;
    $('mapSummary').textContent = drv
      ? `${serverState.map_path}. Frames start with ${drv.sync.join(' ')}.`
      : (serverState.config_error || 'The command map could not be loaded.');
    if (drv) {
      const head = table.insertRow();
      ['Action', 'Firmware command', 'Command byte'].forEach((h) => { const th = document.createElement('th'); th.textContent = h; head.append(th); });
      // Keys are the firmware's command names (protocol_defs.h CMD_*), values like ["0x10"].
      const names = {
        ping: 'Ping', release_all: 'Release everything', key_press: 'Key press', key_release: 'Key release',
        mouse_move_abs: 'Mouse position', mouse_button: 'Mouse button', mouse_click: 'Mouse click',
        mouse_scroll: 'Scroll wheel', mouse_move_rel: 'Mouse movement', stop: 'Emergency stop',
      };
      const commands = drv.commands && typeof drv.commands === 'object' ? drv.commands : {};
      const ops = Object.keys(names).concat(Object.keys(commands).filter((op) => !(op in names)));
      for (const op of ops) {
        const row = table.insertRow();
        row.insertCell().textContent = names[op] || op;
        row.insertCell().textContent = op;
        const cell = row.insertCell();
        const value = commands[op];
        if (value != null && value !== '') cell.textContent = Array.isArray(value) ? value.join(', ') : String(value);
        else {
          const miss = (drv.unresolved || []).find((u) => u.startsWith(op + ' '));
          cell.textContent = miss ? `Not found: ${miss.slice(op.length + 1).replace(/[()]/g, '')}` : 'Not in the map';
          cell.className = 'bad';
        }
      }
    }
    $('mapVerified').checked = !!(drv && drv.verified);
  }

  function readCalibration() {
    const vals = ['calX0', 'calY0', 'calX1', 'calY1'].map((id) => Number($(id).value));
    if (vals.some((v) => !Number.isFinite(v) || v < 0 || v > 100) || vals[0] >= vals[2] || vals[1] >= vals[3]) {
      toast('Screen edges must be between 0 and 100, with left below right and top below bottom.', 'error');
      return;
    }
    prefs.calib = vals;
    savePrefs();
  }

  // Automatic screen edges (ui/calibrate.js): absolute pointer moves only, no button, then the
  // pointer goes back to the middle. Needs the picture, a working link and no agent at work.
  let calibrating = false;
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  function grabGray(el, width, height) {
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d', { willReadFrequently: true });
    ctx.drawImage(el, 0, 0, width, height);
    return window.LKVM_CALIB.toGray(ctx.getImageData(0, 0, width, height).data, width, height);
  }
  async function autoCalibrate() {
    const CALIB = window.LKVM_CALIB;
    const el = activeVideoEl();
    if (calibrating || !CALIB) return;
    if (!video.stream || !el.videoWidth) { toast('Start the capture card first: the edges are read from its picture.', 'warn'); return; }
    if (!hidOn() || linkStatus.killed) { toast(linkStatus.notice || 'Keyboard and mouse are not connected yet.', 'warn'); return; }
    if (agentState && agentState.busy) { toast('An agent is using the other PC. Pause it first.', 'warn'); return; }
    calibrating = true;
    $('calAuto').disabled = true;
    const width = Math.min(960, el.videoWidth);
    const height = Math.round(width * el.videoHeight / el.videoWidth);
    const frames = [];
    try {
      for (const [x, y] of CALIB.PROBES) {
        if (!bridge.send({ t: 'ma', x, y, b: 0 })) throw new Error('The LocalKVM helper is not running.');
        await sleep(450); // the move, the target's next frame and the capture's latency
        frames.push(grabGray(el, width, height));
      }
      bridge.send({ t: 'ma', x: 0.5, y: 0.5, b: 0 });
      const result = CALIB.fit(CALIB.PROBES, CALIB.locate(frames, width, height));
      if (result.error) {
        toast(`Could not find the edges: ${result.error}. Try again on a still part of the desktop, or set them by hand.`, 'error', { ms: 9000 });
        return;
      }
      prefs.calib = result.calib;
      savePrefs();
      renderSettings();
      toast(`Screen edges set to ${result.calib.join(', ')} percent from ${result.points} pointer positions.`, 'ok');
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      calibrating = false;
      $('calAuto').disabled = false;
    }
  }

  async function saveLinkSettings() {
    const timing = { ack_timeout_ms: Number($('tAck').value), max_retries: Number($('tRetries').value), keepalive_ms: Number($('tKeep').value), ping_ms: Number($('tPing').value) };
    try {
      serverState = await bridge.api('/api/config', { timing, link: { firmware_dir: $('fwDir').value.trim() } });
      renderLinkForm();
      renderSettings();
      toast('Link settings saved.', 'ok');
    } catch (err) { toast(err.message, 'error'); }
  }

  async function setMapVerified(on) {
    if (on && !window.confirm('Turn on keyboard and mouse with this command map?\n\nIf a command byte or payload layout does not match your ESP32 firmware, the other PC can receive wrong keys or clicks. Check every row against protocol_defs.h and main.cpp first.')) {
      $('mapVerified').checked = false;
      return;
    }
    try {
      serverState = await bridge.api('/api/map/verified', { verified: on });
      renderSettings();
      if (serverState.status) onStatus(serverState.status);
      toast(on ? 'Keyboard and mouse use the command map now.' : 'Keyboard and mouse are off.', on ? 'ok' : 'info');
    } catch (err) {
      $('mapVerified').checked = !on;
      toast(err.message, 'error');
    }
  }

  function openSettings(scrollToMap) {
    renderSettings();
    const dlg = $('settingsDialog');
    if (!dlg.open) dlg.showModal();
    refreshState().then(renderSettings).catch(() => {});
    if (scrollToMap) $('setMap').scrollIntoView({ block: 'start' });
  }

  // ------------------------------------------------------------------ type dialog -----
  function openTypeDialog() {
    if (!hidOn()) {
      toast(linkStatus.notice || 'Keyboard and mouse are not connected yet.', 'warn');
      return;
    }
    $('typeLayout').value = prefs.typeLayout;
    $('typeSpeed').value = prefs.typeSpeed;
    updateTypeWarning();
    $('typeDialog').showModal();
    $('typeText').focus();
  }
  function updateTypeWarning() {
    const { skipped } = HID.textToSteps($('typeText').value, $('typeLayout').value, $('typeSpeed').value);
    const warn = $('typeWarn');
    if (skipped.length) {
      const shown = skipped.slice(0, 12).map((c) => (c === ' ' ? 'space' : c)).join(' ');
      warn.textContent = `These characters cannot be typed with this layout and will be skipped: ${shown}${skipped.length > 12 ? ' and more' : ''}.`;
      warn.hidden = false;
    } else {
      warn.hidden = true;
    }
  }
  function typeIt() {
    const text = $('typeText').value;
    if (!text) { $('typeText').focus(); return; }
    prefs.typeLayout = $('typeLayout').value;
    prefs.typeSpeed = $('typeSpeed').value;
    savePrefs();
    const { steps, chars } = HID.textToSteps(text, prefs.typeLayout, prefs.typeSpeed);
    if (!steps.length) { toast('Nothing in that text can be typed with this layout.', 'warn'); return; }
    $('typeDialog').close();
    stage.focus({ preventScroll: true });
    if (!sendSteps(steps)) return;
    const perStep = (linkStatus.rtt ? linkStatus.rtt.avg : 4) + steps.reduce((a, s) => a + s[2], 0) / steps.length;
    const seconds = Math.max(1, Math.round((steps.length * perStep) / 1000));
    toast(`Typing ${chars} characters, about ${seconds} s.`, 'info', {
      ms: Math.min(60000, seconds * 1000 + 1500),
      action: { label: 'Cancel', run: () => bridge.send({ t: 'cancel' }) },
    });
    $('typeText').value = '';
  }

  // ------------------------------------------------------------------ wiring ----------
  function bindHome() {
    document.querySelectorAll('.segmented [data-transport]').forEach((b) => {
      b.addEventListener('click', () => { setTransport(b.dataset.transport); saveLink({ transport: b.dataset.transport }); });
    });
    $('udpHost').addEventListener('input', onAddressInput);
    $('udpPort').addEventListener('input', onAddressInput);
    $('udpHost').addEventListener('change', commitAddress);
    $('udpPort').addEventListener('change', commitAddress);
    $('udpHost').addEventListener('keydown', (e) => { if (e.key === 'Enter') commitAddress(); });
    $('udpPort').addEventListener('keydown', (e) => { if (e.key === 'Enter') commitAddress(); });
    $('serialPort').addEventListener('change', () => saveLink({ serial_port: $('serialPort').value }));
    $('serialBaud').addEventListener('change', () => saveLink({ serial_baud: Number($('serialBaud').value) }));
    $('protocol').addEventListener('change', () => saveLink({ protocol: $('protocol').value }));
    $('testLink').addEventListener('click', testLink);
    $('homeNoteMore').addEventListener('click', () => openSettings(true));
    $('homeSettings').addEventListener('click', () => openSettings(false));
    $('connectBtn').addEventListener('click', enterSession);
    $('previewRetry').addEventListener('click', initVideo);
    $('videoDevice').addEventListener('change', () => {
      prefs.videoDevice = $('videoDevice').value;
      prefs.videoLabel = video.label(prefs.videoDevice);
      savePrefs();
      openVideo(prefs.videoDevice, prefs.videoFormat);
    });
    $('videoFormat').addEventListener('change', () => {
      prefs.videoFormat = $('videoFormat').value;
      savePrefs();
      openVideo(video.deviceId, prefs.videoFormat);
    });
  }

  function bindSession() {
    stage.addEventListener('keydown', onKeyDown);
    stage.addEventListener('keyup', onKeyUp);
    stage.addEventListener('pointerdown', onPointerDown);
    stage.addEventListener('pointermove', onPointerMove);
    stage.addEventListener('pointerup', onPointerUp);
    stage.addEventListener('pointercancel', onPointerCancel);
    stage.addEventListener('wheel', onWheel, { passive: false });
    stage.addEventListener('contextmenu', (e) => e.preventDefault());
    stage.addEventListener('auxclick', (e) => e.preventDefault());
    stage.addEventListener('mousedown', (e) => { if (e.button === 1) e.preventDefault(); });
    stage.addEventListener('mouseup', (e) => { if (e.button === 3 || e.button === 4) e.preventDefault(); });
    stage.addEventListener('dragstart', (e) => e.preventDefault());
    stage.addEventListener('focus', () => { input.focused = true; updateTally(); });
    stage.addEventListener('blur', () => { input.focused = false; releaseAllLocal(true); updateTally(); });
    stage.addEventListener('scroll', updateTally);
    window.addEventListener('blur', () => { releaseAllLocal(true); updateTally(); });
    window.addEventListener('focus', updateTally);
    document.addEventListener('visibilitychange', () => { if (document.hidden) releaseAllLocal(true); });
    document.addEventListener('pointerlockchange', () => {
      input.locked = document.pointerLockElement === stage;
      if (!input.locked && input.buttons) { input.buttons = 0; sendRel(true); }
      updateTally();
    });
    document.addEventListener('fullscreenchange', onFullscreenChange);
    new ResizeObserver(() => updateTally()).observe(stage);
    screen.addEventListener('resize', () => { applyViewPrefs(); renderVideoReadout(); });
    screen.addEventListener('loadedmetadata', () => { applyViewPrefs(); renderVideoReadout(); });
    window.addEventListener('dragover', (e) => e.preventDefault());
    window.addEventListener('drop', (e) => e.preventDefault());

    // Emergency stop from this PC's keyboard, never forwarded: Ctrl+Shift+Pause.
    window.addEventListener('keydown', (e) => {
      if (e.code === 'Pause' && e.ctrlKey && e.shiftKey && session.active) {
        e.preventDefault();
        e.stopPropagation();
        emergencyStop();
      }
    }, true);

    $('endBtn').addEventListener('click', endSession);
    $('cadBtn').addEventListener('click', () => { sendSteps(HID.SHORTCUTS.cad.steps); stage.focus({ preventScroll: true }); });
    $('keysBtn').addEventListener('click', () => toggleMenu('keysBtn', 'keysMenu'));
    $('viewBtn').addEventListener('click', () => toggleMenu('viewBtn', 'viewMenu'));
    $('keysMenu').addEventListener('keydown', menuKeys);
    $('viewMenu').addEventListener('keydown', menuKeys);
    document.querySelectorAll('#viewMenu [data-pref]').forEach((b) => {
      b.addEventListener('click', () => {
        const key = b.dataset.pref;
        prefs[key] = b.dataset.value !== undefined ? b.dataset.value : !prefs[key];
        savePrefs();
        applyViewPrefs();
        closeMenus();
        stage.focus({ preventScroll: true });
        if (key === 'mouse' && prefs.mouse === 'rel') toast('Click the screen to capture the mouse. Press Esc to free it.', 'info');
      });
    });
    document.addEventListener('pointerdown', (e) => { if (!e.target.closest('.menu-wrap')) closeMenus(); }, true);
    $('typeBtn').addEventListener('click', openTypeDialog);
    $('fullBtn').addEventListener('click', toggleFullscreen);
    $('shotBtn').addEventListener('click', screenshot);
    $('recBtn').addEventListener('click', () => { if (rec.recorder) stopRecording(); else startRecording(); stage.focus({ preventScroll: true }); });
    $('soundBtn').addEventListener('click', toggleSound);
    $('statsBtn').addEventListener('click', () => { toggleDetails(); stage.focus({ preventScroll: true }); });
    $('settingsBtn').addEventListener('click', () => openSettings(false));
    $('stopBtn').addEventListener('click', () => { emergencyStop(); stage.focus({ preventScroll: true }); });
    $('stageRetry').addEventListener('click', initVideo);
    $('agentPauseBtn').addEventListener('click', toggleAgentPause);
    $('toolbarHandle').addEventListener('pointerenter', showToolbar);
    toolbar.addEventListener('pointerenter', () => { if (document.fullscreenElement) showToolbar(); });
    toolbar.addEventListener('pointerleave', () => {
      if (!document.fullscreenElement) return;
      clearTimeout(tuckTimer);
      tuckTimer = setTimeout(maybeTuck, 900);
    });
    window.addEventListener('beforeunload', (e) => {
      if (!session.active) return;
      releaseAllLocal(true);
      e.preventDefault();
      e.returnValue = '';
    });
  }

  function bindDialogs() {
    $('typeText').addEventListener('input', updateTypeWarning);
    $('typeLayout').addEventListener('change', updateTypeWarning);
    $('typeGo').addEventListener('click', typeIt);
    $('typeText').addEventListener('keydown', (e) => { if (e.key === 'Enter' && e.ctrlKey) { e.preventDefault(); typeIt(); } });
    $('pasteBtn').addEventListener('click', async () => {
      try {
        const text = await navigator.clipboard.readText();
        $('typeText').value = text;
        updateTypeWarning();
      } catch {
        toast('Clipboard access was blocked. Paste with Ctrl+V instead.', 'warn');
      }
      $('typeText').focus();
    });
    $('typeDialog').addEventListener('close', () => { if (session.active) stage.focus({ preventScroll: true }); });
    $('settingsDialog').addEventListener('close', () => { if (session.active) stage.focus({ preventScroll: true }); });

    $('setScroll').addEventListener('input', () => {
      prefs.scroll = Number($('setScroll').value);
      $('setScrollOut').textContent = `${prefs.scroll} px`;
      savePrefs();
    });
    $('setInvert').addEventListener('change', () => { prefs.invert = $('setInvert').checked; savePrefs(); });
    $('setAltGr').addEventListener('change', () => { prefs.altgr = $('setAltGr').checked; savePrefs(); });
    $('setWinKey').addEventListener('change', () => { prefs.winKey = $('setWinKey').value; savePrefs(); });
    ['calX0', 'calY0', 'calX1', 'calY1'].forEach((id) => $(id).addEventListener('change', readCalibration));
    $('calAuto').addEventListener('click', autoCalibrate);
    $('calReset').addEventListener('click', () => {
      prefs.calib = [0, 0, 100, 100];
      savePrefs();
      renderSettings();
    });
    $('saveLink').addEventListener('click', saveLinkSettings);
    $('mapVerified').addEventListener('change', () => setMapVerified($('mapVerified').checked));
  }

  async function onDeviceChange() {
    const before = video.devices.map((d) => d.deviceId).join();
    await video.enumerate();
    if (video.devices.map((d) => d.deviceId).join() === before) return;
    fillDeviceSelect();
    const present = video.devices.some((d) => d.deviceId === video.deviceId);
    if (!video.stream || !present) {
      if (video.devices.length) initVideo();
      else { video.stop(); setPreview('error', 'The capture card was unplugged. Plug it back in.'); reportVideo(); }
    }
  }

  function init() {
    $('versionText').textContent = VERSION;
    buildKeysMenu();
    bindHome();
    bindSession();
    bindDialogs();
    applyViewPrefs();
    bridge.on('open', onBridgeOpen);
    bridge.on('close', onBridgeClose);
    bridge.on('status', onStatus);
    bridge.on('ping', onPing);
    bridge.on('notice', onNotice);
    bridge.on('agent_event', onAgentEvent);
    bridge.on('frame_req', (msg) => {
      if (frames) frames.handleRequest(msg);
      else bridge.send({ t: 'frame_err', id: msg.id, error: 'frame.js did not load in this window' });
    });
    renderAgent(null);
    bridge.connect();
    if (navigator.mediaDevices && navigator.mediaDevices.addEventListener) {
      navigator.mediaDevices.addEventListener('devicechange', onDeviceChange);
    }
    setInterval(renderStatusVideo, 1000);
    initVideo();
  }

  // Exposed for automated tests only.
  window.LKVM_TEST = { input, prefs, linkStatus: () => linkStatus, video, mapPoint, contentRect };

  init();
})();
