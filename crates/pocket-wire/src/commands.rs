//! Parse the brain's command lines into typed commands.
//!
//! A port of Freefall's own parser (clients/core/src/lines.rs), by way of the
//! earlier Python host, so a line means here exactly what the brain
//! checked: the same verb aliases (`hotkey`, `doubleclick`, `write`...), the
//! same quoting and escapes, the same limits, and an error for anything
//! unknown. Lines that post no input (say, done, note, task, inspect, point)
//! become `Noop`. Element lines (`click #3`) and `open` need the target PC's
//! accessibility API, which HID can't reach, so they parse to kinds the hands
//! refuse with a clear error instead of pretending they ran.

use pocket_types::{Button, Command, Kind};

use crate::pystr;

pub const MAX_TYPE_CHARS: usize = 2_000;
pub const MAX_WAIT_MS: i64 = 10_000;
pub const MAX_OPEN_CHARS: usize = 200;

const NO_INPUT: [&str; 6] = ["inspect", "say", "done", "note", "task", "point"];

/// A line the parser refuses, with the reason.
#[derive(Clone, Debug, PartialEq, Eq, thiserror::Error)]
#[error("{0}")]
pub struct BadCommand(pub String);

fn bad<T>(msg: impl Into<String>) -> Result<T, BadCommand> {
    Err(BadCommand(msg.into()))
}

fn alias(word: &str) -> &str {
    match word {
        "doubleclick" | "double_click" | "dblclick" => "double",
        "rightclick" | "right_click" => "click",
        "mouse_move" | "hover" => "move",
        "key" | "hotkey" | "keypress" => "press",
        "sleep" => "wait",
        "finish" => "done",
        "write" => "type",
        w => w,
    }
}

fn tokens(rest: &str) -> Vec<&str> {
    rest.split(|c: char| c == ',' || pystr::is_space(c)).filter(|t| !t.is_empty()).collect()
}

/// `-?\d+(\.\d+)?` with Python's Unicode `\d`, rewritten in ASCII digits.
fn number_text(t: &str) -> Option<String> {
    let mut out = String::with_capacity(t.len());
    let mut chars = t.chars().peekable();
    if chars.peek() == Some(&'-') {
        out.push('-');
        chars.next();
    }
    let mut digits = 0;
    let mut frac: Option<usize> = None;
    for c in chars {
        if let Some(v) = pystr::decimal_value(c) {
            out.push(char::from_digit(v, 10)?);
            match frac.as_mut() {
                Some(n) => *n += 1,
                None => digits += 1,
            }
        } else if c == '.' && frac.is_none() && digits > 0 {
            out.push('.');
            frac = Some(0);
        } else {
            return None;
        }
    }
    if digits == 0 || frac == Some(0) {
        return None;
    }
    Some(out)
}

/// A whole or decimal number in the i32 range, rounded half to even. No exponents.
fn int(tokens: &[&str], i: usize) -> Result<i32, BadCommand> {
    let Some(t) = tokens.get(i) else { return bad("missing number") };
    let Some(text) = number_text(t) else { return bad("not a number") };
    let n = text.parse::<f64>().map_err(|_| BadCommand("not a number".into()))?.round_ties_even();
    if !(-2_147_483_648.0..2_147_483_648.0).contains(&n) {
        return bad("number out of range");
    }
    Ok(n as i32)
}

fn is_quoted(s: &str) -> bool {
    let mut it = s.chars();
    match (it.next(), it.next_back()) {
        (Some(a), Some(b)) => (a == '"' || a == '\'') && a == b,
        _ => false,
    }
}

/// Quoted text with `\\ \" \' \n \t` escapes, or the text as written.
/// An unknown escape stays as it is, so the hands type exactly what was checked.
pub fn unquote(s: &str) -> Result<String, BadCommand> {
    let s = pystr::strip(s);
    let Some(quote) = s.chars().next().filter(|c| *c == '"' || *c == '\'') else {
        return Ok(s.to_string());
    };
    let (mut escaped, mut closed) = (false, false);
    for c in s.chars().skip(1) {
        if !escaped && c == quote {
            closed = true;
            break;
        }
        escaped = !escaped && c == '\\';
    }
    if !closed {
        return bad("unterminated string");
    }
    if !is_quoted(s) {
        return Ok(s.to_string());
    }
    let body: Vec<char> = s.chars().collect();
    let body = &body[1..body.len() - 1];
    let mut out = String::with_capacity(s.len());
    let mut i = 0;
    while i < body.len() {
        let c = body[i];
        i += 1;
        if c != '\\' {
            out.push(c);
            continue;
        }
        if i == body.len() {
            out.push('\\');
            break;
        }
        let n = body[i];
        i += 1;
        match n {
            'n' => out.push('\n'),
            't' => out.push('\t'),
            '"' | '\'' | '\\' => out.push(n),
            _ => {
                out.push('\\');
                out.push(n);
            }
        }
    }
    Ok(out)
}

fn typed(text: String) -> Result<String, BadCommand> {
    if text.is_empty() {
        return bad("type needs text");
    }
    if pystr::len(&text) > MAX_TYPE_CHARS {
        return bad("text too long");
    }
    Ok(text)
}

fn combo(rest: &str) -> Result<Vec<String>, BadCommand> {
    if !rest.contains('+') {
        let toks = tokens(rest);
        let Some(first) = toks.first() else { return bad("missing key") };
        return Ok(vec![pystr::lower(first)]);
    }
    let text = pystr::lower(&pystr::split(rest).concat());
    let mut keys: Vec<String> = text.split('+').map(str::to_string).collect();
    if text.ends_with("++") {
        keys.truncate(keys.len() - 2);
        keys.push("+".into());
    }
    if keys.iter().any(String::is_empty) {
        return bad("empty key in combo");
    }
    Ok(keys)
}

/// `#(\d+)(?!\w)\s*(.*)$`: the element id and what follows it.
fn element_parts(rest: &str) -> Option<(u64, &str)> {
    let after = rest.strip_prefix('#')?;
    let mut n: u64 = 0;
    let mut end = 0;
    for (i, c) in after.char_indices() {
        match pystr::decimal_value(c) {
            Some(v) => {
                n = n.saturating_mul(10).saturating_add(v as u64);
                end = i + c.len_utf8();
            }
            None => break,
        }
    }
    if end == 0 {
        return None;
    }
    let tail = &after[end..];
    if tail.chars().next().is_some_and(pystr::is_word) {
        return None;
    }
    Some((n, tail.trim_start_matches(pystr::is_space)))
}

fn element(verb: &str, right: bool, rest: &str, line: &str) -> Result<Command, BadCommand> {
    let Some((n, tail)) = element_parts(rest).filter(|(n, _)| (1..=100_000).contains(n)) else {
        return bad("bad element id");
    };
    let id = n as u32;
    let tail = pystr::strip(tail);
    if verb == "type" {
        if !is_quoted(tail) {
            return bad("type #N needs quoted text");
        }
        let text = typed(unquote(tail)?)?;
        return Ok(Command::new(Kind::Element { verb: "type".into(), id, text: Some(text) }, line));
    }
    if right || !tail.is_empty() {
        return bad(format!("{verb} #N takes no options"));
    }
    Ok(Command::new(Kind::Element { verb: verb.into(), id, text: None }, line))
}

/// Parse one line the way Freefall does. The line is kept, stripped, for the
/// policy globs and the journal.
pub fn parse(line: &str) -> Result<Command, BadCommand> {
    let line = pystr::strip(line);
    let word_end = line.find(|c: char| !(c.is_ascii_alphabetic() || c == '_')).unwrap_or(line.len());
    let (word, rest) = line.split_at(word_end);
    if rest.chars().next().is_some_and(|c| pystr::is_alnum(c) || c == '_') {
        let first = pystr::split(line).first().copied().unwrap_or("");
        return bad(format!("unknown verb {first}"));
    }
    let word = word.to_ascii_lowercase();
    let right = word == "rightclick" || word == "right_click";
    let verb = alias(&word);
    let rest = pystr::strip(rest);
    if verb == "focus" || (matches!(verb, "press" | "click" | "type") && rest.starts_with('#')) {
        return element(verb, right, rest, line);
    }
    let quoted = rest.strip_prefix(':').unwrap_or(rest);
    let toks = tokens(rest);
    let cmd = |kind| Ok(Command::new(kind, line));
    match verb {
        "move" => cmd(Kind::Move { x: int(&toks, 0)?, y: int(&toks, 1)? }),
        "click" => {
            let (x, y) = (int(&toks, 0)?, int(&toks, 1)?);
            let mut button = if right { Button::Right } else { Button::Left };
            let mut count = 1;
            for t in toks.iter().skip(2) {
                let t = pystr::lower(t);
                match t.as_str() {
                    "left" => button = Button::Left,
                    "right" => button = Button::Right,
                    "middle" => button = Button::Middle,
                    "x1" => count = 1,
                    "x2" => count = 2,
                    "x3" => count = 3,
                    _ => return bad(format!("unknown click option {t}")),
                }
            }
            cmd(Kind::Click { x, y, button, count })
        }
        "double" => cmd(Kind::Click { x: int(&toks, 0)?, y: int(&toks, 1)?, button: Button::Left, count: 2 }),
        "drag" => cmd(Kind::Drag { x1: int(&toks, 0)?, y1: int(&toks, 1)?, x2: int(&toks, 2)?, y2: int(&toks, 3)? }),
        "scroll" => cmd(Kind::Scroll { x: int(&toks, 0)?, y: int(&toks, 1)?, dx: int(&toks, 2)?, dy: int(&toks, 3)? }),
        "type" => cmd(Kind::Type { text: typed(unquote(quoted)?)? }),
        "press" => cmd(Kind::Press { keys: combo(rest)? }),
        "hold" | "release" => {
            let Some(first) = toks.first() else { return bad("missing key") };
            let mut key = pystr::lower(first);
            if key == "mouse" {
                let button = toks.get(1).map(|t| pystr::lower(t)).unwrap_or_else(|| "left".into());
                if !matches!(button.as_str(), "left" | "right" | "middle") {
                    return bad(format!("unknown mouse button {}", pystr::repr(&button)));
                }
                key = format!("mouse_{button}");
            }
            if verb == "hold" {
                cmd(Kind::Hold { key })
            } else {
                cmd(Kind::Release { key })
            }
        }
        "wait" => {
            let ms = int(&toks, 0)?;
            if !(0..=MAX_WAIT_MS).contains(&(ms as i64)) {
                return bad("wait out of range");
            }
            cmd(Kind::Wait { ms: ms as u32 })
        }
        "open" => {
            let target = unquote(quoted)?;
            if pystr::strip(&target).is_empty()
                || pystr::len(&target) > MAX_OPEN_CHARS
                || target.chars().any(|c| (c as u32) < 32 || c as u32 == 127)
            {
                return bad("open needs an app or folder name");
            }
            cmd(Kind::Open { target })
        }
        v if NO_INPUT.contains(&v) => cmd(Kind::Noop { verb: v.into() }),
        "" => bad("empty line"),
        v => bad(format!("unknown verb {v}")),
    }
}

/// The Python kind name of a command ("move", "click", ... "noop").
pub fn kind_name(kind: &Kind) -> &'static str {
    match kind {
        Kind::Move { .. } => "move",
        Kind::Click { .. } => "click",
        Kind::Drag { .. } => "drag",
        Kind::Scroll { .. } => "scroll",
        Kind::Type { .. } => "type",
        Kind::Press { .. } => "press",
        Kind::Hold { .. } => "hold",
        Kind::Release { .. } => "release",
        Kind::Wait { .. } => "wait",
        Kind::Element { .. } => "element",
        Kind::Open { .. } => "open",
        Kind::Noop { .. } => "noop",
    }
}
