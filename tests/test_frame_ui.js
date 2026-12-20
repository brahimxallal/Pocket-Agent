/* Synthetic browser tests only. No device, desktop, network, or third-party dependencies. */
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

function frameHarness(options = {}) {
  let now = 100;
  const draws = [];
  const callbacks = [];
  const canvases = [];
  const timers = new Map();
  let timerId = 0;
  const track = { readyState: 'live', label: 'synthetic', getSettings: () => ({ width: 1920, height: 1080 }) };
  const video = { srcObject: { getVideoTracks: () => [track] }, videoWidth: 1920, videoHeight: 1080,
    readyState: 2, addEventListener() {} };
  if (options.presentation) video.requestVideoFrameCallback = (fn) => { callbacks.push(fn); return callbacks.length; };
  const ctx = { drawImage: (...args) => draws.push(args) };
  const sandbox = { setTimeout, clearTimeout, setInterval: () => 1, clearInterval() {},
    performance: { now: () => now }, Uint8Array, ArrayBuffer, DataView,
    document: { visibilityState: 'visible', addEventListener() {}, createElement: () => {
      const canvas = { getContext: () => ctx, toBlob: (fn) => {
        canvas.encoded = true; fn(new Blob(['synthetic']));
      } };
      canvases.push(canvas); return canvas;
    } },
    AbortController,
  };
  if (options.timers) {
    sandbox.setTimeout = (fn, ms) => { const id = ++timerId; timers.set(id, {fn, at:now + ms}); return id; };
    sandbox.clearTimeout = (id) => timers.delete(id);
  }
  Object.assign(sandbox, options.env);
  if (options.imageCapture) sandbox.ImageCapture = options.imageCapture;
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../ui/frame.js'), 'utf8'), sandbox);
  return { frame: sandbox.LKVM_FRAME, track, video, draws, canvases, timers,
    visibility: (value) => { sandbox.document.visibilityState = value; },
    advance: (ms, runTimers = true) => { now += ms; if (!runTimers) return; for (const [id, timer] of [...timers]) {
      if (timer.at <= now) { timers.delete(id); timer.fn(); }
    } }, present: (seq) => callbacks.shift()(now, { presentedFrames: seq }) };
}

function workerHarness(options = {}) {
  const workers = [], bitmaps = [];
  class Worker {
    constructor(url) {
      this.url = url; this.messages = []; this.terminated = false; workers.push(this);
      Promise.resolve().then(() => options.startupError ? this.onerror?.({message:'startup failed'}) : this.onmessage?.({data:{ready:!options.unsupported}}));
    }
    postMessage(message, transfer) {
      this.messages.push({message, transfer});
      if (options.postError) throw new Error('transfer failed');
      if (!options.hold) Promise.resolve().then(() => this.reply(message.id));
    }
    reply(id = this.messages[0].message.id) {
      this.onmessage?.({data:{id, bytes:new Uint8Array([1,2,3]).buffer}});
    }
    terminate() { this.terminated = true; }
  }
  const h = frameHarness({timers:true, presentation:options.presentation, env:{Worker,
    createImageBitmap: (canvas) => {
      if (options.bitmap) return options.bitmap(canvas);
      const bitmap = {width:canvas.width,height:canvas.height,closed:false,close(){this.closed=true;}};
      bitmaps.push(bitmap); return Promise.resolve(bitmap);
    }}});
  return {...h, workers, bitmaps};
}

// A controllable raw track: never opens a camera or uses target pixels.
function processorHarness() {
  const readers = [], frames = [];
  class MediaStreamTrackProcessor {
    constructor(options) {
      const reader = { options, pending: null, cancelled: false, released: false,
        read() { this.pending = deferred(); return this.pending.promise; },
        cancel() { this.cancelled = true; this.pending?.resolve({done:true}); return Promise.resolve(); },
        releaseLock() { this.released = true; } };
      readers.push(reader); this.readable = {getReader: () => reader};
    }
  }
  const h = frameHarness({timers:true, env:{MediaStreamTrackProcessor}});
  function deliver(timestamp, metadata = {}, reader = readers.at(-1)) {
    function make() {
      const frame = {timestamp, displayWidth:1920, displayHeight:1080, closed:false,
        metadata:()=>metadata, close(){this.closed=true;}, clone:()=>make()};
      frames.push(frame); return frame;
    }
    const frame = make(); reader.pending.resolve({value:frame,done:false}); return frame;
  }
  return {...h, readers, frames, deliver};
}

for (const visibility of ['visible', 'hidden']) test(`raw track frames establish ${visibility} freshness without presentation callbacks`, async () => {
  const h = processorHarness(); h.visibility(visibility);
  const pending = h.frame.grab(h.video); await flush();
  assert.equal(h.readers.length, 1);
  assert.equal(h.readers[0].options.maxBufferSize, 1);
  const source = h.deliver(5000000); await flush();
  const frame = await pending;
  assert.equal(frame.source_mode, 'track_processor');
  assert.equal(frame.source_age_basis, 'track_timeline');
  assert.equal(frame.freshness, 'fresh');
  assert.equal(frame.source_age_ms, 0);
  assert.equal(frame.source_seq, 1);
  assert.equal(source.closed, false); // the single latest source frame is retained
  assert.equal(h.frames[1].closed, true); // the exported clone is released
});

test('raw frame capture time takes precedence over delivery time and includes encoding', async () => {
  const h = processorHarness();
  const encoder = {bytes:async()=>{h.advance(20);return new Uint8Array([1]);}};
  const pending = h.frame.grab(h.video, {}, {encoder}); await flush();
  h.deliver(5000000, {captureTime:50});
  await pending.then(frame => {
    assert.equal(frame.source_age_basis, 'capture_time');
    assert.equal(frame.source_age_ms, 70);
  });
});

test('raw timestamp gaps detect delayed delivery without comparing unrelated clock origins', async () => {
  const h = processorHarness();
  let pending = h.frame.grab(h.video); await flush(); h.deliver(5000000); await pending;
  h.advance(3500);
  pending = h.frame.grab(h.video); await flush(); h.deliver(5010000);
  const frame = await pending;
  assert.equal(frame.source_age_ms, 3490);
  assert.equal(frame.freshness, 'stale');
});

test('repeated raw timestamps never renew freshness, even when pixels are delivered again', async () => {
  const h = processorHarness();
  let pending = h.frame.grab(h.video); await flush(); const first = h.deliver(5000000); await pending;
  h.advance(3500);
  pending = h.frame.grab(h.video); await flush(); const duplicate = h.deliver(5000000);
  await flush(); h.advance(1501);
  const frame = await pending;
  assert.equal(frame.freshness, 'stale');
  assert.equal(frame.source_age_ms, 5001);
  assert.equal(frame.source_seq, 1);
  assert.equal(first.closed, false);
  assert.equal(duplicate.closed, true);
});

test('replayed raw frames cannot satisfy a post-request observation or return fresh on timeout', async () => {
  const h=processorHarness();
  let pending=h.frame.grab(h.video); await flush(); h.deliver(5000000); await pending;
  let settled=false;
  pending=h.frame.grab(h.video).then(frame=>{settled=true;return frame;}); await flush();
  h.deliver(5000000); await flush();
  assert.equal(settled,false);
  h.advance(1501);
  const frame=await pending;
  assert.equal(frame.freshness,'stale');
  assert.equal(frame.source_seq,1);
});

test('a new request waits for a post-request raw frame instead of returning a pre-action frame', async () => {
  const h = processorHarness();
  let pending = h.frame.grab(h.video); await flush(); const first=h.deliver(5000000); await pending;
  let settled=false;
  pending=h.frame.grab(h.video).then(frame=>{settled=true;return frame;}); await flush();
  assert.equal(settled,false);
  h.advance(33); h.deliver(5033000); const frame=await pending;
  assert.equal(frame.source_seq,2);
  assert.equal(frame.source_age_ms,0);
  assert.equal(first.closed,true);
});

test('a stalled raw track returns a bounded, explicitly stale last frame', async () => {
  const h=processorHarness();
  let pending=h.frame.grab(h.video); await flush(); h.deliver(5000000); await pending;
  h.advance(3100); pending=h.frame.grab(h.video); await flush(); h.advance(1501);
  const frame=await pending;
  assert.equal(frame.freshness,'stale');
  assert.equal(frame.source_age_ms,4601);
});

test('raw capture resources are released on relay stop without stopping the original track', async () => {
  const h=processorHarness();
  const link=h.frame.createLink({caps:['frames'],getVideo:()=>h.video,sendText:()=>true});
  link.videoState(); await flush();
  assert.equal(h.readers.length,1);
  const source=h.deliver(5000000); await flush(); link.stop(); await flush();
  assert.equal(source.closed,true);
  assert.equal(h.readers[0].cancelled,true);
  assert.equal(h.readers[0].released,true);
  assert.equal(h.track.readyState,'live');
});

test('a raw source replacement closes retained and late frames from the previous source', async () => {
  const h=processorHarness();
  let pending=h.frame.grab(h.video); await flush(); const first=h.deliver(5000000); await pending;
  const previous=h.readers[0];
  const replacement={readyState:'live'};
  h.video.srcObject={getVideoTracks:()=>[replacement]};
  pending=h.frame.grab(h.video); await flush();
  assert.equal(previous.cancelled,true); assert.equal(first.closed,true);
  h.deliver(100); const frame=await pending;
  assert.equal(frame.source_seq,1); assert.equal(frame.source_age_ms,0);
  assert.notEqual(frame.source_track_id,null);
});

test('cancelling a raw-frame wait does not encode or leak a late snapshot', async () => {
  const h=processorHarness(), controller=new AbortController();
  const pending=h.frame.grab(h.video,{}, {signal:controller.signal}); await flush();
  controller.abort(new Error('cancelled synthetic request'));
  await assert.rejects(pending,/cancelled/);
  assert.equal(h.draws.length,0);
  h.deliver(5000000); await flush();
  assert.equal(h.frames.length,1);
});

for (const captureTime of [null, NaN, Infinity, -1, 101, '50']) test(`invalid raw capture time ${captureTime} uses the relative timeline`, async () => {
  const h=processorHarness();
  const pending=h.frame.grab(h.video); await flush(); h.deliver(5000000,{captureTime});
  const frame=await pending;
  assert.equal(frame.source_age_basis,'track_timeline'); assert.equal(frame.source_age_ms,0);
});

test('an unavailable raw processor retains the ImageCapture compatibility path', async () => {
  const h=frameHarness({env:{MediaStreamTrackProcessor:class {constructor(){throw new Error('unsupported');}}},
    imageCapture:class {grabFrame(){return Promise.resolve({width:1920,height:1080,close(){}});}}});
  const frame=await h.frame.grab(h.video);
  assert.equal(frame.source_mode,'image_capture');
  assert.equal(frame.source_age_basis,'unknown');
});

test('worker receives only the prepared ROI bitmap and returns transferable bytes', async () => {
  const h = workerHarness();
  const frame = await h.frame.grab(h.video,{roi:{x:100,y:200,width:400,height:300},maxWidth:200});
  assert.equal(h.workers.length,1);
  assert.equal(h.workers[0].url,'/frame-encoder-worker.js');
  const {message,transfer} = h.workers[0].messages[0];
  assert.equal(message.bitmap.width,200); assert.equal(message.bitmap.height,150);
  assert.equal(transfer[0],message.bitmap);
  assert.deepEqual([...frame.bytes],[1,2,3]);
  assert.equal(h.canvases[0].encoded,undefined);
  assert.equal(h.canvases[0].width,0);
  await h.frame.grab(h.video);
  assert.equal(h.workers.length,1);
});

test('worker startup failure falls back to the same prepared canvas once', async () => {
  const h = workerHarness({startupError:true});
  await h.frame.grab(h.video);
  await h.frame.grab(h.video);
  assert.equal(h.workers.length,1);
  assert.equal(h.workers[0].terminated,true);
  assert.equal(h.canvases[0].encoded,true);
});

test('unsupported worker context falls back without submitting a bitmap', async () => {
  const h=workerHarness({unsupported:true});
  await h.frame.grab(h.video);
  assert.equal(h.workers[0].messages.length,0);
  assert.equal(h.canvases[0].encoded,true);
});

test('worker timeout terminates the job without falling back or accepting its late reply', async () => {
  const h = workerHarness({hold:true});
  const task = h.frame.grab(h.video);
  const rejected = assert.rejects(task,/timed out/);
  await flush();
  assert.equal(h.workers.length,1);
  h.advance(2801); await rejected;
  assert.equal(h.workers[0].terminated,true);
  assert.equal(h.canvases[0].encoded,undefined);
  h.workers[0].reply(); await flush();
  assert.equal(h.canvases[0].width,0);
});

test('failed bitmap transfer closes the bitmap and releases the prepared canvas', async () => {
  const h = workerHarness({postError:true});
  await assert.rejects(h.frame.grab(h.video),/transfer failed/);
  assert.equal(h.bitmaps[0].closed,true);
  assert.equal(h.canvases[0].width,0);
  assert.equal(h.canvases[0].encoded,undefined);
});

test('relay admits one active and one pending request then rejects excess work', async () => {
  const h = workerHarness({hold:true}); const sent=[];
  const link = h.frame.createLink({caps:['frames'],getVideo:()=>h.video,
    sendText:msg=>{sent.push(msg);return true;},sendBinary:()=>true});
  link.handleRequest({id:1}); link.handleRequest({id:2}); link.handleRequest({id:3});
  await flush();
  assert.match(sent.find(msg=>msg.id===3)?.error || '',/busy/);
  assert.equal(h.workers[0].messages.length,1);
  h.workers[0].reply(); await flush();
  assert.equal(h.workers[0].messages.length,2);
  h.workers[0].reply(h.workers[0].messages[1].message.id); await flush();
  link.stop();
});

test('queued frame deadline is measured from arrival and never starts expired acquisition', async () => {
  const pending = deferred();
  const h = workerHarness({bitmap:()=>pending.promise}); const sent=[];
  const link = h.frame.createLink({caps:['frames'],getVideo:()=>h.video,
    sendText:msg=>{sent.push(msg);return true;},sendBinary:()=>true});
  link.handleRequest({id:1}); link.handleRequest({id:2}); await flush();
  h.advance(2801); await flush();
  assert.equal(sent.filter(msg=>msg.t==='frame_err').length,2);
  assert.equal(h.canvases.length,1);
  let closed=false;
  pending.resolve({width:1920,height:1080,close(){closed=true;}}); await flush();
  assert.equal(closed,true);
  link.stop();
});

test('delayed timeout callbacks cannot start expired queued work or emit a late frame', async () => {
  const h=workerHarness({hold:true}); const sent=[];
  const link=h.frame.createLink({caps:['frames'],getVideo:()=>h.video,
    sendText:msg=>{sent.push(msg);return true;},sendBinary:()=>true});
  link.handleRequest({id:1}); link.handleRequest({id:2}); await flush();
  h.advance(2801,false);
  h.workers[0].reply(); await flush();
  assert.equal(h.canvases.length,1);
  assert.equal(sent.filter(msg=>msg.t==='frame_err').length,2);
  assert.equal(sent.some(msg=>msg.t==='frame_meta'),false);
  link.stop();
});

test('stop and reconnect discard work from an earlier link generation', async () => {
  for (const action of ['stop','onOpen','onClose']) {
    const h = workerHarness({hold:true}); const sent=[];
    const link = h.frame.createLink({caps:['frames'],getVideo:()=>h.video,
      sendText:msg=>{sent.push(msg);return true;},sendBinary:buf=>{sent.push(buf);return true;}});
    link.handleRequest({id:1}); link.handleRequest({id:2}); await flush();
    const worker = h.workers[0];
    link[action](); worker.reply(); await flush();
    assert.equal(worker.terminated,true);
    assert.equal(sent.some(msg=>msg.t==='frame_meta'),false);
    assert.equal(h.canvases.length,1);
    link.stop();
  }
});

test('source age includes worker processing and source replacement discards its result', async () => {
  const h = workerHarness({hold:true,presentation:true});
  const first = h.frame.grab(h.video); await flush(); h.workers[0].reply(); await first;
  h.present(7); h.advance(20);
  const next = h.frame.grab(h.video); await flush(); h.advance(35);
  h.workers[0].reply(h.workers[0].messages[1].message.id);
  assert.equal((await next).source_age_ms,55);
  const last = h.frame.grab(h.video); await flush();
  h.video.srcObject={getVideoTracks:()=>[{readyState:'live'}]};
  h.workers[0].reply(h.workers[0].messages[2].message.id);
  await assert.rejects(last,/changed/);
});

test('queued requests cannot acquire from a replacement capture source', async () => {
  const h = workerHarness({hold:true}); const sent=[];
  const link = h.frame.createLink({caps:['frames'],getVideo:()=>h.video,
    sendText:msg=>{sent.push(msg);return true;},sendBinary:()=>true});
  link.handleRequest({id:1}); link.handleRequest({id:2}); await flush();
  const replacement={readyState:'live'};
  h.video.srcObject={getVideoTracks:()=>[replacement]};
  h.workers[0].reply(); await flush();
  assert.equal(h.canvases.length,1);
  assert.equal(sent.filter(msg=>msg.t==='frame_err').length,2);
  link.stop();
});

test('worker script closes inputs, frees its canvas and transfers encoded storage', async () => {
  const sent=[], canvases=[]; let closed=0;
  class OffscreenCanvas {
    constructor(width,height) {this.width=width;this.height=height;canvases.push(this);}
    getContext(){return {drawImage(){}};}
    convertToBlob({type}) {return Promise.resolve(new Blob(['encoded'],{type}));}
  }
  const self={postMessage:(data,transfer)=>sent.push({data,transfer})};
  const sandbox={self,OffscreenCanvas}; vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../ui/frame-encoder-worker.js'),'utf8'),sandbox);
  assert.equal(sent[0].data.ready,true);
  await self.onmessage({data:{id:9,bitmap:{width:200,height:150,close(){closed++;}},format:'png',quality:.8}});
  const reply=sent.at(-1);
  assert.equal(reply.data.id,9);
  assert.equal(reply.transfer[0],reply.data.bytes);
  assert.ok(closed>=1);
  assert.equal(canvases[0].width,0);
});

test('worker script rejects concurrent input and closes it without queuing pixels', async () => {
  const sent=[], pending=deferred(); let rejectedClosed=false;
  class OffscreenCanvas {
    constructor(width,height){this.width=width;this.height=height;}
    getContext(){return {drawImage(){}};}
    convertToBlob(){return pending.promise;}
  }
  const self={postMessage:(data)=>sent.push(data)};
  const sandbox={self,OffscreenCanvas}; vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../ui/frame-encoder-worker.js'),'utf8'),sandbox);
  const first=self.onmessage({data:{id:1,bitmap:{width:2,height:2,close(){}},format:'png'}});
  await self.onmessage({data:{id:2,bitmap:{close(){rejectedClosed=true;}},format:'png'}});
  assert.equal(rejectedClosed,true); assert.match(sent.at(-1).error,/busy/);
  pending.resolve(new Blob(['pixels'],{type:'image/png'})); await first;
});

test('worker startup rejects an unavailable 2D context and frees its probe canvas', () => {
  const sent=[],canvases=[];
  class OffscreenCanvas {
    constructor(width,height){this.width=width;this.height=height;canvases.push(this);}
    getContext(){return null;}
    convertToBlob(){}
  }
  const sandbox={self:{postMessage:data=>sent.push(data)},OffscreenCanvas}; vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../ui/frame-encoder-worker.js'),'utf8'),sandbox);
  assert.equal(sent[0].ready,false);
  assert.equal(canvases[0].width,0);
});

test('ended video tracks cannot return their frozen last frame', async () => {
  const h = frameHarness();
  h.track.readyState = 'ended';
  await assert.rejects(h.frame.grab(h.video), /stopped/);
  assert.equal(h.draws.length, 0);
});

test('ROI is cropped at source resolution before encoding', async () => {
  const h = frameHarness();
  const result = await h.frame.grab(h.video, { roi: { x: 100, y: 200, width: 400, height: 300 }, maxWidth: 200 });
  assert.equal(result.imgW, 200);
  assert.equal(result.imgH, 150);
  assert.equal(result.fullW, 1920);
  assert.deepEqual(h.draws[0].slice(1), [100, 200, 400, 300, 0, 0, 200, 150]);
});

test('unavailable presentation evidence stays explicitly unknown', async () => {
  const h = frameHarness();
  const result = await h.frame.grab(h.video);
  assert.equal(result.freshness, 'unknown');
  assert.equal(result.source_age_ms, null);
  assert.equal(result.source_seq, null);
  assert.equal(result.source_mode, 'video');
});

test('presentation sequence and age distinguish progressing and stale sources', async () => {
  const h = frameHarness({ presentation: true });
  await h.frame.grab(h.video);
  h.present(8);
  h.advance(40);
  let result = await h.frame.grab(h.video);
  assert.equal(result.freshness, 'fresh');
  assert.equal(result.source_seq, 8);
  assert.equal(result.source_age_ms, 40);
  h.advance(3001);
  result = await h.frame.grab(h.video);
  assert.equal(result.freshness, 'stale');
});

test('relay metadata precedes unchanged binary header and advertises capability', async () => {
  const h = frameHarness();
  const sent = [];
  const link = h.frame.createLink({ caps: ['frames'], getVideo: () => h.video,
    sendText: (msg) => { sent.push(msg); return true; }, sendBinary: (buf) => { sent.push(buf); return true; } });
  link.onOpen();
  link.handleRequest({ id: 7, t: 'frame_req', roi: { x: 10, y: 20, width: 100, height: 80 } });
  await new Promise((resolve) => setImmediate(resolve));
  assert.ok(sent[0].caps.includes('frame_meta_v1'));
  const idx = sent.findIndex((msg) => msg.t === 'frame_meta');
  assert.ok(idx >= 0);
  assert.equal(sent[idx].id, 7);
  assert.equal(sent[idx].roi.width, 100);
  assert.equal(new DataView(sent[idx + 1]).getUint32(0), 7);
  assert.equal(new DataView(sent[idx + 1]).getUint16(4), 100);
});

test('same-size track replacement has a different opaque source identity', () => {
  const h = frameHarness();
  const link = h.frame.createLink({ caps: ['frames'], getVideo: () => h.video, sendText: () => true });
  const first = link.videoState().source_track_id;
  h.video.srcObject = { getVideoTracks: () => [{ readyState: 'live' }] };
  const second = link.videoState().source_track_id;
  assert.ok(first);
  assert.notEqual(first, second);
});

function deferred() {
  let resolve, reject;
  const promise = new Promise((r, j) => { resolve = r; reject = j; });
  return { promise, resolve, reject };
}
const flush = async () => { for (let i = 0; i < 15; i++) await Promise.resolve(); };

function agentHarness(options = {}) {
  let now = 100;
  let timerId = 0;
  const timers = new Map();
  const elements = new Map();
  const calls = [];
  const revoked = [];
  const sockets = [];
  const noopCtx = { drawImage() {}, save() {}, restore() {}, fillRect() {}, beginPath() {}, moveTo() {}, lineTo() {}, stroke() {}, arc() {}, fillText() {} };
  const el = (id) => {
    if (!elements.has(id)) elements.set(id, { id, dataset: {}, style: { setProperty() {} }, checked: true,
      hidden: false, value: '', children: [], options: [], textContent: '', listeners: {},
      parentElement: { clientWidth: 600 },
      addEventListener(name, fn) { this.listeners[name] = fn; }, setAttribute(name, val) { this[name] = val; },
      append() {}, prepend() {}, getBoundingClientRect: () => ({ left: 0, top: 0, width: 100, height: 100 }),
      getContext: () => noopCtx, setPointerCapture() {}, scrollIntoView() {},
    });
    return elements.get(id);
  };
  class SyntheticImage { constructor() { this.naturalWidth = 1600; this.naturalHeight = 900; }
    decode() { return options.decode ? options.decode() : Promise.resolve(); } }
  const response = (extra = {}) => ({ ok: true, status: 200,
    headers: { get: (name) => ({ 'X-Screen-Width': '1920', 'X-Screen-Height': '1080',
      'X-Frame-Freshness': 'fresh', 'X-Source-Age-Ms': '20',
      'X-Observation-Id': extra.id || 'obs-1', 'X-Control-Epoch': 'epoch-synthetic-4', 'X-Source-Generation': 'generation-synthetic-2', ...extra.headers })[name] ?? null },
    blob: () => options.body ? options.body() : Promise.resolve(new Blob(['synthetic'])),
    json: () => Promise.resolve({ ok: true, elapsed_ms: 10 }),
  });
  class SyntheticWebSocket {
    constructor(url) { this.url = url; this.readyState = 1; sockets.push(this); }
    send() {}
    close() {}
  }
  const sandbox = { performance: { now: () => now },
    setTimeout: (fn, delay) => { const id = ++timerId; timers.set(id, { fn, at: now + delay }); return id; },
    clearTimeout: (id) => timers.delete(id), setInterval: () => 1, clearInterval() {},
    requestAnimationFrame: (fn) => { fn(); return 1; }, cancelAnimationFrame() {},
    location: options.location || { protocol: 'http:', host: '127.0.0.1:8766' },
    WebSocket: options.WebSocket || SyntheticWebSocket,
    document: { hidden: false, getElementById: el, querySelector: () => null,
      createElement: () => el(`temp${elements.size}`), createTextNode: (x) => x },
    URL: { createObjectURL: () => `blob:synthetic-${calls.length}`, revokeObjectURL: (url) => revoked.push(url) },
    Image: SyntheticImage, HTMLImageElement: SyntheticImage, Blob, AbortController,
    crypto: { randomUUID: () => `request-${calls.length}` },
    fetch: (url, init) => { calls.push({ url, init }); return options.fetch ? options.fetch(url, init, response) : Promise.resolve(response()); },
  };
  if (options.createImageBitmap) sandbox.createImageBitmap = options.createImageBitmap;
  sandbox.window = sandbox;
  vm.createContext(sandbox);
  const source = fs.readFileSync(path.join(__dirname, '../ui/agent.js'), 'utf8').replace(/  init\(\);\s*\}\)\(\);\s*$/, `
    globalThis.agentTest = { pic, view, queue, refreshPicture, renderScreen, act, bindPicture, bindZoom, zoomPoint, clickAt, clickFromForm, doScroll, doDrag, fullFrame, openZoom, zoom, wsConnect };
  })();`);
  vm.runInContext(source, sandbox);
  sandbox.addEventListener = () => {};
  return { api: sandbox.agentTest, el, calls, revoked, response, sockets,
    advance(ms) { now += ms; for (const [id, t] of [...timers]) { if (t.at <= now) { timers.delete(id); t.fn(); } } },
  };
}

for (const phase of ['fetch', 'body', 'decode']) {
  test(`screenshot deadline includes stalled ${phase}`, async () => {
    const pending = deferred();
    const opts = { [phase]: () => pending.promise };
    const h = agentHarness(opts);
    let settled = false;
    const task = h.api.refreshPicture(true).then(() => { settled = true; });
    await flush();
    h.advance(3001);
    await flush();
    assert.equal(settled, true);
    assert.equal(h.api.pic.inflight, false);
    assert.equal(h.api.pic.error.code, 'timeout');
    assert.equal(h.calls[0].init.signal.aborted, true);
    await task;
  });
}

test('stale watchdog disables picture clicks independently of fetch completion', async () => {
  const h = agentHarness();
  await h.api.refreshPicture(true);
  h.advance(3100);
  h.api.renderScreen();
  h.api.bindPicture();
  const e = { button: 0, pointerId: 1, clientX: 20, clientY: 30, preventDefault() {} };
  h.el('screen').listeners.pointerdown(e);
  h.el('screen').listeners.pointerup(e);
  await flush();
  assert.match(h.el('stScreen').textContent, /stale/i);
  assert.equal(h.calls.filter((c) => c.init.method === 'POST').length, 0);
});

test('refresh-off picture is labelled as a frozen snapshot', async () => {
  const h = agentHarness();
  await h.api.refreshPicture(true);
  h.el('liveToggle').checked = false;
  h.api.renderScreen();
  assert.match(h.el('stScreen').textContent, /frozen snapshot/i);
});

test('an action acknowledgement queues one fresh fetch behind a pre-action fetch', async () => {
  const pending = deferred();
  let shots = 0;
  const h = agentHarness({ fetch: (url, init, response) => {
    if (url.includes('/screenshot')) { shots++; if (shots === 1) return pending.promise; }
    return Promise.resolve(response());
  } });
  const initial = h.api.refreshPicture();
  await flush();
  await h.api.act('test key', '/key', { keys: 'enter' });
  await h.api.act('second key', '/key', { keys: 'tab' });
  assert.equal(shots, 1);
  pending.resolve(h.response());
  await initial;
  await flush();
  assert.equal(shots, 2);
  assert.match(h.calls.filter((c) => c.url.includes('/screenshot'))[1].url, /fresh=1/);
});

test('a failed urgent refresh keeps later retries uncached until a post-action picture arrives', async () => {
  let shots = 0;
  const h = agentHarness({ fetch: (url, init, response) => {
    if (url.includes('/screenshot') && ++shots === 2) return Promise.reject(new Error('synthetic outage'));
    return Promise.resolve(response());
  } });
  await h.api.refreshPicture(true);
  await h.api.act('test key', '/key', { keys: 'enter' });
  await flush();
  h.advance(1001);
  await h.api.refreshPicture();
  assert.match(h.calls.filter((c) => c.url.includes('/screenshot')).at(-1).url, /fresh=1/);
  assert.equal(h.api.pic.observedRevision, h.api.pic.actionRevision);
});

test('gesture keeps the displayed observation when a newer picture arrives before release', async () => {
  const h = agentHarness();
  await h.api.refreshPicture(true);
  h.api.bindPicture();
  const e = { button: 0, pointerId: 1, clientX: 20, clientY: 30, preventDefault() {} };
  h.el('screen').listeners.pointerdown(e);
  h.api.pic.observationId = 'obs-new';
  h.api.pic.controlEpoch = 'epoch-new';
  h.el('screen').listeners.pointerup(e);
  await flush();
  const payload = JSON.parse(h.calls.find((c) => c.init.method === 'POST').init.body);
  assert.equal(payload.observation_id, 'obs-1');
  assert.equal(payload.control_epoch, 'epoch-synthetic-4');
  assert.ok(payload.request_id);
});

test('detail fetch requests a fresh source crop and retains its observation', async () => {
  const h = agentHarness({ fetch: (url, init, response) => Promise.resolve(response({ headers: url.includes('roi=')
    ? { 'X-Crop-X': '720', 'X-Crop-Y': '405', 'X-Crop-Width': '480', 'X-Crop-Height': '270' } : {} })) });
  await h.api.refreshPicture(true);
  const detail = await h.api.fullFrame({ x: 50, y: 50 });
  const url = h.calls[1].url;
  assert.match(url, /fresh=1/);
  assert.match(url, /format=png/);
  assert.match(url, /roi=720,405,480,270/);
  assert.equal(detail.observation.observation_id, 'obs-1');
  assert.equal(detail.observation.control_epoch, 'epoch-synthetic-4');
  assert.equal(h.api.pic.sourceGeneration, 'generation-synthetic-2');
  assert.equal(detail.roi.x, 720);
});

test('detail fallback does not assume an older server applied the ROI', async () => {
  const h = agentHarness();
  await h.api.refreshPicture(true);
  const detail = await h.api.fullFrame({ x: 50, y: 50 });
  assert.equal(detail.roi, null);
});

test('source age at display includes body and decode time after response headers', async () => {
  const pending = deferred();
  const h = agentHarness({ decode: () => pending.promise });
  const refresh = h.api.refreshPicture(true);
  await flush();
  h.advance(2990);
  pending.resolve();
  await refresh;
  assert.match(h.el('stScreen').textContent, /Stale/);
  assert.equal(h.el('screen')['aria-disabled'], 'true');
});

test('a timed-out decode cannot replace a subsequently displayed frame', async () => {
  const pending = deferred();
  let decodes = 0;
  const h = agentHarness({ decode: () => ++decodes === 1 ? pending.promise : Promise.resolve() });
  const first = h.api.refreshPicture(true);
  await flush();
  h.advance(3001);
  await first;
  await h.api.refreshPicture(true);
  const shown = h.el('screen').src;
  pending.resolve();
  await flush();
  assert.equal(h.el('screen').src, shown);
  assert.ok(h.revoked.length);
});

test('a source ending during ImageCapture cannot fall back to a frozen video frame', async () => {
  const pending = deferred();
  const h = frameHarness({ imageCapture: class { grabFrame() { return pending.promise; } } });
  let closed = false;
  const grab = h.frame.grab(h.video);
  h.track.readyState = 'ended';
  pending.resolve({ width: 1920, height: 1080, close() { closed = true; } });
  await assert.rejects(grab, /stopped|changed/);
  assert.equal(closed, true);
  assert.equal(h.draws.length, 0);
});

test('source age includes time spent encoding before relay emission', async () => {
  const h = frameHarness({ presentation: true });
  await h.frame.grab(h.video);
  h.present(1);
  h.advance(2990);
  // Advance during the asynchronous blob read, after source acquisition has occurred.
  const grab = h.frame.grab(h.video);
  await Promise.resolve();
  h.advance(20);
  const frame = await grab;
  assert.equal(frame.source_age_ms, 3010);
  assert.equal(frame.freshness, 'stale');
});

test('a track replacement during encoding discards the old observation', async () => {
  const h = frameHarness();
  const grab = h.frame.grab(h.video);
  await Promise.resolve();
  h.video.srcObject = { getVideoTracks: () => [{ readyState: 'live' }] };
  await assert.rejects(grab, /changed/);
});

test('zoom gesture keeps the original crop point and observation while detail refreshes', async () => {
  const h = agentHarness();
  await h.api.refreshPicture(true);
  Object.assign(h.api.zoom, { open: true, fetchedAt: 100, freshness: 'fresh', sourceAgeMs: 20,
    x0: 25, y0: 25, observation: { observation_id: 'zoom-old', control_epoch: 4 } });
  h.api.bindZoom();
  const e = { button: 0, clientX: 20, clientY: 40, preventDefault() {} };
  assert.equal(typeof h.el('zoomView').listeners.pointerdown, 'function');
  h.el('zoomView').listeners.pointerdown(e);
  Object.assign(h.api.zoom, { x0: 50, y0: 50, observation: { observation_id: 'zoom-new', control_epoch: 5 } });
  h.el('zoomView').listeners.click(e);
  await flush();
  const payload = JSON.parse(h.calls.find((c) => c.init.method === 'POST').init.body);
  assert.equal(payload.observation_id, 'zoom-old');
  assert.equal(payload.x, 30);
  assert.equal(payload.y, 35);
});

test('detail click mapping uses actual returned crop dimensions', () => {
  const h = agentHarness();
  Object.assign(h.api.zoom, { x0: 10, y0: 20,
    src: { roi: { width: 400, height: 100 }, fullW: 2000, fullH: 1000 } });
  const p = h.api.zoomPoint({ clientX: 50, clientY: 50 });
  assert.equal(p.x, 20);
  assert.equal(p.y, 25);
});

for (const visibility of ['hidden', 'visible']) test(`ImageCapture with ${visibility} but aged-out presentation evidence reports unknown freshness`, async () => {
  const h = frameHarness({ presentation: true, imageCapture: class {
    grabFrame() { return Promise.resolve({ width: 1920, height: 1080, close() {} }); }
  } });
  await h.frame.grab(h.video);
  h.present(1);
  h.visibility(visibility);
  h.advance(3500);
  const frame = await h.frame.grab(h.video);
  assert.equal(frame.source_mode, 'image_capture');
  assert.equal(frame.freshness, 'unknown');
  assert.equal(frame.source_age_ms, null);
  assert.equal(frame.source_seq, null);
});

// ---- Regression tests: H18, M6, H20/M12, M4, L4 ----

test('[H18] long-uptime UVC crystal drift never locks track_timeline stale, while real stalls remain stale', async () => {
  const h = processorHarness();
  let tsUs = 5_000_000;
  let pending = h.frame.grab(h.video); await flush(); h.deliver(tsUs); await pending;
  // Simulate 4 hours of steady capture with 500 ppm slow UVC crystal (+5 ms drift per 10 s = 7,200 ms cumulative).
  for (let i = 0; i < 1440; i++) {
    h.advance(10_000, false);
    tsUs += 9_995_000;
    h.deliver(tsUs);
    await Promise.resolve();
  }
  await flush();
  pending = h.frame.grab(h.video); await flush();
  h.advance(33, false);
  tsUs += 33_000;
  h.deliver(tsUs);
  const steady = await pending;
  assert.equal(steady.source_mode, 'track_processor');
  assert.equal(steady.source_age_basis, 'track_timeline');
  assert.equal(steady.freshness, 'fresh');
  assert.ok(steady.source_age_ms < 100, `expected bounded age after 4h drift, got ${steady.source_age_ms}`);

  // A genuine 3.5 s stall / delayed frame right after 4 hours of drift must still be caught as stale.
  h.advance(3500, false);
  pending = h.frame.grab(h.video); await flush();
  tsUs += 10_000;
  h.deliver(tsUs);
  const delayed = await pending;
  assert.equal(delayed.freshness, 'stale');
  assert.ok(delayed.source_age_ms >= 3490, `expected >= 3490 ms age on stall, got ${delayed.source_age_ms}`);
});

test('[H18] sustained slow/stalling timestamps stay stale across sliding-window boundaries', async () => {
  const h = processorHarness();
  let tsUs = 1_000_000;
  let pending = h.frame.grab(h.video); await flush(); h.deliver(tsUs); await pending;
  // Advance 1000 ms wall time per 100 ms timestamp across 70 s (> 2 sliding windows).
  for (let i = 0; i < 70; i++) {
    h.advance(1000, false);
    tsUs += 100_000;
    h.deliver(tsUs);
    await Promise.resolve();
  }
  await flush();
  pending = h.frame.grab(h.video); await flush();
  h.advance(1000, false);
  tsUs += 100_000;
  h.deliver(tsUs);
  const frame = await pending;
  assert.equal(frame.freshness, 'stale');
  assert.ok(frame.source_age_ms >= 3000);
});

test('[H18] MediaStreamTrackProcessor recovers on a live track after initial timeout', async () => {
  const h = processorHarness();
  const first = h.frame.grab(h.video); await flush();
  assert.equal(h.readers.length, 1);
  // First grab times out before any frame arrives -> falls back to <video>, cleans up processor.
  h.advance(1501);
  const fallback = await first;
  assert.equal(fallback.source_mode, 'video');
  assert.equal(h.readers[0].cancelled, true);

  // Subsequent grab on the same live track recreates the processor and recovers raw frames.
  const second = h.frame.grab(h.video); await flush();
  assert.equal(h.readers.length, 2);
  h.deliver(5_000_000);
  const recovered = await second;
  assert.equal(recovered.source_mode, 'track_processor');
  assert.equal(recovered.freshness, 'fresh');
});

test('[H18] MediaStreamTrackProcessor recovers on a live track after a transient read error', async () => {
  const h = processorHarness();
  const first = h.frame.grab(h.video); await flush();
  assert.equal(h.readers.length, 1);
  h.readers[0].pending.reject(new Error('transient UVC reader error'));
  const fallback = await first;
  assert.equal(fallback.source_mode, 'video');
  assert.equal(h.readers[0].released, true);

  const second = h.frame.grab(h.video); await flush();
  assert.equal(h.readers.length, 2);
  h.deliver(6_000_000);
  const recovered = await second;
  assert.equal(recovered.source_mode, 'track_processor');
  assert.equal(recovered.freshness, 'fresh');
});

test('[M6] invalidate sends frame_err for active and pending requests before incrementing generation', async () => {
  const h = workerHarness({ hold: true });
  const sent = [];
  const link = h.frame.createLink({ caps: ['frames'], getVideo: () => h.video,
    sendText: (msg) => { sent.push(msg); return true; }, sendBinary: (buf) => { sent.push(buf); return true; } });
  link.handleRequest({ id: 10 });
  link.handleRequest({ id: 11 });
  await flush();
  const worker = h.workers[0];
  link.setCaps([]);
  worker.reply();
  await flush();
  const errs = sent.filter((m) => m.t === 'frame_err');
  assert.deepEqual(errs.map((m) => m.id), [10, 11]);
  assert.equal(sent.some((m) => m.t === 'frame_meta'), false);
  assert.equal(worker.terminated, true);
  link.stop();
});

test('[M6] worker crash during pending createImageBitmap throws cleanly, closes bitmap, and recovers', async () => {
  let pendingBitmap = deferred();
  let useDeferred = true;
  const h = workerHarness({
    bitmap: (canvas) => {
      if (useDeferred) return pendingBitmap.promise;
      const bitmap = { width: canvas.width, height: canvas.height, closed: false, close() { this.closed = true; } };
      h.bitmaps.push(bitmap);
      return Promise.resolve(bitmap);
    },
  });
  const first = h.frame.grab(h.video);
  await flush();
  assert.equal(h.workers.length, 1);
  // Worker crashes while createImageBitmap is still pending.
  h.workers[0].onerror({ message: 'worker crashed' });
  const lateBitmap = { width: 1920, height: 1080, closed: false, close() { this.closed = true; } };
  pendingBitmap.resolve(lateBitmap);
  await assert.rejects(first, (err) => !(err instanceof TypeError) && /encoder stopped/i.test(err.message));
  assert.equal(lateBitmap.closed, true);

  // Next grab spawns a new persistent worker and succeeds cleanly.
  useDeferred = false;
  const recovered = await h.frame.grab(h.video);
  assert.equal(h.workers.length, 2);
  assert.deepEqual([...recovered.bytes], [1, 2, 3]);
});

test('[M6] recoverable per-frame worker error (e.g. >8 MiB PNG) does not kill persistent worker', async () => {
  const h = workerHarness({ hold: true });
  const first = h.frame.grab(h.video, { format: 'png' });
  await flush();
  assert.equal(h.workers.length, 1);
  const worker = h.workers[0];
  worker.onmessage({ data: { id: worker.messages[0].message.id,
    error: 'the picture is larger than 8 MiB; ask for jpeg or a smaller max_width' } });
  await assert.rejects(first, /larger than 8 MiB/);
  assert.equal(worker.terminated, false);

  // Next request reuses the same persistent worker.
  const second = h.frame.grab(h.video, { format: 'jpeg' });
  await flush();
  assert.equal(h.workers.length, 1);
  worker.reply(worker.messages[1].message.id);
  const frame = await second;
  assert.deepEqual([...frame.bytes], [1, 2, 3]);
});

test('[H20/M12] form actions enforce staleness and valid observation checks', async () => {
  const h = agentHarness();
  await h.api.refreshPicture(true);
  h.el('clickX').value = '40'; h.el('clickY').value = '50'; h.el('clickButton').value = 'left';
  h.el('scrollAmount').value = '3';
  h.el('dragX1').value = '10'; h.el('dragY1').value = '20';
  h.el('dragX2').value = '60'; h.el('dragY2').value = '70';

  // Stale picture blocks all form coordinate actions.
  h.advance(3100);
  h.api.clickFromForm('click');
  h.api.clickFromForm('double');
  h.api.clickFromForm('right');
  h.api.clickFromForm('move');
  h.api.doScroll('down');
  h.api.doDrag();
  await flush();
  assert.equal(h.calls.filter((c) => c.init.method === 'POST').length, 0);
  assert.match(h.el('lastResult').textContent, /stale/i);

  // Missing observation_id blocks form actions even when fresh.
  await h.api.refreshPicture(true);
  h.api.pic.observationId = '';
  h.api.clickFromForm('click');
  h.api.doScroll('up');
  h.api.doDrag();
  await flush();
  assert.equal(h.calls.filter((c) => c.init.method === 'POST').length, 0);
  assert.match(h.el('lastResult').textContent, /valid observation/i);

  // Fresh picture with valid observation allows click, move, scroll, and drag.
  await h.api.refreshPicture(true);
  h.api.clickFromForm('click');
  h.api.clickFromForm('move');
  h.api.doScroll('down');
  h.api.doDrag();
  await h.api.queue.tail;
  const posts = h.calls.filter((c) => c.init.method === 'POST');
  assert.deepEqual(posts.map((p) => p.url), ['/api/agent/v1/click', '/api/agent/v1/move', '/api/agent/v1/scroll', '/api/agent/v1/drag']);
  for (const post of posts) {
    const body = JSON.parse(post.init.body);
    assert.equal(body.observation_id, 'obs-1');
    assert.equal(body.control_epoch, 'epoch-synthetic-4');
  }
});

test('[H20/M12] frozen zoom panel accepts clicks within observation TTL and rejects after TTL or stale source', async () => {
  const h = agentHarness();
  await h.api.refreshPicture(true);
  Object.assign(h.api.zoom, { open: true, fetchedAt: 100, ageMs: 25, freshness: 'fresh', sourceAgeMs: 20,
    x0: 25, y0: 25, observation: { observation_id: 'zoom-ttl-1', control_epoch: 'epoch-synthetic-4' } });
  h.api.bindZoom();
  const e = { button: 0, clientX: 20, clientY: 40, preventDefault() {} };

  // 5 seconds later (> 3s STALE_MS, well within 30s server observation TTL): click MUST succeed.
  h.advance(5000);
  h.el('zoomView').listeners.pointerdown(e);
  h.el('zoomView').listeners.click(e);
  await flush();
  const postsAfter5s = h.calls.filter((c) => c.init.method === 'POST');
  assert.equal(postsAfter5s.length, 1);
  assert.equal(JSON.parse(postsAfter5s[0].init.body).observation_id, 'zoom-ttl-1');

  // 26 more seconds later (31s total > 30s TTL): click MUST be blocked.
  h.advance(26000);
  h.el('zoomView').listeners.pointerdown(e);
  h.el('zoomView').listeners.click(e);
  await flush();
  assert.equal(h.calls.filter((c) => c.init.method === 'POST').length, 1);
  assert.match(h.el('lastResult').textContent, /stale/i);

  // Stale-at-capture zoom source is rejected immediately.
  Object.assign(h.api.zoom, { fetchedAt: 31100, ageMs: 0, freshness: 'stale', sourceAgeMs: 3200 });
  h.el('zoomView').listeners.pointerdown(e);
  h.el('zoomView').listeners.click(e);
  await flush();
  assert.equal(h.calls.filter((c) => c.init.method === 'POST').length, 1);
});

test('[H20/M12] fullFrame and bitmapFrom fallback preserve X-Frame-Age-Ms', async () => {
  let failDetail = false;
  const h = agentHarness({
    fetch: (url, init, response) => {
      if (url.includes('format=png') && failDetail) return Promise.reject(new Error('detail failed'));
      return Promise.resolve(response({ headers: { 'X-Frame-Age-Ms': '1200' } }));
    },
    createImageBitmap: () => Promise.resolve({ width: 1600, height: 900, close() {} }),
  });
  await h.api.refreshPicture(true);
  const detail = await h.api.fullFrame({ x: 50, y: 50 });
  assert.ok(detail.ageMs >= 1200, `expected fullFrame ageMs >= 1200, got ${detail.ageMs}`);

  // Fallback path preserves pic.ageMs when fullFrame fails.
  failDetail = true;
  h.api.pic.ageMs = 2400;
  await h.api.openZoom({ x: 50, y: 50 }, true);
  assert.equal(h.api.zoom.ageMs, 2400);
  assert.equal(h.api.zoom.live, true);
});

test('[H20/M12] refresh-off stale picture displays explicit clicks-disabled notice', async () => {
  const h = agentHarness();
  await h.api.refreshPicture(true);
  h.el('liveToggle').checked = false;
  h.advance(3100);
  h.api.renderScreen();
  assert.match(h.el('stScreen').textContent, /Frozen snapshot/i);
  assert.match(h.el('stScreen').textContent, /clicks disabled/i);
  assert.equal(h.el('pictureNotice').hidden, false);
  assert.match(h.el('pictureNotice').textContent, /clicks disabled/i);
});

test('[H20/M12] agent.js selects wss:// on https: and ws:// on http:', () => {
  const secure = agentHarness({ location: { protocol: 'https:', host: 'kvm.example.test:8443' } });
  secure.api.wsConnect();
  assert.match(secure.sockets[0].url, /^wss:\/\/kvm\.example\.test:8443\/ws\?token=/);

  const plain = agentHarness({ location: { protocol: 'http:', host: '127.0.0.1:8766' } });
  plain.api.wsConnect();
  assert.match(plain.sockets[0].url, /^ws:\/\/127\.0\.0\.1:8766\/ws\?token=/);
});

function appHarness(options = {}) {
  let now = 100;
  let timerId = 0;
  let rafId = 0;
  let docFocused = options.docFocused !== undefined ? options.docFocused : true;
  const timers = new Map();
  const rafs = new Map();
  const elements = new Map();
  const sent = [];
  const sockets = [];
  const el = (id) => {
    if (!elements.has(id)) elements.set(id, { id, dataset: {}, style: {}, hidden: false, value: '',
      children: [], options: [], textContent: '', listeners: {}, videoWidth: 1920, videoHeight: 1080,
      clientWidth: 1000, clientHeight: 1000, scrollLeft: 0, scrollTop: 0,
      addEventListener(name, fn) { this.listeners[name] = fn; },
      setAttribute() {}, querySelector: () => null, append() {}, focus() {},
      getBoundingClientRect: () => id === 'screen'
        ? { left: 0, top: 0, width: 1000, height: 1000 } // 1920x1080 fit => content top ~218.75..781.25
        : { left: 0, top: 0, width: 1000, height: 1000 },
      setPointerCapture() {},
    });
    return elements.get(id);
  };
  class SyntheticWebSocket {
    constructor(url) { this.url = url; this.readyState = 1; sockets.push(this); }
    send(data) { sent.push(typeof data === 'string' ? JSON.parse(data) : data); }
    close() {}
  }
  const sandbox = {
    performance: { now: () => now },
    setTimeout: (fn, delay) => { const id = ++timerId; timers.set(id, { fn, at: now + delay }); return id; },
    clearTimeout: (id) => timers.delete(id),
    setInterval: () => 1, clearInterval() {},
    requestAnimationFrame: (fn) => { const id = ++rafId; rafs.set(id, fn); return id; },
    cancelAnimationFrame: (id) => rafs.delete(id),
    location: options.location || { protocol: 'http:', host: '127.0.0.1:8766' },
    WebSocket: SyntheticWebSocket,
    Audio: class { constructor() { this.autoplay = false; } play() { return Promise.resolve(); } },
    ResizeObserver: class { observe() {} },
    localStorage: { getItem: () => null, setItem() {} },
    navigator: {},
    document: {
      hidden: false, visibilityState: 'visible', activeElement: null, fullscreenElement: null, pointerLockElement: null,
      hasFocus: () => docFocused,
      getElementById: el,
      querySelector: (sel) => sel.includes('kvm-token') ? { content: 'synthetic-token' }
        : sel.includes('kvm-version') ? { content: 'test' } : null,
      querySelectorAll: () => [],
      createElement: () => el(`tmp${elements.size}`),
      addEventListener() {},
    },
    addEventListener() {},
  };
  sandbox.window = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../ui/hid.js'), 'utf8'), sandbox);
  const appSource = fs.readFileSync(path.join(__dirname, '../ui/app.js'), 'utf8').replace(/  init\(\);\s*\}\)\(\);\s*$/, `
    globalThis.appTest = { bridge, session, input, prefs, onKeyDown, onKeyUp, onPointerMove, releaseAllLocal };
  })();`);
  vm.runInContext(appSource, sandbox);
  const api = sandbox.appTest;
  api.bridge.connect();
  sockets[0].onopen();
  api.session.active = true;
  return {
    api, el, sent, sockets,
    setDocFocused(v) { docFocused = v; },
    advance(ms) { now += ms; for (const [id, t] of [...timers]) { if (t.at <= now) { timers.delete(id); t.fn(); } } },
    runRaf() { for (const [id, fn] of [...rafs]) { rafs.delete(id); fn(); } },
  };
}

test('[M4] real ControlLeft keydown clears stale phantomCtrl so ControlLeft never gets stuck', () => {
  const h = appHarness();
  const ev = (extra) => ({ code: '', key: '', location: 0, timeStamp: 100, repeat: false,
    preventDefault() {}, stopPropagation() {}, ...extra });
  // Simulate AltGr press (fake ControlLeft + AltRight within 30ms), then missed ControlLeft keyup.
  h.api.onKeyDown(ev({ code: 'ControlLeft', key: 'Control', timeStamp: 100 }));
  h.api.onKeyDown(ev({ code: 'AltRight', key: 'AltGraph', timeStamp: 105 }));
  assert.equal(h.api.input.phantomCtrl, true);
  h.api.onKeyUp(ev({ code: 'AltRight', key: 'AltGraph', timeStamp: 150 }));
  // ControlLeft keyup was missed; phantomCtrl is still true.
  assert.equal(h.api.input.phantomCtrl, true);

  // Now press and release a real ControlLeft.
  h.api.onKeyDown(ev({ code: 'ControlLeft', key: 'Control', timeStamp: 300 }));
  assert.equal(h.api.input.phantomCtrl, false);
  h.advance(20);
  assert.equal(h.sent.at(-1).m, 0x01); // LCTRL down
  h.api.onKeyUp(ev({ code: 'ControlLeft', key: 'Control', timeStamp: 360 }));
  assert.equal(h.api.input.mods, 0);
  assert.equal(h.sent.at(-1).m, 0); // LCTRL cleanly released
});

test('[M4] synthetic modifier keydown arms auto-release and does not stay stuck without keyup', () => {
  const h = appHarness();
  const ev = (extra) => ({ code: '', key: '', location: 0, timeStamp: 100, repeat: false,
    preventDefault() {}, stopPropagation() {}, ...extra });
  // Synthetic Control keydown (empty code, key='Control') without any matching keyup.
  h.api.onKeyDown(ev({ code: '', key: 'Control' }));
  assert.deepEqual(h.sent.at(-1), { t: 'kb', m: 0x01, k: [] });
  h.advance(1001);
  assert.deepEqual(h.sent.at(-1), { t: 'kb', m: 0, k: [] });

  // Synthetic Shift with explicit keyup releases immediately and keeps physical Alt intact.
  h.api.onKeyDown(ev({ code: 'AltLeft', key: 'Alt' }));
  h.api.onKeyDown(ev({ code: '', key: 'Shift' }));
  assert.equal(h.sent.at(-1).m, 0x04 | 0x02);
  h.advance(1001);
  assert.equal(h.sent.at(-1).m, 0x04); // synthetic Shift auto-released; physical Alt remains held
});

test('[M4] onPointerMove ignores unfocused hover and letterbox hover in abs mode', () => {
  const h = appHarness();
  const move = (clientX, clientY, buttons = 0) => ({ pointerType: 'mouse', clientX, clientY, buttons });
  // Unfocused stage: hover inside video must NOT send ma.
  h.api.input.focused = false;
  h.api.onPointerMove(move(500, 500));
  h.runRaf();
  assert.equal(h.sent.filter((m) => m.t === 'ma').length, 0);

  // Focused stage but unfocused document: hover inside video must NOT send ma.
  h.api.input.focused = true;
  h.setDocFocused(false);
  h.api.onPointerMove(move(500, 500));
  h.runRaf();
  assert.equal(h.sent.filter((m) => m.t === 'ma').length, 0);

  // Focused stage + document, hover on top letterbox bar (y=50 is outside 218.75..781.25): must NOT send ma.
  h.setDocFocused(true);
  h.api.onPointerMove(move(500, 50));
  h.runRaf();
  assert.equal(h.sent.filter((m) => m.t === 'ma').length, 0);

  // Focused stage + document, hover inside content rect: sends ma.
  h.api.onPointerMove(move(500, 500));
  h.runRaf();
  assert.equal(h.sent.filter((m) => m.t === 'ma').length, 1);

  // Active drag moving onto letterbox still sends clamped edge ma.
  h.api.input.buttons = 1;
  h.api.onPointerMove(move(500, 50, 1));
  h.runRaf();
  assert.equal(h.sent.filter((m) => m.t === 'ma').length, 2);
});

test('[M4] app.js selects wss:// on https: and ws:// on http:', () => {
  const secure = appHarness({ location: { protocol: 'https:', host: 'viewer.example.test:8443' } });
  assert.match(secure.sockets[0].url, /^wss:\/\/viewer\.example\.test:8443\/ws\?token=/);

  const plain = appHarness({ location: { protocol: 'http:', host: '127.0.0.1:8766' } });
  assert.match(plain.sockets[0].url, /^ws:\/\/127\.0\.0\.1:8766\/ws\?token=/);
});

test('[L4] ui/llms.txt Section B documents requests lookup, screenshot params/headers, space, result fields, and error codes', () => {
  const text = fs.readFileSync(path.join(__dirname, '../ui/llms.txt'), 'utf8');
  const sectionB = text.slice(text.indexOf('## B. The REST API'));
  for (const required of [
    'GET  /requests/<request_id>',
    'fresh=0|1',
    'roi=x,y,width,height',
    'X-Observation-Id',
    'X-Control-Epoch',
    'X-Source-Generation',
    'X-Frame-Freshness',
    'X-Source-Mode',
    'X-Source-Age-Basis',
    'X-Crop-X/Y/Width/Height',
    'screenshot',
    '"request_id"',
    '"retryable"',
    '"outcome_known"',
    '"input_acknowledged"',
    '"application_verified"',
    'cancelled 409',
    'stale_control 409',
    'stale_observation 409',
    'conflict 409',
    'busy 503',
  ]) {
    assert.ok(sectionB.includes(required), `Section B missing ${required}`);
  }
});
