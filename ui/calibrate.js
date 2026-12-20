/* Automatic screen edges: move the other PC's pointer to known absolute positions, find it in the
 * captured picture, and fit the four "Screen edges" values (percent of the other PC's desktop at
 * the picture's left, top, right and bottom edges; see mapPoint in app.js).
 *
 * Pure functions only: app.js sends the moves and grabs the frames. Finding the pointer needs no
 * template: the pointer at probe i is where frame i differs from every other frame, because each
 * other frame shows the pointer somewhere else. The arrow's tip is the top-left of that region.
 */
'use strict';

(function (root) {
  // Diagonal probes: either axis keeps enough visible points when the picture shows one of two or
  // three monitors side by side or stacked. Away from the corners (hot corners, the taskbar).
  const PROBES = [0.08, 0.22, 0.36, 0.5, 0.64, 0.78, 0.92].map((t) => [t, t]);
  const DIFF = 28;          // grey levels that count as a change (capture noise stays below)
  const MIN_PIXELS = 3;     // a smaller region is noise
  const MAX_FRACTION = 0.02; // a changed region larger than this share of the picture is not a pointer
  const MAX_RMS = 0.012;    // fit error (share of the desktop) above which the result is refused
  const MIN_SPREAD = 0.15;  // the found points must span this share of the picture on each axis

  function toGray(rgba, width, height) {
    const out = new Uint8Array(width * height);
    for (let i = 0, j = 0; j < out.length; i += 4, j++) {
      out[j] = (rgba[i] * 77 + rgba[i + 1] * 150 + rgba[i + 2] * 29) >> 8;
    }
    return out;
  }

  // Pixels where frame i differs from every other frame.
  function uniqueMask(frames, i, size) {
    const mask = new Uint8Array(size);
    const own = frames[i];
    for (let p = 0; p < size; p++) {
      let all = true;
      for (let j = 0; j < frames.length && all; j++) {
        if (j !== i && Math.abs(own[p] - frames[j][p]) < DIFF) all = false;
      }
      if (all) mask[p] = 1;
    }
    return mask;
  }

  // Largest 8-connected region of the mask: {count, minX, minY, maxX, maxY}, or null.
  function largestRegion(mask, width, height) {
    const seen = new Uint8Array(mask.length);
    const stack = [];
    let best = null;
    for (let start = 0; start < mask.length; start++) {
      if (!mask[start] || seen[start]) continue;
      const region = { count: 0, minX: width, minY: height, maxX: -1, maxY: -1 };
      seen[start] = 1;
      stack.push(start);
      while (stack.length) {
        const p = stack.pop();
        const x = p % width;
        const y = (p - x) / width;
        region.count++;
        if (x < region.minX) region.minX = x;
        if (y < region.minY) region.minY = y;
        if (x > region.maxX) region.maxX = x;
        if (y > region.maxY) region.maxY = y;
        for (let dy = -1; dy <= 1; dy++) {
          const ny = y + dy;
          if (ny < 0 || ny >= height) continue;
          for (let dx = -1; dx <= 1; dx++) {
            const nx = x + dx;
            if (nx < 0 || nx >= width) continue;
            const q = ny * width + nx;
            if (mask[q] && !seen[q]) { seen[q] = 1; stack.push(q); }
          }
        }
      }
      if (!best || region.count > best.count) best = region;
    }
    return best;
  }

  // For each frame, where the pointer's tip is as a fraction of the picture, or null when the
  // pointer is not in the picture (another monitor) or cannot be told apart.
  function locate(frames, width, height) {
    if (frames.length < 3) throw new Error('at least three frames are needed');
    const size = width * height;
    return frames.map((_, i) => {
      const region = largestRegion(uniqueMask(frames, i, size), width, height);
      if (!region || region.count < MIN_PIXELS || region.count > size * MAX_FRACTION) return null;
      return { x: (region.minX + 0.5) / width, y: (region.minY + 0.5) / height };
    });
  }

  function lineFit(points) {
    const n = points.length;
    let sp = 0; let sa = 0; let spp = 0; let spa = 0;
    for (const [p, a] of points) { sp += p; sa += a; spp += p * p; spa += p * a; }
    const den = n * spp - sp * sp;
    if (!den) return null;
    const slope = (n * spa - sp * sa) / den;
    const offset = (sa - slope * sp) / n;
    const residuals = points.map(([p, a]) => a - (offset + slope * p));
    const rms = Math.sqrt(residuals.reduce((s, r) => s + r * r, 0) / n);
    return { offset, slope, rms, residuals };
  }

  // Fit desktop = offset + slope * picture on one axis, dropping one outlier (a hover effect
  // next to the pointer) when there are enough points to tell.
  function fitAxis(points) {
    if (points.length < 2) return { error: 'the pointer was found at fewer than two places' };
    const ps = points.map((pt) => pt[0]);
    if (Math.max(...ps) - Math.min(...ps) < MIN_SPREAD) return { error: 'the found pointer positions are too close together' };
    let fit = lineFit(points);
    if (fit && fit.rms > MAX_RMS && points.length >= 4) {
      let worst = 0;
      fit.residuals.forEach((r, i) => { if (Math.abs(r) > Math.abs(fit.residuals[worst])) worst = i; });
      fit = lineFit(points.filter((_, i) => i !== worst));
    }
    if (!fit || fit.slope <= 0) return { error: 'the pointer did not move the way it was sent' };
    if (fit.rms > MAX_RMS) return { error: 'the pointer positions do not line up (something else on the screen changed)' };
    return fit;
  }

  const round1 = (v) => Math.round(v * 1000) / 10;

  // probes: [[x, y], ...] sent as absolute fractions; found: locate()'s result, same order.
  // Returns {calib: [left, top, right, bottom] in percent} or {error}.
  function fit(probes, found) {
    const xs = []; const ys = [];
    found.forEach((pt, i) => {
      if (!pt) return;
      xs.push([pt.x, probes[i][0]]);
      ys.push([pt.y, probes[i][1]]);
    });
    const fx = fitAxis(xs);
    if (fx.error) return { error: fx.error };
    const fy = fitAxis(ys);
    if (fy.error) return { error: fy.error };
    let calib = [fx.offset, fy.offset, fx.offset + fx.slope, fy.offset + fy.slope].map(round1);
    // Edges a little outside 0..100 are rounding; far outside means borders around the picture,
    // which these settings cannot express.
    if (calib.some((v) => v < -1 || v > 101)) {
      return { error: 'the picture has borders around the desktop; crop them in the capture format first' };
    }
    calib = calib.map((v) => Math.min(100, Math.max(0, v)));
    if (calib[0] >= calib[2] || calib[1] >= calib[3]) return { error: 'the edges came out in the wrong order' };
    return { calib, rms: Math.max(fx.rms, fy.rms), points: xs.length };
  }

  const api = { PROBES, toGray, locate, fit, fitAxis };
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.LKVM_CALIB = api;
})(typeof window !== 'undefined' ? window : globalThis);
