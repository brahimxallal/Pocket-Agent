//! Finding the mouse pointer in the HDMI picture.
//!
//! The target PC draws its own pointer, so a frame taken before a move and one
//! taken after it differ where the pointer arrived. That is enough to tell
//! three things apart before a click: the pointer is on the target, it went
//! somewhere else (the scale is off), or it can't be seen at all.

use crate::pixels::{Area, Pixels};

/// Where the pointer turned out to be.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Pointer {
    OnTarget,
    /// Something the size of a pointer appeared here instead.
    Elsewhere { x: i32, y: i32 },
    /// Nothing moved that looks like a pointer.
    Unseen,
}

/// A brightness change this big is not JPEG noise.
const STEP: i32 = 34;

/// Compare the frame before a move with one after it. `from` is where the
/// pointer was, so its leaving isn't taken for an arrival.
pub fn find(before: &Pixels, after: &Pixels, to: (i32, i32), from: Option<(i32, i32)>) -> Pointer {
    if before.w != after.w || before.h != after.h {
        return Pointer::Unseen;
    }
    // Sizes that hold at any capture resolution: a normal pointer is about 12x19 on 1080p, up to twice that.
    let k = (after.h as f32 / 1080.0).max(0.35);
    let px = |v: f32| (v * k).ceil() as i32;
    let near = Area::new(to.0 - px(10.0), to.1 - px(12.0), to.0 + px(26.0), to.1 + px(34.0)).clipped(after.w, after.h);
    let left = from.map(|(x, y)| Area::new(x - px(14.0), y - px(16.0), x + px(34.0), y + px(44.0)));
    let moved = |x: usize, y: usize| (before.luma(x, y) as i32 - after.luma(x, y) as i32).abs() > STEP;
    let count = |a: Area| {
        (a.y0..a.y1).map(|y| (a.x0..a.x1).filter(|&x| moved(x as usize, y as usize)).count()).sum::<usize>()
    };
    // An arrow covers about 100 pixels at 1080p; a text beam about 40.
    let enough = ((26.0 * k * k) as usize).max(5);
    let inside = count(near);
    let overlap = left.is_some_and(|l| l.x0 < near.x1 && near.x0 < l.x1 && l.y0 < near.y1 && near.y0 < l.y1);
    if inside >= enough {
        // When the old place touches the new one, its leaving could be all there is to see.
        let own = left.filter(|_| overlap).map_or(0, |l| {
            let c = Area::new(near.x0.max(l.x0), near.y0.max(l.y0), near.x1.min(l.x1), near.y1.min(l.y1));
            count(c)
        });
        if !overlap || inside - own >= enough / 2 || own >= enough {
            return Pointer::OnTarget;
        }
    }
    // Look for one small blob anywhere else.
    let cell = px(8.0).max(3) as usize;
    let (cols, rows) = (after.w.div_ceil(cell), after.h.div_ceil(cell));
    let mut grid = vec![0u32; cols * rows];
    for y in 0..after.h {
        for x in 0..after.w {
            if moved(x, y) {
                let (xi, yi) = (x as i32, y as i32);
                if !near.holds(xi, yi) && !left.is_some_and(|l| l.holds(xi, yi)) {
                    grid[(y / cell) * cols + x / cell] += 1;
                }
            }
        }
    }
    let mut seen = vec![false; grid.len()];
    let mut found: Vec<(Area, u32)> = Vec::new();
    for s in 0..grid.len() {
        if seen[s] || grid[s] == 0 {
            continue;
        }
        let (mut stack, mut n) = (vec![s], 0u32);
        seen[s] = true;
        let mut b = Area::new(i32::MAX, i32::MAX, 0, 0);
        while let Some(i) = stack.pop() {
            let (cx, cy) = ((i % cols) as i32, (i / cols) as i32);
            b = Area::new(b.x0.min(cx), b.y0.min(cy), b.x1.max(cx + 1), b.y1.max(cy + 1));
            n += grid[i];
            for ny in (cy - 1).max(0)..=(cy + 1).min(rows as i32 - 1) {
                for nx in (cx - 1).max(0)..=(cx + 1).min(cols as i32 - 1) {
                    let j = ny as usize * cols + nx as usize;
                    if !seen[j] && grid[j] > 0 {
                        seen[j] = true;
                        stack.push(j);
                    }
                }
            }
        }
        found.push((b, n));
    }
    let c = cell as i32;
    let small: Vec<&(Area, u32)> =
        found.iter().filter(|(b, n)| *n as usize >= enough && b.w() * c <= px(56.0) && b.h() * c <= px(72.0)).collect();
    // One pointer-sized change (it arrived), or two (it left one place and arrived at another), and nothing
    // else worth noting. The arrival is where something is drawn now that was plainer before; a clock
    // swaps one digit for another and doesn't pass for that.
    if (1..=2).contains(&small.len()) && found.iter().filter(|(_, n)| *n as usize >= enough).count() == small.len() {
        let area = |b: &Area| Area::new(b.x0 * c, b.y0 * c, b.x1 * c, b.y1 * c).clipped(after.w, after.h);
        let more = |a: Area| busy(after, a) - busy(before, a) * 1.3 - 60.0;
        let arrived = small.iter().map(|(b, _)| area(b)).max_by(|p, q| more(*p).total_cmp(&more(*q))).filter(|a| more(*a) > 0.0);
        if let Some(a) = arrived {
            // The pointer's tip is its top left corner: take the exact first changed pixel.
            let (mut x0, mut y0) = (a.x1, a.y1);
            for y in a.y0..a.y1 {
                for x in a.x0..a.x1 {
                    if moved(x as usize, y as usize) {
                        x0 = x0.min(x);
                        y0 = y0.min(y);
                    }
                }
            }
            return Pointer::Elsewhere { x: x0, y: y0 };
        }
    }
    Pointer::Unseen
}

/// How uneven the brightness is inside `a` (its variance).
fn busy(px: &Pixels, a: Area) -> f32 {
    let (mut n, mut sum, mut sq) = (0f32, 0f32, 0f32);
    for y in a.y0..a.y1 {
        for x in a.x0..a.x1 {
            let v = px.luma(x as usize, y as usize) as f32;
            (n, sum, sq) = (n + 1.0, sum + v, sq + v * v);
        }
    }
    if n < 1.0 {
        return 0.0;
    }
    sq / n - (sum / n) * (sum / n)
}
