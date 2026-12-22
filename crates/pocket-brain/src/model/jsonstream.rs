//! An incremental JSON reader for streamed model replies.
//!
//! The model's reply is one object like `{"actions": [{...}, {...}], "note": "..."}`,
//! arriving a few tokens at a time. [`ItemStream`] yields each complete object
//! of one top-level array (by default `actions`) the moment its closing brace
//! arrives, so the first action can start while the model is still writing
//! the rest.

use serde_json::Value;

/// Finds complete items of one top-level array in text that arrives in pieces.
#[derive(Debug)]
pub struct ItemStream {
    key: String,
    text: String,
    /// Bytes of `text` already scanned.
    pos: usize,
    depth: usize,
    in_string: bool,
    escape: bool,
    /// Byte range of the last string seen at depth 1 (a key or a value).
    last_string: Option<(usize, usize)>,
    string_start: usize,
    /// The key whose value starts next, at depth 1.
    key_now: Option<String>,
    /// Depth of the array we watch, while inside it.
    array_depth: Option<usize>,
    item_start: Option<usize>,
    started: bool,
}

impl ItemStream {
    pub fn new(key: &str) -> ItemStream {
        ItemStream {
            key: key.to_string(),
            text: String::new(),
            pos: 0,
            depth: 0,
            in_string: false,
            escape: false,
            last_string: None,
            string_start: 0,
            key_now: None,
            array_depth: None,
            item_start: None,
            started: false,
        }
    }

    /// Everything fed so far.
    pub fn text(&self) -> &str {
        &self.text
    }

    /// Add a piece of text; returns the items it completed, in order.
    pub fn feed(&mut self, piece: &str) -> Vec<Value> {
        self.text.push_str(piece);
        let mut out = Vec::new();
        let bytes = self.text.as_bytes();
        let mut i = self.pos;
        while i < bytes.len() {
            let c = bytes[i];
            if self.in_string {
                if self.escape {
                    self.escape = false;
                } else if c == b'\\' {
                    self.escape = true;
                } else if c == b'"' {
                    self.in_string = false;
                    if self.depth == 1 {
                        self.last_string = Some((self.string_start, i));
                    }
                }
                i += 1;
                continue;
            }
            match c {
                b'"' => {
                    self.in_string = true;
                    self.string_start = i + 1;
                }
                b':' if self.depth == 1 => {
                    self.key_now = self
                        .last_string
                        .take()
                        .map(|(a, b)| self.text[a..b].to_string());
                }
                b',' if self.depth == 1 => self.key_now = None,
                b'{' | b'[' => {
                    if !self.started && c == b'{' {
                        self.started = true;
                    }
                    if self.started {
                        self.depth += 1;
                        if c == b'['
                            && self.depth == 2
                            && self.key_now.as_deref() == Some(self.key.as_str())
                        {
                            self.array_depth = Some(2);
                        } else if c == b'{' && self.array_depth == Some(self.depth - 1) {
                            self.item_start = Some(i);
                        }
                    }
                }
                b'}' | b']' if self.started && self.depth > 0 => {
                    if c == b'}' && self.array_depth == Some(self.depth - 1) {
                        if let Some(s) = self.item_start.take() {
                            if let Ok(v) = serde_json::from_str::<Value>(&self.text[s..=i]) {
                                out.push(v);
                            }
                        }
                    }
                    if c == b']' && self.array_depth == Some(self.depth) {
                        self.array_depth = None;
                    }
                    self.depth -= 1;
                }
                _ => {}
            }
            i += 1;
        }
        self.pos = i;
        out
    }
}
