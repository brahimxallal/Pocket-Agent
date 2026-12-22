//! The gate between the brain and the hands: rules, the floor, and approvals.
//!
//! Three layers, checked in this order:
//!
//! 1. The rules from pocket.toml and skill packs (deny, ask, allow globs).
//! 2. The floor: actions that always ask, even in Fully Autonomous mode (see `floor`).
//!    Before a click it reads the control on the screen itself (see `screen`), so
//!    what the model calls a button can't get it past the floor.
//! 3. The mode: by default every batch asks; with `autonomous = true` only the
//!    floor and the rules' `ask` do.
//!
//! An approval is bound to one batch on one frame (NOCA's idea). The node shows a
//! 4-letter code made from the batch, the frame and a random id, and only a press
//! on a node that holds the approval key can answer: the node's HMAC covers the
//! id and a digest of the exact text it showed, and the nodes adapter checks it
//! before it publishes the answer. After the press the gate waits for a frame
//! taken after the answer: if the screen changed where the batch acts, or no new
//! frame comes, the approval is void and nothing is sent.
//!
//! One ask at a time: a second batch waits for the first to be decided.

use std::str::FromStr;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex, Weak};
use std::time::{Duration, Instant};

use async_trait::async_trait;
use pocket_eyes::{Eyes, Rect};
use pocket_types::{
    anyhow_like, same_keys, ActResult, Ask, Bus, Command, Event, Frame, InputSink, Intent, Kind, Look, Mode,
    ScreenReader, SecondLook, Seen, Session, State,
};
use tokio::sync::{broadcast, oneshot};
use tokio::task::JoinHandle;

use crate::approval::{ask_code, ask_digest, new_ask_id};
use crate::floor::{floor_reason, glob_match, norm, KeyState};
use crate::screen::{harmless, is_search, mentions_risk, needs_around, readable, screen_reason};

/// What the rules say about one line.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Decision {
    Deny,
    Ask,
    Allow,
}

/// The policy as the gate sees it (pocket-wire's Policy implements this).
pub trait Rules: Send + Sync {
    /// (deny | ask | allow, the rule that matched).
    fn decide(&self, line: &str) -> (Decision, String);
    /// The highest mode the rules allow.
    fn max_mode(&self) -> Mode;
}

/// No rules: every line is allowed, up to drive mode.
pub struct AllowAll;

impl Rules for AllowAll {
    fn decide(&self, _line: &str) -> (Decision, String) {
        (Decision::Allow, String::new())
    }
    fn max_mode(&self) -> Mode {
        Mode::Drive
    }
}

/// One planned action: the command, what the brain said it aims at, and where.
#[derive(Clone, Debug)]
pub struct Planned {
    pub command: Command,
    /// What the brain said it aims at ("Save button").
    pub label: String,
    /// Where on screen it acts, for the recheck.
    pub rect: Option<Rect>,
    /// A reason the caller has to ask a person about this one, whatever it is.
    pub ask: Option<&'static str>,
}

impl Planned {
    pub fn new(command: Command) -> Planned {
        Planned {
            command,
            label: String::new(),
            rect: None,
            ask: None,
        }
    }
    pub fn label(mut self, label: impl Into<String>) -> Planned {
        self.label = label.into();
        self
    }
    pub fn rect(mut self, rect: Option<Rect>) -> Planned {
        self.rect = rect;
        self
    }
}

#[derive(Clone, Debug, Default)]
pub struct Verdict {
    pub ok: bool,
    pub reason: String,
    pub asked: bool,
    pub reasons: Vec<String>,
    /// A frame taken after the approval, when one was needed.
    pub fresh: Option<Frame>,
    /// How many commands of the batch this covers. The batch ends at its first
    /// risky action, so a person never approves something the node didn't show.
    pub covers: usize,
}

impl Verdict {
    fn yes(covers: usize) -> Verdict {
        Verdict {
            ok: true,
            covers,
            ..Default::default()
        }
    }
    fn no(reason: impl Into<String>) -> Verdict {
        Verdict {
            ok: false,
            reason: reason.into(),
            ..Default::default()
        }
    }
}

/// In autonomous mode: ask or allow clicks with no named target.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum UnlabeledClicks {
    Ask,
    Allow,
}

impl FromStr for UnlabeledClicks {
    type Err = String;
    fn from_str(s: &str) -> Result<Self, String> {
        match s {
            "ask" => Ok(UnlabeledClicks::Ask),
            "allow" => Ok(UnlabeledClicks::Allow),
            _ => Err("[gate] unlabeled_clicks is ask or allow".into()),
        }
    }
}

/// In autonomous mode: a click on something with no readable words (an icon).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Icons {
    /// A second model looks at a close-up of it; anything but a clear "harmless" asks.
    Look,
    /// Always ask.
    Ask,
    /// Never ask. The floor can't see these clicks then.
    Allow,
}

impl FromStr for Icons {
    type Err = String;
    fn from_str(s: &str) -> Result<Self, String> {
        match s {
            "look" => Ok(Icons::Look),
            "ask" => Ok(Icons::Ask),
            "allow" => Ok(Icons::Allow),
            _ => Err("[gate] icons is look, ask or allow".into()),
        }
    }
}

/// What the gate reads the screen with.
#[derive(Clone, Default)]
pub struct Screen {
    pub reader: Option<Arc<dyn ScreenReader>>,
    /// Asked about icons, when the brain has a model to ask.
    pub second: Option<Arc<dyn SecondLook>>,
}

#[derive(Clone, Debug)]
pub struct GateOptions {
    pub autonomous: bool,
    pub timeout_s: f64,
    /// Who may answer; "serial-press" adds a wired eyes node.
    pub approvers: Vec<String>,
    pub recheck: bool,
    /// More globs that always ask, on top of the built-in floor.
    pub extra_floor: Vec<String>,
    pub unlabeled_clicks: UnlabeledClicks,
    pub icons: Icons,
    /// The same for a button whose words are not known to be harmless.
    pub unknown: Icons,
    /// The same for a link, a menu line or a row in a list.
    pub links: Icons,
}

impl Default for GateOptions {
    fn default() -> Self {
        GateOptions {
            autonomous: false,
            timeout_s: 30.0,
            approvers: vec!["node-mac".into()],
            recheck: true,
            extra_floor: Vec::new(),
            unlabeled_clicks: UnlabeledClicks::Ask,
            icons: Icons::Look,
            unknown: Icons::Look,
            links: Icons::Look,
        }
    }
}

#[derive(Default)]
struct Judged {
    denied: String,
    reason: String,
    name: String,
    /// The click goes into a search box.
    search: bool,
}

#[derive(Default)]
struct Boxes {
    /// The last click, as parts of the screen.
    at: Option<(f64, f64)>,
    typed: Vec<((f64, f64), String)>,
    /// Clicks the screen showed to be in a search box, in the points they were planned with.
    search: std::collections::VecDeque<(i32, i32)>,
}

struct OpenAsk {
    id: String,
    digest: String,
    tx: Option<oneshot::Sender<bool>>,
}

/// Seen from Freefall or MCP it is an InputSink (one command at a time);
/// the V3 actions layer calls review() once per batch and then the raw hands.
pub struct Gate {
    hands: Arc<dyn InputSink>,
    rules: Arc<dyn Rules>,
    bus: Bus,
    session: Arc<Session>,
    eyes: Option<Arc<Eyes>>,
    o: GateOptions,
    extra: Vec<String>,
    keys: Mutex<KeyState>,
    screen: Mutex<Screen>,
    /// The last few texts Pocket typed, so the words of its own typing never
    /// show up as "what the screen says". Kept in memory only.
    typed: Mutex<std::collections::VecDeque<String>>,
    /// Words the second look called harmless, and where they stood, so each is
    /// asked about once per task.
    known: Mutex<std::collections::HashSet<(String, i32, i32)>>,
    /// What went into which box in this task: the box is known by the click before it.
    boxes: Mutex<Boxes>,
    /// Bumped by every stop; the actor checks it between parts.
    stops: AtomicU64,
    open: Mutex<Option<OpenAsk>>,
    one_at_a_time: tokio::sync::Mutex<()>,
    listener: Mutex<Option<JoinHandle<()>>>,
}

impl Drop for Gate {
    fn drop(&mut self) {
        if let Some(h) = self.listener.lock().unwrap().take() {
            h.abort();
        }
    }
}

fn first(s: &str, n: usize) -> &str {
    match s.char_indices().nth(n) {
        Some((i, _)) => &s[..i],
        None => s,
    }
}

/// A pattern about keys holds however the keys are written.
fn same_line(pattern: &str, line: &str) -> bool {
    same_keys(line).is_some_and(|k| glob_match(pattern, &k) || same_keys(pattern).as_ref() == Some(&k))
}

/// The node's screen: two lines of 21 characters, broken at a space unless that
/// wastes half the line (its `wrap`). True when nothing would be cut off.
fn fits(text: &str) -> bool {
    const COLS: usize = 21;
    let mut rest: Vec<u8> = text.bytes().collect();
    for _ in 0..2 {
        while rest.first() == Some(&b' ') {
            rest.remove(0);
        }
        let mut take = rest.len().min(COLS);
        if rest.len() > COLS {
            if let Some(cut) = (0..=COLS).rev().find(|&i| rest[i] == b' ').filter(|c| *c > COLS / 2) {
                take = cut;
            }
        }
        rest.drain(..take);
    }
    rest.iter().all(|b| *b == b' ')
}

/// The line a node shows for a batch, short enough that its small screen holds
/// all of it: the first risky line, masked, named by its label (`click "Delete all"`),
/// else the first line; then how many more lines the batch holds.
pub fn ask_line(posts: &[&Planned], risky: Option<usize>) -> String {
    let Some(p) = posts.get(risky.unwrap_or(0)) else {
        return String::new();
    };
    let more = if posts.len() > 1 { format!(" +{}", posts.len() - 1) } else { String::new() };
    let masked = p.command.masked();
    let label = p.label.trim();
    let named = !label.is_empty() && matches!(p.command.kind, Kind::Click { .. } | Kind::Drag { .. });
    let (head, body, tail) = if named {
        (format!("{} \"", masked.split_whitespace().next().unwrap_or("")), label, "\"")
    } else {
        (String::new(), masked.as_str(), "")
    };
    let whole = format!("{head}{body}{tail}{more}");
    if fits(&whole) {
        return whole;
    }
    (1..body.chars().count())
        .rev()
        .map(|n| format!("{head}{}..{tail}{more}", first(body, n).trim_end()))
        .find(|t| fits(t))
        .unwrap_or_else(|| first(&whole, 21).to_string())
}

impl Gate {
    /// Needs a tokio runtime: it listens on the bus for answers and stops.
    pub fn new(
        hands: Arc<dyn InputSink>,
        rules: Arc<dyn Rules>,
        bus: Bus,
        session: Arc<Session>,
        eyes: Option<Arc<Eyes>>,
        options: GateOptions,
    ) -> Arc<Gate> {
        let rx = bus.subscribe();
        let extra = options.extra_floor.iter().map(|g| norm(g)).collect();
        let gate = Arc::new(Gate {
            hands,
            rules,
            bus,
            session,
            eyes,
            o: options,
            extra,
            keys: Mutex::new(KeyState::default()),
            screen: Mutex::new(Screen::default()),
            typed: Mutex::default(),
            known: Mutex::default(),
            boxes: Mutex::default(),
            stops: AtomicU64::new(0),
            open: Mutex::new(None),
            one_at_a_time: tokio::sync::Mutex::new(()),
            listener: Mutex::new(None),
        });
        let handle = tokio::spawn(listen(Arc::downgrade(&gate), rx));
        *gate.listener.lock().unwrap() = Some(handle);
        gate
    }

    pub fn options(&self) -> &GateOptions {
        &self.o
    }
    pub fn hands(&self) -> &Arc<dyn InputSink> {
        &self.hands
    }
    pub fn eyes(&self) -> Option<&Arc<Eyes>> {
        self.eyes.as_ref()
    }
    pub fn stops(&self) -> u64 {
        self.stops.load(Ordering::SeqCst)
    }
    pub fn keys(&self) -> KeyState {
        self.keys.lock().unwrap().clone()
    }

    pub fn mode_for(&self, mode: Mode) -> Mode {
        let max = self.rules.max_mode();
        if mode.rank() > max.rank() {
            max
        } else {
            mode
        }
    }

    /// Remember what went out: keys, typing, and which box the typing went into.
    /// `size` is the picture the command's points are on.
    pub fn note_sent(&self, command: &Command, size: (u32, u32)) {
        let part = |x: i32, y: i32| (x as f64 / size.0.max(1) as f64, y as f64 / size.1.max(1) as f64);
        self.keys.lock().unwrap().after(command);
        let mut b = self.boxes.lock().unwrap();
        match &command.kind {
            Kind::Type { text } => {
                let mut t = self.typed.lock().unwrap();
                t.push_back(crate::screen::fold(text));
                while t.len() > 24 {
                    t.pop_front();
                }
                if let Some(at) = b.at {
                    match b.typed.iter_mut().find(|(p, _)| *p == at) {
                        Some((_, all)) => all.push_str(&crate::screen::fold(text)),
                        None => b.typed.push((at, crate::screen::fold(text))),
                    }
                }
            }
            Kind::Click { x, y, .. } => {
                b.at = Some(part(*x, *y));
                self.keys.lock().unwrap().searching = b.search.contains(&(*x, *y));
            }
            Kind::Drag { .. } => b.at = None,
            // Tab and the shortcuts that open a box of their own: typing no longer goes where the click was.
            Kind::Press { .. } => {
                let chord = self.keys.lock().unwrap().chord(command);
                const EDITING: &[&str] = &[
                    "shift", "ctrl", "a", "c", "v", "x", "z", "y", "left", "right", "up", "down", "home", "end", "backspace", "delete",
                ];
                if !chord.iter().all(|k| EDITING.contains(&k.as_str())) {
                    b.at = None;
                }
            }
            _ => {}
        }
    }

    /// A new task: what an earlier one typed, copied or was told is harmless no longer counts.
    pub fn new_task(&self) {
        self.known.lock().unwrap().clear();
        *self.boxes.lock().unwrap() = Boxes::default();
        let mut k = self.keys.lock().unwrap();
        (k.copied, k.searching) = (false, false);
    }

    /// Give the gate its eyes: from now on it reads each control before a click.
    pub fn set_screen(&self, screen: Screen) {
        *self.screen.lock().unwrap() = screen;
    }
    pub fn screen(&self) -> Screen {
        self.screen.lock().unwrap().clone()
    }

    /// True when these words are ones Pocket typed (a piece of them, or around them).
    fn is_typed(&self, text: &str) -> bool {
        let t = crate::screen::fold(text.trim());
        t.chars().count() >= 3
            && self.typed.lock().unwrap().iter().any(|x| x.contains(&t) || (x.chars().count() >= 4 && t.contains(x.as_str())))
    }

    /// Answers and stops from the bus. The listener calls this; so may a caller
    /// that wants an event handled right away.
    pub fn on_event(&self, e: &Event) {
        match e {
            Event::Answer {
                id,
                ok,
                source,
                digest,
            } => self.on_answer(id, *ok, source, digest),
            Event::Intent(Intent::Stop) => {
                self.stops.fetch_add(1, Ordering::SeqCst);
                if let Some(a) = self.open.lock().unwrap().as_mut() {
                    if let Some(tx) = a.tx.take() {
                        let _ = tx.send(false);
                    }
                }
            }
            _ => {}
        }
    }

    fn on_answer(&self, id: &str, ok: bool, source: &str, digest: &str) {
        let mut open = self.open.lock().unwrap();
        let Some(a) = open.as_mut() else { return };
        // An answer without a digest (a wired press) passes when its source is trusted.
        // A node-mac answer always carries the digest its MAC covered, and it must match.
        let digest_ok = if source == "node-mac" {
            !digest.is_empty() && digest == a.digest
        } else {
            digest.is_empty() || digest == a.digest
        };
        if a.id != id || !self.o.approvers.iter().any(|s| s == source) || !digest_ok {
            return;
        }
        if let Some(tx) = a.tx.take() {
            let _ = tx.send(ok);
        }
    }

    /// (id, digest) of the ask waiting for an answer, for the nodes adapter.
    pub fn open_ask(&self) -> Option<(String, String)> {
        self.open
            .lock()
            .unwrap()
            .as_ref()
            .map(|a| (a.id.clone(), a.digest.clone()))
    }

    /// The controls a command lands on, as the screen shows them. Empty for
    /// commands that aim at nothing; None where a control could not be read.
    async fn see(&self, cmd: &Command, frame: Option<&Frame>, size: (u32, u32)) -> Vec<((i32, i32), Option<Seen>)> {
        let points = match cmd.kind {
            Kind::Click { x, y, .. } => vec![(x, y)],
            Kind::Drag { x1, y1, x2, y2 } => vec![(x1, y1), (x2, y2)],
            _ => return Vec::new(),
        };
        let reader = self.screen.lock().unwrap().reader.clone();
        let (Some(reader), Some(f)) = (reader, frame) else {
            return points.into_iter().map(|p| (p, None)).collect();
        };
        let fit = |v: i32, to: u32, of: u32| (v as i64 * to as i64 / of.max(1) as i64) as i32;
        let mut out = Vec::with_capacity(points.len());
        for (x, y) in points {
            let at = (fit(x, f.width, size.0), fit(y, f.height, size.1));
            out.push((at, reader.target(f, at, needs_around).await));
        }
        out
    }

    /// What the control says apart from what Pocket itself typed into it. A box
    /// that holds "delete account" because Pocket typed that is no button; the
    /// same words anywhere else are.
    fn unwritten(&self, s: &Seen, at: (i32, i32), frame: &Frame) -> Option<Seen> {
        let (w, h) = (frame.width.max(1) as f64, frame.height.max(1) as f64);
        let text = crate::screen::fold(s.text.trim());
        if text.is_empty() {
            return None;
        }
        let b = self.boxes.lock().unwrap();
        let mine = |p: &(f64, f64)| match s.control {
            Some(c) if ((c.3 - c.1) as f64) < h * 0.3 => {
                (c.0 as f64 - 2.0..=c.2 as f64 + 2.0).contains(&(p.0 * w)) && (c.1 as f64 - 2.0..=c.3 as f64 + 2.0).contains(&(p.1 * h))
            }
            _ => (p.0 * w - at.0 as f64).abs() < w * 0.25 && (p.1 * h - at.1 as f64).abs() < h * 0.02,
        };
        let typed = b.typed.iter().filter(|(p, t)| mine(p) && t.trim().chars().count() >= 2).map(|(_, t)| t.trim()).next_back()?;
        let left = if typed.contains(&text) {
            String::new()
        } else if text.contains(typed) {
            text.replacen(typed, " ", 1).trim().to_string()
        } else {
            return None;
        };
        Some(Seen { text: left, word: String::new(), ..s.clone() })
    }

    /// `why`, without words Pocket typed itself: they may be private, and this goes to the nodes and the log.
    fn discreet(&self, why: String, says: &str) -> String {
        if !why.is_empty() && self.is_typed(says) {
            return "the words there need a person".into();
        }
        why
    }

    /// Why the screen itself says this click needs a person, or "", and what the
    /// second look took the control for.
    async fn screen_floor(&self, seen: &[((i32, i32), Option<Seen>)], frame: Option<&Frame>) -> (String, String) {
        for (at, s) in seen {
            let Some(s) = s else { return ("clicks where the screen can't be read".into(), String::new()) };
            let own = frame.and_then(|f| self.unwritten(s, *at, f));
            let s = own.as_ref().unwrap_or(s);
            let why = self.discreet(screen_reason(s), &s.text);
            if !why.is_empty() {
                return (why, String::new());
            }
            if s.text.is_empty() && (own.is_some() || !s.ink) {
                continue; // its own typing, an empty box, or bare background
            }
            let words = readable(&s.text);
            let loose = s.row || s.control.is_none();
            // A long line is content; only when it speaks of sending or deleting does it get the second look.
            let content = loose && (s.text.split_whitespace().count() > 6 || crate::screen::is_hint(&s.text));
            if words && if content { !mentions_risk(s) } else { harmless(&s.text) } {
                continue;
            }
            let how = match (words, loose) {
                (false, _) => self.o.icons,
                (true, true) => self.o.links,
                (true, false) => self.o.unknown,
            };
            let unsure = if words { self.discreet(format!("it says \"{}\"", first(&s.text, 40)), &s.text) } else { "nothing there can be read".into() };
            match how {
                Icons::Allow => {}
                Icons::Ask => return (unsure, String::new()),
                Icons::Look => {
                    let mid = s.control.or(s.area).map_or(*at, |c| ((c.0 + c.2) / 2, (c.1 + c.3) / 2));
                    let key = (crate::screen::fold(&s.text), mid.0 / 16, mid.1 / 16);
                    if words && self.known.lock().unwrap().contains(&key) {
                        continue;
                    }
                    let second = self.screen.lock().unwrap().second.clone();
                    let look = match (second, frame) {
                        (Some(l), Some(f)) => l.look(f, *at, s.control.filter(|_| !loose).or(s.area).or(s.control)).await,
                        _ => None,
                    };
                    match look {
                        Some(Look::Harmless(_)) if words => {
                            self.known.lock().unwrap().insert(key);
                        }
                        Some(Look::Harmless(_)) => {}
                        Some(Look::Risky(what)) => return (format!("looks like \"{}\"", first(&what, 40)), what),
                        None => return (unsure, String::new()),
                    }
                }
            }
        }
        Default::default()
    }

    /// Note whether a click goes into a search box, for the Enter that may follow.
    fn note_search(&self, cmd: &Command, seen: &[((i32, i32), Option<Seen>)]) -> bool {
        let Kind::Click { x, y, .. } = cmd.kind else { return false };
        let search = seen.first().and_then(|(_, s)| s.as_ref()).is_some_and(|s| is_search(&s.text));
        let list = &mut self.boxes.lock().unwrap().search;
        list.retain(|p| *p != (x, y));
        if search {
            list.push_back((x, y));
            while list.len() > 16 {
                list.pop_front();
            }
        }
        search
    }

    /// True when the control under a planned click is still the one that was judged.
    pub async fn same_target(&self, planned: &Frame, now: &Frame, at: (i32, i32), pointer: Option<(i32, i32)>) -> bool {
        match self.screen().reader {
            Some(r) => r.same(planned, now, at, pointer, needs_around).await,
            None => true,
        }
    }

    /// Judge one command: denied, a reason to ask, or neither; and the name to
    /// show for it, which is what the screen says when that could be read.
    async fn judge(&self, p: &Planned, keys: &KeyState, frame: Option<&Frame>, size: (u32, u32)) -> Judged {
        // The line as it was written, and the keys that are really down when it runs: with Ctrl held,
        // "press w" is Ctrl+W to every rule.
        let mut lines = vec![p.command.line.clone()];
        if let (Kind::Press { .. }, false) = (&p.command.kind, keys.held.is_empty()) {
            lines.push(format!("press {}", keys.chord(&p.command).into_iter().collect::<Vec<_>>().join("+")));
        }
        let rank = |d: &Decision| matches!(d, Decision::Ask) as u8 + 2 * matches!(d, Decision::Deny) as u8;
        let (decision, rule) = lines.iter().map(|l| self.rules.decide(l)).max_by_key(|(d, _)| rank(d)).unwrap_or((Decision::Allow, String::new()));
        if decision == Decision::Deny {
            return Judged { denied: format!("denied_by_policy: {rule}"), ..Default::default() };
        }
        let seen = self.see(&p.command, frame, size).await;
        let read = !seen.is_empty() && self.screen.lock().unwrap().reader.is_some();
        // A click nobody named is fine once its words are read off the screen.
        let unlabeled = self.o.autonomous && self.o.unlabeled_clicks == UnlabeledClicks::Ask && !read;
        let mut floor = floor_reason(&p.command, keys, &p.label, unlabeled);
        let mut taken_for = String::new();
        if floor.is_empty() && read && self.o.autonomous {
            (floor, taken_for) = self.screen_floor(&seen, frame).await;
        } else if floor.is_empty() && read {
            // Every batch asks anyway: only point at the risky line, with no second model.
            floor = seen
                .iter()
                .filter_map(|(at, s)| Some((at, s.as_ref()?)))
                .map(|(at, s)| self.discreet(screen_reason(frame.and_then(|f| self.unwritten(s, *at, f)).as_ref().unwrap_or(s)), &s.text))
                .find(|w| !w.is_empty())
                .unwrap_or_default();
        }
        if floor.is_empty() {
            floor = p.ask.unwrap_or_default().to_string();
        }
        if floor.is_empty() {
            if let Some(g) = lines.iter().find_map(|l| self.extra.iter().find(|g| glob_match(g, &norm(l)) || same_line(g, l))) {
                floor = format!("matches {g}");
            }
        }
        let name = match seen.first() {
            // What the screen says, when that could be read. A long row or typed words fall back to the model's name.
            Some((_, Some(s))) if readable(&s.text) && s.text.split_whitespace().count() <= 8 && !self.is_typed(&s.text) => s.text.clone(),
            _ if !taken_for.is_empty() => taken_for,
            _ => p.label.clone(),
        };
        let search = self.note_search(&p.command, &seen);
        let shown = p.command.masked();
        let reason = if !floor.is_empty() {
            format!("{}: {floor}", first(&shown, 50))
        } else if decision == Decision::Ask {
            format!("{}: rule {rule}", first(&shown, 50))
        } else {
            String::new()
        };
        Judged { denied: String::new(), reason, name, search }
    }

    /// True when a person would have to approve this command. The brain asks
    /// this before it acts on a reply that is still streaming in.
    pub async fn would_ask(&self, p: &Planned, frame: &Frame, mode: Mode) -> bool {
        if !p.command.posts_input() || self.mode_for(mode) == Mode::DryRun {
            return false;
        }
        if !self.o.autonomous {
            return true;
        }
        let j = self.judge(p, &self.keys(), Some(frame), frame.size()).await;
        !j.denied.is_empty() || !j.reason.is_empty()
    }

    /// ("denied_by_policy: rule" or "", reasons to ask, index in `batch` of the
    /// first line with a reason, the batch with the names the screen gave). Runs
    /// the batch on a copy of the key state, so `type` then `press enter` in one
    /// batch is caught. Unless `all`, it ends at the first line that needs a person:
    /// what comes after is planned again once that one is done. Reasons quote the
    /// masked line only: typed text (maybe a password) never reaches a node, a log or a trace.
    async fn reasons(&self, batch: &[&Planned], frame: Option<&Frame>, size: (u32, u32), all: bool) -> (String, Vec<String>, Option<usize>, Vec<Planned>) {
        let mut reasons = Vec::new();
        let mut risky = None;
        let mut keys = self.keys();
        let mut named = Vec::with_capacity(batch.len());
        for (i, p) in batch.iter().enumerate() {
            if risky.is_some() && !all {
                if let (Decision::Deny, rule) = self.rules.decide(&p.command.line) {
                    return (format!("denied_by_policy: {rule}"), Vec::new(), None, Vec::new());
                }
                continue;
            }
            let j = self.judge(p, &keys, frame, size).await;
            if !j.denied.is_empty() {
                return (j.denied, Vec::new(), None, Vec::new());
            }
            if !j.reason.is_empty() {
                reasons.push(j.reason);
                risky.get_or_insert(i);
            }
            named.push(Planned { label: j.name, ..(*p).clone() });
            keys.after(&p.command);
            keys.searching |= j.search;
        }
        (String::new(), reasons, risky, named)
    }

    /// Decide one batch. Asks on the nodes when the rules say so.
    pub async fn review(&self, batch: &[Planned], frame: Option<&Frame>, mode: Mode) -> Verdict {
        let size = frame.map_or((1, 1), Frame::size);
        self.review_sized(batch, frame, size, mode).await
    }

    /// As `review`, for points given on a picture of `size` rather than the frame's own.
    async fn review_sized(&self, batch: &[Planned], frame: Option<&Frame>, size: (u32, u32), mode: Mode) -> Verdict {
        let mut covers = batch.len();
        let mut posts: Vec<&Planned> = batch.iter().filter(|p| p.command.posts_input()).collect();
        if posts.is_empty() {
            return Verdict::yes(covers);
        }
        // A single command (Freefall's way) may come with no frame: look now.
        let mut looked = None;
        if frame.is_none() && self.screen.lock().unwrap().reader.is_some() && mode != Mode::DryRun {
            if let Some(e) = self.eyes.as_ref() {
                looked = e.latest(Duration::from_secs(1)).await;
            }
        }
        let (denied, reasons, risky, named) = self.reasons(&posts, frame.or(looked.as_ref()), size, mode == Mode::DryRun).await;
        if !denied.is_empty() {
            return Verdict::no(denied);
        }
        if mode == Mode::DryRun {
            return Verdict {
                ok: true,
                reasons,
                covers,
                ..Default::default()
            };
        }
        if reasons.is_empty() && self.o.autonomous {
            return Verdict::yes(covers);
        }
        if posts.len() > named.len() {
            let last = posts[named.len() - 1];
            covers = batch.iter().position(|p| std::ptr::eq(p, last)).map_or(covers, |i| i + 1);
            posts.truncate(named.len());
        }
        let why = if reasons.is_empty() {
            "approve each action (autonomous mode is off)".to_string()
        } else {
            reasons.join("; ")
        };
        let _one = self.one_at_a_time.lock().await; // one ask at a time
        let stops = self.stops();
        let shown: Vec<&Planned> = named.iter().collect();
        let (ask_id, ok) = self.confirm(&shown, risky, frame, &why).await;
        if !ok || self.stops() != stops {
            if ok {
                self.end(&ask_id, "declined"); // approved, but a stop came in meanwhile
            }
            return Verdict {
                ok: false,
                reason: format!("declined_by_user: {why}"),
                asked: true,
                reasons,
                ..Default::default()
            };
        }
        let mut fresh = None;
        if let (true, Some(frame), Some(eyes)) = (self.o.recheck, frame, self.eyes.as_ref()) {
            let answered = Instant::now();
            let Some(f) = eyes
                .frames
                .next_frame(Some(answered), Duration::from_millis(1500))
                .await
            else {
                self.end(&ask_id, "void");
                return Verdict {
                    asked: true,
                    ..Verdict::no("screen_changed: no new frame after the approval")
                };
            };
            eyes.warm(frame, false).await;
            eyes.warm(&f, false).await;
            let rects: Vec<Rect> = posts.iter().filter_map(|p| p.rect).collect();
            let mut moved = if rects.is_empty() {
                eyes.changed(frame, &f, None)
            } else {
                rects.iter().any(|r| eyes.changed(frame, &f, Some(*r)))
            };
            // A word can change without the picture changing much: read the controls again.
            for p in &posts {
                let at = |x: i32, y: i32| (x * frame.width as i32 / size.0.max(1) as i32, y * frame.height as i32 / size.1.max(1) as i32);
                if let (false, Kind::Click { x, y, .. }) = (moved, &p.command.kind) {
                    moved = !self.same_target(frame, &f, at(*x, *y), None).await;
                }
            }
            if moved {
                self.end(&ask_id, "void");
                return Verdict {
                    asked: true,
                    ..Verdict::no("screen_changed: the screen moved while you were deciding")
                };
            }
            fresh = Some(f);
        }
        if self.stops() != stops {
            // A stop came in while the screen was rechecked: the approval no longer stands.
            self.end(&ask_id, "declined");
            return Verdict {
                asked: true,
                reasons,
                ..Verdict::no("stopped: a stop came in after the approval")
            };
        }
        self.end(&ask_id, "approved");
        Verdict {
            ok: true,
            reason: String::new(),
            asked: true,
            reasons,
            fresh,
            covers,
        }
    }

    fn end(&self, ask_id: &str, result: &str) {
        self.bus.publish(Event::AskEnd {
            id: ask_id.to_string(),
            result: result.to_string(),
        });
    }

    async fn confirm(
        &self,
        posts: &[&Planned],
        risky: Option<usize>,
        frame: Option<&Frame>,
        why: &str,
    ) -> (String, bool) {
        let ask_id = new_ask_id();
        let (seq, crc) = frame.map(|f| (f.seq, f.crc)).unwrap_or((0, 0));
        // The code binds the exact batch; it is a 4-letter hash, so it shows none of it.
        let raw: Vec<String> = posts.iter().map(|p| p.command.line.clone()).collect();
        let code = ask_code(&ask_id, &raw, seq, crc);
        // What the node's screen holds: the line (60 characters) and why (63). Only
        // masked text goes out, so a typed password never reaches the node or the logs.
        let summary = ask_line(posts, risky);
        let why = first(why, 63).to_string();
        let lines: Vec<String> = posts.iter().take(20).map(|p| p.command.masked()).collect();
        let digest = ask_digest(&code, &summary, &why);
        let (tx, rx) = oneshot::channel();
        *self.open.lock().unwrap() = Some(OpenAsk {
            id: ask_id.clone(),
            digest: digest.clone(),
            tx: Some(tx),
        });
        let back = self.session.state().await;
        let restore = matches!(back, State::Acting | State::Thinking);
        if restore {
            let _ = self.session.to(State::Asking, first(&why, 60)).await;
        }
        let mut guard = AskGuard {
            gate: self,
            id: ask_id.clone(),
            back: restore.then_some(back),
            armed: true,
        };
        self.bus.publish(Event::Ask(Ask {
            id: ask_id.clone(),
            code: code.clone(),
            line: summary.clone(),
            lines,
            why: why.clone(),
            timeout_s: self.o.timeout_s.max(0.0) as u32,
            digest,
        }));
        self.bus
            .publish(Event::Say(format!("Allow {summary}? Code {code}. {why}")));
        let wait = Duration::from_secs_f64(self.o.timeout_s.max(0.0));
        let (ok, result) = match tokio::time::timeout(wait, rx).await {
            Ok(Ok(ok)) => (ok, if ok { "approved" } else { "declined" }),
            Ok(Err(_)) => (false, "declined"),
            Err(_) => (false, "timeout"), // no answer is a no
        };
        guard.armed = false;
        *self.open.lock().unwrap() = None;
        if result != "approved" {
            self.end(&ask_id, result);
        }
        if restore && self.session.state().await == State::Asking {
            let _ = self.session.to(back, "").await;
        }
        (ask_id, ok)
    }
}

/// Cleans up an ask whose wait was dropped (the task was cancelled): no open
/// ask left behind, the nodes told, the session moved back.
struct AskGuard<'a> {
    gate: &'a Gate,
    id: String,
    back: Option<State>,
    armed: bool,
}

impl Drop for AskGuard<'_> {
    fn drop(&mut self) {
        if !self.armed {
            return;
        }
        *self.gate.open.lock().unwrap() = None;
        self.gate.end(&self.id, "timeout");
        if let (Some(back), Ok(rt)) = (self.back, tokio::runtime::Handle::try_current()) {
            let session = self.gate.session.clone();
            rt.spawn(async move {
                if session.state().await == State::Asking {
                    let _ = session.to(back, "").await;
                }
            });
        }
    }
}

async fn listen(gate: Weak<Gate>, mut rx: broadcast::Receiver<Event>) {
    loop {
        match rx.recv().await {
            Ok(e) => {
                if !matches!(e, Event::Answer { .. } | Event::Intent(Intent::Stop)) {
                    continue;
                }
                let Some(g) = gate.upgrade() else { break };
                g.on_event(&e);
            }
            Err(broadcast::error::RecvError::Lagged(_)) => continue,
            Err(broadcast::error::RecvError::Closed) => break,
        }
    }
}

#[async_trait]
impl InputSink for Gate {
    async fn start(&self) -> anyhow_like::Result<()> {
        self.hands.start().await
    }

    async fn stop(&self) {
        self.hands.stop().await
    }

    async fn run(
        &self,
        cmd: &Command,
        frame_size: (u32, u32),
        mode: Mode,
        bound: Option<&Frame>,
    ) -> ActResult {
        let mode = self.mode_for(mode);
        let verdict = self.review_sized(&[Planned::new(cmd.clone())], bound, frame_size, mode).await;
        if !verdict.ok {
            return ActResult::fail(verdict.reason);
        }
        // Reading and judging took a moment: a click still has to land on what was read.
        if let (Kind::Click { x, y, .. }, Some(b), None, Some(eyes), true) = (&cmd.kind, bound, &verdict.fresh, &self.eyes, mode != Mode::DryRun) {
            let at = (*x * b.width as i32 / frame_size.0.max(1) as i32, *y * b.height as i32 / frame_size.1.max(1) as i32);
            if let Some(now) = eyes.frames.next_frame(Some(b.captured), Duration::from_millis(600)).await {
                if !self.same_target(b, &now, at, None).await {
                    return ActResult::fail("screen_changed: the target changed before the click");
                }
            }
        }
        let result = self
            .hands
            .run(cmd, frame_size, mode, verdict.fresh.as_ref().or(bound))
            .await;
        self.note_sent(cmd, frame_size);
        result
    }

    async fn release_all(&self) -> anyhow_like::Result<Vec<String>> {
        self.keys.lock().unwrap().held.clear();
        self.hands.release_all().await
    }
}
