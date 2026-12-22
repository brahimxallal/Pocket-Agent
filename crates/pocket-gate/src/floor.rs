//! The floor: actions that always ask, even in Fully Autonomous mode, because
//! they send, pay, delete or close things (DeskDive's idea, rewritten). The
//! floor is code, not config: a config can add to it, never empty it.

use std::collections::BTreeSet;
use std::sync::OnceLock;

use pocket_types::{Command, Kind};
use regex::Regex;

pub const RISKY_WORDS: &[&str] = &[
    "send",
    "pay",
    "buy",
    "purchase",
    "order",
    "checkout",
    "delete",
    "remove",
    "erase",
    "confirm",
    "submit",
    "transfer",
    "publish",
    "post",
    "uninstall",
    "format",
    "sign",
    "accept",
    "envoyer",
    "payer",
    "acheter",
    "commander",
    "supprimer",
    "effacer",
    "confirmer",
    "valider",
    "publier",
    "إرسال",
    "ارسال",
    "دفع",
    "شراء",
    "حذف",
    "تأكيد",
];

pub const CLOSING_KEYS: &[&[&str]] = &[
    &["ctrl", "w"],
    &["ctrl", "q"],
    &["alt", "f4"],
    &["ctrl", "shift", "delete"],
    &["ctrl", "shift", "w"],
    &["shift", "delete"],
    &["ctrl", "alt", "delete"],
    &["ctrl", "f4"],
    &["gui", "q"],
    &["gui", "w"],
];

pub const KEY_ALIASES: &[(&str, &str)] = &[
    ("control", "ctrl"),
    ("return", "enter"),
    ("del", "delete"),
    ("opt", "alt"),
    ("option", "alt"),
    ("win", "gui"),
    ("windows", "gui"),
    ("cmd", "gui"),
    ("command", "gui"),
    ("super", "gui"),
    ("meta", "gui"),
    ("esc", "escape"),
];

pub fn shell_danger() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(concat!(
            r"(?i)\b(rm\s+-[a-z]*[rf]|rmdir\s+/s|rd\s+/s|del\s+/[a-z]|format\s+[a-z]:|remove-item|diskpart|",
            r"shutdown|reg\s+delete|mkfs|dd\s+if=|git\s+push\s+.*--force|drop\s+table|truncate\s+table)"
        ))
        .expect("SHELL_DANGER")
    })
}

/// A key name, lowercased, with its aliases folded ("Control" -> "ctrl").
pub fn key(name: &str) -> String {
    let low = name.to_lowercase();
    KEY_ALIASES
        .iter()
        .find(|(a, _)| *a == low)
        .map(|(_, b)| b.to_string())
        .unwrap_or(low)
}

/// What the floor needs to remember between commands: keys the agent holds
/// (so `hold ctrl` + `press w` reads as Ctrl+W) and whether text was typed
/// that no Enter has sent yet (a flag, not a timer: a slow model can't outwait it).
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct KeyState {
    pub held: BTreeSet<String>,
    pub unsent_text: bool,
    /// Tab moved the focus since the last click: nobody has read what Enter or
    /// Space would press now.
    pub focus_moved: bool,
    /// Pocket put something on the clipboard itself, so pasting is no surprise.
    pub copied: bool,
    /// The last click went into a search box (the screen said so) and only text
    /// followed it: Enter then searches.
    pub searching: bool,
}

impl KeyState {
    /// Just the unsent-text flag, nothing held.
    pub fn unsent(unsent_text: bool) -> KeyState {
        KeyState {
            unsent_text,
            ..Default::default()
        }
    }

    pub fn after(&mut self, cmd: &Command) {
        match &cmd.kind {
            Kind::Type { text } => {
                self.unsent_text = !(text.ends_with('\n') || text.ends_with('\r'));
                if text.contains('\t') {
                    (self.focus_moved, self.searching) = (true, false);
                }
            }
            Kind::Click { .. } | Kind::Drag { .. } => (self.focus_moved, self.searching) = (false, false),
            Kind::Hold { key: k } if !k.starts_with("mouse_") => {
                self.held.insert(key(k));
            }
            Kind::Release { key: k } => {
                if k == "all" {
                    self.held.clear();
                } else {
                    self.held.remove(&key(k));
                }
            }
            _ => {}
        }
        let chord = self.chord(cmd);
        if chord.is_empty() {
            return;
        }
        let has = |k: &str| chord.contains(k);
        if has("enter") {
            self.unsent_text = false;
        }
        if is_paste(&chord) {
            self.unsent_text = true;
        } else if (has("ctrl") || has("gui")) && ["c", "x", "insert"].iter().any(|k| has(k)) {
            self.copied = true;
        }
        if (has("tab") || has("f6")) && !["ctrl", "alt", "gui"].iter().any(|m| has(m)) {
            self.focus_moved = true;
        } else if opens_a_text_box(&chord) {
            self.focus_moved = false;
        }
        if !(has("backspace") || is_paste(&chord) || chord.iter().all(|k| MODS.contains(&k.as_str())) || same(&chord, &["ctrl", "a"])) {
            self.searching = false;
        }
    }

    /// The keys down together when this command runs (with what is held).
    pub fn chord(&self, cmd: &Command) -> BTreeSet<String> {
        match &cmd.kind {
            Kind::Press { keys } => keys
                .iter()
                .map(|k| key(k))
                .chain(self.held.iter().cloned())
                .collect(),
            Kind::Hold { key: k } if !k.starts_with("mouse_") => std::iter::once(key(k))
                .chain(self.held.iter().cloned())
                .collect(),
            _ => BTreeSet::new(),
        }
    }
}

const MODS: &[&str] = &["ctrl", "shift", "alt", "gui"];

fn same(chord: &BTreeSet<String>, keys: &[&str]) -> bool {
    chord.len() == keys.len() && keys.iter().all(|k| chord.contains(*k))
}

fn is_paste(chord: &BTreeSet<String>) -> bool {
    [&["ctrl", "v"][..], &["gui", "v"], &["ctrl", "shift", "v"], &["gui", "shift", "v"], &["shift", "insert"]].iter().any(|k| same(chord, k))
}

/// Shortcuts that put the caret in a box of their own: the address bar, find, the Start menu.
fn opens_a_text_box(chord: &BTreeSet<String>) -> bool {
    same(chord, &["gui"]) || ["l", "f", "t", "n", "k", "e"].iter().any(|k| same(chord, &["ctrl", k]))
}

/// Keys that only move around, show something, or can be taken back with
/// undo. A list of dangerous shortcuts can't be complete (every app has its
/// own), so this is the list of plain ones and everything else asks.
fn plain_keys(chord: &BTreeSet<String>) -> bool {
    let has = |k: &str| chord.contains(k);
    let (ctrl, shift, alt, gui) = (has("ctrl"), has("shift"), has("alt"), has("gui"));
    let rest: Vec<&str> = chord.iter().map(String::as_str).filter(|k| !MODS.contains(k)).collect();
    let [k] = rest[..] else {
        return rest.is_empty() && !alt; // Alt alone opens a menu bar, where every letter is a command
    };
    match (ctrl, shift, alt, gui) {
        _ if matches!(k, "up" | "down" | "left" | "right" | "home" | "end" | "pageup" | "pagedown") => !(ctrl && alt),
        _ if matches!(k, "tab" | "escape") => !(ctrl && alt),
        _ if k == "printscreen" => true,
        (false, false, false, false) => matches!(k, "f1" | "f2" | "f3" | "f5" | "f6" | "f11" | "backspace" | "insert" | "capslock"),
        (true, false, false, false) => {
            matches!(k, "a" | "b" | "c" | "e" | "f" | "g" | "h" | "i" | "j" | "k" | "l" | "n" | "o" | "p" | "r" | "s" | "t" | "u" | "x" | "y" | "z")
                || matches!(k, "+" | "-" | "=" | "plus" | "minus" | "backspace" | "insert" | "f5")
                || (k.len() == 1 && k.as_bytes()[0].is_ascii_digit())
        }
        (true, true, false, false) => matches!(k, "c" | "n" | "s" | "t" | "z"),
        // Both a Windows key and a Mac's Command: only what is plain on either. Win+R, Win+X and Win+L are not.
        (false, false, false, true) => {
            matches!(k, "a" | "b" | "c" | "d" | "e" | "f" | "g" | "i" | "m" | "n" | "s" | "t" | "u" | "y" | "z" | "." | "," | "+" | "-" | "=")
                || (k.len() == 1 && k.as_bytes()[0].is_ascii_digit())
        }
        (false, true, false, true) => matches!(k, "s" | "t" | "n" | "z"),
        _ => false,
    }
}

fn is_word(c: char) -> bool {
    c.is_alphanumeric() || c == '_'
}

/// `word` in `text` with no word character on either side (Python's `(?<!\w)word(?!\w)`).
pub fn has_word(text: &str, word: &str) -> bool {
    text.match_indices(word).any(|(i, w)| {
        let before = text[..i].chars().next_back();
        let after = text[i + w.len()..].chars().next();
        !before.is_some_and(is_word) && !after.is_some_and(is_word)
    })
}

fn first_chars(s: &str, n: usize) -> &str {
    match s.char_indices().nth(n) {
        Some((i, _)) => &s[..i],
        None => s,
    }
}

/// Why these keys need a person, or "".
fn keys_reason(chord: &BTreeSet<String>, keys: &KeyState) -> &'static str {
    let has = |k: &str| chord.contains(k);
    if has("enter") && same(chord, &["enter"]) && keys.searching {
        return "";
    }
    if has("enter") && keys.unsent_text {
        return "sends what was just typed";
    }
    if has("delete") {
        return "deletes";
    }
    if CLOSING_KEYS.iter().any(|c| c.iter().all(|k| has(k))) {
        return "closes a window or app";
    }
    if (has("enter") && (has("ctrl") || has("alt") || has("gui"))) || same(chord, &["alt", "s"]) {
        return "a send shortcut"; // Alt+S: Outlook
    }
    // A click names its target and the screen is read. Enter and Space press whatever has the focus.
    if has("enter") || has("space") {
        return if keys.focus_moved || has("tab") { "presses what Tab moved to" } else { "presses whatever is selected" };
    }
    if is_paste(chord) {
        return if keys.copied { "" } else { "pastes what Pocket didn't copy" };
    }
    if plain_keys(chord) {
        ""
    } else {
        "not a shortcut Pocket knows as harmless"
    }
}

/// Why typing this needs a person, or "".
fn typing_reason(text: &str, keys: &KeyState) -> &'static str {
    if shell_danger().is_match(text) {
        return "types a command that deletes or shuts down";
    }
    if text.contains('\n') || text.contains('\r') {
        return "types and presses Enter";
    }
    if keys.held.iter().any(|k| k != "shift") {
        return "types while a key is held down";
    }
    // On a button that Tab reached, a space is a press.
    let after_tab = if keys.focus_moved { Some(text) } else { text.split_once('\t').map(|(_, rest)| rest) };
    if after_tab.is_some_and(|t| t.contains(' ')) {
        return "a space after Tab can press a button";
    }
    // One lone key is a shortcut in many apps: "#" deletes in Gmail.
    let mut chars = text.chars();
    if let (Some(c), None) = (chars.next(), chars.next()) {
        if !c.is_ascii_digit() && c != '\t' {
            return "a single key can be a shortcut";
        }
    }
    ""
}

/// Why this command must always be approved by hand, or "" when it needn't.
pub fn floor_reason(cmd: &Command, keys: &KeyState, label: &str, unlabeled_clicks: bool) -> String {
    let chord = keys.chord(cmd);
    if !chord.is_empty() {
        return keys_reason(&chord, keys).into();
    }
    match &cmd.kind {
        Kind::Type { text } => return typing_reason(text, keys).into(),
        // A button pressed here and let go there: no single place to read.
        Kind::Hold { key } if key.starts_with("mouse_") => return "holds a mouse button down".into(),
        Kind::Click { .. } | Kind::Drag { .. } => {
            if !label.is_empty() {
                let low = label.to_lowercase();
                if RISKY_WORDS.iter().any(|w| has_word(&low, w)) {
                    return format!("clicks \"{}\"", first_chars(label, 40));
                }
            } else if unlabeled_clicks {
                return "clicks something nobody named".into();
            }
        }
        _ => {}
    }
    String::new()
}

/// Python's fnmatchcase: `*`, `?`, `[seq]`, `[!seq]`.
pub fn glob_match(pattern: &str, text: &str) -> bool {
    let p: Vec<char> = pattern.chars().collect();
    let t: Vec<char> = text.chars().collect();
    let (mut pi, mut ti) = (0, 0);
    let mut star: Option<(usize, usize)> = None;
    while ti < t.len() {
        if pi < p.len() {
            match p[pi] {
                '*' => {
                    star = Some((pi, ti));
                    pi += 1;
                    continue;
                }
                '?' => {
                    pi += 1;
                    ti += 1;
                    continue;
                }
                '[' => {
                    if let Some((ok, next)) = class(&p, pi, t[ti]) {
                        if ok {
                            pi = next;
                            ti += 1;
                            continue;
                        }
                    } else if t[ti] == '[' {
                        pi += 1;
                        ti += 1;
                        continue;
                    }
                }
                c if c == t[ti] => {
                    pi += 1;
                    ti += 1;
                    continue;
                }
                _ => {}
            }
        }
        match star {
            Some((sp, st)) => {
                pi = sp + 1;
                ti = st + 1;
                star = Some((sp, st + 1));
            }
            None => return false,
        }
    }
    p[pi..].iter().all(|&c| c == '*')
}

/// A `[...]` class at `p[at]`: (matches `c`, index after it), or None if unclosed (a literal `[`).
fn class(p: &[char], at: usize, c: char) -> Option<(bool, usize)> {
    let mut i = at + 1;
    let negate = i < p.len() && p[i] == '!';
    if negate {
        i += 1;
    }
    let start = i;
    let mut ok = false;
    while i < p.len() && (p[i] != ']' || i == start) {
        if i + 2 < p.len() && p[i + 1] == '-' && p[i + 2] != ']' {
            if p[i] <= c && c <= p[i + 2] {
                ok = true;
            }
            i += 3;
        } else {
            if p[i] == c {
                ok = true;
            }
            i += 1;
        }
    }
    if i >= p.len() {
        return None;
    }
    Some((ok != negate, i + 1))
}

/// A line as the policy sees it: lowercased, spaces squeezed.
pub fn norm(line: &str) -> String {
    line.to_lowercase()
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
}
