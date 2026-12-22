//! Turn commands into HID steps for the Pro Micro, and pack them for the S3.
//!
//! A step is one 12-byte report the Pro Micro already understands (its 28-byte
//! UART packet carries it unchanged): op 2 is a keyboard+mouse report, op 4 an
//! absolute pointer position (0..32767 on both axes). Keyboard layouts are
//! data: pass a JSON file to add one, no code change.

use std::collections::HashMap;
use std::path::Path;

use pocket_types::{Button, Command, Kind};

use crate::commands::kind_name;
use crate::pystr;

pub const REPORT: u8 = 2;
pub const ABSOLUTE: u8 = 4;

/// Modifier names and bits.
pub const MODS: [(&str, u8); 10] = [
    ("ctrl", 0x01),
    ("control", 0x01),
    ("shift", 0x02),
    ("alt", 0x04),
    ("option", 0x04),
    ("gui", 0x08),
    ("win", 0x08),
    ("cmd", 0x08),
    ("super", 0x08),
    ("meta", 0x08),
];

/// Mouse buttons and bits.
pub const BUTTONS: [(&str, u8); 3] = [("left", 1), ("right", 2), ("middle", 4)];

fn modifier(name: &str) -> Option<u8> {
    MODS.iter().find(|(n, _)| *n == name).map(|(_, b)| *b)
}

fn button_bit(name: &str) -> Option<u8> {
    BUTTONS.iter().find(|(n, _)| *n == name).map(|(_, b)| *b)
}

/// The usage id of a named key ("enter", "f5"...).
pub fn named_key(name: &str) -> Option<u8> {
    Some(match name {
        "enter" | "return" => 0x28,
        "escape" | "esc" => 0x29,
        "backspace" => 0x2A,
        "tab" => 0x2B,
        "space" => 0x2C,
        "capslock" => 0x39,
        "printscreen" => 0x46,
        "insert" => 0x49,
        "home" => 0x4A,
        "pageup" => 0x4B,
        "delete" => 0x4C,
        "end" => 0x4D,
        "pagedown" => 0x4E,
        "right" => 0x4F,
        "left" => 0x50,
        "down" => 0x51,
        "up" => 0x52,
        _ => {
            let n: u8 = name.strip_prefix('f')?.parse().ok()?;
            if !(1..=12).contains(&n) || name.len() != format!("f{n}").len() {
                return None;
            }
            0x39 + n
        }
    })
}

/// Each character a layout can type: its usage id and whether it needs Shift.
pub type Layout = HashMap<char, (u8, bool)>;

/// The US layout.
pub fn us_layout() -> Layout {
    let mut m = Layout::new();
    for (i, c) in "abcdefghijklmnopqrstuvwxyz".chars().enumerate() {
        m.insert(c, (0x04 + i as u8, false));
        m.insert(c.to_ascii_uppercase(), (0x04 + i as u8, true));
    }
    for (i, c) in "1234567890".chars().enumerate() {
        m.insert(c, (0x1E + i as u8, false));
    }
    for (i, c) in "!@#$%^&*()".chars().enumerate() {
        m.insert(c, (0x1E + i as u8, true));
    }
    let plain = [
        (' ', 0x2C), ('\n', 0x28), ('\t', 0x2B), ('-', 0x2D), ('=', 0x2E), ('[', 0x2F), (']', 0x30),
        ('\\', 0x31), (';', 0x33), ('\'', 0x34), ('`', 0x35), (',', 0x36), ('.', 0x37), ('/', 0x38),
    ];
    let shifted = [
        ('_', 0x2D), ('+', 0x2E), ('{', 0x2F), ('}', 0x30), ('|', 0x31), (':', 0x33), ('"', 0x34),
        ('~', 0x35), ('<', 0x36), ('>', 0x37), ('?', 0x38),
    ];
    m.extend(plain.iter().map(|&(c, k)| (c, (k, false))));
    m.extend(shifted.iter().map(|&(c, k)| (c, (k, true))));
    m
}

#[derive(Debug, thiserror::Error)]
pub enum LayoutError {
    #[error("{0}: {1}")]
    Read(String, std::io::Error),
    #[error("{0}: {1}")]
    Json(String, serde_json::Error),
    #[error("{0}: {1}")]
    Bad(String, String),
}

/// No path: US. A JSON file maps each character to [usage_id, shift].
/// Keys longer than one character can never be typed, so they are skipped.
pub fn load_layout(path: Option<&Path>) -> Result<Layout, LayoutError> {
    let Some(path) = path else { return Ok(us_layout()) };
    let at = path.display().to_string();
    let text = std::fs::read_to_string(path).map_err(|e| LayoutError::Read(at.clone(), e))?;
    let raw: serde_json::Map<String, serde_json::Value> =
        serde_json::from_str(&text).map_err(|e| LayoutError::Json(at.clone(), e))?;
    let mut m = Layout::new();
    for (ch, v) in raw {
        let pair = v.as_array().filter(|a| a.len() >= 2);
        let code = pair.and_then(|a| a[0].as_f64()).map(|f| f.trunc());
        let shift = pair.map(|a| match &a[1] {
            serde_json::Value::Bool(b) => *b,
            serde_json::Value::Number(n) => n.as_f64() != Some(0.0),
            serde_json::Value::String(s) => !s.is_empty(),
            serde_json::Value::Null => false,
            serde_json::Value::Array(x) => !x.is_empty(),
            serde_json::Value::Object(x) => !x.is_empty(),
        });
        let (Some(code), Some(shift)) = (code, shift) else {
            return Err(LayoutError::Bad(at, format!("{} must be [usage_id, shift]", pystr::repr(&ch))));
        };
        if !(0.0..=255.0).contains(&code) {
            return Err(LayoutError::Bad(at, format!("{}: usage id out of range", pystr::repr(&ch))));
        }
        let mut it = ch.chars();
        if let (Some(c), None) = (it.next(), it.next()) {
            m.insert(c, (code as u8, shift));
        }
    }
    Ok(m)
}

/// One report for the Pro Micro and how long to wait after it.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Step {
    pub op: u8,
    pub data: [u8; 12],
    pub delay_ms: u32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Timing {
    pub hold_ms: u32,
    pub gap_ms: u32,
    pub click_hold_ms: u32,
}

impl Default for Timing {
    fn default() -> Self {
        Timing { hold_ms: 12, gap_ms: 8, click_hold_ms: 30 }
    }
}

/// A command the HID can't send as asked.
#[derive(Clone, Debug, PartialEq, Eq, thiserror::Error)]
#[error("{0}")]
pub struct Unsupported(pub String);

pub const SCROLL_PX_PER_LINE: i64 = 40;
pub const LINES_PER_NOTCH: i64 = 3;

fn round_div(a: i64, b: i64) -> i64 {
    (a as f64 / b as f64).round_ties_even() as i64
}

/// Wheel notches for a Freefall scroll distance in pixels, positive up.
///
/// Freefall's planners turn pixels into lines as -round(px / 40), half to even,
/// with one line the right way for any small non-zero distance.
pub fn notches(pixels: i64) -> i64 {
    if pixels == 0 {
        return 0;
    }
    let mut lines = round_div(pixels, SCROLL_PX_PER_LINE);
    if lines == 0 {
        lines = if pixels > 0 { 1 } else { -1 };
    }
    let mut n = round_div(lines, LINES_PER_NOTCH);
    if n == 0 {
        n = if lines > 0 { 1 } else { -1 };
    }
    -n
}

/// Commands in, steps out. Keeps what is held so every report carries the
/// full keyboard and button state.
#[derive(Clone, Debug)]
pub struct Compiler {
    pub layout: Layout,
    pub timing: Timing,
    mods: u8,
    keys: Vec<u8>,
    buttons: u8,
}

impl Compiler {
    pub fn new(layout: Layout, timing: Timing) -> Self {
        Compiler { layout, timing, mods: 0, keys: Vec::new(), buttons: 0 }
    }

    fn report(mods: u8, keys: &[u8], buttons: u8, wheel: i64, delay: u32) -> Result<Step, Unsupported> {
        if keys.len() > 6 {
            return Err(Unsupported("more than 6 keys at once".into()));
        }
        let mut data = [0u8; 12];
        data[0] = mods;
        data[2..2 + keys.len()].copy_from_slice(keys);
        data[8] = buttons & 7;
        data[11] = (wheel & 0xFF) as u8;
        Ok(Step { op: REPORT, data, delay_ms: delay })
    }

    fn state(&self, delay: u32, wheel: i64, extra_mods: u8, extra_keys: &[u8], buttons: Option<u8>) -> Result<Step, Unsupported> {
        let mut keys = self.keys.clone();
        keys.extend(extra_keys.iter().filter(|k| !self.keys.contains(k)));
        Self::report(self.mods | extra_mods, &keys, buttons.unwrap_or(self.buttons), wheel, delay)
    }

    fn plain(&self, delay: u32) -> Result<Step, Unsupported> {
        self.state(delay, 0, 0, &[], None)
    }

    fn absolute(x: i32, y: i32, size: (u32, u32), delay: u32) -> Result<Step, Unsupported> {
        let (w, h) = (size.0 as i64, size.1 as i64);
        let (xi, yi) = (x as i64, y as i64);
        if !((0..=w).contains(&xi) && (0..=h).contains(&yi)) {
            return Err(Unsupported(format!("point {x},{y} is outside the {w}x{h} frame")));
        }
        let scale = |v: i64, n: i64| ((v as f64 / (n - 1).max(1) as f64).min(1.0) * 32767.0).round_ties_even() as u16;
        let (ax, ay) = (scale(xi, w), scale(yi, h));
        let mut data = [0u8; 12];
        data[0..2].copy_from_slice(&ax.to_be_bytes());
        data[2..4].copy_from_slice(&ay.to_be_bytes());
        Ok(Step { op: ABSOLUTE, data, delay_ms: delay })
    }

    fn combo(&self, names: &[String]) -> Result<(u8, Vec<u8>), Unsupported> {
        let (mut mods, mut keys) = (0u8, Vec::new());
        for name in names {
            if let Some(bit) = modifier(name) {
                mods |= bit;
            } else if let Some(code) = named_key(name) {
                keys.push(code);
            } else if let Some((code, shift)) = single_char(name).and_then(|c| self.layout.get(&c)) {
                keys.push(*code);
                if *shift {
                    mods |= 0x02;
                }
            } else {
                return Err(Unsupported(format!("unknown key {}", pystr::repr(name))));
            }
        }
        Ok((mods, keys))
    }

    /// The steps for one command, at a frame of `size` pixels.
    pub fn compile(&mut self, c: &Command, size: (u32, u32)) -> Result<Vec<Step>, Unsupported> {
        let t = self.timing;
        match &c.kind {
            Kind::Move { x, y } => Ok(vec![Self::absolute(*x, *y, size, 0)?]),
            Kind::Click { x, y, button, count } => {
                let bit = button_bit(button_name(*button)).unwrap_or(1);
                let mut steps = vec![Self::absolute(*x, *y, size, t.gap_ms)?];
                for _ in 0..*count {
                    steps.push(self.state(t.click_hold_ms, 0, 0, &[], Some(self.buttons | bit))?);
                    steps.push(self.plain(if *count > 1 { t.gap_ms * 4 } else { t.gap_ms })?);
                }
                Ok(steps)
            }
            Kind::Drag { x1, y1, x2, y2 } => Ok(vec![
                Self::absolute(*x1, *y1, size, t.gap_ms)?,
                self.state(t.click_hold_ms, 0, 0, &[], Some(self.buttons | 1))?,
                Self::absolute(*x2, *y2, size, t.click_hold_ms)?,
                self.plain(t.gap_ms)?,
            ]),
            Kind::Scroll { x, y, dx, dy } => {
                let mut steps = vec![Self::absolute(*x, *y, size, t.gap_ms)?];
                // Freefall's DX/DY are screenshot pixels: 40 px a wheel line, three
                // lines a notch, and one HID wheel unit is one notch. Horizontal
                // scroll goes as Shift+wheel, which Windows apps read sideways.
                for (dist, mods) in [(*dy, 0u8), (*dx, 0x02u8)] {
                    let mut remaining = notches(dist as i64);
                    while remaining != 0 {
                        let part = remaining.clamp(-127, 127);
                        steps.push(self.state(t.gap_ms, part, mods, &[], None)?);
                        remaining -= part;
                    }
                }
                Ok(steps)
            }
            Kind::Type { text } => {
                if let Some(ch) = text.chars().find(|ch| !self.layout.contains_key(ch)) {
                    return Err(Unsupported(format!(
                        "character {} is not in the keyboard layout",
                        pystr::repr(&ch.to_string())
                    )));
                }
                let mut steps = Vec::with_capacity(text.chars().count() * 2);
                for ch in text.chars() {
                    let (code, shift) = self.layout[&ch];
                    steps.push(self.state(t.hold_ms, 0, if shift { 0x02 } else { 0 }, &[code], None)?);
                    steps.push(self.plain(t.gap_ms)?);
                }
                Ok(steps)
            }
            Kind::Press { keys } => {
                let (mods, codes) = self.combo(keys)?;
                Ok(vec![self.state(t.hold_ms, 0, mods, &codes, None)?, self.plain(t.gap_ms)?])
            }
            Kind::Hold { key } | Kind::Release { key } => {
                let hold = matches!(c.kind, Kind::Hold { .. });
                if let Some(name) = key.strip_prefix("mouse_") {
                    let Some(bit) = button_bit(name) else {
                        return Err(Unsupported(format!("unknown mouse button {}", pystr::repr(name))));
                    };
                    self.buttons = if hold { self.buttons | bit } else { self.buttons & !bit };
                    return Ok(vec![self.plain(t.gap_ms)?]);
                }
                if !hold && key == "all" {
                    return Ok(self.release_all());
                }
                let (mods, codes) = self.combo(std::slice::from_ref(key))?;
                if hold {
                    self.mods |= mods;
                    for k in codes {
                        if !self.keys.contains(&k) {
                            self.keys.push(k);
                        }
                    }
                    if self.keys.len() > 6 {
                        self.keys.truncate(6);
                        return Err(Unsupported("more than 6 keys held at once".into()));
                    }
                } else {
                    self.mods &= !mods;
                    self.keys.retain(|k| !codes.contains(k));
                }
                Ok(vec![self.plain(t.gap_ms)?])
            }
            other => Err(Unsupported(format!("{} lines can't be sent as HID input", kind_name(other)))),
        }
    }

    /// Names of what the agent holds, for a stop's `released` list.
    pub fn held(&self) -> Vec<String> {
        let mut names: Vec<String> = MODS
            .iter()
            .filter(|(n, b)| self.mods & b != 0 && matches!(*n, "ctrl" | "shift" | "alt" | "win"))
            .map(|(n, _)| n.to_string())
            .collect();
        names.extend(BUTTONS.iter().filter(|(_, b)| self.buttons & b != 0).map(|(n, _)| format!("mouse_{n}")));
        names.extend(self.keys.iter().map(|k| format!("key_0x{k:02x}")));
        names
    }

    /// Let go of everything: one report with nothing held.
    pub fn release_all(&mut self) -> Vec<Step> {
        self.mods = 0;
        self.keys.clear();
        self.buttons = 0;
        vec![Self::report(0, &[], 0, 0, 0).expect("an empty report always fits")]
    }
}

fn single_char(s: &str) -> Option<char> {
    let mut it = s.chars();
    match (it.next(), it.next()) {
        (Some(c), None) => Some(c),
        _ => None,
    }
}

fn button_name(b: Button) -> &'static str {
    match b {
        Button::Left => "left",
        Button::Right => "right",
        Button::Middle => "middle",
    }
}

pub const MAGIC: &[u8; 4] = b"PV2I";
pub const MAGIC_V3: &[u8; 4] = b"PV3I";
pub const REQUIRE_UNCHANGED: u8 = 0x01;
/// The board refuses anything bigger.
pub const MAX_STEPS: usize = 256;
pub const MAX_STEP_MS: u32 = 1000;
pub const MAX_BATCH_MS: u32 = 3000;

/// A batch the board would refuse.
#[derive(Clone, Debug, PartialEq, Eq, thiserror::Error)]
#[error("{0}")]
pub struct PackError(pub String);

/// The S3's /v2/input body: magic, count, steps (op, delay, 12-byte report), CRC-32.
pub fn pack(steps: &[Step]) -> Result<Vec<u8>, PackError> {
    if !(1..=MAX_STEPS).contains(&steps.len()) {
        return Err(PackError(format!("1..{MAX_STEPS} steps per batch")));
    }
    if steps.iter().map(|s| s.delay_ms as u64).sum::<u64>() > MAX_BATCH_MS as u64 {
        return Err(PackError(format!("a batch may run {MAX_BATCH_MS} ms at most")));
    }
    let mut body = Vec::with_capacity(6 + 15 * steps.len() + 4);
    body.extend_from_slice(MAGIC);
    body.extend_from_slice(&(steps.len() as u16).to_be_bytes());
    for s in steps {
        if s.delay_ms > MAX_STEP_MS {
            return Err(PackError("bad step".into()));
        }
        body.push(s.op);
        body.extend_from_slice(&(s.delay_ms as u16).to_be_bytes());
        body.extend_from_slice(&s.data);
    }
    let crc = crc32fast::hash(&body);
    body.extend_from_slice(&crc.to_be_bytes());
    Ok(body)
}

/// The PV3I body: the PV2I steps plus the frame they were planned on, so the
/// board itself refuses them (409) when that frame is stale or the screen moved.
/// "PV3I", u32 planned_seq, u16 max_age_ms, u8 flags, u8 0, u16 count, steps, CRC-32.
pub fn pack_v3(steps: &[Step], planned_seq: u32, max_age_ms: u16, require_unchanged: bool) -> Result<Vec<u8>, PackError> {
    let v2 = pack(steps)?; // validates the steps and limits
    let mut body = Vec::with_capacity(v2.len() + 8);
    body.extend_from_slice(MAGIC_V3);
    body.extend_from_slice(&planned_seq.to_be_bytes());
    body.extend_from_slice(&max_age_ms.to_be_bytes());
    body.push(if require_unchanged { REQUIRE_UNCHANGED } else { 0 });
    body.push(0);
    body.extend_from_slice(&v2[4..v2.len() - 4]); // count + steps, without PV2I's magic and CRC
    let crc = crc32fast::hash(&body);
    body.extend_from_slice(&crc.to_be_bytes());
    Ok(body)
}
