//! RGB pixels of a frame, and the few things done to them.

/// A box in frame pixels: x0, y0 inside, x1, y1 just past the edge.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]
pub struct Area {
    pub x0: i32,
    pub y0: i32,
    pub x1: i32,
    pub y1: i32,
}

impl Area {
    pub fn new(x0: i32, y0: i32, x1: i32, y1: i32) -> Area {
        Area { x0, y0, x1, y1 }
    }
    pub fn w(&self) -> i32 {
        (self.x1 - self.x0).max(0)
    }
    pub fn h(&self) -> i32 {
        (self.y1 - self.y0).max(0)
    }
    pub fn holds(&self, x: i32, y: i32) -> bool {
        self.x0 <= x && x < self.x1 && self.y0 <= y && y < self.y1
    }
    pub fn centre(&self) -> (i32, i32) {
        ((self.x0 + self.x1) / 2, (self.y0 + self.y1) / 2)
    }
    pub fn grown(&self, dx: i32, dy: i32) -> Area {
        Area::new(self.x0 - dx, self.y0 - dy, self.x1 + dx, self.y1 + dy)
    }
    /// The part inside a `w` x `h` picture.
    pub fn clipped(&self, w: usize, h: usize) -> Area {
        let (w, h) = (w as i32, h as i32);
        Area::new(self.x0.clamp(0, w), self.y0.clamp(0, h), self.x1.clamp(0, w), self.y1.clamp(0, h))
    }
    pub fn moved(&self, dx: i32, dy: i32) -> Area {
        Area::new(self.x0 + dx, self.y0 + dy, self.x1 + dx, self.y1 + dy)
    }
}

#[derive(Clone, Debug)]
pub struct Pixels {
    pub w: usize,
    pub h: usize,
    /// 3 bytes a pixel, row by row.
    pub rgb: Vec<u8>,
}

impl Pixels {
    /// None when the bytes aren't a JPEG this can read.
    pub fn from_jpeg(jpeg: &[u8]) -> Option<Pixels> {
        let opts = zune_core::options::DecoderOptions::default()
            .jpeg_set_out_colorspace(zune_core::colorspace::ColorSpace::RGB);
        let mut d = zune_jpeg::JpegDecoder::new_with_options(zune_core::bytestream::ZCursor::new(jpeg), opts);
        let rgb = d.decode().ok()?;
        let (w, h) = d.output_dimensions()?;
        (w > 0 && h > 0 && rgb.len() >= w * h * 3).then_some(Pixels { w, h, rgb })
    }

    #[inline]
    pub fn at(&self, x: usize, y: usize) -> [u8; 3] {
        let i = (y * self.w + x) * 3;
        [self.rgb[i], self.rgb[i + 1], self.rgb[i + 2]]
    }

    #[inline]
    pub fn luma(&self, x: usize, y: usize) -> u8 {
        let [r, g, b] = self.at(x, y);
        ((r as u32 * 77 + g as u32 * 150 + b as u32 * 29) >> 8) as u8
    }

    /// The middle brightness and colour inside `a`: its background, when most of it is that.
    pub fn ground(&self, a: Area) -> [u8; 3] {
        let a = a.clipped(self.w, self.h);
        let mut bins: std::collections::HashMap<[u8; 3], (u32, [u32; 3])> = std::collections::HashMap::new();
        for y in a.y0 as usize..a.y1 as usize {
            for x in a.x0 as usize..a.x1 as usize {
                let c = self.at(x, y);
                let e = bins.entry(c.map(|v| v >> 4)).or_default();
                e.0 += 1;
                (0..3).for_each(|i| e.1[i] += c[i] as u32);
            }
        }
        bins.into_iter().max_by_key(|(k, (n, _))| (*n, *k)).map_or([0; 3], |(_, (n, s))| s.map(|v| (v / n.max(1)) as u8))
    }

    /// Paint over `a`.
    pub fn fill(&mut self, a: Area, c: [u8; 3]) {
        let a = a.clipped(self.w, self.h);
        for y in a.y0 as usize..a.y1 as usize {
            for x in a.x0 as usize..a.x1 as usize {
                let i = (y * self.w + x) * 3;
                self.rgb[i..i + 3].copy_from_slice(&c);
            }
        }
    }

    pub fn crop(&self, a: Area) -> Pixels {
        let a = a.clipped(self.w, self.h);
        let (w, h) = (a.w() as usize, a.h() as usize);
        let mut rgb = Vec::with_capacity(w * h * 3);
        for y in a.y0 as usize..a.y1 as usize {
            let i = (y * self.w + a.x0 as usize) * 3;
            rgb.extend_from_slice(&self.rgb[i..i + w * 3]);
        }
        Pixels { w, h, rgb }
    }

    /// `area` of this picture resized to `w` x `h`, as planes in `BGR` order
    /// scaled to -1..1: what both text models take.
    pub fn planes(&self, area: Area, w: usize, h: usize, out: &mut [f32], stride: usize) {
        let (aw, ah) = (area.w().max(1) as f32, area.h().max(1) as f32);
        let plane = out.len() / 3;
        // Averages when shrinking a lot would be better; text is only ever enlarged or kept here.
        let xs: Vec<(usize, usize, f32)> = (0..w)
            .map(|x| {
                let s = ((x as f32 + 0.5) * aw / w as f32 - 0.5).max(0.0) + area.x0 as f32;
                let i = (s as usize).min(self.w - 1);
                (i, (i + 1).min(self.w - 1).min(area.x1.max(1) as usize - 1).max(i), s - i as f32)
            })
            .collect();
        for y in 0..h {
            let s = ((y as f32 + 0.5) * ah / h as f32 - 0.5).max(0.0) + area.y0 as f32;
            let y0 = (s as usize).min(self.h - 1);
            let y1 = (y0 + 1).min(self.h - 1).min(area.y1.max(1) as usize - 1).max(y0);
            let fy = s - y0 as f32;
            let (r0, r1) = (y0 * self.w, y1 * self.w);
            for (x, &(x0, x1, fx)) in xs.iter().enumerate() {
                for c in 0..3 {
                    let p = |i: usize| self.rgb[i * 3 + c] as f32;
                    let top = p(r0 + x0) + (p(r0 + x1) - p(r0 + x0)) * fx;
                    let low = p(r1 + x0) + (p(r1 + x1) - p(r1 + x0)) * fx;
                    let v = top + (low - top) * fy;
                    out[(2 - c) * plane + y * stride + x] = v / 127.5 - 1.0;
                }
            }
        }
    }
}

/// True when the two pictures show something different inside `area`: a word
/// swapped for another counts, JPEG noise doesn't.
pub fn differ(a: &Pixels, b: &Pixels, area: Area) -> bool {
    if a.w != b.w || a.h != b.h {
        return true;
    }
    let r = area.clipped(a.w, a.h);
    let k = (a.h as f32 / 720.0).max(0.6);
    let enough = (10.0 * k * k) as usize;
    let mut n = 0;
    for y in r.y0 as usize..r.y1 as usize {
        for x in r.x0 as usize..r.x1 as usize {
            if a.luma(x, y).abs_diff(b.luma(x, y)) > 48 {
                n += 1;
                if n >= enough {
                    return true;
                }
            }
        }
    }
    false
}

/// How alike the drawings inside `area` are, each against its own background, so
/// a button that lights up is still the same: 0 (nothing shared) to 1. Looked at in
/// squares of `tile` pixels, and the worst one counts: "Save" and "Send" share a letter.
pub fn alike(a: &Pixels, b: &Pixels, area: Area, tile: i32) -> f32 {
    let r = area.clipped(a.w, a.h);
    let luma = |c: [u8; 3]| ((c[0] as u32 * 77 + c[1] as u32 * 150 + c[2] as u32 * 29) >> 8) as i32;
    let (ga, gb) = (luma(a.ground(r)), luma(b.ground(r)));
    let (w, h) = (r.w() as usize, r.h() as usize);
    let ink = |p: &Pixels, g: i32| -> Vec<bool> {
        (0..h).flat_map(|y| (0..w).map(move |x| (x, y))).map(|(x, y)| (p.luma(r.x0 as usize + x, r.y0 as usize + y) as i32 - g).abs() > 40).collect()
    };
    let (p, q) = (ink(a, ga), ink(b, gb));
    // One pixel of slack: the edge of a letter falls either side of the line between ink and none.
    let near = |m: &[bool], x: usize, y: usize| {
        (y.saturating_sub(1)..=(y + 1).min(h - 1)).any(|yy| (x.saturating_sub(1)..=(x + 1).min(w - 1)).any(|xx| m[yy * w + xx]))
    };
    let tile = tile.max(4) as usize;
    let mut worst = 1f32;
    for ty in (0..h).step_by(tile) {
        for tx in (0..w).step_by((tile / 2).max(1)) {
            let (mut shared, mut all) = (0u32, 0u32);
            for y in ty..(ty + tile).min(h) {
                for x in tx..(tx + tile).min(w) {
                    let i = y * w + x;
                    if p[i] || q[i] {
                        all += 1;
                        shared += ((p[i] && near(&q, x, y)) || (q[i] && near(&p, x, y))) as u32;
                    }
                }
            }
            if all as usize >= tile * tile / 14 {
                worst = worst.min(shared as f32 / all as f32);
            }
        }
    }
    worst
}
