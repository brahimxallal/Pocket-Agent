/* LocalKVM Agent frame relay: grabs still frames from a capture-card <video> and answers the
   server's frame requests over the WebSocket (system_design §4). Shared by the viewer (app.js)
   and the agent console (agent.js). No dependencies; exposes window.LKVM_FRAME. */
'use strict';

(function (global) {
  const FORMAT_CODE = { jpeg: 1, png: 2 };
  const HEADER_BYTES = 16;
  const MAX_MESSAGE_BYTES = 8 * 1024 * 1024; // the server's WebSocket limit per message
  const GRAB_TIMEOUT_MS = 1500;              // ImageCapture.grabFrame, before falling back
  const REQUEST_TIMEOUT_MS = 2800;           // the server waits 3 s for a reply
  const WORKER_START_TIMEOUT_MS = 500;
  const ENCODE_TIMEOUT_MS = REQUEST_TIMEOUT_MS;
  const OFFSET_WINDOW_MS = 30000;            // sliding anchor window prevents UVC crystal drift lockout
  const U16_MAX = 0xffff;
  const captures = new WeakMap();            // MediaStreamTrack -> ImageCapture
  const presentations = new WeakMap();       // <video> -> last browser presentation evidence
  const processors = new WeakMap();          // <video> -> bounded raw-track reader
  const trackIds = new WeakMap();
  let nextTrackId = 0;

  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
  const errorText = (err) => String((err && err.message) || err || 'unknown error').slice(0, 300);

  function cancellation(signal) {
    return signal && signal.reason || new Error('the picture request was cancelled');
  }

  function checkCancelled(signal) {
    if (signal && signal.aborted) throw cancellation(signal);
  }

  function withTimeout(promise, ms, text, onLate, signal) {
    return new Promise((resolve, reject) => {
      let settled = false;
      const finish = (err, value) => {
        if (settled) { if (!err && onLate) onLate(value); return; }
        settled = true;
        clearTimeout(timer);
        if (signal) signal.removeEventListener('abort', abort);
        if (err) reject(err); else resolve(value);
      };
      const abort = () => finish(cancellation(signal));
      const timer = setTimeout(() => finish(new Error(text)), ms);
      if (signal) signal.addEventListener('abort', abort, { once: true });
      promise.then((value) => finish(null, value), (err) => finish(err));
      if (signal && signal.aborted) abort();
    });
  }

  function videoTrack(videoEl) {
    const stream = videoEl && videoEl.srcObject;
    if (!stream || typeof stream.getVideoTracks !== 'function') return null;
    return stream.getVideoTracks()[0] || null;
  }

  function liveTrack(videoEl) {
    const track = videoTrack(videoEl);
    return track && track.readyState === 'live' ? track : null;
  }

  function trackId(track) {
    if (!track) return null;
    if (!trackIds.has(track)) trackIds.set(track, `track-${++nextTrackId}`);
    return trackIds.get(track);
  }

  function watchPresentation(el) {
    if (!el || typeof el.requestVideoFrameCallback !== 'function') return null;
    const track = liveTrack(el);
    let state = presentations.get(el);
    if (state && state.track === track) return state;
    state = { track, seq: null, at: null };
    presentations.set(el, state);
    const presented = (now, meta) => {
      if (presentations.get(el) !== state || liveTrack(el) !== track || !track) return;
      // A static desktop can still produce new frames. Image equality is not a freshness signal.
      const seq = Number(meta.presentedFrames);
      if (Number.isFinite(seq) && seq !== state.seq) { state.seq = seq; state.at = now; }
      el.requestVideoFrameCallback(presented);
    };
    el.requestVideoFrameCallback(presented);
    return state;
  }

  function sourceMetadata(el, mode, track) {
    const state = watchPresentation(el);
    const sampledAt = performance.now();
    const age = state && state.at !== null ? Math.max(0, sampledAt - state.at) : null;
    return {
      source_mode: mode, source_track_id: trackId(track),
      source_seq: state ? state.seq : null, source_age_ms: age,
      source_age_basis: age === null ? 'unknown' : 'video_presentation',
      source_sampled_at: sampledAt,
      freshness: age === null ? 'unknown' : age >= 3000 ? 'stale' : 'fresh',
    };
  }

  function closeBitmap(bitmap) {
    try { if (bitmap && typeof bitmap.close === 'function') bitmap.close(); } catch { /* already closed */ }
  }

  function stopProcessor(el) {
    const state = processors.get(el);
    if (state) { state.stop(); processors.delete(el); }
  }

  // Presentation callbacks can stop in covered/minimized windows. Read the actual track
  // instead, keeping just one frame and one pending read. Never subtract VideoFrame.timestamp
  // from performance.now(): their clock origins are unrelated. A bounded sliding-window
  // minimum delivery offset anchors a relative source timeline (a lower bound on age) without
  // letting long-uptime UVC crystal skew lock the stream stale; metadata.captureTime, when
  // exposed, supplies the browser's actual capture-time estimate for this exact frame.
  function watchProcessor(el) {
    if (!el) return null;
    const track = liveTrack(el);
    let state = processors.get(el);
    if (state && state.track === track && !state.stopped && !state.failed) return state;
    stopProcessor(el);
    if (!track || typeof global.MediaStreamTrackProcessor !== 'function') return null;
    const waiters = new Set();
    state = {track, reader:null, latest:null, timestamp:null,
      offset:Infinity, prevOffset:Infinity, currOffset:Infinity, offsetWindowStart:null,
      at:null, basis:'unknown', seq:0, stopped:false, failed:false,
      wake() { for (const resolve of waiters) resolve(); waiters.clear(); },
      stop() {
        if (state.stopped) return;
        state.stopped = true;
        if (processors.get(el) === state) processors.delete(el);
        closeBitmap(state.latest); state.latest = null;
        state.wake();
        track.removeEventListener?.('ended', state.stop);
        if (state.reader) state.reader.cancel().catch(() => {});
      },
      wait(signal) {
        let notify;
        const next = new Promise(resolve => { notify = resolve; waiters.add(resolve); });
        return withTimeout(next, GRAB_TIMEOUT_MS, 'raw frame timed out', null, signal)
          .finally(() => waiters.delete(notify));
      }};
    processors.set(el, state);
    try {
      const processor = new global.MediaStreamTrackProcessor({track, maxBufferSize:1});
      state.reader = processor.readable.getReader();
      track.addEventListener?.('ended', state.stop, {once:true});
    } catch { state.failed = true; state.stop(); return state; }
    (async () => {
      try {
        while (!state.stopped) {
          const {value:frame, done} = await state.reader.read();
          if (done) { closeBitmap(frame); break; }
          if (state.stopped || liveTrack(el) !== track) { closeBitmap(frame); break; }
          const timestamp = frame.timestamp;
          if (typeof timestamp !== 'number' || !Number.isFinite(timestamp) ||
              (state.timestamp !== null && timestamp <= state.timestamp)) {
            closeBitmap(frame); continue; // duplicates cannot renew age or satisfy a request
          }
          const now = performance.now();
          const tsMs = timestamp / 1000;
          const sample = now - tsMs;
          if (state.offsetWindowStart === null) {
            state.offsetWindowStart = now;
            state.currOffset = sample;
          } else if (now - state.offsetWindowStart >= OFFSET_WINDOW_MS) {
            state.prevOffset = state.currOffset;
            state.currOffset = sample;
            state.offsetWindowStart = now;
          } else {
            state.currOffset = Math.min(state.currOffset, sample);
          }
          state.offset = Math.min(state.prevOffset, state.currOffset);
          let captureTime;
          try { captureTime = frame.metadata?.().captureTime; } catch { /* optional */ }
          const timed = typeof captureTime === 'number' && Number.isFinite(captureTime) && captureTime >= 0 && captureTime <= now;
          closeBitmap(state.latest);
          state.latest = frame; state.timestamp = timestamp; state.seq++;
          state.at = timed ? captureTime : tsMs + state.offset;
          state.basis = timed ? 'capture_time' : 'track_timeline';
          state.wake();
        }
      } catch { state.failed = true; }
      finally {
        state.stop();
        try { state.reader.releaseLock(); } catch { /* cancelled read */ }
      }
    })();
    return state;
  }

  async function processorSource(videoEl, signal) {
    const state = watchProcessor(videoEl);
    if (!state || state.failed || state.stopped) return null;
    // Require a delivery after this request, including after an input ACK. A cached frame
    // must not silently become a new observation of an application result.
    let stalled = false;
    try { await state.wait(signal); }
    catch { checkCancelled(signal); stalled = true; }
    checkCancelled(signal);
    if (liveTrack(videoEl) !== state.track) throw new Error('the capture source changed');
    if (state.stopped || !state.latest) {
      state.stop(); return null; // unsupported/silent processor: retain compatibility fallback
    }
    const image = state.latest.clone();
    const sampledAt = performance.now();
    return {image, w:image.displayWidth, h:image.displayHeight,
      source_mode:'track_processor', source_track_id:trackId(state.track),
      source_seq:state.seq, source_age_ms:Math.max(0, sampledAt - state.at), source_sampled_at:sampledAt,
      source_age_basis:state.basis, source_stalled:stalled, done:() => closeBitmap(image)};
  }

  // Prefer a timestamped raw VideoFrame. ImageCapture and the <video> element remain
  // compatibility fallbacks when the browser cannot expose raw track frames here.
  async function frameSource(videoEl, signal) {
    checkCancelled(signal);
    const track = liveTrack(videoEl);
    watchPresentation(videoEl);
    if (!videoEl) throw new Error('this page has no picture from the capture card');
    if (!videoTrack(videoEl)) throw new Error('the capture card is not running on this page');
    if (!track) throw new Error('the capture card stopped');
    const raw = await processorSource(videoEl, signal);
    if (raw) return raw;
    if (track && typeof global.ImageCapture === 'function') {
      try {
        let capture = captures.get(track);
        if (!capture) {
          capture = new global.ImageCapture(track);
          captures.set(track, capture);
        }
        const bitmap = await withTimeout(capture.grabFrame(), GRAB_TIMEOUT_MS, 'grabFrame timed out', closeBitmap, signal);
        if (liveTrack(videoEl) !== track) { closeBitmap(bitmap); throw new Error('the capture source changed'); }
        if (bitmap && bitmap.width && bitmap.height) {
          return { image: bitmap, w: bitmap.width, h: bitmap.height, ...sourceMetadata(videoEl, 'image_capture', track), done: () => closeBitmap(bitmap) };
        }
        closeBitmap(bitmap);
      } catch { checkCancelled(signal); /* fall back to the element */ }
    }
    if (liveTrack(videoEl) !== track) throw new Error('the capture card stopped or changed');
    if (videoEl && videoEl.videoWidth && videoEl.videoHeight && videoEl.readyState >= 2) {
      return { image: videoEl, w: videoEl.videoWidth, h: videoEl.videoHeight, ...sourceMetadata(videoEl, 'video', track), done() {} };
    }
    throw new Error('the capture card has not delivered a picture yet');
  }

  function strokeLine(ctx, color, x1, y1, x2, y2) {
    ctx.strokeStyle = color;
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.stroke();
  }

  function drawLabel(ctx, text, x, y, align, font) {
    const pad = Math.max(2, Math.round(font / 5));
    const w = Math.ceil(ctx.measureText(text).width) + pad * 2;
    const h = font + pad * 2;
    let left = x;
    let top = y;
    if (align === 'top') left = x - w / 2;
    else top = y - h / 2;
    ctx.fillStyle = 'rgba(0, 0, 0, 0.8)';
    ctx.fillRect(Math.round(left), Math.round(top), w, h);
    ctx.fillStyle = '#ffffff';
    ctx.fillText(text, Math.round(left + pad), Math.round(top + pad));
  }

  /** Grid every 10 % of the full screen, labelled 10..90 along the top and left edges. */
  function drawGrid(ctx, w, h) {
    ctx.save();
    ctx.lineWidth = 1;
    for (let i = 1; i < 10; i++) {
      const x = Math.round((w * i) / 10) + 0.5;
      const y = Math.round((h * i) / 10) + 0.5;
      strokeLine(ctx, 'rgba(0, 0, 0, 0.45)', x + 1, 0, x + 1, h);
      strokeLine(ctx, 'rgba(255, 255, 255, 0.6)', x, 0, x, h);
      strokeLine(ctx, 'rgba(0, 0, 0, 0.45)', 0, y + 1, w, y + 1);
      strokeLine(ctx, 'rgba(255, 255, 255, 0.6)', 0, y, w, y);
    }
    const font = clamp(Math.round(Math.min(w, h) / 45), 9, 28);
    ctx.font = `bold ${font}px "Segoe UI", system-ui, sans-serif`;
    ctx.textBaseline = 'top';
    for (let i = 1; i < 10; i++) {
      const label = String(i * 10);
      drawLabel(ctx, label, (w * i) / 10, 1, 'top', font);
      drawLabel(ctx, label, 1, (h * i) / 10, 'left', font);
    }
    ctx.restore();
  }

  function encode(canvas, format, quality) {
    return new Promise((resolve, reject) => {
      try {
        canvas.toBlob((blob) => {
          if (blob) resolve(blob);
          else reject(new Error('the browser could not encode the picture'));
        }, format === 'png' ? 'image/png' : 'image/jpeg', quality);
      } catch (err) {
        reject(err);
      }
    });
  }

  // One persistent worker per relay, with no worker-side request queue. Only the prepared
  // crop/scale/grid bitmap crosses this boundary; full capture pixels stay on this thread.
  function createEncoder() {
    let state = null;
    let unavailable = false;
    let active = null;
    let nextId = 0;

    function stop(error) {
      const old = state;
      state = null;
      if (old) {
        clearTimeout(old.timer);
        old.worker.onmessage = old.worker.onerror = old.worker.onmessageerror = null;
        old.worker.terminate();
        old.resolveReady(false);
      }
      if (active && active.reject) active.reject(error || new Error('the picture encoder stopped'));
    }

    function start() {
      if (unavailable || typeof global.Worker !== 'function' || typeof global.createImageBitmap !== 'function') return Promise.resolve(false);
      if (state) return state.ready;
      let worker;
      try { worker = new global.Worker('/frame-encoder-worker.js'); }
      catch { unavailable = true; return Promise.resolve(false); }
      const current = { worker, started: false, resolveReady: null, ready: null, timer: 0 };
      current.ready = new Promise((resolve) => { current.resolveReady = resolve; });
      state = current;
      const failed = () => {
        if (state !== current) return;
        if (!current.started) unavailable = true;
        stop(new Error('the picture encoder failed'));
      };
      current.timer = setTimeout(failed, WORKER_START_TIMEOUT_MS);
      worker.onerror = worker.onmessageerror = failed;
      worker.onmessage = ({ data }) => {
        if (state !== current || !data) return;
        if (!current.started) {
          if (data.ready !== true) { failed(); return; }
          current.started = true;
          clearTimeout(current.timer);
          current.resolveReady(true);
        } else if (active && data.id === active.id && active.resolve) {
          if (data.error) {
            active.recoverable = data.error !== 'the picture encoder is busy';
            active.reject(new Error(errorText(data.error)));
          } else if (!(data.bytes instanceof ArrayBuffer) || !data.bytes.byteLength ||
                   HEADER_BYTES + data.bytes.byteLength > MAX_MESSAGE_BYTES) {
            active.recoverable = data.bytes instanceof ArrayBuffer &&
              HEADER_BYTES + data.bytes.byteLength > MAX_MESSAGE_BYTES;
            active.reject(new Error('the picture encoder returned invalid bytes'));
          } else active.resolve(new Uint8Array(data.bytes));
        }
      };
      return current.ready;
    }

    async function bytes(canvas, format, quality, signal) {
      if (active) throw new Error('the picture encoder is busy');
      const job = { id: ++nextId, resolve: null, reject: null, recoverable: false };
      active = job;
      let bitmap = null;
      const abort = () => stop(cancellation(signal));
      if (signal) signal.addEventListener('abort', abort, { once: true });
      try {
        checkCancelled(signal);
        const ready = await start();
        checkCancelled(signal);
        if (!ready) {
          // Compatibility fallback only: never retry a submitted worker job or recapture.
          const blob = await withTimeout(encode(canvas, format, quality), REQUEST_TIMEOUT_MS,
            'picture encoding timed out', null, signal);
          return new Uint8Array(await withTimeout(blob.arrayBuffer(), REQUEST_TIMEOUT_MS,
            'picture encoding timed out', null, signal));
        }
        bitmap = await withTimeout(global.createImageBitmap(canvas), ENCODE_TIMEOUT_MS,
          'picture bitmap transfer timed out', closeBitmap, signal);
        checkCancelled(signal);
        if (!state || !state.started) throw new Error('the picture encoder stopped');
        const result = new Promise((resolve, reject) => {
          job.resolve = resolve; job.reject = reject;
          state.worker.postMessage({ id: job.id, bitmap, format, quality }, [bitmap]);
          bitmap = null; // ownership belongs to the worker after a successful transfer
        });
        return await withTimeout(result, ENCODE_TIMEOUT_MS, 'picture encoding timed out', null, signal);
      } catch (err) {
        if (!job.recoverable) stop(err);
        throw err;
      } finally {
        closeBitmap(bitmap);
        if (signal) signal.removeEventListener('abort', abort);
        if (active === job) active = null;
      }
    }
    return { bytes, stop };
  }

  const defaultEncoder = createEncoder();

  /**
   * Grab one frame from a <video> playing a MediaStream.
   * opts: {format: 'jpeg'|'png', quality: 0.1..1, maxWidth: px (0 = full size), grid: bool,
   *        roi?: {x, y, width, height} in full-source pixels}
   * Resolves image bytes/dimensions, ROI and source freshness/acquisition/encoding metadata.
   */
  async function grab(videoEl, opts, control) {
    const o = opts || {};
    const signal = control && control.signal;
    const encoder = control && control.encoder || defaultEncoder;
    const format = o.format === 'png' ? 'png' : 'jpeg';
    const q = Number(o.quality);
    const quality = Number.isFinite(q) && q > 0 ? clamp(q, 0.1, 1) : 0.85;
    const started = performance.now();
    const src = await frameSource(videoEl, signal);
    const captureMs = performance.now() - started;
    let canvas = null;
    try {
      checkCancelled(signal);
      const fullW = src.w;
      const fullH = src.h;
      if (fullW > U16_MAX || fullH > U16_MAX) throw new Error('the picture is too large');
      const roi = o.roi || { x: 0, y: 0, width: fullW, height: fullH };
      if (![roi.x, roi.y, roi.width, roi.height].every(Number.isInteger) ||
          roi.x < 0 || roi.y < 0 || roi.width < 1 || roi.height < 1 ||
          roi.x + roi.width > fullW || roi.y + roi.height > fullH) {
        throw new Error('roi must be a rectangle inside the full screen');
      }
      const maxW = Number(o.maxWidth);
      const imgW = Number.isFinite(maxW) && maxW >= 1 && maxW < roi.width ? Math.max(1, Math.round(maxW)) : roi.width;
      const imgH = Math.max(1, Math.round((roi.height * imgW) / roi.width));
      canvas = document.createElement('canvas');
      canvas.width = imgW;
      canvas.height = imgH;
      const ctx = canvas.getContext('2d', { alpha: false });
      if (!ctx) throw new Error('the browser could not draw the picture');
      ctx.imageSmoothingEnabled = true;
      ctx.imageSmoothingQuality = 'high';
      if (o.roi) ctx.drawImage(src.image, roi.x, roi.y, roi.width, roi.height, 0, 0, imgW, imgH);
      else ctx.drawImage(src.image, 0, 0, imgW, imgH); // preserve the browser's full-frame scaling path
      // Cropped coordinates are supplied in metadata; a full-screen percent grid would mislabel them.
      if (o.grid && !o.roi) drawGrid(ctx, imgW, imgH);
      const encodeAt = performance.now();
      const bytes = await encoder.bytes(canvas, format, quality, signal);
      const encodeMs = performance.now() - encodeAt;
      checkCancelled(signal);
      if (trackId(liveTrack(videoEl)) !== src.source_track_id) throw new Error('the capture source changed while encoding');
      const sourceAge = src.source_age_ms === null ? null : src.source_age_ms + performance.now() - src.source_sampled_at;
      // ImageCapture reads the track even when the browser suppresses video presentation.
      // Old/missing presentation callbacks cannot prove that such a successful grab is stale.
      const suppressed = src.source_mode === 'image_capture' &&
        (document.visibilityState !== 'visible' || (sourceAge !== null && sourceAge >= 3000));
      const reportedAge = suppressed ? null : sourceAge;
      return { bytes, imgW, imgH, fullW, fullH, format, roi,
        source_mode: src.source_mode, source_track_id: src.source_track_id,
        source_seq: suppressed ? null : src.source_seq, source_age_ms: reportedAge,
        source_age_basis: reportedAge === null ? 'unknown' : src.source_age_basis,
        freshness: src.source_stalled ? 'stale' : reportedAge === null ? 'unknown' : reportedAge >= 3000 ? 'stale' : 'fresh',
        capture_ms: captureMs, encode_ms: encodeMs };
    } finally {
      if (canvas) { canvas.width = 0; canvas.height = 0; }
      src.done();
    }
  }

  /** Binary reply: 16-byte big-endian header + image (system_design §4). */
  function pack(id, frame) {
    const buf = new ArrayBuffer(HEADER_BYTES + frame.bytes.length);
    const view = new DataView(buf); // DataView writes big-endian by default
    view.setUint32(0, id >>> 0);
    view.setUint16(4, frame.imgW);
    view.setUint16(6, frame.imgH);
    view.setUint16(8, frame.fullW);
    view.setUint16(10, frame.fullH);
    view.setUint8(12, FORMAT_CODE[frame.format] || FORMAT_CODE.jpeg);
    // bytes 13..15 stay 0
    new Uint8Array(buf, HEADER_BYTES).set(frame.bytes);
    return buf;
  }

  /** Server text message {t:'frame_req', id, format, quality, max_width, grid, roi?} -> grab options. */
  function parseRequest(msg) {
    const id = Number(msg && msg.id);
    if (!Number.isInteger(id) || id < 0 || id > 0xffffffff) return null;
    const maxWidth = Number(msg.max_width);
    let roi = msg.roi;
    if (typeof roi === 'string') {
      const [x, y, width, height] = roi.split(',').map(Number);
      roi = { x, y, width, height };
    }
    return {
      id,
      format: msg.format === 'png' ? 'png' : 'jpeg',
      quality: Number(msg.quality),
      maxWidth: Number.isFinite(maxWidth) && maxWidth > 0 ? maxWidth : 0,
      grid: msg.grid === true || msg.grid === 1 || msg.grid === '1',
      roi: roi || null,
    };
  }

  /**
   * One page's side of the frame relay.
   * opts: {role: 'viewer'|'console', caps: ['frames'] or [], getVideo() -> <video>|null,
   *        label() -> string, sendText(obj) -> bool, sendBinary(ArrayBuffer) -> bool}
   * Call link.onOpen() after every WebSocket open and link.handleRequest(msg) for frame_req.
   */
  function createLink(opts) {
    const o = opts || {};
    const role = o.role === 'console' ? 'console' : 'viewer';
    let caps = Array.isArray(o.caps) ? o.caps.slice() : [];
    let lastVideo = '';
    let active = null;
    let pending = null;
    let generation = 0;
    let stopped = false;
    const encoder = createEncoder();
    const watched = new WeakSet();

    const sendText = (msg) => {
      try { return !!o.sendText(msg); } catch { return false; }
    };
    const sendBinary = (buf) => {
      try { return !!o.sendBinary(buf); } catch { return false; }
    };
    const currentVideo = () => {
      try { return o.getVideo ? o.getVideo() : null; } catch { return null; }
    };

    function videoState() {
      const el = currentVideo();
      const track = liveTrack(el);
      watchPresentation(el);
      if (!stopped && caps.includes('frames')) watchProcessor(el);
      else if (el) stopProcessor(el);
      let w = el ? el.videoWidth || 0 : 0;
      let h = el ? el.videoHeight || 0 : 0;
      if (track && (!w || !h)) {
        try {
          const s = track.getSettings ? track.getSettings() : {};
          w = s.width || 0;
          h = s.height || 0;
        } catch { /* no settings */ }
      }
      const ok = !!track && w > 0 && h > 0;
      let label = '';
      try { label = (o.label && o.label()) || (track && track.label) || ''; } catch { label = ''; }
      return {
        t: 'video', ok, w: ok ? w : 0, h: ok ? h : 0, label: String(label).slice(0, 200),
        visible: document.visibilityState === 'visible',
        source_track_id: trackId(track),
      };
    }

    function reportVideo(force) {
      const state = videoState();
      const key = JSON.stringify(state);
      if (!force && key === lastVideo) return;
      if (sendText(state)) lastVideo = key; // remembered only once it actually went out
    }

    function sayHello() {
      const advertised = caps.slice();
      if (advertised.includes('frames') && !advertised.includes('frame_meta_v1')) advertised.push('frame_meta_v1');
      sendText({ t: 'hello', role, caps: advertised });
    }

    function onOpen() {
      if (stopped) return;
      invalidate();
      lastVideo = '';
      sayHello();
      reportVideo(true);
    }

    function setCaps(list) {
      caps = Array.isArray(list) ? list.slice() : [];
      if (!caps.includes('frames')) invalidate();
      sayHello();
      reportVideo(true);
    }

    function finish(entry, error, frame) {
      if (entry.replied) return;
      entry.replied = true;
      clearTimeout(entry.timer);
      if (entry.generation !== generation || stopped) return;
      const req = entry.req;
      if (error) { sendText({ t: 'frame_err', id: req.id, error: errorText(error) }); return; }
      const { source_mode, source_track_id, source_seq, source_age_ms, source_age_basis, freshness, capture_ms, encode_ms, roi } = frame;
      sendText({ t: 'frame_meta', id: req.id, source_mode, source_track_id,
        source_seq, source_age_ms, source_age_basis, freshness, capture_ms, encode_ms, roi });
      sendBinary(pack(req.id, frame));
    }

    function invalidate() {
      const error = new Error('the picture connection changed');
      for (const entry of [active, pending]) if (entry) {
        entry.controller.abort(error);
        finish(entry, error);
      }
      generation++;
      pending = null;
      encoder.stop(error);
      const el = currentVideo();
      if (el) stopProcessor(el);
    }

    async function respond(entry) {
      active = entry;
      try {
        checkCancelled(entry.controller.signal);
        if (performance.now() >= entry.deadline) throw new Error('the picture did not arrive in time');
        if (liveTrack(currentVideo()) !== entry.track) throw new Error('the capture source changed while waiting');
        const frame = await grab(currentVideo(), entry.req, { signal: entry.controller.signal, encoder });
        if (performance.now() >= entry.deadline) throw new Error('the picture did not arrive in time');
        if (HEADER_BYTES + frame.bytes.length > MAX_MESSAGE_BYTES) {
          throw new Error('the picture is larger than 8 MiB; ask for jpeg or a smaller max_width');
        }
        finish(entry, null, frame);
      } catch (err) {
        finish(entry, err);
      } finally {
        if (active === entry) active = null;
        if (pending && !stopped) {
          const next = pending;
          pending = null;
          if (!next.controller.signal.aborted && next.generation === generation) respond(next);
        }
      }
    }

    function handleRequest(msg) {
      const req = parseRequest(msg);
      if (!req) return;
      if (stopped || !caps.includes('frames') || (active && pending)) {
        sendText({ t: 'frame_err', id: req.id, error: active && pending ?
          'the picture relay is busy; at most one request may wait' : 'this page does not provide frames' });
        return;
      }
      const entry = { req, generation, track: liveTrack(currentVideo()),
        controller: new AbortController(), deadline: performance.now() + REQUEST_TIMEOUT_MS,
        replied: false, timer: 0 };
      // Include queue residence in the deadline: the server starts waiting when it sends.
      entry.timer = setTimeout(() => {
        const error = new Error('the picture did not arrive in time');
        entry.controller.abort(error);
        if (pending === entry) pending = null;
        finish(entry, error);
      }, REQUEST_TIMEOUT_MS);
      if (active) pending = entry;
      else respond(entry);
    }

    function watch(el) {
      if (!el || watched.has(el)) return;
      watched.add(el);
      ['loadedmetadata', 'resize', 'emptied', 'playing', 'ended'].forEach((type) => {
        el.addEventListener(type, () => reportVideo(false));
      });
    }

    document.addEventListener('visibilitychange', () => reportVideo(false));
    // Safety net for changes no event announces (track ended, device swapped): sends only on change.
    const poll = setInterval(() => reportVideo(false), 2000);

    return {
      onOpen, onClose: invalidate, setCaps, reportVideo, handleRequest, watch, videoState,
      caps: () => caps.slice(),
      stop() { stopped = true; invalidate(); clearInterval(poll); },
    };
  }

  global.LKVM_FRAME = { grab, pack, parseRequest, createLink, drawGrid, FORMAT_CODE, HEADER_BYTES };
})(typeof window !== 'undefined' ? window : globalThis);
