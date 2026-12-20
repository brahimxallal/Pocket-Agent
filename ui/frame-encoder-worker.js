/* Local image encoding only. Receives the already cropped/scaled bitmap, never a track. */
'use strict';

let busy = false;
self.onmessage = async ({ data }) => {
  const { id, bitmap, format, quality } = data;
  let canvas = null;
  if (busy) {
    bitmap.close();
    self.postMessage({ id, error: 'the picture encoder is busy' });
    return;
  }
  busy = true;
  try {
    canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
    const ctx = canvas.getContext('2d', { alpha: false });
    if (!ctx) throw new Error('the browser could not draw the picture');
    ctx.drawImage(bitmap, 0, 0);
    bitmap.close();
    const type = format === 'png' ? 'image/png' : 'image/jpeg';
    const blob = await canvas.convertToBlob({ type, quality });
    if (blob.type !== type || !blob.size) throw new Error('the browser could not encode the picture');
    if (blob.size + 16 > 8 * 1024 * 1024) throw new Error('the picture is larger than 8 MiB; ask for jpeg or a smaller max_width');
    const bytes = await blob.arrayBuffer();
    self.postMessage({ id, bytes }, [bytes]);
  } catch (err) {
    self.postMessage({ id, error: String(err && err.message || err).slice(0, 300) });
  } finally {
    bitmap.close();
    if (canvas) { canvas.width = 0; canvas.height = 0; }
    busy = false;
  }
};

let ready = false;
let probe = null;
try {
  if (typeof OffscreenCanvas === 'function' && typeof OffscreenCanvas.prototype.convertToBlob === 'function') {
    probe = new OffscreenCanvas(1, 1);
    ready = !!probe.getContext('2d', { alpha: false });
  }
} catch { /* unsupported worker canvas: the page can use its compatibility encoder */ }
finally { if (probe) { probe.width = 0; probe.height = 0; } }
self.postMessage({ ready });
