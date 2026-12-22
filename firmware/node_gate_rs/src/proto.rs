//! Host frames, parsed and bounded before they reach the UI. Every string is cut to its limit
//! and anything outside printable ASCII becomes '?', so the screen never sees raw bytes.
//!
//! Host to node:
//!   {"state": "idle|listening|thinking|acting|asking|paused|done|error", "detail": "..."}
//!   {"say": "..."}
//!   {"ask": {"id": "<16 hex>", "code": "7F3A", "line": "...", "why": "...", "timeout_s": 30}}
//!   {"ask_end": {"id": "<same>", "result": "approved|declined|void|timeout"}}

use serde_json::{Map, Value};

use crate::mac;

pub const FRAME_MAX: usize = 1024; // longest text frame accepted from the host
pub const DETAIL_MAX: usize = 63;
pub const SAY_MAX: usize = 120;
pub const LINE_MAX: usize = 63;
pub const WHY_MAX: usize = 63;
pub const ID_LEN: usize = 16;
pub const CODE_LEN: usize = 4;
pub const JSON_DEPTH_MAX: u32 = 8; // deeper frames are refused before the parser sees them

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum State {
    Idle,
    Listening,
    Thinking,
    Acting,
    Asking,
    Paused,
    Done,
    Error,
}

const STATES: [(&str, State, &str); 8] = [
    ("idle", State::Idle, "IDLE"),
    ("listening", State::Listening, "LISTENING"),
    ("thinking", State::Thinking, "THINKING"),
    ("acting", State::Acting, "ACTING"),
    ("asking", State::Asking, "ASKING"),
    ("paused", State::Paused, "PAUSED"),
    ("done", State::Done, "DONE"),
    ("error", State::Error, "ERROR"),
];

impl State {
    pub fn word(self) -> &'static str {
        STATES.iter().find(|s| s.1 == self).map_or("?", |s| s.2)
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum End {
    Approved,
    Declined,
    Void,
    Timeout,
}

const ENDS: [(&str, End, &str); 4] = [
    ("approved", End::Approved, "APPROVED"),
    ("declined", End::Declined, "DECLINED"),
    ("void", End::Void, "VOID"),
    ("timeout", End::Timeout, "TIMED OUT"),
];

impl End {
    pub fn word(self) -> &'static str {
        ENDS.iter().find(|e| e.1 == self).map_or("?", |e| e.2)
    }
}

#[derive(Clone, Debug)]
pub struct Ask {
    pub id: String,
    pub code: String, // in capitals, the way the host prints it
    pub line: String,
    pub why: String,
    pub digest: String, // over the text as received, before any cleaning
    pub timeout_s: u16,
}

#[derive(Clone, Debug)]
pub enum Msg {
    State { state: State, detail: String },
    Say(String),
    Ask(Ask),
    AskEnd { id: String, result: End },
    // from the network code
    LinkUp,
    LinkDown,
}

/// A message and the link generation it arrived on.
#[derive(Clone, Debug)]
pub struct Envelope {
    pub epoch: u32,
    pub msg: Msg,
}

/// The C firmware read strings as C strings, which end at the first NUL (a "\u0000" escape).
/// Cutting there too keeps the text digest, and so the MAC, identical.
fn c_str(s: &str) -> &[u8] {
    let b = s.as_bytes();
    &b[..b.iter().position(|&c| c == 0).unwrap_or(b.len())]
}

/// Copy at most `max` characters: one '?' per non-ASCII UTF-8 sequence, a space for each
/// control character (tabs and newlines read as spaces).
pub fn clean(src: &[u8], max: usize) -> String {
    let mut out = String::with_capacity(max.min(src.len()));
    for &c in src {
        if out.len() >= max {
            break;
        }
        if c >= 0x80 {
            if c & 0xC0 == 0x80 {
                continue; // continuation byte: already marked
            }
            out.push('?');
        } else if c < 0x20 || c == 0x7F {
            out.push(' ');
        } else {
            out.push(c as char);
        }
    }
    out
}

fn str_of<'a>(obj: &'a Map<String, Value>, name: &str) -> Option<&'a str> {
    obj.get(name).and_then(Value::as_str)
}

pub fn id_valid(id: &[u8]) -> bool {
    id.len() == ID_LEN && id.iter().all(u8::is_ascii_hexdigit)
}

fn code_valid(c: &[u8]) -> bool {
    c.len() == CODE_LEN && c.iter().all(u8::is_ascii_alphanumeric)
}

/// The JSON parser recurses per nesting level: refuse deep frames before parsing, so a
/// "[[[[..." frame can't run the WebSocket task out of stack.
fn shallow(json: &[u8]) -> bool {
    let mut depth: i32 = 0;
    let (mut in_str, mut esc) = (false, false);
    for &ch in json {
        if in_str {
            if esc {
                esc = false;
            } else if ch == b'\\' {
                esc = true;
            } else if ch == b'"' {
                in_str = false;
            }
        } else if ch == b'"' {
            in_str = true;
        } else if ch == b'{' || ch == b'[' {
            depth += 1;
            if depth > JSON_DEPTH_MAX as i32 {
                return false;
            }
        } else if ch == b'}' || ch == b']' {
            depth -= 1;
        }
    }
    true
}

/// Parse one text frame. A frame may carry several keys; each valid one goes to `sink`.
/// Returns the number of messages produced.
pub fn parse(json: &[u8], epoch: u32, mut sink: impl FnMut(Envelope)) -> usize {
    if json.is_empty() || json.len() > FRAME_MAX || !shallow(json) {
        return 0;
    }
    // The first JSON value counts and anything after it is ignored, as cJSON did.
    let first = serde_json::Deserializer::from_slice(json).into_iter::<Value>().next();
    let Some(Ok(Value::Object(root))) = first else {
        return 0;
    };
    let mut count = 0;
    let mut emit = |msg: Msg| {
        sink(Envelope { epoch, msg });
        count += 1;
    };

    if let Some(state) = str_of(&root, "state") {
        if let Some(s) = STATES.iter().find(|s| s.0.as_bytes() == c_str(state)) {
            let detail = clean(c_str(str_of(&root, "detail").unwrap_or("")), DETAIL_MAX);
            emit(Msg::State { state: s.1, detail });
        }
    }

    if let Some(say) = str_of(&root, "say") {
        emit(Msg::Say(clean(c_str(say), SAY_MAX)));
    }

    if let Some(Value::Object(ask)) = root.get("ask") {
        let id = str_of(ask, "id").map(c_str);
        let code = str_of(ask, "code").map(c_str);
        let line = str_of(ask, "line").map(c_str);
        let why = str_of(ask, "why").map_or(&b""[..], c_str);
        // A malformed ask is ignored: no answer goes back.
        if let (Some(id), Some(code), Some(line)) = (id, code, line) {
            if id_valid(id) && code_valid(code) {
                // 5 to 120 s, 30 if missing (JSON has no NaN; clamp keeps it that way)
                let secs = ask.get("timeout_s").and_then(Value::as_f64).unwrap_or(30.0).clamp(5.0, 120.0);
                emit(Msg::Ask(Ask {
                    id: String::from_utf8_lossy(id).into_owned(),
                    code: String::from_utf8_lossy(code).to_ascii_uppercase(),
                    line: clean(line, LINE_MAX),
                    why: clean(why, WHY_MAX),
                    digest: mac::ask_digest(code, line, why),
                    timeout_s: secs as u16,
                }));
            }
        }
    }

    if let Some(Value::Object(end)) = root.get("ask_end") {
        let id = str_of(end, "id").map(c_str);
        let res = str_of(end, "result").map(c_str);
        let r = res.and_then(|r| ENDS.iter().find(|e| e.0.as_bytes() == r));
        if let (Some(id), Some(r)) = (id, r) {
            if id_valid(id) {
                emit(Msg::AskEnd { id: String::from_utf8_lossy(id).into_owned(), result: r.1 });
            }
        }
    }
    count
}
