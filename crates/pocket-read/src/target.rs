//! What is under a click: the control's shape, and the text on it.
//!
//! The control is found by its own colour. Starting where the click lands,
//! every touching pixel of about the same colour belongs to it: a filled button
//! gives the whole button, an outlined one stops at its outline, and a plain
//! page gives a region so big it can't be a button. Then the text inside that
//! shape, on the row that was aimed at, is what the control says.

use crate::ocr::{Line, Ocr};
use crate::pixels::{Area, Pixels};
use crate::ReadError;

/// What stands where a click would land.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Target {
    /// The text on the control. Empty: nothing there could be read (an icon,
    /// a picture, Arabic).
    pub text: String,
    /// In a longer run of text, the word at the point itself: a link in a sentence.
    pub word: String,
    /// The control's box, when it has a shape of its own.
    pub control: Option<Area>,
    /// Text around it, read only when the control's own words need it ("OK").
    pub around: String,
    /// The text starts at the left of a much wider box: an input field or a list row.
    pub row: bool,
    /// Something is drawn there: words, an icon, a picture. False: an empty box or bare background.
    pub ink: bool,
    /// Where those words stand.
    pub area: Option<Area>,
}

#[derive(Clone, Debug)]
pub struct TargetOptions {
    /// Half the width and height that is searched for the control, as a part of the
    /// screen. Wide on purpose: a "Pay" button can run across the whole page.
    pub reach: (f32, f32),
    /// How far to each side, and up and down, a row of text is read for a click on the bare page.
    pub near: (f32, f32),
    /// A click on a bare spot belongs to the words this far to its left or right on the same row:
    /// a menu line is clickable from edge to edge.
    pub beside: (f32, f32),
    /// Farther to the left still counts when nothing else stands on the row: the empty part of a list row.
    pub far_left: f32,
    /// Half the width and height of what counts as the text around a control.
    pub around: (f32, f32),
    /// Text is enlarged until the screen is about this many pixels high.
    pub read_height: f32,
    /// How far a colour may be from the control's own (0-255), JPEG noise included.
    pub colour: i32,
}

impl Default for TargetOptions {
    fn default() -> Self {
        TargetOptions { reach: (1.0, 0.13), near: (0.3, 0.032), beside: (0.16, 0.08), far_left: 0.5, around: (0.26, 0.3), read_height: 1600.0, colour: 22 }
    }
}

/// How much to enlarge a frame of this height before reading it.
pub fn read_scale(o: &TargetOptions, h: usize) -> f32 {
    (o.read_height / h.max(1) as f32).clamp(1.0, 3.0)
}

fn near(a: [u8; 3], b: [i32; 3], t: i32) -> bool {
    (a[0] as i32 - b[0]).abs() <= t && (a[1] as i32 - b[1]).abs() <= t && (a[2] as i32 - b[2]).abs() <= t
}

/// The two most common colours in a small window around the click. One of them
/// is the control's own; the other can be its lettering, when the click lands
/// on a letter.
fn own_colours(px: &Pixels, x: i32, y: i32, reach: (i32, i32)) -> Vec<[i32; 3]> {
    let a = Area::new(x - reach.0, y - reach.1, x + reach.0 + 1, y + reach.1 + 1).clipped(px.w, px.h);
    let mut bins: std::collections::HashMap<[u8; 3], (u32, [u32; 3])> = std::collections::HashMap::new();
    for yy in a.y0 as usize..a.y1 as usize {
        for xx in a.x0 as usize..a.x1 as usize {
            let c = px.at(xx, yy);
            let e = bins.entry([c[0] >> 4, c[1] >> 4, c[2] >> 4]).or_default();
            e.0 += 1;
            (0..3).for_each(|i| e.1[i] += c[i] as u32);
        }
    }
    let mut all: Vec<_> = bins.into_iter().collect();
    all.sort_by_key(|(k, (n, _))| std::cmp::Reverse((*n, *k)));
    let mean = |v: &(u32, [u32; 3])| [0, 1, 2].map(|i| (v.1[i] / v.0.max(1)) as i32);
    let mut out: Vec<[i32; 3]> = Vec::new();
    for (_, v) in &all {
        let c = mean(v);
        if out.iter().all(|o| (0..3).any(|i| (o[i] - c[i]).abs() > 40)) {
            out.push(c);
        }
        if out.len() == 2 {
            break;
        }
    }
    out
}

/// The shape around (x, y) inside `within`: its box, and whether it reached the
/// edge of `within` (then it is the page, not a control).
pub fn shape(px: &Pixels, x: i32, y: i32, within: Area, colour: i32) -> Option<(Area, bool)> {
    let a = within.clipped(px.w, px.h);
    if a.w() == 0 || a.h() == 0 || !a.holds(x, y) {
        return None;
    }
    let k = px.h as f32 / 720.0;
    let reach = ((9.0 * k).ceil() as i32, (5.0 * k).ceil() as i32);
    let found: Vec<Shape> =
        own_colours(px, x, y, reach).into_iter().filter_map(|own| flood(px, (x, y), reach, a, own, colour)).collect();
    let big = |s: &Shape| s.area.w() as i64 * s.area.h() as i64;
    let button = |s: &Shape| s.area.h() as f32 >= 11.0 * k && s.area.w() as f32 >= 11.0 * k;
    // The smallest closed surface the click sits on is the control. Lettering is no surface: it
    // fills little of its box. With no surface at all, the biggest closed shape is the best guess,
    // and an open one (the page) comes last.
    let solid = |s: &Shape| s.pixels as f32 >= big(s) as f32 * 0.55 && s.area.holds(x, y);
    let closed = || found.iter().filter(|s| !s.open && button(s));
    closed()
        .filter(|s| solid(s))
        .min_by_key(|s| big(s))
        .or_else(|| closed().max_by_key(|s| big(s)))
        .or_else(|| found.iter().max_by_key(|s| big(s)))
        .map(|s| (s.area, s.open))
}

/// A region of one colour.
struct Shape {
    area: Area,
    /// It ran into the edge of the searched part above or below, so it is the page.
    open: bool,
    pixels: usize,
}

/// Every touching pixel of colour `own`, starting from those close to the point.
fn flood(px: &Pixels, at: (i32, i32), reach: (i32, i32), a: Area, own: [i32; 3], colour: i32) -> Option<Shape> {
    let w = a.w() as usize;
    let mut seen = vec![false; w * a.h() as usize];
    let mut stack: Vec<(i32, i32)> = Vec::new();
    let mut visit = |x: i32, y: i32, stack: &mut Vec<(i32, i32)>| {
        if !a.holds(x, y) {
            return;
        }
        let i = (y - a.y0) as usize * w + (x - a.x0) as usize;
        // Two pixels wide at least, so nothing leaks through the soft corner of an outline.
        let ok = |x: i32, y: i32| !a.holds(x, y) || near(px.at(x as usize, y as usize), own, colour);
        if !seen[i] && ok(x, y) && ok(x + 1, y) && ok(x, y + 1) && ok(x + 1, y + 1) {
            seen[i] = true;
            stack.push((x, y));
        }
    };
    for y in at.1 - reach.1..=at.1 + reach.1 {
        for x in at.0 - reach.0..=at.0 + reach.0 {
            visit(x, y, &mut stack);
        }
    }
    let (mut b, mut pixels): (Option<Area>, usize) = (None, 0);
    while let Some((x, y)) = stack.pop() {
        pixels += 1;
        let o = b.unwrap_or(Area::new(x, y, x + 1, y + 1));
        b = Some(Area::new(o.x0.min(x), o.y0.min(y), o.x1.max(x + 1), o.y1.max(y + 1)));
        for (nx, ny) in [(x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)] {
            visit(nx, ny, &mut stack);
        }
    }
    // A strip may run from side to side; only its top and bottom tell a control from the page. At the very
    // top or bottom of the screen (a title bar, a taskbar) the screen's edge closes it.
    b.map(|b| Area::new(b.x0, b.y0, b.x1 + 1, b.y1 + 1).clipped(px.w, px.h)).map(|b| {
        let open = (b.y0 <= a.y0 && a.y0 > 0) || (b.y1 >= a.y1 && a.y1 < px.h as i32) || b.h() * 5 >= px.h as i32 * 2;
        Shape { area: b, open, pixels }
    })
}

/// As `flood`, for a surface that shades from one colour into another: each pixel
/// may differ a little from its neighbour. Used when the plain way finds no words.
fn shaded(px: &Pixels, at: (i32, i32), a: Area) -> Option<Shape> {
    let a = a.clipped(px.w, px.h);
    if !a.holds(at.0, at.1) {
        return None;
    }
    let w = a.w() as usize;
    let mut seen = vec![false; w * a.h() as usize];
    let mut stack = vec![at];
    seen[(at.1 - a.y0) as usize * w + (at.0 - a.x0) as usize] = true;
    let (mut b, mut pixels) = (Area::new(at.0, at.1, at.0 + 1, at.1 + 1), 0);
    while let Some((x, y)) = stack.pop() {
        pixels += 1;
        b = Area::new(b.x0.min(x), b.y0.min(y), b.x1.max(x + 1), b.y1.max(y + 1));
        let here = px.at(x as usize, y as usize).map(i32::from);
        for (nx, ny) in [(x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)] {
            if a.holds(nx, ny) {
                let i = (ny - a.y0) as usize * w + (nx - a.x0) as usize;
                if !seen[i] && near(px.at(nx as usize, ny as usize), here, 9) {
                    seen[i] = true;
                    stack.push((nx, ny));
                }
            }
        }
    }
    let open = (b.y0 <= a.y0 && a.y0 > 0) || (b.y1 >= a.y1 && a.y1 < px.h as i32) || b.h() * 5 >= px.h as i32 * 2;
    Some(Shape { area: b, open, pixels })
}

/// True when something is drawn on `a`, against its most common colour.
fn has_ink(px: &Pixels, a: Area) -> bool {
    let a = a.clipped(px.w, px.h);
    let mut hist = [0u32; 32];
    let each = |f: &mut dyn FnMut(u8)| {
        for y in a.y0 as usize..a.y1 as usize {
            for x in a.x0 as usize..a.x1 as usize {
                f(px.luma(x, y));
            }
        }
    };
    each(&mut |v| hist[v as usize >> 3] += 1);
    let own = hist.iter().enumerate().max_by_key(|(_, n)| **n).map_or(0, |(i, _)| i as i32 * 8 + 4);
    let (w, h) = (a.w() as usize, a.h() as usize);
    let on = |x: usize, y: usize| (px.luma(a.x0 as usize + x, a.y0 as usize + y) as i32 - own).abs() > 36;
    // A line right across is a border or a divider passing by, not something drawn here.
    let rows: Vec<bool> = (0..h).map(|y| (0..w).filter(|&x| on(x, y)).count() * 10 >= w * 9).collect();
    let cols: Vec<bool> = (0..w).map(|x| (0..h).filter(|&y| on(x, y)).count() * 10 >= h * 9).collect();
    let n = (0..h).map(|y| (0..w).filter(|&x| !rows[y] && !cols[x] && on(x, y)).count()).sum::<usize>();
    let k = px.h as f32 / 720.0;
    n as f32 >= (12.0 * k * k).max(5.0)
}

/// The lines on the row at height `y`, left to right.
fn row_at(lines: &[Line], y: i32) -> Vec<&Line> {
    let mut on: Vec<&Line> = lines
        .iter()
        .filter(|l| {
            let pad = l.area.h() * 3 / 10;
            l.area.y0 - pad <= y && y < l.area.y1 + pad
        })
        .collect();
    on.sort_by_key(|l| l.area.x0);
    on
}

/// The widest gap between words standing next to each other on a row.
fn spread(row: &[&Line]) -> i32 {
    row.windows(2).map(|p| p[1].area.x0 - p[0].area.x1).max().unwrap_or(0)
}

/// The word of a line at x, going by the share of the line's width each letter takes.
fn word_at(l: &Line, x: i32) -> String {
    let chars: Vec<char> = l.text.chars().collect();
    let i = ((x - l.area.x0).max(0) as usize * chars.len() / l.area.w().max(1) as usize).min(chars.len().saturating_sub(1));
    // Letters differ in width, so look one to each side for the word when i is a gap.
    let i = [i, i.saturating_sub(1), (i + 1).min(chars.len() - 1)].into_iter().find(|&j| chars[j].is_alphanumeric()).unwrap_or(i);
    let start = (0..i).rev().find(|&j| chars[j].is_whitespace()).map_or(0, |j| j + 1);
    let end = (i..chars.len()).find(|&j| chars[j].is_whitespace()).unwrap_or(chars.len());
    chars[start..end.max(start)].iter().collect()
}

/// How far x is from a line, sideways.
fn gap(l: &Line, x: i32) -> i32 {
    (l.area.x0 - x).max(x - l.area.x1).max(0)
}

fn closest<'a>(row: &[&'a Line], x: i32) -> Option<&'a Line> {
    row.iter().copied().min_by_key(|l| (gap(l, x), (l.area.centre().0 - x).abs()))
}

/// The box around some lines.
fn around(lines: &[&Line]) -> Option<Area> {
    lines.iter().map(|l| l.area).reduce(|a, b| Area::new(a.x0.min(b.x0), a.y0.min(b.y0), a.x1.max(b.x1), a.y1.max(b.y1)))
}

fn join(lines: &[&Line]) -> String {
    lines.iter().map(|l| l.text.as_str()).collect::<Vec<_>>().join(" ")
}

/// True when at most one letter was added, dropped or misread.
fn one_off(a: &str, b: &str) -> bool {
    let (a, b): (Vec<char>, Vec<char>) = (a.chars().collect(), b.chars().collect());
    let head = a.iter().zip(&b).take_while(|(x, y)| x == y).count();
    let tail = a[head..].iter().rev().zip(b[head..].iter().rev()).take_while(|(x, y)| x == y).count();
    a.len().max(b.len()) - head - tail <= 1
}

/// True when what stood under a click on `a` still stands there on `b`. With
/// `pointer`, the mouse pointer has arrived at that spot on `b`: what it covers is
/// left out on both sides, and a button may have lit up.
pub fn same(ocr: &Ocr, a: &Pixels, b: &Pixels, t: &Target, at: (i32, i32), pointer: Option<(i32, i32)>, o: &TargetOptions) -> Result<bool, ReadError> {
    if (a.w, a.h) != (b.w, b.h) {
        return Ok(false);
    }
    let k = a.h as f32 / 720.0;
    let px = |v: f32| (v * k).ceil() as i32;
    // The whole control and its words. A wide strip or a page: the words, or what is drawn close by.
    let spot = Area::new(at.0, at.1, at.0, at.1).grown(px(18.0), px(14.0));
    let control = t.control.filter(|c| (c.w() as f32) < a.w as f32 * 0.6 && (c.h() as f32) < a.h as f32 * 0.25);
    let zone = match (control, t.area) {
        (Some(c), Some(w)) => Area::new(c.x0.min(w.x0), c.y0.min(w.y0), c.x1.max(w.x1), c.y1.max(w.y1)),
        (Some(c), None) => c,
        (None, Some(w)) => w.grown(px(3.0), px(2.0)),
        (None, None) => spot,
    }
    .clipped(a.w, a.h);
    if !crate::pixels::differ(a, b, zone) {
        return Ok(true);
    }
    // The biggest usual pointer, tip at its top left corner, a hand a little to the left of it.
    // On a small picture it is still as big: Windows draws it 12 by 19 pixels at the least.
    let pt = |v: f32| (v * k.max(1.0)).ceil() as i32;
    let covered = pointer.map(|(x, y)| Area::new(x - pt(8.0), y - pt(4.0), x + pt(17.0), y + pt(24.0)));
    let (mut p, mut q) = (a.clone(), b.clone());
    if let Some(c) = covered {
        let (ga, gb) = (a.ground(zone), b.ground(zone));
        let c = Area::new(c.x0.max(zone.x0), c.y0.max(zone.y0), c.x1.min(zone.x1), c.y1.min(zone.y1));
        p.fill(c, ga);
        q.fill(c, gb);
    }
    let drawn = crate::pixels::alike(&p, &q, zone, px(16.0));
    if t.text.trim().is_empty() || drawn < 0.5 {
        return Ok(drawn >= 0.75);
    }
    let words = |px: &Pixels| -> Result<String, ReadError> {
        let read = ocr.lines(px, zone.grown(2, 2), read_scale(o, px.h))?;
        Ok(read.iter().map(|l| l.text.as_str()).collect::<String>().chars().filter(|c| c.is_alphanumeric()).flat_map(char::to_lowercase).collect())
    };
    let (m, n) = (words(&p)?, words(&q)?);
    if m == n && !m.is_empty() {
        return Ok(true);
    }
    // The pointer hides part of a short word, or splits one: then the drawing itself has to match.
    Ok(drawn >= 0.97 && one_off(&m, &n))
}

/// Read the control at (x, y). `wants_around` says, from the control's own
/// text, whether the words around it matter too.
pub fn read(
    ocr: &Ocr,
    px: &Pixels,
    x: i32,
    y: i32,
    o: &TargetOptions,
    wants_around: impl Fn(&str) -> bool,
) -> Result<Target, ReadError> {
    let (w, h) = (px.w as f32, px.h as f32);
    let reach = |(rx, ry): (f32, f32)| {
        let (dx, dy) = ((w * rx) as i32, (h * ry) as i32);
        Area::new(x - dx, y - dy, x + dx, y + dy).clipped(px.w, px.h)
    };
    let scale = read_scale(o, px.h);
    let found = shape(px, x, y, reach(o.reach), o.colour);
    let mut t = Target::default();
    let mut icon = false;
    let lines;
    match found {
        // A closed shape: a button, a field, a menu, a card.
        Some((b, false)) if b.w() >= 6 && b.h() >= 6 => {
            lines = ocr.lines(px, b.grown(2, 2), scale)?;
            t.control = Some(b);
            let line_h = lines.iter().map(|l| l.area.h()).max().unwrap_or(b.h()).max(1);
            let row = row_at(&lines, y);
            // One or two rows of text: all of it is the control's. More: a list, so the row aimed at.
            let tall = b.h() > line_h * 4 && lines.len() > 1;
            // A wide strip with words in many places is a toolbar: only the closest words count. With a
            // few it is one wide button ("Pay ... $39.99") or a table row, and all of them do.
            let strip = b.w() as f32 > w * 0.24 && row.len() > 3 && spread(&row) > (b.w() / 20).max(line_h * 2);
            // An icon inside a wide box (the send arrow in a chat field) is a control of its own.
            icon = b.w() as f32 > w * 0.24 && {
                let k = px.h as f32 / 720.0;
                match closest(&row, x).filter(|l| gap(l, x) <= line_h) {
                    Some(l) => l.text.chars().filter(|c| c.is_alphanumeric()).count() < 3 && !l.text.chars().any(|c| c.is_ascii_digit()),
                    None => has_ink(px, Area::new(x, y, x, y).grown((13.0 * k) as i32, (b.h() / 3).min((13.0 * k) as i32))),
                }
            };
            let mine: Vec<&Line> = if icon {
                Vec::new()
            } else if strip {
                let near = |l: &&Line| (gap(l, x) as f32) < w * o.beside.1;
                closest(&row, x).filter(near).into_iter().collect()
            } else if let Some(l) = closest(&row, x).filter(|l| b.w() as f32 > w * 0.24 && gap(l, x) <= line_h && !l.text.chars().any(|c| c.is_ascii_digit())) {
                vec![l] // the words that were hit; a price or nothing there leaves the whole row
            } else if tall && row.is_empty() {
                // Between two lines: the closer one.
                lines.iter().min_by_key(|l| (l.area.centre().1 - y).abs()).into_iter().collect()
            } else if tall {
                row.clone()
            } else {
                lines.iter().collect()
            };
            (t.text, t.area) = (join(&mine), around(&mine));
            if let (true, Some(l)) = (b.w() as f32 > w * 0.24, closest(&row, x).filter(|l| (gap(l, x) as f32) < w * o.beside.1)) {
                t.word = l.text.clone(); // the button at the end of a settings row
            }
            if let Some(first) = row.first().or(lines.first().as_ref()) {
                let text_w: i32 = row.iter().map(|l| l.area.w()).sum::<i32>().max(1);
                t.row = first.area.x0 - b.x0 <= b.w() / 5 && b.w() >= text_w * 5 / 2 && b.w() as f32 > w * 0.1;
            }
        }
        // The page itself: the text at the point, or else the closest words on the same row.
        _ => {
            lines = ocr.lines(px, reach(o.near), scale)?;
            let row = row_at(&lines, y);
            let hit: Vec<&Line> = row
                .iter()
                .copied()
                .filter(|l| l.area.grown(l.area.h() * 6 / 5, 0).holds(x, y.clamp(l.area.y0, l.area.y1 - 1)))
                .collect();
            t.text = match closest(&hit, x) {
                Some(l) => {
                    t.word = word_at(l, x);
                    t.area = Some(l.area);
                    l.text.clone()
                }
                None => {
                    let ok = |l: &&&Line| {
                        let (left, right) = (x - l.area.x1, l.area.x0 - x);
                        (left as f32) < w * o.beside.0 && (right as f32) < w * o.beside.1
                    };
                    let l = row.iter().filter(ok).min_by_key(|l| gap(l, x));
                    t.row = l.is_some();
                    t.area = l.map(|l| l.area);
                    l.map(|l| l.text.clone()).unwrap_or_default()
                }
            };
        }
    }
    if t.text.is_empty() && t.control.is_none() {
        // A thin outline can be too faint to stop at. Look again with a finer eye before calling it the page.
        let fine = shape(px, x, y, reach(o.reach), 9).filter(|(b, open)| !open && b.w() as f32 > 40.0 && (b.w() as f32) < w * 0.6);
        if let Some((b, _)) = fine {
            let all = ocr.lines(px, b.grown(2, 2), scale)?;
            let mine: Vec<&Line> = all.iter().collect();
            if !mine.is_empty() && mine.len() <= 3 {
                t.control = Some(b);
                (t.text, t.area) = (join(&mine), around(&mine));
            }
        }
        if t.text.is_empty() {
            // The empty part of a list row: its name stands far to the left.
            let left = Area::new(x - (w * o.far_left) as i32, y - (h * o.near.1) as i32, x, y + (h * o.near.1) as i32).clipped(px.w, px.h);
            let all = ocr.lines(px, left, scale)?;
            if let [l] = row_at(&all, y)[..] {
                t.row = true;
                (t.text, t.area) = (l.text.clone(), Some(l.area));
            }
        }
    }
    if let (true, false, Some(b)) = (t.text.is_empty(), icon, t.control) {
        // A shaded button comes apart into bands of colour: look for the whole of it.
        if let Some(s) = shaded(px, (x, y), reach(o.reach)).filter(|s| !s.open && s.area.w() * s.area.h() > b.w() * b.h() * 5 / 4) {
            let all = ocr.lines(px, s.area.grown(2, 2), scale)?;
            let row = row_at(&all, y);
            if spread(&row) <= (s.area.w() / 6).max(s.area.h()) && s.pixels as i64 * 2 >= s.area.w() as i64 * s.area.h() as i64 {
                t.control = Some(s.area);
                (t.text, t.area) = (join(&row), around(&row));
            }
        }
    }
    let k = px.h as f32 / 720.0;
    // A small closed shape with no words is something drawn: a solid icon, a checkbox, a switch.
    let small = |b: Area| (b.w().max(b.h()) as f32) < 52.0 * k;
    t.ink = !t.text.is_empty()
        || t.control.is_some_and(small)
        || icon
        || has_ink(px, match t.control {
            // Without the edge: an empty box still has an outline.
            // A strip has other things on it: only what is drawn near the point counts.
            Some(b) if b.w() as f32 > w * 0.24 => Area::new(x, y, x, y).grown((16.0 * k) as i32, (b.h() / 3).min((14.0 * k) as i32)),
            Some(b) => b.grown(-(b.w() / 12).clamp(2, 12), -(b.h() / 6).clamp(2, 8)),
            None => Area::new(x, y, x, y).grown((16.0 * k) as i32, (14.0 * k) as i32),
        });
    if wants_around(&t.text) {
        t.around = ocr.lines(px, reach(o.around), scale)?.iter().map(|l| l.text.as_str()).collect::<Vec<_>>().join(" ");
    }
    Ok(t)
}
