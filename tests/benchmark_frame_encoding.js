/* Local synthetic-only encoding probe. No target screen, camera, HID, existing profile or external URLs.
   node tests/benchmark_frame_encoding.js [artifact-directory] [samples]
   Uses installed Chrome/playwright-core. A second isolated tab backgrounds the tested page. */
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const os = require('node:os');
const { spawn } = require('node:child_process');

async function main() {
  let playwright;
  try { playwright = require('playwright-core'); }
  catch { playwright = require(path.join(process.env.APPDATA || '', 'npm/node_modules/gsd-pi/node_modules/playwright-core')); }
  const out = path.resolve(process.argv[2] || 'runs/capture-encoding-synthetic');
  const samples = Number(process.argv[3] || 10);
  assert.ok(Number.isInteger(samples) && samples >= 1 && samples <= 500);
  fs.mkdirSync(out, { recursive: true });
  const flags = ['--disable-background-timer-throttling', '--disable-renderer-backgrounding',
    '--disable-backgrounding-occluded-windows', '--disable-background-networking',
    '--disable-component-update', '--no-first-run', '--window-position=-20000,-20000'];
  // A normal Playwright launch forces visibility through its own CDP session. Attach without
  // those overrides to a new, synthetic-only profile so background measurements are real.
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'localkvm-encoding-'));
  const child = spawn(path.join(process.env.ProgramFiles, 'Google/Chrome/Application/chrome.exe'),
    [...flags, `--user-data-dir=${profile}`, '--remote-debugging-address=127.0.0.1',
      '--remote-debugging-port=0', '--no-startup-window'], { windowsHide: true, stdio: 'ignore' });
  let browser;
  try {
    const portFile = path.join(profile, 'DevToolsActivePort');
    for (let i = 0; !fs.existsSync(portFile) && i < 100; i++) await new Promise((resolve) => setTimeout(resolve, 100));
    const port = Number(fs.readFileSync(portFile, 'utf8').split('\n')[0]);
    assert.ok(Number.isInteger(port) && port > 0 && port <= 65535);
    browser = await playwright.chromium.connectOverCDP(`http://127.0.0.1:${port}`, { noDefaults: true });
    const context = browser.contexts()[0];
    await context.route('**/*', (route) => route.abort());
    const page = await context.newPage();
    await page.setContent('<!doctype html><title>Synthetic encoding probe</title>');
    await page.evaluate(() => {
      if (navigator.mediaDevices) navigator.mediaDevices.getUserMedia = () => Promise.reject(new Error('Real capture forbidden'));
    });
    const backgroundTab = await context.newPage();
    const results = {};
    for (const visibility of ['visible', 'hidden']) {
      await (visibility === 'hidden' ? backgroundTab : page).bringToFront();
      await page.waitForFunction((expected) => document.visibilityState === expected, visibility, { polling: 50 });
      const rows = await page.evaluate(async (count) => {
        const source = document.createElement('canvas'); source.width = 1920; source.height = 1080;
        const ctx = source.getContext('2d', { alpha: false });
        ctx.fillStyle = '#edf2f7'; ctx.fillRect(0, 0, source.width, source.height);
        ctx.font = '20px monospace';
        for (let row = 0; row < 35; row++) {
          ctx.fillStyle = row % 2 ? '#d5e0f0' : '#fff'; ctx.fillRect(30, row * 30, 1860, 29);
          ctx.fillStyle = '#122033'; ctx.fillText(`Synthetic row ${row} | Ready | Value ${row * 37}`, 55, row * 30 + 22);
        }
        const modes = { jpeg1280: { type: 'image/jpeg', width: 1280, height: 720 },
          pngFull: { type: 'image/png', width: 1920, height: 1080 } };
        const output = {};
        for (const [name, mode] of Object.entries(modes)) {
          const byEncoder = { html: [], offscreen: [] };
          for (let i = -2; i < count; i++) for (const encoder of i % 2 ? ['html', 'offscreen'] : ['offscreen', 'html']) {
            const canvas = encoder === 'offscreen' ? new OffscreenCanvas(mode.width, mode.height) : document.createElement('canvas');
            canvas.width = mode.width; canvas.height = mode.height;
            canvas.getContext('2d', { alpha: false }).drawImage(source, 0, 0, mode.width, mode.height);
            const start = performance.now();
            const blob = encoder === 'offscreen' ? await canvas.convertToBlob({ type: mode.type, quality: 0.8 })
              : await new Promise((resolve) => canvas.toBlob(resolve, mode.type, 0.8));
            if (!blob) throw new Error('Encoding returned no blob');
            const blobMs = performance.now() - start;
            const bytes = await blob.arrayBuffer();
            if (i >= 0) byEncoder[encoder].push({ blob_ms: blobMs, encode_ms: performance.now() - start,
              bytes: bytes.byteLength, mime: blob.type, visibility: document.visibilityState });
            canvas.width = 0; canvas.height = 0;
          }
          output[name] = byEncoder;
        }
        return output;
      }, samples);
      results[visibility] = rows;
      console.log(`${visibility}: ${JSON.stringify(Object.fromEntries(Object.entries(rows).map(([name, versions]) => [name,
        Object.fromEntries(Object.entries(versions).map(([encoder, values]) => [encoder, summarize(values)]))])))}`);
    }
    const source = fs.readFileSync(path.join(__dirname, '../ui/frame.js'));
    const report = { scope: 'Synthetic table pixels only; fresh canvas for each encoding; main-thread HTML toBlob versus OffscreenCanvas convertToBlob; two warmups per mode, alternating encoder order. No ImageCapture, HDMI, HTTP or physical source-age measurement.',
      browser: browser.version(), flags, samples, frame_sha256: crypto.createHash('sha256').update(source).digest('hex'), results };
    fs.writeFileSync(path.join(out, 'encoding-benchmark.json'), JSON.stringify(report, null, 2));
    console.log(`Report: ${path.join(out, 'encoding-benchmark.json')}`);
  } finally {
    if (browser) {
      const cdp = await browser.newBrowserCDPSession();
      await cdp.send('Browser.close').catch(() => {});
      await browser.close();
    }
    if (child.exitCode === null) {
      await Promise.race([new Promise((resolve) => child.once('exit', resolve)),
        new Promise((resolve) => setTimeout(resolve, 5000))]);
      if (child.exitCode === null) child.kill();
    }
    const resolved = path.resolve(profile);
    assert.equal(path.dirname(resolved).toLowerCase(), path.resolve(os.tmpdir()).toLowerCase());
    assert.ok(path.basename(resolved).startsWith('localkvm-encoding-'));
    // Chromium child processes may release profile files shortly after Browser.close returns.
    for (let attempt = 0; ; attempt++) {
      try { fs.rmSync(resolved, { recursive: true, force: true }); break; }
      catch (err) {
        if (attempt >= 50) throw err;
        await new Promise((resolve) => setTimeout(resolve, 100));
      }
    }
  }
}
function summarize(rows) {
  const sorted = rows.map((row) => row.encode_ms).sort((a, b) => a - b);
  return { count: rows.length, p50_ms: sorted[Math.floor((sorted.length - 1) * 0.5)],
    p95_ms: sorted[Math.ceil(sorted.length * 0.95) - 1], visibility: [...new Set(rows.map((row) => row.visibility))] };
}
main().catch((err) => { console.error(err); process.exitCode = 1; });
