/* Automatic screen edges (ui/calibrate.js) on synthetic frames. No device, browser or desktop. */
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const CALIB = require('../ui/calibrate.js');

const W = 480;
const H = 270;

// A busy, deterministic grey background: gradients, stripes and a few windows.
function background(seed = 1) {
  const img = new Uint8Array(W * H);
  let s = seed;
  const rnd = () => { s = (s * 1103515245 + 12345) & 0x7fffffff; return s / 0x7fffffff; };
  for (let y = 0; y < H; y++) {
    for (let x = 0; x < W; x++) img[y * W + x] = 60 + ((x * 3 + y * 2) % 90) + (((x >> 4) + (y >> 4)) & 1) * 30;
  }
  for (let k = 0; k < 6; k++) {
    const x0 = Math.floor(rnd() * W * 0.8); const y0 = Math.floor(rnd() * H * 0.8);
    const w = 20 + Math.floor(rnd() * 80); const h = 15 + Math.floor(rnd() * 50); const v = Math.floor(rnd() * 255);
    for (let y = y0; y < Math.min(H, y0 + h); y++) for (let x = x0; x < Math.min(W, x0 + w); x++) img[y * W + x] = v;
  }
  return img;
}

// A small arrow with its tip at (tx, ty): black outline, white inside, like a desktop pointer.
function drawPointer(img, tx, ty) {
  for (let r = 0; r < 9; r++) {
    for (let c = 0; c <= Math.min(r, 5); c++) {
      const x = tx + c; const y = ty + r;
      if (x < 0 || y < 0 || x >= W || y >= H) continue;
      const edge = c === 0 || c === Math.min(r, 5) || r === 8;
      img[y * W + x] = edge ? 0 : 255;
    }
  }
}

function noisy(img, seed) {
  let s = seed;
  const out = new Uint8Array(img.length);
  for (let i = 0; i < img.length; i++) {
    s = (s * 1103515245 + 12345) & 0x7fffffff;
    out[i] = Math.max(0, Math.min(255, img[i] + ((s >> 8) % 11) - 5));
  }
  return out;
}

// What the capture shows for each probe, given the true edges (fractions of the desktop).
function capture(edges, extra = () => {}) {
  const [x0, y0, x1, y1] = edges;
  const base = background();
  return CALIB.PROBES.map(([ax, ay], i) => {
    const img = base.slice();
    const px = (ax - x0) / (x1 - x0);
    const py = (ay - y0) / (y1 - y0);
    if (px >= 0 && px < 1 && py >= 0 && py < 1) drawPointer(img, Math.floor(px * W), Math.floor(py * H));
    extra(img, i, px, py);
    return noisy(img, 7 + i);
  });
}

function solve(edges, extra) {
  const frames = capture(edges, extra);
  return CALIB.fit(CALIB.PROBES, CALIB.locate(frames, W, H));
}

function near(actual, expected, tolerance = 0.6) {
  actual.forEach((v, i) => assert.ok(Math.abs(v - expected[i]) <= tolerance, `${actual} vs ${expected}`));
}

test('one monitor shown whole gives the full screen', () => {
  const result = solve([0, 0, 1, 1]);
  assert.ok(!result.error, result.error);
  near(result.calib, [0, 0, 100, 100]);
});

test('the left of two side-by-side monitors', () => {
  const result = solve([0, 0, 0.5, 1]);
  assert.ok(!result.error, result.error);
  near(result.calib, [0, 0, 50, 100]);
});

test('the middle of three monitors and the lower of two stacked ones', () => {
  near(solve([1 / 3, 0, 2 / 3, 1]).calib, [33.3, 0, 66.7, 100], 0.8);
  near(solve([0, 0.5, 1, 1]).calib, [0, 50, 100, 100], 0.8);
});

test('the pointer is located at its tip', () => {
  const frames = capture([0, 0, 1, 1]);
  const found = CALIB.locate(frames, W, H);
  found.forEach((pt, i) => {
    assert.ok(pt, `probe ${i}`);
    assert.ok(Math.abs(pt.x - CALIB.PROBES[i][0]) < 2 / W && Math.abs(pt.y - CALIB.PROBES[i][1]) < 2 / H);
  });
});

test('a hover highlight next to one probe is dropped as an outlier', () => {
  const hover = (img, i, px, py) => {
    if (i !== 2) return;
    const tx = Math.floor(px * W) - 30; const ty = Math.floor(py * H) - 14;
    for (let y = ty; y < ty + 30; y++) for (let x = tx; x < tx + 50; x++) {
      if (img[y * W + x] !== 0 && img[y * W + x] !== 255) img[y * W + x] = 250 - (img[y * W + x] >> 2);
    }
  };
  const found = CALIB.locate(capture([0, 0, 1, 1], hover), W, H);
  assert.ok(Math.abs(found[2].x - CALIB.PROBES[2][0]) > 20 / W, 'the highlight moves that point');
  const result = solve([0, 0, 1, 1], hover);
  assert.ok(!result.error, result.error);
  near(result.calib, [0, 0, 100, 100], 1.0);
});

test('refusals instead of a wrong answer', () => {
  // Black borders around the desktop cannot be expressed as 0..100 edges.
  assert.match(solve([-0.1, -0.1, 1.1, 1.1]).error, /borders/);
  // Nothing moves on the screen (no pointer drawn, or the input never arrived).
  const still = CALIB.PROBES.map(() => background());
  assert.match(CALIB.fit(CALIB.PROBES, CALIB.locate(still, W, H)).error, /fewer than two/);
  // Something unrelated changes in every frame: no consistent line.
  const chaos = CALIB.PROBES.map((_, i) => { const img = background(); drawPointer(img, (i * 97) % W, (i * 53) % H); return img; });
  assert.ok(CALIB.fit(CALIB.PROBES, CALIB.locate(chaos, W, H)).error);
  assert.throws(() => CALIB.locate([background(), background()], W, H));
});

test('grey conversion keeps the size and weights green most', () => {
  const g = CALIB.toGray(new Uint8ClampedArray([255, 0, 0, 255, 0, 255, 0, 255]), 2, 1);
  assert.equal(g.length, 2);
  assert.ok(g[1] > g[0]);
});
