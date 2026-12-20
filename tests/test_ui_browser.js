/* Optional real-browser verification with synthetic pixels and stub REST only.
   node tests/test_ui_browser.js [artifact-directory] [extracted-baseline-frame.js] [--baseline-roi] [--roi-only]
   For baseline post-ack comparison, put baseline-agent.js beside the baseline frame script.
   Use --baseline-roi only when that baseline supports ROI. --roi-only requires it and
   measures only paired ROI capture (same 200 samples), skipping post-ack timing.
   Uses an already installed playwright-core; never downloads or opens a capture device. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');

async function main() {
  let playwright;
  try { playwright = require('playwright-core'); }
  catch {
    const installed = path.join(process.env.APPDATA || '', 'npm/node_modules/gsd-pi/node_modules/playwright-core');
    playwright = require(installed);
  }
  const out = path.resolve(process.argv[2] || 'runs/capture-ui-synthetic');
  fs.mkdirSync(out, { recursive: true });
  const ui = path.resolve(__dirname, '../ui');
  const baselineFrame = process.argv[3] ? fs.readFileSync(path.resolve(process.argv[3]), 'utf8') : null;
  const baselineAgentPath = process.argv[3] ? path.join(path.dirname(path.resolve(process.argv[3])), 'baseline-agent.js') : null;
  const baselineAgent = baselineAgentPath && fs.existsSync(baselineAgentPath) ? fs.readFileSync(baselineAgentPath, 'utf8') : null;
  const baselineRoi = process.argv.includes('--baseline-roi');
  const roiOnly = process.argv.includes('--roi-only');
  assert.ok(!baselineRoi || baselineFrame, '--baseline-roi requires a baseline frame script');
  assert.ok(!roiOnly || baselineRoi, '--roi-only requires --baseline-roi');
  const harnessSource = fs.readFileSync(__filename);
  const state = { shots: 0, actions: [], queries: [], stall: false };
  const sockets = new Set();
  const server = http.createServer((req, res) => {
    const url = new URL(req.url, 'http://127.0.0.1');
    if (url.pathname.endsWith('/screenshot')) {
      state.queries.push(url.search);
      if (state.stall) return;
      const crop = url.searchParams.get('roi');
      const [x, y, width, height] = crop ? crop.split(',').map(Number) : [0, 0, 1920, 1080];
      res.writeHead(200, { 'Content-Type': 'image/svg+xml', 'X-Screen-Width': '1920', 'X-Screen-Height': '1080',
        'X-Crop-X': String(x), 'X-Crop-Y': String(y), 'X-Crop-Width': String(width), 'X-Crop-Height': String(height),
        'X-Frame-Freshness': 'fresh', 'X-Source-Age-Ms': '15', 'X-Frame-Age-Ms': '0',
        'X-Observation-Id': `synthetic-${++state.shots}`, 'X-Control-Epoch': 'epoch-synthetic-1', 'X-Source-Generation': 'generation-synthetic-1',
        'X-Capture-Ms': '2', 'X-Encode-Ms': '3' });
      res.end(`<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="${x} ${y} ${width} ${height}"><rect width="1920" height="1080" fill="#102436"/><rect x="160" y="140" width="1600" height="790" rx="20" fill="#f0f3f7"/><text x="240" y="260" font-family="sans-serif" font-size="48" fill="#102436">Synthetic capture test — no remote data</text><path d="M240 350h1400M240 450h1400M240 550h1400M240 650h1400M240 750h1400" stroke="#bdc8d7" stroke-width="3"/><circle cx="960" cy="540" r="55" fill="#0b57d0"/></svg>`);
      return;
    }
    if (url.pathname.startsWith('/api/')) {
      res.setHeader('Content-Type', 'application/json');
      if (req.method === 'POST') {
        let body = '';
        req.on('data', (chunk) => { body += chunk; });
        req.on('end', () => { state.actions.push(JSON.parse(body)); res.end(JSON.stringify({ ok: true, elapsed_ms: 7, results: [] })); });
      } else res.end(JSON.stringify({ agent: { enabled: true, paused: false }, link: { state: 'up', hid: true }, limits: {} }));
      return;
    }
    const name = url.pathname.endsWith('/agent') ? 'agent.html' : path.basename(url.pathname);
    if (!['agent.html', 'agent.js', 'agent.css', 'frame.js', 'frame-encoder-worker.js', 'favicon.svg'].includes(name)) { res.writeHead(404); res.end(); return; }
    res.setHeader('Content-Type', name.endsWith('.js') ? 'text/javascript' : name.endsWith('.css') ? 'text/css' : name.endsWith('.svg') ? 'image/svg+xml' : 'text/html');
    let body = fs.readFileSync(path.join(ui, name));
    if (url.pathname.startsWith('/baseline/')) {
      if (name === 'frame.js' && baselineFrame) body = baselineFrame;
      if (name === 'agent.js' && baselineAgent) body = baselineAgent;
    }
    if (name === 'agent.html') body = body.toString().replace('{{TOKEN}}', 'synthetic-token').replace('{{VERSION}}', 'synthetic');
    res.end(body);
  });
  server.on('connection', (socket) => { sockets.add(socket); socket.on('close', () => sockets.delete(socket)); });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const origin = `http://127.0.0.1:${server.address().port}`;
  let browser;
  try {
    browser = await playwright.chromium.launch({ headless: true, executablePath: path.join(process.env.ProgramFiles, 'Google/Chrome/Application/chrome.exe'),
      args: ['--disable-background-networking', '--disable-component-update', '--no-first-run'] });
    const context = await browser.newContext({ viewport: { width: 1440, height: 1050 } });
    await context.route('**/*', (route) => route.request().url().startsWith(origin) ? route.continue() : route.abort());
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', (e) => errors.push(String(e)));
    await page.addInitScript(() => {
      window.WebSocket = class { constructor() { this.readyState = 1; queueMicrotask(() => this.onopen && this.onopen()); } send() {} close() {} };
      navigator.mediaDevices.getUserMedia = () => Promise.reject(new Error('Real capture forbidden in synthetic test'));
      // Pair each acknowledged stub action only with a request started after that acknowledgement.
      const fetchOriginal = window.fetch.bind(window);
      const urls = new Map();
      const blobs = new WeakMap();
      const createURL = URL.createObjectURL.bind(URL);
      URL.createObjectURL = (blob) => { const url = createURL(blob); urls.set(url, blobs.get(blob)); return url; };
      window.__postAckSamples = [];
      window.__pendingAck = null;
      window.fetch = async (url, init) => {
        const started = performance.now();
        const res = await fetchOriginal(url, init);
        if (String(url).includes('/screenshot')) {
          const readBlob = res.blob.bind(res);
          res.blob = async () => { const blob = await readBlob(); blobs.set(blob, started); return blob; };
        } else if (init && init.method === 'POST' && String(url).endsWith('/key')) window.__pendingAck = performance.now();
        return res;
      };
      document.addEventListener('DOMContentLoaded', () => {
        const screen = document.querySelector('#screen');
        new MutationObserver(() => {
          const started = urls.get(screen.src);
          if (window.__pendingAck !== null && started >= window.__pendingAck) {
            window.__postAckSamples.push(performance.now() - window.__pendingAck);
            window.__pendingAck = null;
          }
        }).observe(screen, { attributes: true, attributeFilter: ['src'] });
      });
    });
    await page.goto(`${origin}/agent`);
    await page.locator('#screenFrame').waitFor({ state: 'visible' });
    await page.locator('#autoDetail').check();
    await page.locator('#screen').click({ position: { x: 180, y: 140 } });
    await page.locator('#zoomPanel').waitFor({ state: 'visible' });
    assert.ok(state.actions[0].observation_id);
    assert.ok(state.actions[0].request_id);
    assert.equal(state.actions[0].control_epoch, 'epoch-synthetic-1');
    assert.ok(state.queries.some((q) => q.includes('roi=') && q.includes('fresh=1')));
    await page.locator('#liveToggle').uncheck();
    assert.match(await page.locator('#stScreen').innerText(), /Frozen snapshot/);
    await page.screenshot({ path: path.join(out, 'synthetic-console.png'), fullPage: true });
    await page.locator('#fullScreenPicture').click();
    await page.waitForFunction(() => document.fullscreenElement && document.fullscreenElement.id === 'screenSection');
    await page.screenshot({ path: path.join(out, 'synthetic-fullscreen.png') });
    await page.locator('#fullScreenPicture').click();
    await page.locator('#liveToggle').check();
    state.stall = true;
    await page.waitForFunction(() => document.querySelector('#screen').getAttribute('aria-disabled') === 'true', { timeout: 6000 });
    const count = state.actions.length;
    await page.locator('#screen').click({ position: { x: 80, y: 80 } });
    assert.equal(state.actions.length, count);
    await page.screenshot({ path: path.join(out, 'synthetic-stale.png'), fullPage: true });
    state.stall = false;
    await page.locator('#liveToggle').uncheck();
    await page.evaluate(() => { window.__finalFrame = window.LKVM_FRAME; });
    if (baselineFrame) await page.addScriptTag({ content: baselineFrame });
    const benchmark = await page.evaluate(async ({ hasBaseline, baselineRoi, roiOnly }) => {
      const canvas = document.createElement('canvas'); canvas.width = 1920; canvas.height = 1080;
      const ctx = canvas.getContext('2d'); ctx.fillStyle = '#f2f4f7'; ctx.fillRect(0, 0, 1920, 1080);
      ctx.font = '20px monospace';
      for (let i = 0; i < 35; i++) { ctx.fillStyle = i % 2 ? '#d5e0f0' : '#ffffff'; ctx.fillRect(30, i * 30, 1860, 29); ctx.fillStyle = '#122033'; ctx.fillText(`Synthetic table row ${i} | Status ready | Value ${i * 37}`, 55, i * 30 + 22); }
      const stream = canvas.captureStream(30);
      let tick = 0;
      const drawTimer = setInterval(() => {
        ctx.fillStyle = '#102436'; ctx.fillRect(0, 1050, 1920, 30);
        ctx.fillStyle = '#ffffff'; ctx.fillText(`Synthetic frame ${++tick}`, 30, 1073);
      }, 1000 / 30);
      const video = document.createElement('video'); video.srcObject = stream; video.muted = true;
      document.body.append(video); await video.play();
      const modes = { jpeg1280: { format: 'jpeg', quality: 0.8, maxWidth: 1280 }, pngFull: { format: 'png' }, pngRoi: { format: 'png', roi: { x: 720, y: 405, width: 480, height: 270 } } };
      const output = {};
      const implementations = hasBaseline ? { baseline: window.LKVM_FRAME, final: window.__finalFrame } : { final: window.__finalFrame };
      for (const [name, opts] of Object.entries(modes)) {
        if (roiOnly && name !== 'pngRoi') continue;
        const versions = Object.entries(implementations).filter(([version]) => version !== 'baseline' || name !== 'pngRoi' || baselineRoi);
        const samples = Object.fromEntries(versions.map(([version]) => [version, []]));
        for (let i = -8; i < 200; i++) {
          // Alternate both implementations and their order to reduce drift from browser/CPU load.
          for (const [version, frameAPI] of i % 2 ? versions : [...versions].reverse()) {
            const start = performance.now(); const frame = await frameAPI.grab(video, opts);
            if (i >= 0) samples[version].push({ total_ms: performance.now() - start, capture_ms: frame.capture_ms ?? null, encode_ms: frame.encode_ms ?? null, bytes: frame.bytes.length });
          }
        }
        for (const [version, rows] of Object.entries(samples)) {
          const sorted = rows.map((row) => row.total_ms).sort((a, b) => a - b);
          output[`${version}_${name}`] = { samples: rows.length, p50_ms: sorted[99], p95_ms: sorted[189],
            mean_bytes: Math.round(rows.reduce((sum, row) => sum + row.bytes, 0) / rows.length), raw: rows };
        }
      }
      clearInterval(drawTimer);
      stream.getTracks().forEach((track) => track.stop()); video.remove();
      return output;
    }, { hasBaseline: !!baselineFrame, baselineRoi, roiOnly });
    console.log('Capture benchmark complete (synthetic 1080p30, 200 samples per requested mode).');
    const postAck = {};
    for (const version of roiOnly ? [] : baselineAgent ? ['baseline', 'final'] : ['final']) {
      await page.goto(`${origin}/${version === 'baseline' ? 'baseline/' : ''}agent`);
      await page.locator('#screenFrame').waitFor({ state: 'visible' });
      const samples = await page.evaluate(async () => {
        window.__postAckSamples = [];
        for (let i = 0; i < 200; i++) {
          const length = window.__postAckSamples.length;
          document.querySelector('#keyF5').click();
          const until = performance.now() + 4000;
          while (window.__postAckSamples.length === length) {
            if (performance.now() > until) throw new Error('No post-acknowledgement displayed screenshot');
            await new Promise((resolve) => setTimeout(resolve, 5));
          }
        }
        return window.__postAckSamples;
      });
      const sorted = [...samples].sort((a, b) => a - b);
      postAck[version] = { samples: samples.length, p50_ms: sorted[99], p95_ms: sorted[189], raw: samples };
      console.log(`${version} post-ack benchmark complete (200 stub actions).`);
    }
    assert.deepEqual(errors, []);
    const hash = (source) => source ? require('node:crypto').createHash('sha256').update(source).digest('hex') : null;
    const report = { scope: 'Animated synthetic canvas 1920x1080 with 30fps stream in isolated headless Chrome. Capture comparison interleaves baseline/final and alternates order, with 8 warmups and 200 measured samples each. ' +
      (roiOnly ? 'Only paired ROI capture is timed; post-ack timing is skipped. ' : 'JPEG1280 and PNG are timed; post-ack uses loopback stub REST and SVG frames in separate 200-sample runs. ') +
      'Excludes HDMI, real USB, hardware acknowledgement and provider latency.',
      harness_sha256: hash(harnessSource), baseline_roi: baselineRoi, roi_only: roiOnly,
      browser: browser.version(), baseline_frame_sha256: hash(baselineFrame), final_frame_sha256: hash(fs.readFileSync(path.join(ui, 'frame.js'))),
      baseline_agent_sha256: hash(baselineAgent), final_agent_sha256: hash(fs.readFileSync(path.join(ui, 'agent.js'))), benchmark, post_ack: postAck };
    fs.writeFileSync(path.join(out, 'synthetic-benchmark.json'), JSON.stringify(report, null, 2));
    const compact = (items) => Object.fromEntries(Object.entries(items).map(([key, { raw, ...rest }]) => [key, rest]));
    console.log(JSON.stringify({ ok: true, checks: ['console layout', 'action metadata', 'automatic ROI detail', 'frozen label', 'fullscreen', 'stale click block', 'no page errors'], benchmark: compact(benchmark), post_ack: compact(postAck), artifacts: out }, null, 2));
  } finally {
    if (browser) await browser.close();
    for (const socket of sockets) socket.destroy();
    await new Promise((resolve) => server.close(resolve));
  }
}
main().catch((err) => { console.error(err); process.exitCode = 1; });
