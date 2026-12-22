//! Box averages: a plane of samples -> a cols x rows brightness grid.
//!
//! Each grid cell is the area-weighted mean of the samples under it, like
//! PIL's BOX filter: a sample that straddles a cell edge counts by the part
//! that falls inside.

/// For each output cell along one axis: the first sample it touches and the
/// weight (overlap in pixels) of each sample from there on.
struct Spans {
    first: Vec<usize>,
    start: Vec<usize>, // into `w`
    w: Vec<f32>,
}

impl Spans {
    /// `n` samples of `unit` pixels each cover `total` pixels (the last may be cut).
    fn new(n: usize, unit: usize, total: usize, out: usize) -> Spans {
        let mut s = Spans {
            first: Vec::with_capacity(out),
            start: Vec::with_capacity(out + 1),
            w: Vec::new(),
        };
        let scale = total as f64 / out as f64;
        for o in 0..out {
            let (a, b) = (o as f64 * scale, (o + 1) as f64 * scale);
            let i0 = ((a / unit as f64).floor() as usize).min(n - 1);
            s.first.push(i0);
            s.start.push(s.w.len());
            let mut i = i0;
            while i < n {
                let lo = (i * unit) as f64;
                let hi = (((i + 1) * unit).min(total)) as f64;
                if lo >= b {
                    break;
                }
                let ov = hi.min(b) - lo.max(a);
                s.w.push(ov.max(0.0) as f32);
                i += 1;
            }
        }
        s.start.push(s.w.len());
        s
    }

    #[inline]
    fn cell(&self, o: usize) -> (usize, &[f32]) {
        (self.first[o], &self.w[self.start[o]..self.start[o + 1]])
    }
}

/// Grid of `cols` x `rows` from samples laid out `stride` per row.
///
/// `n_x`, `n_y`: samples used across and down; `unit`: pixels per sample;
/// `width`, `height`: the real picture size in pixels.
#[allow(clippy::too_many_arguments)]
pub fn box_grid<T: Copy + Into<f32>>(
    src: &[T],
    stride: usize,
    n_x: usize,
    n_y: usize,
    unit: usize,
    width: usize,
    height: usize,
    cols: usize,
    rows: usize,
) -> Vec<u8> {
    let sx = Spans::new(n_x, unit, width, cols);
    let sy = Spans::new(n_y, unit, height, rows);
    // Across first: each sample row -> cols partial sums.
    let used_rows = n_y.min((height).div_ceil(unit));
    let mut tmp = vec![0f32; used_rows * cols];
    for r in 0..used_rows {
        let row = &src[r * stride..r * stride + n_x];
        let out = &mut tmp[r * cols..(r + 1) * cols];
        for (c, o) in out.iter_mut().enumerate() {
            let (i0, w) = sx.cell(c);
            let mut acc = 0f32;
            for (k, &wk) in w.iter().enumerate() {
                acc += wk * row[i0 + k].into();
            }
            *o = acc;
        }
    }
    let cell_w = width as f32 / cols as f32;
    let cell_h = height as f32 / rows as f32;
    let area = cell_w * cell_h;
    let mut grid = vec![0u8; cols * rows];
    let mut acc = vec![0f32; cols];
    for gy in 0..rows {
        let (j0, w) = sy.cell(gy);
        acc.iter_mut().for_each(|a| *a = 0.0);
        for (k, &wk) in w.iter().enumerate() {
            let r = (j0 + k).min(used_rows - 1);
            let t = &tmp[r * cols..(r + 1) * cols];
            for (a, &v) in acc.iter_mut().zip(t) {
                *a += wk * v;
            }
        }
        for (g, &a) in grid[gy * cols..(gy + 1) * cols].iter_mut().zip(&acc) {
            *g = (a / area + 0.5).clamp(0.0, 255.0) as u8;
        }
    }
    grid
}

/// Box grid of an 8-bit luma plane (one sample per pixel). Whole-pixel sums
/// with the two straddling pixels weighted: fast enough for a full 1080p plane.
pub fn box_grid_u8(px: &[u8], width: usize, height: usize, cols: usize, rows: usize) -> Vec<u8> {
    let (cw, ch) = (width / cols, height / rows);
    if cw > 0 && ch > 0 && cw * cols == width && ch * rows == height {
        // Cells of whole pixels: plain integer sums.
        let mut sums = vec![0u32; cols * rows];
        for y in 0..height {
            let row = &px[y * width..(y + 1) * width];
            let out = &mut sums[(y / ch) * cols..(y / ch + 1) * cols];
            for (o, cell) in out.iter_mut().zip(row.chunks_exact(cw)) {
                *o += cell.iter().map(|&v| v as u32).sum::<u32>();
            }
        }
        let n = (cw * ch) as u32;
        return sums.iter().map(|&s| ((s + n / 2) / n) as u8).collect();
    }
    box_grid(px, width, width, height, 1, width, height, cols, rows)
}
