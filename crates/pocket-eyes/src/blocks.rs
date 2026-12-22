//! Block means straight from a baseline JPEG, without decoding the picture.
//!
//! A grid only needs the average brightness of each area. The DC coefficient
//! of an 8x8 block *is* that block's average, so the coarse grid can skip the
//! IDCT, the colour planes and every AC value: it only walks the Huffman codes.
//! For a finer grid the four 4x4 quarters of a block are read from 25 of its
//! coefficients (the even ones add nothing to a half-block average).
//!
//! Anything this doesn't handle (progressive, arithmetic, 12-bit, odd scans)
//! returns None and the caller decodes the frame the ordinary way.

/// Luma means per block (`per` = 1) or per quarter block (`per` = 2).
#[derive(Clone, Debug)]
pub struct Blocks {
    /// Samples across and down (padded to whole blocks).
    pub cols: usize,
    pub rows: usize,
    /// Pixels each sample covers on one side (8 or 4).
    pub unit: usize,
    /// The luma plane's real size in pixels (the samples past it are padding).
    pub width: usize,
    pub height: usize,
    /// Mean brightness, 0..255 (not clamped: a hair outside is fine).
    pub means: Vec<f32>,
}

// Zigzag position -> natural (row-major) index.
const ZIGZAG: [u8; 64] = [
    0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20,
    13, 6, 7, 14, 21, 28, 35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59,
    52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63,
];

/// The frequencies a half-block average depends on.
const FREQ: [usize; 5] = [0, 1, 3, 5, 7];

const LOOK_DC: u32 = 9;
const LOOK_AC: u32 = 12;

struct Huff {
    /// DC: (len << 8 | symbol), 0 = longer code.
    dc: Vec<u16>,
    /// AC: total_bits | adv << 8 | size << 16 | codelen << 20 | sym << 24. adv 0 = not a one-step code.
    ac: Vec<u32>,
    maxcode: [i32; 18],
    valptr: [i32; 17],
    mincode: [i32; 17],
    vals: Vec<u8>,
}

impl Huff {
    fn new(counts: &[u8; 16], vals: &[u8]) -> Option<Huff> {
        let mut h = Huff {
            dc: vec![0; 1 << LOOK_DC],
            ac: vec![0; 1 << LOOK_AC],
            maxcode: [-1; 18],
            valptr: [0; 17],
            mincode: [0; 17],
            vals: vals.to_vec(),
        };
        let mut code: u32 = 0;
        let mut k = 0usize;
        for len in 1..=16u32 {
            let n = counts[len as usize - 1] as usize;
            h.valptr[len as usize] = k as i32;
            h.mincode[len as usize] = code as i32;
            for _ in 0..n {
                let sym = *vals.get(k)?;
                if code >= (1 << len) {
                    return None; // bad table
                }
                if len <= LOOK_DC {
                    let shift = LOOK_DC - len;
                    for j in 0..(1u32 << shift) {
                        h.dc[((code << shift) | j) as usize] = ((len as u16) << 8) | sym as u16;
                    }
                }
                if len <= LOOK_AC {
                    let shift = LOOK_AC - len;
                    let r = (sym >> 4) as u32;
                    let s = (sym & 15) as u32;
                    let base = (len << 20) | ((sym as u32) << 24) | (s << 16);
                    for j in 0..(1u32 << shift) {
                        let mut e = base;
                        if sym == 0 {
                            e |= len | (64 << 8); // end of block
                        } else if sym == 0xF0 {
                            e |= len | (16 << 8); // sixteen zeros
                        } else if s != 0 && len + s <= LOOK_AC {
                            e |= (len + s) | ((r + 1) << 8);
                        }
                        h.ac[((code << shift) | j) as usize] = e;
                    }
                }
                code += 1;
                k += 1;
            }
            if n > 0 {
                h.maxcode[len as usize] = code as i32 - 1;
            }
            code <<= 1;
        }
        h.maxcode[17] = i32::MAX;
        Some(h)
    }
}

struct Bits<'a> {
    d: &'a [u8],
    pos: usize,
    buf: u64,
    n: u32,
    marker: bool,
}

impl<'a> Bits<'a> {
    /// Make sure at least 32 bits are buffered (enough for any code and its value).
    #[inline(always)]
    fn refill(&mut self) {
        if self.n >= 32 {
            return;
        }
        if !self.marker && self.pos + 8 <= self.d.len() {
            let x = u64::from_be_bytes(self.d[self.pos..self.pos + 8].try_into().unwrap());
            let y = !x; // a 0xFF byte in x is a zero byte in y
            if (y.wrapping_sub(0x0101_0101_0101_0101) & !y & 0x8080_8080_8080_8080) == 0 {
                let take = (64 - self.n) >> 3;
                self.buf |= (x >> (64 - 8 * take)) << (64 - self.n - 8 * take);
                self.pos += take as usize;
                self.n += 8 * take;
                return;
            }
        }
        while self.n <= 56 {
            let mut b = 0u8;
            if !self.marker {
                match self.d.get(self.pos) {
                    Some(&0xFF) => {
                        if self.d.get(self.pos + 1) == Some(&0) {
                            b = 0xFF;
                            self.pos += 2;
                        } else {
                            self.marker = true;
                        }
                    }
                    Some(&v) => {
                        b = v;
                        self.pos += 1;
                    }
                    None => self.marker = true,
                }
            }
            self.buf |= (b as u64) << (56 - self.n);
            self.n += 8;
        }
    }

    #[inline(always)]
    fn peek(&self, k: u32) -> u32 {
        (self.buf >> (64 - k)) as u32
    }

    #[inline(always)]
    fn skip(&mut self, k: u32) {
        self.buf <<= k;
        self.n -= k;
    }

    #[inline(always)]
    fn take(&mut self, k: u32) -> i32 {
        if k == 0 {
            return 0;
        }
        let v = self.peek(k) as i32;
        self.skip(k);
        extend(v, k)
    }

    /// A code longer than the lookup: walk the lengths (JPEG F.2.2.3).
    fn slow(&mut self, h: &Huff) -> Option<u8> {
        let code16 = self.peek(16) as i32;
        for len in 1..=16usize {
            let c = code16 >> (16 - len);
            if c <= h.maxcode[len] {
                self.skip(len as u32);
                let i = h.valptr[len] + c - h.mincode[len];
                return h.vals.get(i as usize).copied();
            }
        }
        None
    }

    /// Skip to just past the next RSTn marker and start a fresh byte.
    fn restart(&mut self) {
        self.buf = 0;
        self.n = 0;
        self.marker = false;
        let d = self.d;
        while self.pos + 1 < d.len() {
            if d[self.pos] == 0xFF && (0xD0..=0xD7).contains(&d[self.pos + 1]) {
                self.pos += 2;
                return;
            }
            self.pos += 1;
        }
    }
}

#[inline(always)]
fn extend(v: i32, k: u32) -> i32 {
    if v < (1 << (k - 1)) {
        v - (1 << k) + 1
    } else {
        v
    }
}

/// How much each AC coefficient (zigzag order) adds to the three quarter
/// sums: across (the v = 0 row), down (the u = 0 column) and both. Zero for
/// the coefficients a half-block mean doesn't depend on.
struct Want {
    a: [f32; 64],
    d: [f32; 64],
    b: [f32; 64],
}

#[inline(always)]
fn extend_any(v: i32, s: u32) -> i32 {
    // Branch-free JPEG EXTEND; s = 0 gives 0.
    let half = (1i32 << s) >> 1;
    v - ((v < half) as i32) * ((1 << s) - 1)
}

/// Decode one block: DC into `pred`; with Q, the weighted AC sums into `acc`.
/// Without Q the AC codes are only walked over, never valued.
#[inline(always)]
fn block<const Q: bool>(
    bits: &mut Bits,
    dc: &Huff,
    ac: &Huff,
    pred: &mut i32,
    want: &Want,
    acc: &mut [f32; 3],
) -> Option<()> {
    bits.refill();
    let e = dc.dc[bits.peek(LOOK_DC) as usize];
    let s = if e != 0 {
        bits.skip((e >> 8) as u32);
        (e & 0xFF) as u32
    } else {
        bits.slow(dc)? as u32
    };
    if s > 16 {
        return None;
    }
    bits.refill();
    *pred += bits.take(s);
    let mut k: u32 = 1;
    while k < 64 {
        bits.refill();
        let e = ac.ac[bits.peek(LOOK_AC) as usize];
        let adv = (e >> 8) & 0xFF;
        if adv != 0 {
            let total = e & 0xFF;
            if Q {
                let s = (e >> 16) & 15;
                let at = ((k + adv - 1) & 63) as usize;
                let v = extend_any((bits.peek(total) & ((1u32 << s) - 1)) as i32, s) as f32;
                acc[0] += v * want.a[at];
                acc[1] += v * want.d[at];
                acc[2] += v * want.b[at];
            }
            bits.skip(total);
            k += adv;
            continue;
        }
        let sym = if e != 0 {
            bits.skip((e >> 20) & 15);
            (e >> 24) as u8
        } else {
            bits.slow(ac)?
        };
        let (r, s) = ((sym >> 4) as u32, (sym & 15) as u32);
        if s == 0 {
            if r == 15 {
                k += 16;
                continue;
            }
            break;
        }
        bits.refill();
        if Q {
            let at = ((k + r) & 63) as usize;
            let v = bits.take(s) as f32;
            acc[0] += v * want.a[at];
            acc[1] += v * want.d[at];
            acc[2] += v * want.b[at];
        } else {
            bits.skip(s);
        }
        k += r + 1;
    }
    Some(())
}

struct Comp {
    id: u8,
    h: usize,
    v: usize,
    tq: usize,
}

fn be16(d: &[u8], at: usize) -> Option<usize> {
    Some(((*d.get(at)? as usize) << 8) | *d.get(at + 1)? as usize)
}

/// Means of the luma plane: `per` 1 = one per 8x8 block, 2 = one per 4x4 quarter.
pub fn luma_means(d: &[u8], per: usize) -> Option<Blocks> {
    if d.len() < 4 || d[0] != 0xFF || d[1] != 0xD8 || !(per == 1 || per == 2) {
        return None;
    }
    let mut dc: [Option<Huff>; 4] = [None, None, None, None];
    let mut ac: [Option<Huff>; 4] = [None, None, None, None];
    let mut qt = [[1i32; 64]; 4];
    let mut comps: Vec<Comp> = Vec::new();
    let (mut width, mut height) = (0usize, 0usize);
    let mut interval = 0usize;
    let mut pos = 2;
    loop {
        while *d.get(pos)? != 0xFF {
            pos += 1;
        }
        while *d.get(pos)? == 0xFF {
            pos += 1;
        }
        let m = d[pos];
        pos += 1;
        if m == 0xD8 || (0xD0..=0xD7).contains(&m) || m == 0x01 {
            continue;
        }
        if m == 0xD9 {
            return None;
        }
        let len = be16(d, pos)?;
        let seg = d.get(pos + 2..pos + len)?;
        match m {
            0xC0 | 0xC1 => {
                if *seg.first()? != 8 {
                    return None;
                }
                height = be16(seg, 1)?;
                width = be16(seg, 3)?;
                let n = *seg.get(5)? as usize;
                for i in 0..n {
                    let c = seg.get(6 + 3 * i..9 + 3 * i)?;
                    let (h, v) = ((c[1] >> 4) as usize, (c[1] & 15) as usize);
                    if h == 0 || v == 0 || h > 4 || v > 4 || c[2] > 3 {
                        return None;
                    }
                    comps.push(Comp {
                        id: c[0],
                        h,
                        v,
                        tq: c[2] as usize,
                    });
                }
                if width == 0 || height == 0 || comps.is_empty() {
                    return None;
                }
            }
            0xC2..=0xC3 | 0xC5..=0xC7 | 0xC9..=0xCB | 0xCD..=0xCF => return None,
            0xC4 => {
                let mut i = 0;
                while i < seg.len() {
                    let tc = seg[i] >> 4;
                    let th = (seg[i] & 15) as usize;
                    let counts: [u8; 16] = seg.get(i + 1..i + 17)?.try_into().ok()?;
                    let total: usize = counts.iter().map(|&c| c as usize).sum();
                    let vals = seg.get(i + 17..i + 17 + total)?;
                    if th > 3 {
                        return None;
                    }
                    let h = Huff::new(&counts, vals)?;
                    if tc == 0 {
                        dc[th] = Some(h);
                    } else {
                        ac[th] = Some(h);
                    }
                    i += 17 + total;
                }
            }
            0xDB => {
                let mut i = 0;
                while i < seg.len() {
                    let pq = seg[i] >> 4;
                    let tq = (seg[i] & 15) as usize;
                    if tq > 3 {
                        return None;
                    }
                    let step = if pq == 0 { 1 } else { 2 };
                    let raw = seg.get(i + 1..i + 1 + 64 * step)?;
                    for z in 0..64 {
                        qt[tq][z] = if step == 1 {
                            raw[z] as i32
                        } else {
                            ((raw[2 * z] as i32) << 8) | raw[2 * z + 1] as i32
                        };
                    }
                    i += 1 + 64 * step;
                }
            }
            0xDD => interval = be16(seg, 0)?,
            0xDA => {
                if comps.is_empty() {
                    return None;
                }
                let ns = *seg.first()? as usize;
                let mut scan = Vec::with_capacity(ns);
                for i in 0..ns {
                    let c = seg.get(1 + 2 * i..3 + 2 * i)?;
                    let ci = comps.iter().position(|k| k.id == c[0])?;
                    let (td, ta) = ((c[1] >> 4) as usize, (c[1] & 15) as usize);
                    if td > 3 || ta > 3 {
                        return None;
                    }
                    scan.push((ci, dc[td].as_ref()?, ac[ta].as_ref()?));
                }
                // Baseline: Ss 0, Se 63, no approximation.
                let tail = seg.get(1 + 2 * ns..4 + 2 * ns)?;
                if tail != [0, 63, 0] || !scan.iter().any(|s| s.0 == 0) {
                    return None;
                }
                let data = d.get(pos + len..)?;
                return decode(data, &comps, &scan, &qt, width, height, interval, per);
            }
            _ => {}
        }
        pos += len;
    }
}

// The quarter-block weights: c[u] = C(u) * average of cos((2x+1)u*pi/16) over x in 0..4.
fn quarter_weights() -> [f32; 8] {
    let mut c = [0f32; 8];
    for (u, cu) in c.iter_mut().enumerate() {
        let cn = if u == 0 {
            std::f64::consts::FRAC_1_SQRT_2
        } else {
            1.0
        };
        let avg: f64 = (0..4)
            .map(|x| ((2 * x + 1) as f64 * u as f64 * std::f64::consts::PI / 16.0).cos())
            .sum::<f64>()
            / 4.0;
        *cu = (cn * avg) as f32;
    }
    c
}

#[allow(clippy::too_many_arguments)]
fn decode(
    data: &[u8],
    comps: &[Comp],
    scan: &[(usize, &Huff, &Huff)],
    qt: &[[i32; 64]; 4],
    width: usize,
    height: usize,
    interval: usize,
    per: usize,
) -> Option<Blocks> {
    let hmax = comps.iter().map(|c| c.h).max()?;
    let vmax = comps.iter().map(|c| c.v).max()?;
    let y = &comps[0];
    let yw = (width * y.h).div_ceil(hmax);
    let yh = (height * y.v).div_ceil(vmax);
    let q = &qt[y.tq];

    // Quarter means: TL = dc + a + d + b, TR = dc - a + d - b, BL = dc + a - d - b,
    // BR = dc - a - d + b, where a sums the v = 0 row, d the u = 0 column and b
    // the rest, each coefficient weighted by c[u] c[v] q / 4 (see quarter_weights).
    let cw = quarter_weights();
    let mut want = Want {
        a: [0.0; 64],
        d: [0.0; 64],
        b: [0.0; 64],
    };
    for (z, &nat) in ZIGZAG.iter().enumerate().skip(1) {
        let (u, v) = ((nat % 8) as usize, (nat / 8) as usize);
        if FREQ.contains(&u) && FREQ.contains(&v) {
            let w = cw[u] * cw[v] * q[z] as f32 / 4.0;
            let lane = if v == 0 {
                &mut want.a
            } else if u == 0 {
                &mut want.d
            } else {
                &mut want.b
            };
            lane[z] = w;
        }
    }
    let interleaved = scan.len() > 1;
    let (mcux, mcuy, gw, gh) = if interleaved {
        let mx = width.div_ceil(8 * hmax);
        let my = height.div_ceil(8 * vmax);
        (mx, my, mx * y.h, my * y.v)
    } else {
        let bw = yw.div_ceil(8);
        let bh = yh.div_ceil(8);
        (bw, bh, bw, bh)
    };
    let (cols, rows) = (gw * per, gh * per);
    let mut means = vec![128f32; cols * rows];
    let mut bits = Bits {
        d: data,
        pos: 0,
        buf: 0,
        n: 0,
        marker: false,
    };
    let mut preds = vec![0i32; scan.len()];
    let dcq = q[0] as f32 / 8.0;
    let mut put = |bx: usize, by: usize, pred: i32, acc: &[f32; 3]| {
        let m = pred as f32 * dcq + 128.0;
        if per == 1 {
            means[by * cols + bx] = m;
            return;
        }
        let [a, d, b] = *acc;
        let (x0, y0) = (bx * 2, by * 2);
        means[y0 * cols + x0] = m + a + d + b;
        means[y0 * cols + x0 + 1] = m - a + d - b;
        means[(y0 + 1) * cols + x0] = m + a - d - b;
        means[(y0 + 1) * cols + x0 + 1] = m - a - d + b;
    };
    let total = mcux * mcuy;
    let mut left = interval;
    for m in 0..total {
        if interval > 0 {
            if left == 0 {
                bits.restart();
                preds.iter_mut().for_each(|p| *p = 0);
                left = interval;
            }
            left -= 1;
        }
        let (mx, my) = (m % mcux, m / mcux);
        for (si, &(ci, dch, ach)) in scan.iter().enumerate() {
            let c = &comps[ci];
            let (bh, bv) = if interleaved { (c.h, c.v) } else { (1, 1) };
            for by in 0..bv {
                for bx in 0..bh {
                    let mut acc = [0f32; 3];
                    if ci == 0 {
                        if per == 2 {
                            block::<true>(&mut bits, dch, ach, &mut preds[si], &want, &mut acc)?;
                        } else {
                            block::<false>(&mut bits, dch, ach, &mut preds[si], &want, &mut acc)?;
                        }
                        let (gx, gy) = if interleaved {
                            (mx * c.h + bx, my * c.v + by)
                        } else {
                            (mx, my)
                        };
                        put(gx, gy, preds[si], &acc);
                    } else {
                        block::<false>(&mut bits, dch, ach, &mut preds[si], &want, &mut acc)?;
                    }
                }
            }
        }
    }
    Some(Blocks {
        cols,
        rows,
        unit: 8 / per,
        width: yw,
        height: yh,
        means,
    })
}

/// The picture's width and height from its SOF header.
pub fn size(d: &[u8]) -> Option<(usize, usize)> {
    if d.len() < 4 || d[0] != 0xFF || d[1] != 0xD8 {
        return None;
    }
    let mut pos = 2;
    loop {
        while *d.get(pos)? != 0xFF {
            pos += 1;
        }
        while *d.get(pos)? == 0xFF {
            pos += 1;
        }
        let m = d[pos];
        pos += 1;
        if m == 0xD8 || (0xD0..=0xD7).contains(&m) || m == 0x01 {
            continue;
        }
        if m == 0xD9 || m == 0xDA {
            return None;
        }
        let len = be16(d, pos)?;
        if matches!(m, 0xC0..=0xC3 | 0xC5..=0xC7 | 0xC9..=0xCB | 0xCD..=0xCF) {
            return Some((be16(d, pos + 5)?, be16(d, pos + 3)?));
        }
        pos += len;
    }
}
