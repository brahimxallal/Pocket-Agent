//! Cheap signals from frames: did the screen change, where, and has it settled.
//!
//! Every frame is shrunk to a small brightness grid (DeskDive's idea, rewritten
//! here). Comparing two grids is a few thousand subtractions, so the host can
//! check every frame without a model call. The MS2109 compresses each frame, so
//! a cell only counts as changed when it moves by more than `noise` levels.
//!
//! A text cursor blinks: it flips one or two cells on and off. A change that
//! small which flips back on the next frame is ignored, so a blinking cursor
//! never reads as "the screen moved".
//!
//! Speed: a grid needs only block averages, and a baseline JPEG carries those
//! in its DC coefficients, so the usual frame is never fully decoded (see
//! `blocks`). Frames this can't read go through zune-jpeg.

pub mod blocks;
pub mod grid;

use std::collections::VecDeque;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use pocket_types::{Frame, FrameSource};

pub const COLS: usize = 64;
pub const ROWS: usize = 40;
/// The fine grid: 256x160, where one letter at 1080p moves a cell.
pub const FINE_COLS: usize = COLS * 4;
pub const FINE_ROWS: usize = ROWS * 4;

/// A rectangle in 0..1 screen fractions.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Rect {
    pub x0: f64,
    pub y0: f64,
    pub x1: f64,
    pub y1: f64,
}

impl Rect {
    pub fn new(x0: f64, y0: f64, x1: f64, y1: f64) -> Rect {
        Rect { x0, y0, x1, y1 }
    }

    /// The area around a point in a `w` x `h` frame, `pad` (0.04) of the screen each way.
    pub fn around(x: f64, y: f64, w: u32, h: u32) -> Rect {
        Rect::around_pad(x, y, w, h, 0.04)
    }

    pub fn around_pad(x: f64, y: f64, w: u32, h: u32, pad: f64) -> Rect {
        let (fx, fy) = (x / w.max(1) as f64, y / h.max(1) as f64);
        Rect::new(
            (fx - pad).max(0.0),
            (fy - pad).max(0.0),
            (fx + pad).min(1.0),
            (fy + pad).min(1.0),
        )
    }

    /// (x0, y0, x1, y1) in cells of a `cols` x `rows` grid; never empty.
    pub fn cells_of(&self, cols: usize, rows: usize) -> (usize, usize, usize, usize) {
        let x0 = ((self.x0 * cols as f64) as usize).min(cols.saturating_sub(1));
        let y0 = ((self.y0 * rows as f64) as usize).min(rows.saturating_sub(1));
        let x1 = (x0 + 1).max(cols.min((self.x1 * cols as f64 + 0.999) as usize));
        let y1 = (y0 + 1).max(rows.min((self.y1 * rows as f64 + 0.999) as usize));
        (x0, y0, x1, y1)
    }

    /// The same on the 64x40 grid.
    pub fn cells(&self) -> (usize, usize, usize, usize) {
        self.cells_of(COLS, ROWS)
    }

    /// Every cell of that grid it covers, by number.
    pub fn cell_list(&self) -> Vec<usize> {
        let (x0, y0, x1, y1) = self.cells();
        (y0..y1).flat_map(|y| (x0..x1).map(move |x| y * COLS + x)).collect()
    }
}

/// JPEG -> `cols` x `rows` brightness grid (0..255 box averages of luma).
/// None when the bytes aren't a JPEG anyone here can read.
pub fn grid_of(jpeg: &[u8], cols: usize, rows: usize) -> Option<Vec<u8>> {
    if let Some((w, h)) = blocks::size(jpeg) {
        // Like PIL's draft(): read at a reduced scale with about 2 samples per
        // cell. Block means (8 px) when there are that many, quarter blocks
        // (4 px) when they give 1.5 per cell, else a full decode.
        let (bw, bh) = (w.div_ceil(8), h.div_ceil(8));
        let per = if bw >= 2 * cols && bh >= 2 * rows {
            Some(1)
        } else if 4 * bw >= 3 * cols && 4 * bh >= 3 * rows {
            Some(2)
        } else {
            None
        };
        if let Some(b) = per.and_then(|p| blocks::luma_means(jpeg, p)) {
            return Some(grid::box_grid(
                &b.means, b.cols, b.cols, b.rows, b.unit, b.width, b.height, cols, rows,
            ));
        }
    }
    let opts = zune_core::options::DecoderOptions::default()
        .jpeg_set_out_colorspace(zune_core::colorspace::ColorSpace::Luma);
    let mut d =
        zune_jpeg::JpegDecoder::new_with_options(zune_core::bytestream::ZCursor::new(jpeg), opts);
    let px = d.decode().ok()?;
    let (w, h) = d.output_dimensions()?;
    if w == 0 || h == 0 || px.len() < w * h {
        return None;
    }
    Some(grid::box_grid_u8(&px[..w * h], w, h, cols, rows))
}

/// (CRC, length): what makes two frames "the same" for the cache.
type FrameKey = (u32, usize);
type Cached = (FrameKey, Option<Arc<[u8]>>);

/// Frame -> grid, cached by (CRC, length) so a "same" frame costs nothing.
pub struct Grids {
    pub cols: usize,
    pub rows: usize,
    size: usize,
    cache: Mutex<VecDeque<Cached>>,
}

impl Grids {
    pub fn new(size: usize, cols: usize, rows: usize) -> Grids {
        Grids {
            cols,
            rows,
            size: size.max(1),
            cache: Mutex::new(VecDeque::with_capacity(size + 1)),
        }
    }

    fn cached(&self, key: FrameKey) -> Option<Option<Arc<[u8]>>> {
        let mut c = self.cache.lock().unwrap();
        let i = c.iter().position(|(k, _)| *k == key)?;
        let hit = c.remove(i)?;
        let g = hit.1.clone();
        c.push_back(hit);
        Some(g)
    }

    /// The grid of a frame; None if its JPEG can't be read.
    pub fn of(&self, frame: &Frame) -> Option<Arc<[u8]>> {
        let key = (frame.crc, frame.jpeg.len());
        if let Some(g) = self.cached(key) {
            return g;
        }
        let g: Option<Arc<[u8]>> = grid_of(&frame.jpeg, self.cols, self.rows).map(Into::into);
        let mut c = self.cache.lock().unwrap();
        if !c.iter().any(|(k, _)| *k == key) {
            c.push_back((key, g.clone()));
            if c.len() > self.size {
                c.pop_front();
            }
        }
        g
    }

    pub fn has(&self, frame: &Frame) -> bool {
        let key = (frame.crc, frame.jpeg.len());
        self.cache.lock().unwrap().iter().any(|(k, _)| *k == key)
    }
}

/// The cells (row-major indices) that moved by more than `noise`, inside `rect` if given.
pub fn changed_cells(
    a: &[u8],
    b: &[u8],
    noise: u8,
    rect: Option<Rect>,
    cols: usize,
    rows: usize,
) -> Vec<usize> {
    let (x0, y0, x1, y1) = match rect {
        Some(r) => r.cells_of(cols, rows),
        None => (0, 0, cols, rows),
    };
    let mut out = Vec::new();
    for y in y0..y1 {
        let row = y * cols;
        for x in x0..x1 {
            let i = row + x;
            if a[i].abs_diff(b[i]) > noise {
                out.push(i);
            }
        }
    }
    out
}

/// The box around some cells of the 64x40 grid, in screen fractions.
pub fn bounds(cells: &[usize]) -> Option<Rect> {
    if cells.is_empty() {
        return None;
    }
    let xs = cells.iter().map(|c| c % COLS);
    let ys = cells.iter().map(|c| c / COLS);
    let (x0, x1) = (xs.clone().min()?, xs.max()?);
    let (y0, y1) = (ys.clone().min()?, ys.max()?);
    Some(Rect::new(
        x0 as f64 / COLS as f64,
        y0 as f64 / ROWS as f64,
        (x1 + 1) as f64 / COLS as f64,
        (y1 + 1) as f64 / ROWS as f64,
    ))
}

#[derive(Clone, Debug)]
pub struct EyesOptions {
    /// Brightness levels (0-255) a cell must move to count.
    pub noise: u8,
    /// Fewer changed cells than this is noise.
    pub min_cells: usize,
    /// A change this small that flips back is a cursor blink.
    pub blink_cells: usize,
    /// This many quiet frames in a row = settled.
    pub settle_frames: usize,
    /// The fine grid (for a few typed letters) needs a bigger jump per cell.
    pub fine_noise: u8,
    /// A change over this share of the screen counts as a click's effect wherever it is.
    pub big_percent: u8,
}

/// What `wait_effect` saw, with the frame that shows it.
#[derive(Clone, Debug)]
pub enum Effect {
    Near(Frame),
    Big(Frame),
    /// Only a change away from the click. `sizable`: more than a clock or a caret.
    Elsewhere { frame: Frame, sizable: bool },
    Nothing,
}

impl Default for EyesOptions {
    fn default() -> Self {
        EyesOptions {
            noise: 14,
            min_cells: 2,
            blink_cells: 3,
            settle_frames: 2,
            fine_noise: 40,
            big_percent: 8,
        }
    }
}

pub struct Eyes {
    pub frames: Arc<dyn FrameSource>,
    pub o: EyesOptions,
    pub grids: Arc<Grids>,
    pub fine: Arc<Grids>,
}

fn left(deadline: Instant) -> Option<Duration> {
    let d = deadline.saturating_duration_since(Instant::now());
    (!d.is_zero()).then_some(d)
}

impl Eyes {
    pub fn new(frames: Arc<dyn FrameSource>, options: EyesOptions) -> Eyes {
        Eyes {
            frames,
            o: options,
            grids: Arc::new(Grids::new(64, COLS, ROWS)),
            fine: Arc::new(Grids::new(16, FINE_COLS, FINE_ROWS)),
        }
    }

    /// Changed cells between two frames (inside `rect` if given); empty when
    /// fewer than `min_cells` moved. A frame that can't be read counts as
    /// changed everywhere: when unsure, the screen moved.
    pub fn diff(&self, a: &Frame, b: &Frame, rect: Option<Rect>) -> Vec<usize> {
        let cells = match (self.grids.of(a), self.grids.of(b)) {
            (Some(ga), Some(gb)) => changed_cells(&ga, &gb, self.o.noise, rect, COLS, ROWS),
            _ => {
                let (x0, y0, x1, y1) = rect.map(|r| r.cells()).unwrap_or((0, 0, COLS, ROWS));
                (y0..y1)
                    .flat_map(|y| (x0..x1).map(move |x| y * COLS + x))
                    .collect()
            }
        };
        if cells.len() >= self.o.min_cells {
            cells
        } else {
            Vec::new()
        }
    }

    pub fn changed(&self, a: &Frame, b: &Frame, rect: Option<Rect>) -> bool {
        !self.diff(a, b, rect).is_empty()
    }

    /// Small changes, like a few typed letters, on the 256x160 grid.
    pub fn fine_changed(&self, a: &Frame, b: &Frame) -> bool {
        self.fine_changed_in(a, b, None)
    }

    /// The same, inside `rect` only.
    pub fn fine_changed_in(&self, a: &Frame, b: &Frame, rect: Option<Rect>) -> bool {
        if a.crc == b.crc && a.jpeg == b.jpeg {
            return false;
        }
        match (self.fine.of(a), self.fine.of(b)) {
            (Some(ga), Some(gb)) => {
                !changed_cells(&ga, &gb, self.o.fine_noise, rect, FINE_COLS, FINE_ROWS).is_empty()
            }
            _ => true,
        }
    }

    /// Work out a frame's grid off the async threads (a 1080p frame takes a few ms).
    pub async fn warm(&self, frame: &Frame, fine: bool) {
        let grids = if fine { &self.fine } else { &self.grids };
        if grids.has(frame) {
            return;
        }
        let (g, f) = (grids.clone(), frame.clone());
        let _ = tokio::task::spawn_blocking(move || {
            g.of(&f);
        })
        .await;
    }

    pub async fn wait_fine_change(&self, base: &Frame, timeout: Duration) -> Option<Frame> {
        let deadline = Instant::now() + timeout;
        let mut last = base.captured;
        self.warm(base, true).await;
        while let Some(left) = left(deadline) {
            let f = self.frames.next_frame(Some(last), left).await?;
            last = f.captured;
            self.warm(&f, true).await;
            if self.fine_changed(base, &f) {
                return Some(f);
            }
        }
        None
    }

    fn is_blink(&self, prev: &Frame, cur: &Frame, nxt: &Frame) -> bool {
        let first = self.diff(prev, cur, None).len();
        0 < first && first <= self.o.blink_cells && self.diff(prev, nxt, None).is_empty()
    }

    /// The first frame after `base` that differs from it (inside `rect` if given),
    /// ignoring a cursor blink. None when nothing changed in time.
    pub async fn wait_change(
        &self,
        base: &Frame,
        rect: Option<Rect>,
        timeout: Duration,
    ) -> Option<Frame> {
        let deadline = Instant::now() + timeout;
        let mut last = base.captured;
        let mut pending: Option<Frame> = None;
        self.warm(base, false).await;
        while let Some(left) = left(deadline) {
            let Some(f) = self.frames.next_frame(Some(last), left).await else {
                break;
            };
            last = f.captured;
            self.warm(&f, false).await;
            if let Some(p) = pending.take() {
                if self.is_blink(base, &p, &f) {
                    continue; // flipped back: a cursor blink, keep waiting
                }
                return Some(if self.changed(base, &f, rect) { f } else { p });
            }
            if !self.changed(base, &f, rect) {
                continue;
            }
            if self.diff(base, &f, None).len() <= self.o.blink_cells {
                pending = Some(f); // might be a blink: decide on the next frame
                continue;
            }
            return Some(f);
        }
        pending
    }

    /// What a click did, on the first frame that shows it: a change in the area
    /// around the click, or a big one anywhere (a new page). A small change
    /// somewhere else (a clock, a caret) is not the click's doing, and neither
    /// is one in a cell that was already moving before it (`restless`: a video).
    pub async fn wait_effect(&self, base: &Frame, near: Rect, restless: &[usize], timeout: Duration) -> Effect {
        let deadline = Instant::now() + timeout;
        let mut last = base.captured;
        let mut other: Option<Frame> = None;
        let mut sizable = 0;
        let still = |i: usize| {
            !restless.iter().any(|&r| (r % COLS).abs_diff(i % COLS) <= 1 && (r / COLS).abs_diff(i / COLS) <= 1)
        };
        self.warm(base, false).await;
        self.warm(base, true).await;
        while let Some(left) = left(deadline) {
            let Some(f) = self.frames.next_frame(Some(last), left).await else { break };
            last = f.captured;
            if f.crc == base.crc && f.jpeg == base.jpeg {
                continue;
            }
            self.warm(&f, false).await;
            self.warm(&f, true).await;
            if self.changed(base, &f, Some(near)) || self.fine_changed_in(base, &f, Some(near)) {
                return Effect::Near(f);
            }
            let moved = self.diff(base, &f, None).into_iter().filter(|&i| still(i)).count();
            if moved * 100 >= COLS * ROWS * self.o.big_percent as usize {
                return Effect::Big(f);
            }
            if moved > 2 * self.o.blink_cells {
                sizable += 1;
                if sizable >= 2 {
                    return Effect::Elsewhere { frame: f, sizable: true }; // it stays, and nothing moved at the click
                }
            }
            if moved > 0 {
                other = Some(f);
            }
        }
        other.map_or(Effect::Nothing, |frame| Effect::Elsewhere { frame, sizable: sizable > 0 })
    }

    /// The newest frame once `settle_frames` frames in a row showed no change.
    /// On timeout, the newest frame seen (the screen may be animating).
    pub async fn wait_settled(&self, after: Option<&Frame>, timeout: Duration) -> Option<Frame> {
        let deadline = Instant::now() + timeout;
        let mut f = self
            .frames
            .next_frame(after.map(|a| a.captured), timeout)
            .await?;
        self.warm(&f, false).await;
        let mut quiet = 0;
        while quiet < self.o.settle_frames {
            let Some(left) = left(deadline) else { break };
            let Some(g) = self.frames.next_frame(Some(f.captured), left).await else {
                break;
            };
            self.warm(&g, false).await;
            quiet = if self.changed(&f, &g, None) {
                0
            } else {
                quiet + 1
            };
            f = g;
        }
        Some(f)
    }

    pub async fn latest(&self, timeout: Duration) -> Option<Frame> {
        self.frames.next_frame(None, timeout).await
    }
}
