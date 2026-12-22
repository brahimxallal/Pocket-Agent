//! The board's frame stream: multipart/x-mixed-replace parts with Content-Length,
//! and the mapping from the board's microsecond clock to host time.

use std::collections::HashMap;
use std::sync::OnceLock;
use std::time::{Duration, Instant};

use memchr::memmem;

/// Most a part may hold; also how much stream may pass with no boundary.
pub const MAX_PART: usize = 4 * 1024 * 1024;

/// One part: lowercase header names, and the body.
pub type Part = (HashMap<String, String>, Vec<u8>);

/// Incremental parser for multipart/x-mixed-replace parts with Content-Length.
/// Feed it any split of the stream; it returns each part once it is whole.
pub struct MultipartReader {
    marker: Vec<u8>,
    buf: Vec<u8>,
}

impl MultipartReader {
    pub fn new(boundary: &str) -> Self {
        MultipartReader { marker: [b"--", boundary.as_bytes()].concat(), buf: Vec::with_capacity(256 * 1024) }
    }

    pub fn feed(&mut self, data: &[u8]) -> Result<Vec<Part>, String> {
        self.buf.extend_from_slice(data);
        let mut parts = Vec::new();
        let mut at = 0usize;
        let result = loop {
            let rest = &self.buf[at..];
            let Some(start) = memmem::find(rest, &self.marker) else {
                if rest.len() > MAX_PART {
                    break Err("no boundary in 4 MB of stream".to_string());
                }
                break Ok(());
            };
            let Some(head_end) = memmem::find(&rest[start..], b"\r\n\r\n").map(|i| i + start) else {
                break Ok(());
            };
            let mut headers = HashMap::new();
            for line in rest[start + self.marker.len()..head_end].split(|b| *b == b'\n') {
                let line: String = line.iter().map(|&b| b as char).collect(); // latin-1
                if let Some((k, v)) = line.split_once(':') {
                    headers.insert(k.trim().to_ascii_lowercase(), v.trim().to_string());
                }
            }
            let Some(len) = headers.get("content-length") else {
                break Err("part without Content-Length".to_string());
            };
            let n: usize = match len.parse::<i64>() {
                Ok(n) if (0..=MAX_PART as i64).contains(&n) => n as usize,
                Ok(_) => break Err("part too large".to_string()),
                Err(_) => break Err(format!("bad Content-Length {len:?}")),
            };
            let body_start = head_end + 4;
            if rest.len() < body_start + n {
                break Ok(());
            }
            parts.push((headers, rest[body_start..body_start + n].to_vec()));
            at += body_start + n;
        };
        self.buf.drain(..at);
        result.map(|_| parts)
    }
}

fn epoch() -> Instant {
    static EPOCH: OnceLock<Instant> = OnceLock::new();
    *EPOCH.get_or_init(Instant::now)
}

/// Seconds since a fixed host instant.
pub fn host_secs(t: Instant) -> f64 {
    t.saturating_duration_since(epoch()).as_secs_f64()
}

/// Maps the board's microsecond clock to host monotonic time. The smallest
/// (host receive - board time) seen is the best offset: that frame waited
/// least in transit. Made fresh for every stream connection, and reset when
/// the board's clock goes backwards (a reboot).
pub struct BoardClock {
    offset: Option<f64>,
    last_us: Option<u64>,
}

impl Default for BoardClock {
    fn default() -> Self {
        epoch(); // fixed before any receive time it is compared with
        BoardClock { offset: None, last_us: None }
    }
}

impl BoardClock {
    pub fn host_time(&mut self, board_us: u64, received: Instant) -> Instant {
        if self.last_us.is_some_and(|last| board_us < last) {
            self.offset = None;
        }
        self.last_us = Some(board_us);
        let board = board_us as f64 / 1e6;
        let guess = host_secs(received) - board;
        if self.offset.is_none_or(|o| guess < o) {
            self.offset = Some(guess);
        }
        let t = board + self.offset.unwrap_or(guess);
        // Never later than it arrived.
        (epoch() + Duration::from_secs_f64(t.max(0.0))).min(received)
    }
}
