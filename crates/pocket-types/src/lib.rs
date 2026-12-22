//! Shared types and seams for the Pocket V3 host.
//!
//! Every other crate builds on these: frames, commands, action results, the
//! session state machine, the event bus, and the four seams (frames, input,
//! brain, indicators). 

use std::sync::Arc;
use std::time::{Duration, Instant};

use async_trait::async_trait;
use bytes::Bytes;
use serde::{Deserialize, Serialize};
use tokio::sync::{broadcast, Mutex};

// ---------------------------------------------------------------------------
// Frames

/// One captured screen. `captured` is host monotonic time when the pixels were taken.
#[derive(Clone, Debug)]
pub struct Frame {
    pub jpeg: Bytes,
    pub width: u32,
    pub height: u32,
    /// The board's frame number (X-Seq): what a PV3I batch is bound to.
    pub seq: u32,
    pub captured: Instant,
    pub crc: u32,
}

impl Frame {
    pub fn size(&self) -> (u32, u32) {
        (self.width, self.height)
    }
    pub fn age(&self) -> Duration {
        self.captured.elapsed()
    }
}

// ---------------------------------------------------------------------------
// Commands (the brain's lines, parsed; see pocket-wire for the parser)

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Button {
    Left,
    Right,
    Middle,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Kind {
    Move { x: i32, y: i32 },
    Click { x: i32, y: i32, button: Button, count: u8 },
    Drag { x1: i32, y1: i32, x2: i32, y2: i32 },
    /// dx, dy in Freefall's screenshot pixels: 40 px a line, 3 lines a notch, positive dy = down.
    Scroll { x: i32, y: i32, dx: i32, dy: i32 },
    Type { text: String },
    /// Keys of one chord, lowercase as written ("ctrl", "s").
    Press { keys: Vec<String> },
    /// "ctrl", "a", or "mouse_left" / "mouse_right" / "mouse_middle".
    Hold { key: String },
    /// As Hold, plus "all".
    Release { key: String },
    Wait { ms: u32 },
    /// Accessibility-element lines (`click #3`): HID can't do them; the hands refuse.
    Element { verb: String, id: u32, text: Option<String> },
    /// `open "app"`: needs the target's OS; the hands refuse.
    Open { target: String },
    /// say, done, note, task, inspect, point: post no input.
    Noop { verb: String },
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Command {
    pub kind: Kind,
    /// The line as the brain wrote it (what the policy globs match).
    pub line: String,
}

impl Command {
    pub fn new(kind: Kind, line: impl Into<String>) -> Self {
        Command { kind, line: line.into() }
    }
    /// True for the kinds that send HID input.
    pub fn posts_input(&self) -> bool {
        matches!(
            self.kind,
            Kind::Move { .. }
                | Kind::Click { .. }
                | Kind::Drag { .. }
                | Kind::Scroll { .. }
                | Kind::Type { .. }
                | Kind::Press { .. }
                | Kind::Hold { .. }
                | Kind::Release { .. }
        )
    }
    /// The point it acts on, in frame pixels, if any.
    pub fn point(&self) -> Option<(i32, i32)> {
        match self.kind {
            Kind::Move { x, y } | Kind::Click { x, y, .. } | Kind::Scroll { x, y, .. } => Some((x, y)),
            Kind::Drag { x1, y1, .. } => Some((x1, y1)),
            _ => None,
        }
    }
    /// The line with typed text replaced by its length, for logs and the journal.
    pub fn masked(&self) -> String {
        match &self.kind {
            Kind::Type { text } => format!("type <{} characters>", text.chars().count()),
            Kind::Element { verb, id, text: Some(text) } => {
                format!("{verb} #{id} <{} characters>", text.chars().count())
            }
            _ => self.line.clone(),
        }
    }
    /// True when the line holds text to type (which `masked` hides).
    pub fn types_text(&self) -> bool {
        matches!(self.kind, Kind::Type { .. } | Kind::Element { text: Some(_), .. })
    }
}

// ---------------------------------------------------------------------------
// What became of one input command

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Status {
    /// Nothing reached the PC: safe to plan again.
    NotSent,
    /// The hands took it; no frame has shown its effect yet.
    Sent,
    /// A later frame showed the expected change.
    Confirmed,
    /// The link failed midway: it may have landed. Never resend blindly.
    Unknown,
    /// Not run because an earlier action in the batch stopped it.
    NotRun,
}

impl Status {
    pub fn as_str(&self) -> &'static str {
        match self {
            Status::NotSent => "not_sent",
            Status::Sent => "sent",
            Status::Confirmed => "confirmed",
            Status::Unknown => "unknown",
            Status::NotRun => "not_run",
        }
    }
}

/// The hands' answer for one command.
#[derive(Clone, Debug, Default)]
pub struct ActResult {
    pub ok: bool,
    /// HID reports the hands acknowledged.
    pub acted: u32,
    pub error: String,
    /// The board's newest frame number, when it said (PV3I replies).
    pub newest_seq: Option<u32>,
}

impl ActResult {
    pub fn ok(acted: u32) -> Self {
        ActResult { ok: true, acted, ..Default::default() }
    }
    pub fn fail(error: impl Into<String>) -> Self {
        ActResult { ok: false, error: error.into(), ..Default::default() }
    }
    pub fn status(&self) -> Status {
        if self.ok {
            Status::Sent
        } else if self.error.starts_with("unknown_outcome") || self.acted > 0 {
            Status::Unknown
        } else {
            Status::NotSent
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize, Default)]
pub enum Mode {
    #[default]
    #[serde(rename = "dry-run")]
    DryRun,
    #[serde(rename = "drive")]
    Drive,
}

impl Mode {
    pub fn rank(self) -> u8 {
        match self {
            Mode::DryRun => 0,
            Mode::Drive => 1,
        }
    }
    pub fn min(self, other: Mode) -> Mode {
        if self.rank() <= other.rank() { self } else { other }
    }
}

// ---------------------------------------------------------------------------
// Session state machine

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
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

impl State {
    pub fn as_str(&self) -> &'static str {
        match self {
            State::Idle => "idle",
            State::Listening => "listening",
            State::Thinking => "thinking",
            State::Acting => "acting",
            State::Asking => "asking",
            State::Paused => "paused",
            State::Done => "done",
            State::Error => "error",
        }
    }
    pub fn working(&self) -> bool {
        matches!(self, State::Thinking | State::Acting | State::Asking)
    }
    pub fn ended(&self) -> bool {
        matches!(self, State::Done | State::Idle | State::Error)
    }
    /// Every allowed move (same table as session.py).
    pub fn can_go(&self, to: State) -> bool {
        use State::*;
        match self {
            Idle => matches!(to, Listening | Thinking | Error),
            Listening => matches!(to, Thinking | Idle | Error),
            Thinking => matches!(to, Acting | Asking | Done | Paused | Idle | Error),
            Acting => matches!(to, Thinking | Asking | Done | Paused | Idle | Error),
            Asking => matches!(to, Thinking | Acting | Done | Paused | Idle | Error),
            Paused => matches!(to, Thinking | Idle | Error),
            Done => matches!(to, Idle | Listening | Thinking),
            Error => matches!(to, Idle | Listening | Thinking),
        }
    }
}

#[derive(Debug, thiserror::Error)]
#[error("illegal state change {from:?} -> {to:?}")]
pub struct IllegalTransition {
    pub from: State,
    pub to: State,
}

// ---------------------------------------------------------------------------
// Events and the bus

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Intent {
    Talk,
    Stop,
    Yes,
    No,
}

/// An approval prompt, as the nodes get it.
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct Ask {
    pub id: String,
    pub code: String,
    pub line: String,
    pub lines: Vec<String>,
    pub why: String,
    pub timeout_s: u32,
    /// First 16 hex of SHA-256(code \n line \n why): what the node's MAC covers.
    pub digest: String,
}

#[derive(Clone, Debug, PartialEq)]
pub enum Event {
    State(State, String),
    Say(String),
    Ask(Ask),
    /// result: approved | declined | void | timeout
    AskEnd { id: String, result: String },
    /// source: "node-mac" (signed by a gate node), "serial-press", "ws-press"
    Answer { id: String, ok: bool, source: String, digest: String },
    Intent(Intent),
    Error(String),
}

/// A broadcast bus: parts subscribe; nobody calls another part directly.
#[derive(Clone)]
pub struct Bus {
    tx: broadcast::Sender<Event>,
}

impl Default for Bus {
    fn default() -> Self {
        Self::new()
    }
}

impl Bus {
    pub fn new() -> Self {
        let (tx, _) = broadcast::channel(1024);
        Bus { tx }
    }
    pub fn publish(&self, e: Event) {
        let _ = self.tx.send(e); // no subscribers is fine
    }
    pub fn subscribe(&self) -> broadcast::Receiver<Event> {
        self.tx.subscribe()
    }
}

/// Where the session is. Every move is checked against the table.
pub struct Session {
    bus: Bus,
    inner: Mutex<(State, String)>,
}

impl Session {
    pub fn new(bus: Bus) -> Arc<Self> {
        Arc::new(Session { bus, inner: Mutex::new((State::Idle, String::new())) })
    }
    pub async fn state(&self) -> State {
        self.inner.lock().await.0
    }
    pub async fn detail(&self) -> String {
        self.inner.lock().await.1.clone()
    }
    pub async fn to(&self, new: State, detail: &str) -> Result<(), IllegalTransition> {
        let mut g = self.inner.lock().await;
        if new == g.0 {
            if !detail.is_empty() && detail != g.1 {
                g.1 = detail.to_string();
                self.bus.publish(Event::State(new, g.1.clone()));
            }
            return Ok(());
        }
        if !g.0.can_go(new) {
            return Err(IllegalTransition { from: g.0, to: new });
        }
        *g = (new, detail.to_string());
        self.bus.publish(Event::State(new, detail.to_string()));
        Ok(())
    }
    /// Move if the table allows it; otherwise stay. For cleanup paths.
    pub async fn try_to(&self, new: State, detail: &str) -> bool {
        self.to(new, detail).await.is_ok()
    }
}

// ---------------------------------------------------------------------------
// Seams

#[async_trait]
pub trait FrameSource: Send + Sync {
    async fn start(&self) -> anyhow_like::Result<()>;
    async fn stop(&self);
    /// The newest frame captured after `after`, or None on timeout.
    async fn next_frame(&self, after: Option<Instant>, timeout: Duration) -> Option<Frame>;
    fn features(&self) -> serde_json::Value;
}

#[async_trait]
pub trait InputSink: Send + Sync {
    async fn start(&self) -> anyhow_like::Result<()>;
    async fn stop(&self);
    /// `bound` is the frame the command was planned on. Hands that can let the
    /// board refuse it when that frame is stale (PV3I); others ignore it.
    async fn run(&self, cmd: &Command, frame_size: (u32, u32), mode: Mode, bound: Option<&Frame>) -> ActResult;
    /// Let go of every key and button. Returns the names of what was held.
    async fn release_all(&self) -> anyhow_like::Result<Vec<String>>;
}

#[async_trait]
pub trait Indicator: Send + Sync {
    /// Listen on the bus for State/Say/Ask/AskEnd; publish Intent and Answer.
    async fn start(&self, bus: Bus, gestures: std::collections::HashMap<String, Intent>) -> anyhow_like::Result<()>;
    async fn stop(&self);
}

/// Where the actions layer writes before it sends (the write-ahead journal).
pub trait JournalSink: Send + Sync {
    /// Record a command about to be sent; returns its row id.
    fn before(&self, cmd: &Command, frame: Option<&Frame>) -> i64;
    fn after(&self, row: i64, status: Status, error: &str);
    /// Save a frame into the task folder, with a crosshair at `point`.
    fn frame(&self, frame: &Frame, tag: &str, point: Option<(i32, i32)>);
    fn trace(&self, record: serde_json::Value);
}

/// One spelling for every way to write the same keys: "press cmd+shift+r",
/// "hotkey Shift+Win+R" and "press win+shift+r" are one line. None: not a key line,
/// or one with wildcards in it.
pub fn same_keys(line: &str) -> Option<String> {
    let text = line.to_lowercase().split_whitespace().collect::<Vec<_>>().join(" ");
    let (verb, keys) = text.split_once(' ')?;
    let verb = match verb {
        "press" | "key" | "hotkey" | "keypress" => "press",
        "hold" => "hold",
        _ => return None,
    };
    if keys.contains(['*', '?', '[']) {
        return None;
    }
    let mut all: Vec<&str> = keys
        .split(['+', ' '])
        .filter(|k| !k.is_empty())
        .map(|k| match k {
            "control" => "ctrl",
            "option" | "opt" => "alt",
            "gui" | "cmd" | "command" | "super" | "meta" | "windows" => "win",
            "return" => "enter",
            "esc" => "escape",
            "del" => "delete",
            k => k,
        })
        .collect();
    let rank = |k: &str| ["ctrl", "shift", "alt", "win"].iter().position(|m| *m == k).unwrap_or(9);
    all.sort_by_key(|k| (rank(k), k.to_string()));
    all.dedup();
    Some(format!("{verb} {}", all.join("+")))
}

/// What the PC's own screen shows where an action would land, read on this machine.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Seen {
    /// The words on the control. Empty: nothing readable (an icon, a picture, Arabic).
    pub text: String,
    /// In a longer run of text, the one word at the point: a link in a sentence.
    pub word: String,
    /// The words around it, read when the control's own don't say enough ("OK").
    pub around: String,
    /// The control's box in frame pixels (x0, y0, x1, y1), when it has a shape of its own.
    pub control: Option<(i32, i32, i32, i32)>,
    /// Words at the left of a much wider box: an input field or a list row.
    pub row: bool,
    /// Something is drawn there. False: an empty box or bare background.
    pub ink: bool,
    /// Where those words stand (x0, y0, x1, y1).
    pub area: Option<(i32, i32, i32, i32)>,
}

/// One line of text on the screen, in frame pixels (x0, y0, x1, y1).
#[derive(Clone, Debug, PartialEq)]
pub struct TextLine {
    pub text: String,
    pub conf: f32,
    pub area: (i32, i32, i32, i32),
}

/// Where the mouse pointer turned out to be after a move.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PointerSeen {
    OnTarget,
    Elsewhere { x: i32, y: i32 },
    /// Nothing that looks like a pointer moved.
    Unseen,
}

/// Says, from a control's own words, whether the words around it matter too.
pub type WantsMore = fn(&str) -> bool;

/// Reads the target's screen with no model call: the words under a click, and
/// where the pointer is. The gate trusts this, never the model's own name for
/// what it clicks.
#[async_trait]
pub trait ScreenReader: Send + Sync {
    /// What is at `at` (frame pixels). `more` says, from the control's own
    /// words, whether the words around it matter too. None: the frame can't be read.
    async fn target(&self, frame: &Frame, at: (i32, i32), more: WantsMore) -> Option<Seen>;
    /// Every line of text on the frame, or inside `area`.
    async fn lines(&self, frame: &Frame, area: Option<(i32, i32, i32, i32)>) -> Option<Vec<TextLine>>;
    /// Compare a frame from before a move with one after it.
    async fn pointer(&self, before: &Frame, after: &Frame, to: (i32, i32), from: Option<(i32, i32)>) -> PointerSeen;
    /// True when the pixels inside `area` differ between two frames.
    async fn differs(&self, a: &Frame, b: &Frame, area: (i32, i32, i32, i32)) -> bool;
    /// True when the control at `at` on `planned` is still there on `now`, saying the same.
    /// `pointer`: the mouse pointer stands there on `now`, so what it covers doesn't count,
    /// and neither does a button that lights up under it.
    async fn same(&self, planned: &Frame, now: &Frame, at: (i32, i32), _pointer: Option<(i32, i32)>, more: WantsMore) -> bool {
        let (w, h) = (planned.width as i32, planned.height as i32);
        if (planned.width, planned.height) != (now.width, now.height) {
            return false;
        }
        if !self.differs(planned, now, (at.0 - w / 40, at.1 - h / 45, at.0 + w / 40, at.1 + h / 45)).await {
            return true;
        }
        match (self.target(planned, at, more).await, self.target(now, at, more).await) {
            (Some(a), Some(b)) => a.control == b.control && !a.text.trim().is_empty() && a.text == b.text,
            _ => false,
        }
    }
}

/// What a second model said about a control, seeing only its picture.
#[derive(Clone, Debug, PartialEq)]
pub enum Look {
    /// It looks harmless; what it seems to be.
    Harmless(String),
    /// It sends, pays, deletes or the like; what it seems to be.
    Risky(String),
}

/// A second pair of eyes for controls with no readable words. It gets a close-up
/// and nothing else: not the task, not what the first model called the control.
#[async_trait]
pub trait SecondLook: Send + Sync {
    /// None: no clear answer (then a person decides).
    async fn look(&self, frame: &Frame, at: (i32, i32), control: Option<(i32, i32, i32, i32)>) -> Option<Look>;
}

/// A tiny error alias so this crate needs no anyhow.
pub mod anyhow_like {
    pub type Error = Box<dyn std::error::Error + Send + Sync + 'static>;
    pub type Result<T> = std::result::Result<T, Error>;
}
