//! Run a batch of actions honestly.
//!
//! A batch is planned on one frame. It is refused when that frame is too old,
//! reviewed once by the gate, then run in order and stopped at the first
//! surprise (NOCA and cua's rule): an action that failed, a target area that
//! changed before Pocket got to it, or typing that didn't show up. What wasn't
//! run comes back as "not_run", so the brain plans again from the screen as it
//! is now.
//!
//! Each action ends as one of (agent-desktop's states):
//! - not_sent: nothing reached the PC. Safe to plan again.
//! - sent: the hands took it, but no frame showed a change yet.
//! - confirmed: a frame after it showed the change.
//! - unknown: the link failed midway. It may have landed, so it is never resent;
//!   the checker looks at the screen instead.
//!
//! A click goes out in two halves. First the pointer moves, and the next frame
//! has to show it on the target: HDMI carries the real pointer, so this catches
//! a scale that is off before anything is pressed. Then it clicks, and only a
//! change it can have caused counts as its effect: one on the control, a new
//! page, or a sizable one in a part of the screen that was still before. A clock
//! ticking in the corner doesn't. If a click on anything but a text box shows no
//! effect, typing meant for it is held back.
//!
//! Long text is typed 32 characters at a time with a look in between, so a
//! dropped keystroke or a lost focus stops the typing early.

use std::sync::{Arc, Mutex};
use std::time::Duration;

use pocket_eyes::{Effect, Eyes, Rect};
use pocket_types::{Command, Frame, JournalSink, Kind, Mode, PointerSeen, Status};

use crate::gate::{Gate, Planned};
use crate::guards::{GuardOptions, Guards};
use crate::screen::{is_hint, is_search, needs_around};

/// Whether the pointer is looked for before a click.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PointerCheck {
    Off,
    /// Refuse a click when the pointer went somewhere else.
    On,
    /// Also refuse when the pointer can't be seen at all.
    Strict,
}

impl std::str::FromStr for PointerCheck {
    type Err = String;
    fn from_str(s: &str) -> Result<Self, String> {
        match s {
            "off" => Ok(PointerCheck::Off),
            "on" => Ok(PointerCheck::On),
            "strict" => Ok(PointerCheck::Strict),
            _ => Err("[act] pointer_check is on, strict or off".into()),
        }
    }
}

#[derive(Clone, Debug)]
pub struct ActOptions {
    /// A plan older than this is refused outright.
    pub max_frame_age_s: f64,
    pub chunk_chars: usize,
    /// How long to wait for an action's change to show.
    pub verify_s: f64,
    /// True: a click with no visible effect stops the batch.
    pub stop_on_no_change: bool,
    pub pointer_check: PointerCheck,
    /// How long to wait for the pointer to show up on the target.
    pub pointer_s: f64,
    /// Typing right after a click that showed no effect is held back.
    pub hold_typing: bool,
    pub guards: GuardOptions,
    /// Where the pointer really lands: seen = ax * sent + bx, and the same for y,
    /// as parts of the screen. Set by `pocket calibrate`; None when it is right.
    pub pointer_map: Option<[f64; 4]>,
}

/// The command with its points moved so they land where they were meant to.
pub fn mapped(cmd: &Command, size: (u32, u32), map: Option<[f64; 4]>) -> Command {
    let Some([ax, bx, ay, by]) = map else { return cmd.clone() };
    let fix = |v: i32, of: u32, a: f64, b: f64| {
        let n = of.max(1) as f64;
        ((((v as f64 / n) - b) / a).clamp(0.0, 1.0) * n).round().min(n - 1.0) as i32
    };
    let (x_, y_) = (|x| fix(x, size.0, ax, bx), |y| fix(y, size.1, ay, by));
    let kind = match cmd.kind.clone() {
        Kind::Click { x, y, button, count } => Kind::Click { x: x_(x), y: y_(y), button, count },
        Kind::Move { x, y } => Kind::Move { x: x_(x), y: y_(y) },
        Kind::Scroll { x, y, dx, dy } => Kind::Scroll { x: x_(x), y: y_(y), dx, dy },
        Kind::Drag { x1, y1, x2, y2 } => Kind::Drag { x1: x_(x1), y1: y_(y1), x2: x_(x2), y2: y_(y2) },
        k => k,
    };
    Command::new(kind, cmd.line.clone())
}

impl Default for ActOptions {
    fn default() -> Self {
        ActOptions {
            max_frame_age_s: 30.0,
            chunk_chars: 32,
            verify_s: 1.5,
            stop_on_no_change: false,
            pointer_check: PointerCheck::On,
            pointer_s: 0.9,
            hold_typing: true,
            guards: GuardOptions::default(),
            pointer_map: None,
        }
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Outcome {
    /// The line, with typed text masked.
    pub line: String,
    pub status: Status,
    pub error: String,
}

#[derive(Clone, Debug)]
pub struct BatchResult {
    pub ok: bool,
    pub outcomes: Vec<Outcome>,
    pub error: String,
    /// The newest frame seen, for the next plan.
    pub frame: Option<Frame>,
    /// When the last command went out. A frame captured after this shows its result.
    pub sent: Option<std::time::Instant>,
}

impl BatchResult {
    fn new(
        ok: bool,
        outcomes: Vec<Outcome>,
        error: impl Into<String>,
        frame: &Frame,
    ) -> BatchResult {
        BatchResult {
            ok,
            outcomes,
            error: error.into(),
            frame: Some(frame.clone()),
            sent: None,
        }
    }

    pub fn summary(&self) -> String {
        self.outcomes
            .iter()
            .map(|o| {
                let line: String = o.line.chars().take(40).collect();
                let err = if o.error.is_empty() {
                    String::new()
                } else {
                    format!(" ({})", o.error)
                };
                format!("{line} -> {}{err}", o.status.as_str())
            })
            .collect::<Vec<_>>()
            .join("; ")
    }
}

/// Why an element or open line never runs: HID is a keyboard and mouse only.
pub const UNSUPPORTED: &str = "unsupported: HID input can't reach the target's accessibility tree";

/// Long `type` commands split into `size`-character parts.
pub fn chunks(cmd: &Command, size: usize) -> Vec<Command> {
    let Kind::Type { text } = &cmd.kind else {
        return vec![cmd.clone()];
    };
    let chars: Vec<char> = text.chars().collect();
    if chars.len() <= size || size == 0 {
        return vec![cmd.clone()];
    }
    chars
        .chunks(size)
        .enumerate()
        .map(|(i, part)| {
            Command::new(
                Kind::Type {
                    text: part.iter().collect(),
                },
                format!("type <part {}>", i + 1),
            )
        })
        .collect()
}

/// Where a command acts, for the target checks: a box around its point.
pub fn plan_rect(cmd: &Command, frame: &Frame) -> Option<Rect> {
    let (x, y) = cmd.point()?;
    Some(Rect::around(x as f64, y as f64, frame.width, frame.height))
}

fn verify_kind(kind: &Kind) -> bool {
    matches!(
        kind,
        Kind::Click { .. }
            | Kind::Type { .. }
            | Kind::Press { .. }
            | Kind::Scroll { .. }
            | Kind::Drag { .. }
    )
}

/// Keys that move the caret or do nothing alone.
fn quiet_keys(chord: &std::collections::BTreeSet<String>) -> bool {
    chord.iter().all(|k| {
        matches!(
            k.as_str(),
            "ctrl" | "shift" | "alt" | "gui" | "tab" | "up" | "down" | "left" | "right" | "home" | "end" | "pageup" | "pagedown" | "backspace" | "a" | "c" | "escape"
        )
    })
}

/// The error of a send the journal could not record.
const UNWRITABLE: &str = "journal not writable";

/// Marks a journal row unknown when the send is dropped midway.
struct SendGuard<'a> {
    journal: &'a dyn JournalSink,
    row: i64,
    armed: bool,
}

impl Drop for SendGuard<'_> {
    fn drop(&mut self) {
        if self.armed {
            self.journal
                .after(self.row, Status::Unknown, "cancelled mid-send");
        }
    }
}

pub struct Actor {
    pub gate: Arc<Gate>,
    pub eyes: Arc<Eyes>,
    pub journal: Option<Arc<dyn JournalSink>>,
    pub mode: Mode,
    pub o: ActOptions,
    guards: Mutex<Guards>,
    pointer: Mutex<Pointer>,
    last_sent: Mutex<Option<std::time::Instant>>,
    /// The last click showed an effect. Kept between batches: a click and the
    /// typing meant for it can come in two.
    landed: Mutex<bool>,
}

/// Why a batch ended early though nothing went wrong.
pub const ONE_RISKY: &str = "one risky action at a time: plan the rest from here";

/// What is known about the real pointer, as fractions of the screen.
#[derive(Clone, Copy, Debug, Default)]
struct Pointer {
    /// Where it was last seen to arrive.
    seen: Option<(f64, f64)>,
    /// It went somewhere else last time, so an unseen pointer is no excuse now.
    astray: bool,
}

/// How the first half of a click ended.
enum Aim {
    /// The pointer is there, or may be: the newest frame, and the places that
    /// moved on their own while it travelled (a video, a spinner).
    Ready(Frame, Vec<usize>),
    /// Nothing was clicked: why, and the newest frame.
    Off(Status, String, Frame),
}

impl Actor {
    pub fn new(
        gate: Arc<Gate>,
        eyes: Arc<Eyes>,
        journal: Option<Arc<dyn JournalSink>>,
        mode: Mode,
        o: ActOptions,
    ) -> Actor {
        let guards = Mutex::new(Guards::new(o.guards));
        Actor {
            gate,
            eyes,
            journal,
            mode,
            o,
            guards,
            pointer: Mutex::default(),
            last_sent: Mutex::new(None),
            landed: Mutex::new(true),
        }
    }

    /// A new task: forget what earlier ones did to the screen.
    pub fn new_task(&self) {
        self.guards.lock().unwrap().clear();
        *self.pointer.lock().unwrap() = Pointer::default();
        *self.landed.lock().unwrap() = true;
        self.gate.new_task();
    }

    /// Send one command with its journal row around it.
    async fn send(&self, cmd: &Command, size: (u32, u32), mode: Mode, seen: &Frame, bound: Option<&Frame>) -> (pocket_types::ActResult, Option<i64>) {
        let mut guard = self.journal.as_deref().map(|j| SendGuard { journal: j, row: j.before(cmd, Some(seen)), armed: true });
        if let Some(g) = guard.as_mut().filter(|g| g.row < 0) {
            g.armed = false;
            // Write-ahead failed: nothing would record this send, so it doesn't go.
            return (pocket_types::ActResult::fail(UNWRITABLE), None);
        }
        let result = self.gate.hands().run(&mapped(cmd, size, self.o.pointer_map), size, mode, bound).await;
        self.gate.note_sent(cmd, size);
        *self.last_sent.lock().unwrap() = Some(std::time::Instant::now());
        let row = guard.as_mut().map(|g| {
            g.armed = false;
            g.row
        });
        (result, row)
    }

    fn record(&self, row: Option<i64>, status: Status, error: &str) {
        if let (Some(j), Some(row)) = (&self.journal, row) {
            j.after(row, status, error);
        }
    }

    /// Move the pointer to (x, y) and look for it there before anything is pressed.
    async fn aim(&self, (x, y): (i32, i32), size: (u32, u32), mode: Mode, now: &Frame, bound: Option<&Frame>) -> Aim {
        let Some(reader) = self.gate.screen().reader else { return Aim::Ready(now.clone(), Vec::new()) };
        let at = |x: i32, y: i32| (x as f64 / size.0.max(1) as f64, y as f64 / size.1.max(1) as f64);
        let on = |f: &Frame, p: (f64, f64)| ((p.0 * f.width as f64) as i32, (p.1 * f.height as f64) as i32);
        let goal = at(x, y);
        let Pointer { seen: from, astray } = std::mem::take(&mut *self.pointer.lock().unwrap());
        if from.is_some_and(|p| (p.0 - goal.0).abs() < 0.002 && (p.1 - goal.1).abs() < 0.003) {
            self.pointer.lock().unwrap().seen = from; // it was seen there and hasn't been sent away since
            return Aim::Ready(now.clone(), Vec::new());
        }
        // Until this look ends well, the next one remembers what this one knew.
        self.pointer.lock().unwrap().astray = astray;
        let (mut before, mut from) = (now.clone(), from);
        let mut last = std::time::Instant::now();
        if astray {
            // The pointer may be sitting where it went last time, and then sending it to the same
            // target again shows nothing. Send it well away first, so its arrival can be seen.
            let aside = (if goal.0 < 0.5 { goal.0 + 0.3 } else { goal.0 - 0.3 }, if goal.1 < 0.5 { goal.1 + 0.3 } else { goal.1 - 0.3 });
            let (ax, ay) = ((aside.0 * size.0 as f64) as i32, (aside.1 * size.1 as f64) as i32);
            if let Err(e) = self.point(ax, ay, size, mode, now, bound).await {
                return Aim::Off(Status::NotSent, e, now.clone());
            }
            tokio::time::sleep(Duration::from_millis(80)).await;
            if let Some(f) = self.eyes.frames.next_frame(Some(std::time::Instant::now()), Duration::from_secs_f64(self.o.pointer_s.max(0.0))).await {
                before = f;
            }
            from = Some(aside);
            last = std::time::Instant::now();
        }
        let bound = if astray { None } else { bound };
        if let Err(e) = self.point(x, y, size, mode, &before, bound).await {
            return Aim::Off(Status::NotSent, e, before);
        }
        let deadline = tokio::time::Instant::now() + Duration::from_secs_f64(self.o.pointer_s.max(0.0));
        let (mut newest, mut away) = (before.clone(), None);
        let mut seen_away = 0;
        while let Some(left) = deadline.checked_duration_since(tokio::time::Instant::now()).filter(|d| !d.is_zero()) {
            let Some(f) = self.eyes.frames.next_frame(Some(last), left).await else { break };
            last = f.captured;
            let seen = reader.pointer(&before, &f, on(&f, goal), from.map(|p| on(&f, p))).await;
            newest = f;
            match seen {
                PointerSeen::OnTarget => {
                    *self.pointer.lock().unwrap() = Pointer { seen: Some(goal), astray: false };
                    let moving = self.restless(&before, &newest, [Some(goal), from]).await;
                    return Aim::Ready(newest, moving);
                }
                PointerSeen::Elsewhere { x, y } => {
                    seen_away += 1;
                    away = Some((x, y));
                    if seen_away >= 2 {
                        break; // two frames in a row: not a slow capture
                    }
                }
                PointerSeen::Unseen => seen_away = 0,
            }
        }
        if let Some((ax, ay)) = away.filter(|_| seen_away >= 2) {
            self.pointer.lock().unwrap().astray = true;
            let e = format!("pointer_off_target: sent to {x},{y}, seen at {ax},{ay}; run `pocket calibrate`");
            return Aim::Off(Status::NotSent, e, newest);
        }
        if astray {
            let e = "pointer_off_target: it missed its last target and can't be seen on this one; run `pocket calibrate`";
            return Aim::Off(Status::NotSent, e.into(), newest);
        }
        if self.o.pointer_check == PointerCheck::Strict {
            return Aim::Off(Status::NotSent, "pointer_unseen: no pointer on the screen after the move".into(), newest);
        }
        let moving = self.restless(&before, &newest, [Some(goal), from]).await;
        Aim::Ready(newest, moving)
    }

    /// Cells that changed between two frames, apart from where the pointer left and arrived.
    async fn restless(&self, a: &Frame, b: &Frame, pointer: [Option<(f64, f64)>; 2]) -> Vec<usize> {
        self.eyes.warm(a, false).await;
        self.eyes.warm(b, false).await;
        let mine: Vec<usize> = pointer.into_iter().flatten().flat_map(|(x, y)| Rect::around(x, y, 1, 1).cell_list()).collect();
        self.eyes.diff(a, b, None).into_iter().filter(|i| !mine.contains(i)).collect()
    }

    /// Move the pointer, with its journal row. Only the pointer moves, so a
    /// failure here leaves nothing pressed and planning again is safe.
    async fn point(&self, x: i32, y: i32, size: (u32, u32), mode: Mode, seen: &Frame, bound: Option<&Frame>) -> Result<(), String> {
        let cmd = Command::new(Kind::Move { x, y }, format!("move {x} {y}"));
        let (r, row) = self.send(&cmd, size, mode, seen, bound).await;
        self.record(row, r.status(), &r.error);
        match r.ok {
            true => Ok(()),
            false if r.error.is_empty() => Err("the move failed".into()),
            false => Err(r.error),
        }
    }

    /// False when the last click changed nothing that could be seen.
    pub fn landed(&self) -> bool {
        *self.landed.lock().unwrap()
    }

    /// The newest frame, taken after the last thing that was sent or waited for.
    async fn up_to_date(&self, now: &Frame, since: Option<std::time::Instant>) -> Frame {
        let sent = *self.last_sent.lock().unwrap();
        match since.max(sent).filter(|t| now.captured <= *t) {
            Some(t) => self.eyes.frames.next_frame(Some(t), Duration::from_secs(1)).await.unwrap_or_else(|| now.clone()),
            None => now.clone(),
        }
    }

    pub async fn run(&self, batch: &[Planned], frame: &Frame) -> BatchResult {
        self.run_as(batch, frame, self.mode).await
    }

    /// As `run`, in `mode` (capped by the rules) instead of the actor's own.
    pub async fn run_as(&self, batch: &[Planned], frame: &Frame, mode: Mode) -> BatchResult {
        *self.last_sent.lock().unwrap() = None;
        let res = self.run_batch(batch, frame, mode).await;
        BatchResult { sent: *self.last_sent.lock().unwrap(), ..res }
    }

    async fn run_batch(&self, batch: &[Planned], frame: &Frame, mode: Mode) -> BatchResult {
        let mode = self.gate.mode_for(mode);
        let mut outcomes: Vec<Outcome> = batch
            .iter()
            .map(|p| Outcome {
                line: p.command.masked(),
                status: Status::NotRun,
                error: String::new(),
            })
            .collect();
        let age = frame.age().as_secs_f64();
        if age > self.o.max_frame_age_s {
            return BatchResult::new(
                false,
                outcomes,
                format!("stale_frame: planned on a frame {age:.0} s old"),
                frame,
            );
        }
        let stops = self.gate.stops();
        let verdict = self.gate.review(batch, Some(frame), mode).await;
        if !verdict.ok {
            return BatchResult::new(false, outcomes, verdict.reason, frame);
        }
        // Bind the batch to a frame taken just now, but only if the places it acts on
        // look as they did when it was planned. Planning and asking take seconds; the
        // rest of the screen (a clock, a caret) may change, the targets may not.
        let mut current = verdict.fresh;
        if current.is_none() && mode != Mode::DryRun {
            current = self
                .eyes
                .frames
                .next_frame(Some(frame.captured), Duration::from_secs(1))
                .await;
        }
        let new_frame = current.is_some();
        let mut current = current.unwrap_or_else(|| frame.clone());
        let rects: Vec<Rect> = batch
            .iter()
            .filter(|p| p.command.posts_input())
            .filter_map(|p| p.rect)
            .collect();
        if new_frame && !rects.is_empty() {
            self.eyes.warm(frame, false).await;
            self.eyes.warm(&current, false).await;
            if rects
                .iter()
                .any(|r| self.eyes.changed(frame, &current, Some(*r)))
            {
                return BatchResult::new(
                    false,
                    outcomes,
                    "screen_changed: a target moved before the first action",
                    &current,
                );
            }
        }
        // The batch ends at its first risky action: that is all the person saw on the node.
        let batch = &batch[..verdict.covers.min(batch.len())];
        let size = frame.size();
        let verify = Duration::from_secs_f64(self.o.verify_s.max(0.0));
        // Only the first command goes to the board bound to a frame, and every click
        // to the frame that showed the pointer.
        let mut bound = Some(current.clone());
        let reader = self.gate.screen().reader;
        let mut waited = None;
        for (i, p) in batch.iter().enumerate() {
            let cmd = &p.command;
            if self.gate.stops() != stops {
                return BatchResult::new(false, outcomes, "stopped", &current);
            }
            if let Kind::Wait { ms } = cmd.kind {
                tokio::time::sleep(Duration::from_millis(ms as u64)).await;
                waited = Some(std::time::Instant::now());
                outcomes[i].status = Status::Confirmed;
                continue;
            }
            if matches!(cmd.kind, Kind::Element { .. } | Kind::Open { .. }) {
                // HID can't reach these; saying "confirmed" would claim something that never ran.
                outcomes[i].status = Status::NotSent;
                outcomes[i].error = UNSUPPORTED.into();
                return BatchResult::new(false, outcomes, UNSUPPORTED, &current);
            }
            if !cmd.posts_input() {
                outcomes[i].status = Status::Confirmed;
                continue;
            }
            if mode != Mode::DryRun {
                let why = {
                    let mut g = self.guards.lock().unwrap();
                    let why = g.stops(cmd, size);
                    if why.is_some() {
                        g.forgive(); // the caller is told, and gets one more run at it
                    }
                    why
                };
                if let Some(why) = why {
                    outcomes[i].status = Status::NotSent;
                    outcomes[i].error = why.clone();
                    return BatchResult::new(false, outcomes, why, &current);
                }
                if self.o.hold_typing && !*self.landed.lock().unwrap() && matches!(cmd.kind, Kind::Type { .. }) {
                    let why = "click_not_seen: the click before this showed no effect, so the typing was held back";
                    outcomes[i].error = why.into();
                    return BatchResult::new(false, outcomes, why, &current);
                }
            }
            let click = match cmd.kind {
                Kind::Click { x, y, .. } => Some((x, y)),
                Kind::Drag { x1, y1, .. } => Some((x1, y1)),
                _ => None,
            };
            if click.is_some() && mode != Mode::DryRun {
                current = self.up_to_date(&current, waited).await;
            }
            if let Some(r) = p.rect.filter(|_| bound.is_none()) {
                // The pointer itself, or a button lit up under it, is no reason to stop: the words settle that below.
                let judged = click.is_some() && reader.is_some();
                if !judged && self.eyes.changed(frame, &current, Some(r)) {
                    outcomes[i].error = "target area changed before this action".into();
                    return BatchResult::new(false, outcomes, "screen_changed", &current);
                }
            }
            // What the click may light up: the whole control, not only the spot that was hit.
            // Without a reader nobody knows how big it is, so look wider.
            let pad = if reader.is_some() { 0.04 } else { 0.1 };
            let mut near = click.map(|(x, y)| Rect::around_pad(x as f64, y as f64, size.0, size.1, pad));
            let (mut field, mut verify) = (false, verify);
            if let (Some(rd), Some(at), true) = (&reader, click, mode != Mode::DryRun) {
                if let Some(s) = rd.target(frame, at, needs_around).await {
                    // A text box may show nothing when it is clicked: it can already hold the caret.
                    let empty = (s.text.trim().is_empty() && !s.ink) || is_hint(&s.text) || is_search(&s.text);
                    field = empty || s.row;
                    if empty {
                        verify = verify.min(Duration::from_millis(500)); // a caret shows at once, or not at all
                    }
                    let (w, h) = (size.0 as f64, size.1 as f64);
                    if let (Some(n), Some(c)) = (near.as_mut(), s.control.filter(|c| (c.2 - c.0) as f64 <= w * 0.7 && (c.3 - c.1) as f64 <= h * 0.25)) {
                        n.x0 = n.x0.min(c.0 as f64 / w - 0.008).max(0.0);
                        n.y0 = n.y0.min(c.1 as f64 / h - 0.01).max(0.0);
                        n.x1 = n.x1.max(c.2 as f64 / w + 0.008).min(1.0);
                        n.y1 = n.y1.max(c.3 as f64 / h + 0.01).min(1.0);
                    }
                }
            }
            let mut restless = Vec::new();
            if let Some(at) = click {
                if let Some(j) = &self.journal {
                    j.frame(&current, "aim", Some(at));
                }
                if reader.is_some() && mode != Mode::DryRun {
                    // The words the gate approved must still be the ones under the click: the coarse
                    // check above can miss "Save" turning into "Send".
                    let there = self.pointer.lock().unwrap().seen.map(|p| ((p.0 * size.0 as f64).round() as i32, (p.1 * size.1 as f64).round() as i32));
                    if !self.gate.same_target(frame, &current, at, there).await {
                        outcomes[i].status = Status::NotSent;
                        outcomes[i].error = "the target changed before the click".into();
                        return BatchResult::new(false, outcomes, "screen_changed: the target changed before the click", &current);
                    }
                    if self.o.pointer_check != PointerCheck::Off {
                        match self.aim(at, size, mode, &current, bound.as_ref()).await {
                            Aim::Ready(f, moving) => {
                                restless = moving;
                                bound = Some(f.clone());
                                current = f;
                            }
                            Aim::Off(status, why, f) => {
                                outcomes[i].status = status;
                                outcomes[i].error = why.clone();
                                return BatchResult::new(false, outcomes, why, &f);
                            }
                        }
                        if self.gate.stops() != stops {
                            return BatchResult::new(false, outcomes, "stopped", &current);
                        }
                        // And once more with the pointer on it: a page can swap a button the moment it is hovered.
                        if !self.gate.same_target(frame, &current, at, Some(at)).await {
                            outcomes[i].status = Status::NotSent;
                            outcomes[i].error = "the target changed when the pointer reached it".into();
                            return BatchResult::new(false, outcomes, "screen_changed: the target changed when the pointer reached it", &current);
                        }
                    }
                }
            } else if matches!(cmd.kind, Kind::Move { .. } | Kind::Scroll { .. }) {
                self.pointer.lock().unwrap().seen = None; // it goes somewhere nobody checked
            }
            let mut changed_any = false;
            for part in chunks(cmd, self.o.chunk_chars) {
                if self.gate.stops() != stops {
                    return BatchResult::new(false, outcomes, "stopped", &current);
                }
                let (result, row) = self.send(&part, size, mode, &current, bound.as_ref()).await;
                if !result.ok && result.error == UNWRITABLE {
                    outcomes[i].status = Status::NotSent;
                    outcomes[i].error = UNWRITABLE.into();
                    return BatchResult::new(false, outcomes, "journal_unwritable", &current);
                }
                bound = None;
                let mut status = result.status();
                let mut note = result.error.clone();
                if result.ok && mode != Mode::DryRun && verify_kind(&part.kind) {
                    let changed = match (&part.kind, near) {
                        (Kind::Type { .. }, _) => self.eyes.wait_fine_change(&current, verify).await,
                        (Kind::Click { .. }, Some(near)) => match self.eyes.wait_effect(&current, near, &restless, verify).await {
                            Effect::Near(f) | Effect::Big(f) => Some(f),
                            Effect::Elsewhere { frame, sizable: true } => {
                                note = "the change was away from the click".into();
                                Some(frame)
                            }
                            Effect::Elsewhere { frame, .. } => {
                                current = frame;
                                note = "only a small change away from the click".into();
                                None
                            }
                            Effect::Nothing => None,
                        },
                        // A tick in a box, a focus ring, one letter gone: too small for the coarse grid.
                        (Kind::Press { .. }, _) => {
                            let quiet = quiet_keys(&self.gate.keys().chord(cmd));
                            self.eyes.wait_fine_change(&current, if quiet { verify.min(Duration::from_millis(450)) } else { verify }).await
                        }
                        _ => self.eyes.wait_change(&current, None, verify).await,
                    };
                    if let Some(f) = changed {
                        status = Status::Confirmed;
                        current = f;
                        changed_any = true;
                    }
                }
                self.record(row, status, &note);
                outcomes[i].status = status;
                outcomes[i].error = note;
                if !result.ok {
                    let error = if result.error.is_empty() { status.as_str().to_string() } else { result.error };
                    return BatchResult::new(false, outcomes, error, &current);
                }
                if status == Status::Sent && mode != Mode::DryRun {
                    if let Kind::Type { text } = &part.kind {
                        if text.chars().count() >= 8 {
                            // Sent but not seen. Never type it again blindly: the checker looks first.
                            outcomes[i].error = "typed text was sent but did not show on screen".into();
                            self.guards.lock().unwrap().note(cmd, size, false);
                            return BatchResult::new(false, outcomes, "typing_not_seen", &current);
                        }
                    }
                    if self.o.stop_on_no_change {
                        return BatchResult::new(false, outcomes, "no_visible_change", &current);
                    }
                }
            }
            if mode != Mode::DryRun {
                // Moving the caret, or a click into a box that has it already, may rightly show nothing.
                let silent = field || (matches!(cmd.kind, Kind::Press { .. }) && quiet_keys(&self.gate.keys().chord(cmd)));
                if changed_any || !silent {
                    self.guards.lock().unwrap().note(cmd, size, changed_any);
                }
                if matches!(cmd.kind, Kind::Click { .. }) {
                    // Without a reader the pointer's own arrival is in the picture, so "no effect" can't be told apart.
                    *self.landed.lock().unwrap() = changed_any || field || reader.is_none();
                } else if changed_any {
                    *self.landed.lock().unwrap() = true;
                }
            }
        }
        if let Some(j) = &self.journal {
            j.frame(&current, "after", None);
        }
        if batch.len() < outcomes.len() {
            return BatchResult::new(false, outcomes, ONE_RISKY, &current);
        }
        BatchResult::new(true, outcomes, "", &current)
    }
}
