//! 128x64 one-bit framebuffer in SH1106 page order, with text in the 5x7 font at any whole scale.
//! Scale 1 is the 5x7 font, scale 2 the big one used for state words, scale 3 the ask code.

use crate::font;

pub const W: i32 = 128;
pub const H: i32 = 64;
pub const PAGES: usize = (H / 8) as usize;
pub const BYTES: usize = PAGES * W as usize;

/// Longest line `wrap` makes (21 characters at scale 1 fill the 128-pixel width).
pub const COLS_MAX: usize = 21;

#[derive(Clone)]
pub struct Fb {
    pub px: [u8; BYTES],
}

impl Default for Fb {
    fn default() -> Self {
        Self { px: [0; BYTES] }
    }
}

impl Fb {
    pub fn clear(&mut self) {
        self.px.fill(0);
    }

    pub fn pixel(&mut self, x: i32, y: i32, on: bool) {
        if !(0..W).contains(&x) || !(0..H).contains(&y) {
            return;
        }
        let b = &mut self.px[(y >> 3) as usize * W as usize + x as usize];
        if on {
            *b |= 1 << (y & 7);
        } else {
            *b &= !(1 << (y & 7));
        }
    }

    pub fn fill(&mut self, x: i32, y: i32, w: i32, h: i32, on: bool) {
        // Clip first, so a huge rectangle costs no more than the screen.
        let (x0, y0) = (x.max(0), y.max(0));
        let (x1, y1) = ((x + w).min(W), (y + h).min(H));
        for j in y0..y1 {
            for i in x0..x1 {
                self.pixel(i, j, on);
            }
        }
    }

    pub fn frame(&mut self, x: i32, y: i32, w: i32, h: i32) {
        self.fill(x, y, w, 1, true);
        self.fill(x, y + h - 1, w, 1, true);
        self.fill(x, y, 1, h, true);
        self.fill(x + w - 1, y, 1, h, true);
    }

    pub fn round_fill(&mut self, x: i32, y: i32, w: i32, h: i32, r: i32) {
        self.fill(x, y, w, h, true);
        let mut r = r;
        if r * 2 > w {
            r = w / 2;
        }
        if r * 2 > h {
            r = h / 2;
        }
        for j in 0..r {
            for i in 0..r {
                let (dx, dy) = (r - i, r - j); // outside the quarter circle: clear the corner pixel
                if dx * dx + dy * dy <= r * r + r {
                    continue;
                }
                self.pixel(x + i, y + j, false);
                self.pixel(x + w - 1 - i, y + j, false);
                self.pixel(x + i, y + h - 1 - j, false);
                self.pixel(x + w - 1 - i, y + h - 1 - j, false);
            }
        }
    }

    fn glyph(&mut self, x: i32, y: i32, c: u8, scale: i32) {
        let c = if (font::FIRST..=font::LAST).contains(&c) { c } else { b'?' };
        let g = &font::GLYPHS[(c - font::FIRST) as usize];
        for (col, bits) in g.iter().enumerate() {
            for row in 0..font::H {
                if bits >> row & 1 != 0 {
                    self.fill(x + col as i32 * scale, y + row * scale, scale, scale, true);
                }
            }
        }
    }

    /// Draw text with its top-left at (x, y). Returns the width drawn.
    pub fn text(&mut self, x: i32, y: i32, s: &str, scale: i32) -> i32 {
        let mut cx = x;
        for &c in s.as_bytes() {
            self.glyph(cx, y, c, scale);
            cx += (font::W + 1) * scale;
        }
        cx - x
    }

    pub fn text_center(&mut self, y: i32, s: &str, scale: i32) {
        self.text((W - text_width(s, scale)) / 2, y, s, scale);
    }

    pub fn text_right(&mut self, y: i32, s: &str, scale: i32) {
        self.text(W - text_width(s, scale), y, s, scale);
    }
}

pub fn text_width(s: &str, scale: i32) -> i32 {
    let n = s.len() as i32;
    if n == 0 {
        0
    } else {
        n * (font::W + 1) * scale - scale
    }
}

/// One wrapped line, at most `COLS_MAX` bytes of plain ASCII.
#[derive(Clone, Copy, Default)]
pub struct Line {
    buf: [u8; COLS_MAX + 1],
    len: u8,
}

impl Line {
    fn set(&mut self, s: &[u8]) {
        let n = s.len().min(COLS_MAX);
        self.buf[..n].copy_from_slice(&s[..n]);
        self.len = n as u8;
    }

    pub fn as_str(&self) -> &str {
        // Only ever filled from text that `proto::clean` reduced to ASCII, but stay safe anyway.
        core::str::from_utf8(&self.buf[..self.len as usize]).unwrap_or("?")
    }
}

/// Split `s` into at most `out.len()` lines of at most `cols` characters, breaking at spaces
/// where it can. If the text doesn't fit, the last line ends in "..". Returns the lines written.
pub fn wrap(s: &str, cols: usize, out: &mut [Line]) -> usize {
    let cols = cols.min(COLS_MAX);
    let s = s.as_bytes();
    let mut p = 0;
    let mut n = 0;
    while p < s.len() && s[p] == b' ' {
        p += 1;
    }
    while p < s.len() && n < out.len() {
        let rest = &s[p..];
        let len = rest.len();
        let mut take = len.min(cols);
        if len > cols {
            let mut cut = cols;
            while cut > 0 && rest[cut] != b' ' {
                cut -= 1;
            }
            if cut > cols / 2 {
                take = cut; // break at a space unless it wastes half the line
            }
        }
        out[n].set(&rest[..take]);
        p += take;
        while p < s.len() && s[p] == b' ' {
            p += 1;
        }
        n += 1;
    }
    if p < s.len() && n > 0 {
        // more text than room: mark the cut
        let last = &mut out[n - 1];
        let l = (last.len as usize).min(cols.saturating_sub(2));
        last.buf[l] = b'.';
        last.buf[l + 1] = b'.';
        last.len = (l + 2) as u8;
    }
    n
}
