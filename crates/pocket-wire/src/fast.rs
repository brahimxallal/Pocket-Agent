//! The fast path: common spoken commands that need no screenshot and no model.
//!
//! "scroll down", "new tab", "go back", "type hello there", "press enter"... go
//! straight to keyboard and mouse. In opensky this path took 266 ms from the
//! end of speech to the first changed pixel; anything through a vision model
//! took over a second in every repo that measured it. So Pocket answers these
//! locally and sends everything else to the brain.
//!
//! The phrases are data: a [fast] table in pocket.toml can add or override
//! them, in English, French or any other words, with no code change. Risky
//! ones still go through the gate ("close this" asks on the node).

use std::collections::HashMap;
use std::sync::OnceLock;

use pocket_types::{Command, Kind};
use regex::Regex;

use crate::commands::parse;
use crate::pystr;

/// phrase -> command lines. {w} and {h} are the frame size, {cx} {cy} its centre.
pub const PHRASES: [(&str, &[&str]); 50] = [
    ("scroll down", &["scroll {cx} {cy} 0 360"]),
    ("scroll up", &["scroll {cx} {cy} 0 -360"]),
    ("page down", &["press pagedown"]),
    ("page up", &["press pageup"]),
    ("go to the top", &["press ctrl+home"]),
    ("go to the bottom", &["press ctrl+end"]),
    ("new tab", &["press ctrl+t"]),
    ("close tab", &["press ctrl+w"]),
    ("close this", &["press alt+f4"]),
    ("next tab", &["press ctrl+tab"]),
    ("previous tab", &["press ctrl+shift+tab"]),
    ("reopen tab", &["press ctrl+shift+t"]),
    ("go back", &["press alt+left"]),
    ("go forward", &["press alt+right"]),
    ("refresh", &["press f5"]),
    ("reload", &["press f5"]),
    ("address bar", &["press ctrl+l"]),
    ("search", &["press win"]),
    ("start menu", &["press win"]),
    ("show desktop", &["press win+d"]),
    ("switch window", &["press alt+tab"]),
    ("task view", &["press win+tab"]),
    ("copy", &["press ctrl+c"]),
    ("paste", &["press ctrl+v"]),
    ("cut", &["press ctrl+x"]),
    ("undo", &["press ctrl+z"]),
    ("redo", &["press ctrl+y"]),
    ("select all", &["press ctrl+a"]),
    ("save", &["press ctrl+s"]),
    ("find", &["press ctrl+f"]),
    ("zoom in", &["press ctrl+="]),
    ("zoom out", &["press ctrl+-"]),
    ("press enter", &["press enter"]),
    ("press escape", &["press esc"]),
    ("press tab", &["press tab"]),
    ("press space", &["press space"]),
    ("lock the pc", &["press win+l"]),
    ("screenshot", &["press win+shift+s"]),
    ("task manager", &["press ctrl+shift+esc"]),
    ("file explorer", &["press win+e"]),
    // French
    ("descends", &["scroll {cx} {cy} 0 360"]),
    ("monte", &["scroll {cx} {cy} 0 -360"]),
    ("nouvel onglet", &["press ctrl+t"]),
    ("ferme l'onglet", &["press ctrl+w"]),
    ("retour", &["press alt+left"]),
    ("actualise", &["press f5"]),
    ("copie", &["press ctrl+c"]),
    ("colle", &["press ctrl+v"]),
    ("annule", &["press ctrl+z"]),
    ("enregistre", &["press ctrl+s"]),
];

// Python's `\s` is Rust's White_Space plus U+001C..U+001F.
fn type_prefix() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"(?is)^(type|write|tape|écris|ecris)[\s\x1c-\x1f]+(.+)$").expect("valid"))
}

fn filler() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(r"(?i)^(please|pocket|hey pocket|ok|okay|stp|s'il te plaît|s'il te plait)[,\s\x1c-\x1f]+|[\s\x1c-\x1f,.!?]+$")
            .expect("valid")
    })
}

/// A phrase that matched and the commands it stands for.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct FastMatch {
    pub phrase: String,
    pub commands: Vec<Command>,
}

/// A phrase whose lines don't parse or don't format.
#[derive(Clone, Debug, PartialEq, Eq, thiserror::Error)]
#[error("{0}")]
pub struct FastError(pub String);

#[derive(Clone, Debug)]
pub struct FastPath {
    pub enabled: bool,
    phrases: HashMap<String, Vec<String>>,
}

impl Default for FastPath {
    fn default() -> Self {
        FastPath::new(&[], true)
    }
}

fn norm(text: &str) -> String {
    let mut text = pystr::strip(text).to_string();
    loop {
        let new = pystr::strip(&filler().replace_all(&text, "")).to_string();
        if new == text {
            break;
        }
        text = new;
    }
    pystr::split(&pystr::lower(&text)).join(" ")
}

/// Python's str.format with only {w} {h} {cx} {cy} and doubled braces.
fn format_line(line: &str, vals: &[(&str, u32)]) -> Result<String, String> {
    let mut out = String::with_capacity(line.len());
    let mut it = line.chars().peekable();
    while let Some(c) = it.next() {
        match c {
            '{' if it.peek() == Some(&'{') => {
                it.next();
                out.push('{');
            }
            '}' if it.peek() == Some(&'}') => {
                it.next();
                out.push('}');
            }
            '}' => return Err("Single '}' encountered in format string".into()),
            '{' => {
                let mut name = String::new();
                loop {
                    match it.next() {
                        Some('}') => break,
                        Some(c) => name.push(c),
                        None => return Err("expected '}' before end of string".into()),
                    }
                }
                match vals.iter().find(|(k, _)| *k == name) {
                    Some((_, v)) => out.push_str(&v.to_string()),
                    None => return Err(pystr::repr(&name)),
                }
            }
            c => out.push(c),
        }
    }
    Ok(out)
}

impl FastPath {
    /// The built-in phrases plus `extra` (later entries win), keyed by their
    /// normalised text.
    /// True for a whole phrase from the table ("scroll down"), not for "type ...",
    /// which has no end anyone could know early.
    pub fn is_phrase(&self, text: &str) -> bool {
        self.enabled && self.phrases.contains_key(&norm(text))
    }

    pub fn new(extra: &[(String, Vec<String>)], enabled: bool) -> Self {
        // Merge by the key as written first (an override keeps the built-in's
        // place), then normalise: the same order Python's dicts give.
        let mut merged: Vec<(String, Vec<String>)> =
            PHRASES.iter().map(|(k, v)| (k.to_string(), v.iter().map(|s| s.to_string()).collect())).collect();
        for (k, v) in extra {
            match merged.iter_mut().find(|(m, _)| m == k) {
                Some(slot) => slot.1 = v.clone(),
                None => merged.push((k.clone(), v.clone())),
            }
        }
        let mut phrases = HashMap::new();
        for (k, v) in merged {
            phrases.insert(norm(&k), v);
        }
        FastPath { enabled, phrases }
    }

    /// The phrase's commands, None when the text isn't a fast phrase.
    pub fn match_text(&self, text: &str, size: (u32, u32)) -> Result<Option<FastMatch>, FastError> {
        if !self.enabled {
            return Ok(None);
        }
        let raw = pystr::strip(text);
        let cleaned = if raw.is_empty() { String::new() } else { filler().replace_all(raw, "").into_owned() };
        if let Some(m) = type_prefix().captures(&cleaned) {
            let body = &m[2];
            if pystr::len(body) <= 500 {
                let cmd = Command::new(Kind::Type { text: body.to_string() }, format!("type {}", pystr::repr(body)));
                return Ok(Some(FastMatch { phrase: "type".into(), commands: vec![cmd] }));
            }
        }
        let key = norm(raw);
        let Some(lines) = self.phrases.get(&key) else { return Ok(None) };
        let (w, h) = size;
        let vals = [("w", w), ("h", h), ("cx", w / 2), ("cy", h / 2)];
        let mut cmds = Vec::with_capacity(lines.len());
        for line in lines {
            let text = format_line(line, &vals).map_err(|e| FastError(format!("[fast] {}: {e}", pystr::repr(&key))))?;
            cmds.push(parse(&text).map_err(|e| FastError(format!("[fast] {}: {e}", pystr::repr(&key))))?);
        }
        Ok(Some(FastMatch { phrase: key, commands: cmds }))
    }
}
