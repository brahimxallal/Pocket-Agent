//! The model's actions, read from JSON and turned into planned commands.
//!
//! A click or scroll names its target in words (the label feeds the gate's
//! floor checks) and may give `box_2d`, the target's box on the screenshot as
//! `[ymin, xmin, ymax, xmax]` on a 0-1000 grid. The box becomes a point on the
//! frame, so a click lands the same at 640x480 or 1080p.

use pocket_eyes::Rect;
use pocket_gate::Planned;
use pocket_types::{Command, Frame, Kind};
use serde_json::Value;

/// One action as the model wrote it.
#[derive(Clone, Debug, PartialEq)]
pub enum Action {
    Click { label: String, bbox: Option<[f64; 4]>, right: bool, double: bool },
    Type { text: String },
    Press { keys: String },
    Scroll { down: bool, notches: i32, label: String, bbox: Option<[f64; 4]> },
    Wait { ms: u32 },
}

fn bbox(v: &Value) -> Result<Option<[f64; 4]>, String> {
    let Some(b) = v.get("box_2d") else { return Ok(None) };
    if b.is_null() {
        return Ok(None);
    }
    let Some(a) = b.as_array().filter(|a| a.len() == 4) else {
        return Err("box_2d must be [ymin, xmin, ymax, xmax]".into());
    };
    let mut out = [0.0; 4];
    for (i, x) in a.iter().enumerate() {
        let n = x.as_f64().ok_or("box_2d holds a non-number")?;
        out[i] = n.clamp(0.0, 1000.0);
    }
    if out[0] > out[2] {
        out.swap(0, 2);
    }
    if out[1] > out[3] {
        out.swap(1, 3);
    }
    Ok(Some(out))
}

fn label_of(v: &Value) -> String {
    match v {
        Value::String(s) => s.chars().take(120).collect(),
        _ => String::new(),
    }
}

impl Action {
    /// Read one action object. Errors never quote typed text.
    pub fn from_json(v: &Value) -> Result<Action, String> {
        let Some(o) = v.as_object() else { return Err("an action must be an object".into()) };
        if let Some(c) = o.get("click") {
            let label = match c {
                Value::String(_) => label_of(c),
                Value::Null | Value::Bool(_) => o.get("label").map(label_of).unwrap_or_default(),
                _ => return Err("click takes the target in words".into()),
            };
            let bbox = bbox(v)?;
            if label.trim().is_empty() && bbox.is_none() {
                return Err("a click needs a target: words and box_2d".into());
            }
            let right = o.get("button").and_then(Value::as_str) == Some("right");
            let double = o.get("count").and_then(Value::as_i64) == Some(2);
            return Ok(Action::Click { label, bbox, right, double });
        }
        if let Some(t) = o.get("type") {
            let Some(text) = t.as_str() else { return Err("type takes a string".into()) };
            if text.is_empty() {
                return Err("type with no text".into());
            }
            if text.chars().count() > pocket_wire::commands::MAX_TYPE_CHARS {
                return Err("type text too long".into());
            }
            return Ok(Action::Type { text: text.to_string() });
        }
        if let Some(p) = o.get("press") {
            let Some(keys) = p.as_str().filter(|k| !k.trim().is_empty()) else {
                return Err("press takes keys like \"ctrl+s\"".into());
            };
            // Check it parses now, so a bad key fails before anything runs.
            pocket_wire::parse(&format!("press {keys}")).map_err(|e| format!("press {keys}: {e}"))?;
            return Ok(Action::Press { keys: keys.to_string() });
        }
        if let Some(s) = o.get("scroll") {
            let down = match s.as_str() {
                Some("down") => true,
                Some("up") => false,
                _ => return Err("scroll is \"down\" or \"up\"".into()),
            };
            let notches = o.get("notches").and_then(Value::as_f64).unwrap_or(3.0).clamp(1.0, 15.0) as i32;
            let label = o.get("at").map(label_of).unwrap_or_default();
            return Ok(Action::Scroll { down, notches, label, bbox: bbox(v)? });
        }
        if let Some(w) = o.get("wait") {
            let ms = w.as_f64().ok_or("wait takes milliseconds")?;
            return Ok(Action::Wait { ms: ms.clamp(0.0, 3000.0) as u32 });
        }
        Err("unknown action".into())
    }

    /// The words that name the target, if the action aims at one.
    pub fn label(&self) -> Option<&str> {
        match self {
            Action::Click { label, .. } => Some(label),
            Action::Scroll { label, .. } if !label.is_empty() => Some(label),
            _ => None,
        }
    }

    /// True when the target still has to be found on the screen.
    pub fn needs_point(&self) -> bool {
        match self {
            Action::Click { bbox, .. } => bbox.is_none(),
            Action::Scroll { bbox, label, .. } => bbox.is_none() && !label.is_empty(),
            _ => false,
        }
    }

    /// The action for logs: typed text replaced by its length.
    pub fn masked(&self) -> String {
        match self {
            Action::Click { label, .. } => format!("click {label:?}"),
            Action::Type { text } => format!("type <{} characters>", text.chars().count()),
            Action::Press { keys } => format!("press {keys}"),
            Action::Scroll { down, notches, .. } => format!("scroll {} {notches}", if *down { "down" } else { "up" }),
            Action::Wait { ms } => format!("wait {ms}"),
        }
    }

    /// The planned command on `frame`. `point` overrides the box (from a grounder).
    pub fn planned(&self, frame: &Frame, point: Option<(i32, i32)>) -> Result<Planned, String> {
        let at = |b: &Option<[f64; 4]>| point.or_else(|| b.map(|b| box_point(b, frame)));
        match self {
            Action::Click { label, bbox: b, right, double } => {
                let (x, y) = at(b).ok_or("no point for the click")?;
                let line = format!("click {x} {y}{}{}", if *right { " right" } else { "" }, if *double { " x2" } else { "" });
                let cmd = pocket_wire::parse(&line).map_err(|e| e.to_string())?;
                Ok(Planned::new(cmd).label(label.clone()).rect(Some(around(x, y, frame))))
            }
            Action::Type { text } => {
                let line = format!("type {}", serde_json::to_string(text).unwrap_or_default());
                Ok(Planned::new(Command::new(Kind::Type { text: text.clone() }, line)))
            }
            Action::Press { keys } => Ok(Planned::new(pocket_wire::parse(&format!("press {keys}")).map_err(|e| e.to_string())?)),
            Action::Scroll { down, notches, label, bbox: b } => {
                let (x, y) = at(b).unwrap_or((frame.width as i32 / 2, frame.height as i32 / 2));
                let dy = notches * 120 * if *down { 1 } else { -1 };
                let cmd = Command::new(Kind::Scroll { x, y, dx: 0, dy }, format!("scroll {x} {y} 0 {dy}"));
                Ok(Planned::new(cmd).label(label.clone()).rect(Some(around(x, y, frame))))
            }
            Action::Wait { ms } => Ok(Planned::new(Command::new(Kind::Wait { ms: *ms }, format!("wait {ms}")))),
        }
    }
}

fn around(x: i32, y: i32, frame: &Frame) -> Rect {
    Rect::around(x as f64, y as f64, frame.width, frame.height)
}

/// The centre of a 0-1000 `[ymin, xmin, ymax, xmax]` box, in frame pixels.
pub fn box_point(b: [f64; 4], frame: &Frame) -> (i32, i32) {
    let x = ((b[1] + b[3]) / 2.0 / 1000.0 * (frame.width as f64 - 1.0)).round() as i32;
    let y = ((b[0] + b[2]) / 2.0 / 1000.0 * (frame.height as f64 - 1.0)).round() as i32;
    (x, y)
}

/// Every typed text in a reply, for scrubbing notes before they are traced.
pub fn typed_texts(actions: &[Value]) -> Vec<String> {
    actions
        .iter()
        .filter_map(|a| a.get("type").and_then(Value::as_str))
        .filter(|t| t.chars().count() >= 3)
        .map(str::to_string)
        .collect()
}

/// Shortest piece of a typed text that is scrubbed on its own: a line of it, or
/// the start of it where a message cut it short.
const MIN_PIECE: usize = 8;

/// The ways a typed text can show up in a message: as typed, escaped as JSON or
/// as Rust's Debug does it, and each of its lines (a multi-line text is often
/// quoted one line at a time). Longest first.
fn forms(t: &str) -> Vec<String> {
    let unquote = |q: String| q.get(1..q.len().saturating_sub(1)).unwrap_or("").to_string();
    let mut out = vec![t.to_string(), unquote(serde_json::to_string(t).unwrap_or_default()), unquote(format!("{t:?}"))];
    for piece in t.split(['\n', '\r']).filter(|p| p.chars().count() >= MIN_PIECE) {
        out.push(piece.to_string());
        out.push(unquote(serde_json::to_string(piece).unwrap_or_default()));
    }
    out.retain(|f| !f.is_empty());
    out.sort_by_key(|f| std::cmp::Reverse(f.len()));
    out.dedup();
    out
}

/// The longest start of `form` (at least MIN_PIECE characters) found in `text`.
/// Being found is monotone in the length, so a binary search does it.
fn longest_start(text: &str, form: &str) -> Option<String> {
    let ends: Vec<usize> = form.char_indices().map(|(i, _)| i).skip(1).chain(std::iter::once(form.len())).collect();
    // ends[k - 1] is the byte end of the first k characters
    let found = |k: usize| text.contains(&form[..ends[k - 1]]);
    let (mut lo, mut hi) = (MIN_PIECE, ends.len());
    if hi < lo || !found(lo) {
        return None;
    }
    while lo < hi {
        let mid = (lo + hi).div_ceil(2);
        if found(mid) {
            lo = mid;
        } else {
            hi = mid - 1;
        }
    }
    Some(form[..ends[lo - 1]].to_string())
}

/// `text` with every typed string replaced by its length, in any of its forms,
/// and with the start of one that a message cut short.
pub fn scrub(text: &str, typed: &[String]) -> String {
    let mut out = text.to_string();
    for t in typed {
        let mask = format!("<{} characters>", t.chars().count());
        for f in forms(t) {
            out = out.replace(&f, &mask);
            // A cut-off copy ("type \"abc...": ...) leaves a start of it behind.
            for _ in 0..8 {
                match longest_start(&out, &f) {
                    Some(start) => out = out.replace(&start, &mask),
                    None => break,
                }
            }
        }
    }
    out
}

/// An action object for traces: typed text masked.
pub fn mask_json(v: &Value) -> Value {
    match v.get("type").and_then(Value::as_str) {
        Some(t) => {
            let mut m = v.clone();
            m["type"] = Value::String(format!("<{} characters>", t.chars().count()));
            m
        }
        None => v.clone(),
    }
}
