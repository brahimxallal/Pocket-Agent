//! A simulated PC, hands, gate node and journal, for tests and the benchmark.
//!
//! A small screen: a text box and
//! three buttons. A click on "Send" sends what was typed; typing shows up in
//! the box. Frames are captured on a fixed clock (like the board's camera),
//! drawn as JPEGs, and only re-encoded when the screen changed.

use std::collections::BTreeSet;
use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use async_trait::async_trait;
use bytes::Bytes;
use image::{Rgb, RgbImage};
use pocket_eyes::{Eyes, EyesOptions};
use pocket_gate::{answer_mac, ask_digest, verify_answer, ActOptions, Actor, AllowAll, Gate, GateOptions, Screen};
use pocket_types::{
    anyhow_like, ActResult, Ask, Bus, Command, Event, Frame, FrameSource, InputSink, JournalSink, Kind, Mode, Session,
    State, Status,
};
use serde_json::{json, Value};
use tokio::sync::watch;
use tokio::task::JoinHandle;

use pocket_adapters::font;

use crate::model::ScriptFn;
use crate::{Brain, Parts};

/// A button on the simulated screen: label and box (x0, y0, x1, y1) in pixels.
#[derive(Clone, Debug)]
pub struct Button {
    pub label: String,
    pub bbox: (i32, i32, i32, i32),
    pub clicks: u32,
}

/// The simulated PC.
#[derive(Clone, Debug)]
pub struct World {
    pub width: u32,
    pub height: u32,
    pub text: String,
    pub focused: bool,
    pub status: String,
    pub pointer: (i32, i32),
    pub buttons: Vec<Button>,
    pub text_box: (i32, i32, i32, i32),
    pub version: u64,
    pub log: Vec<String>,
    /// The PC draws its pointer (a real one always does).
    pub draw_pointer: bool,
    /// The pointer lands this far off, as with a wrong resolution or scale.
    pub skew: (i32, i32),
    /// A clock in the corner; it changes the screen on its own.
    pub clock: Option<u32>,
    /// Buttons that do nothing when clicked.
    pub dead: Vec<String>,
}

impl Default for World {
    fn default() -> Self {
        let b = |l: &str, bbox| Button { label: l.into(), bbox, clicks: 0 };
        World {
            width: 640,
            height: 480,
            text: String::new(),
            focused: false,
            status: "ready".into(),
            pointer: (0, 0),
            buttons: vec![b("Send", (460, 200, 600, 250)), b("Clear", (460, 270, 600, 320)), b("Open settings", (40, 380, 240, 430))],
            text_box: (40, 200, 420, 250),
            version: 0,
            log: Vec::new(),
            draw_pointer: true,
            skew: (0, 0),
            clock: None,
            dead: Vec::new(),
        }
    }
}

fn inside((x0, y0, x1, y1): (i32, i32, i32, i32), x: i32, y: i32) -> bool {
    x0 <= x && x <= x1 && y0 <= y && y <= y1
}

impl World {
    pub fn point(&mut self, x: i32, y: i32) {
        self.pointer = (x + self.skew.0, y + self.skew.1);
        self.version += 1;
    }

    pub fn click(&mut self, x: i32, y: i32) {
        self.point(x, y);
        let (x, y) = self.pointer;
        self.focused = inside(self.text_box, x, y);
        for i in 0..self.buttons.len() {
            if inside(self.buttons[i].bbox, x, y) {
                self.buttons[i].clicks += 1;
                let label = self.buttons[i].label.clone();
                if self.dead.contains(&label) {
                    continue;
                }
                self.log.push(format!("click {label}"));
                match label.as_str() {
                    "Send" => {
                        self.status = format!("sent: {}", self.text);
                        self.text.clear();
                    }
                    "Clear" => self.text.clear(),
                    _ => self.status = "settings open".into(),
                }
            }
        }
        self.version += 1;
    }

    pub fn key(&mut self, c: char) {
        if self.focused {
            self.text.push(c);
            self.version += 1;
        }
    }

    /// The box of what a label names, like a model that reads the screen.
    pub fn find(&self, label: &str) -> Option<(i32, i32, i32, i32)> {
        let low = label.to_lowercase();
        if let Some(b) = self.buttons.iter().find(|b| low.contains(&b.label.to_lowercase())) {
            return Some(b.bbox);
        }
        ["text", "box", "field", "message"].iter().any(|w| low.contains(w)).then_some(self.text_box)
    }

    /// A box as `box_2d` ([ymin, xmin, ymax, xmax] on 0-1000).
    pub fn box_2d(&self, b: (i32, i32, i32, i32)) -> Value {
        let (w, h) = (self.width as f64, self.height as f64);
        json!([b.1 as f64 / h * 1000.0, b.0 as f64 / w * 1000.0, b.3 as f64 / h * 1000.0, b.2 as f64 / w * 1000.0])
    }
}

fn fill(img: &mut RgbImage, (x0, y0, x1, y1): (i32, i32, i32, i32), c: [u8; 3]) {
    for y in y0.max(0)..=y1.min(img.height() as i32 - 1) {
        for x in x0.max(0)..=x1.min(img.width() as i32 - 1) {
            img.put_pixel(x as u32, y as u32, Rgb(c));
        }
    }
}

fn outline(img: &mut RgbImage, (x0, y0, x1, y1): (i32, i32, i32, i32), w: i32, c: [u8; 3]) {
    fill(img, (x0, y0, x1, y0 + w - 1), c);
    fill(img, (x0, y1 - w + 1, x1, y1), c);
    fill(img, (x0, y0, x0 + w - 1, y1), c);
    fill(img, (x1 - w + 1, y0, x1, y1), c);
}

/// Real letters (the 5x7 font the nodes use), so the text reader has something to read.
fn letters(img: &mut RgbImage, x: i32, y: i32, text: &str, c: [u8; 3]) {
    font::draw(img, x, y, text, c, 1);
}

/// The usual arrow, 12x19, tip at (x, y).
fn arrow(img: &mut RgbImage, (x, y): (i32, i32)) {
    const ROWS: [&str; 19] = [
        "#", "##", "#.#", "#..#", "#...#", "#....#", "#.....#", "#......#", "#.......#", "#........#", "#.........#",
        "#......#####", "#...#..#", "#..##..#", "#.#  #..#", "##   #..#", "#     #..#", "      #..#", "       ##",
    ];
    for (dy, row) in ROWS.iter().enumerate() {
        for (dx, c) in row.chars().enumerate() {
            let (px, py) = (x + dx as i32, y + dy as i32);
            if c != ' ' && (0..img.width() as i32).contains(&px) && (0..img.height() as i32).contains(&py) {
                img.put_pixel(px as u32, py as u32, Rgb(if c == '#' { [0, 0, 0] } else { [255, 255, 255] }));
            }
        }
    }
}

/// Draw the world as a JPEG.
pub fn render(w: &World) -> Bytes {
    let mut img = RgbImage::from_pixel(w.width, w.height, Rgb([245, 245, 245]));
    fill(&mut img, (0, 0, w.width as i32 - 1, 40), [30, 60, 110]);
    letters(&mut img, 12, 15, &format!("Sim PC | {}", w.status), [255, 255, 255]);
    let tb = w.text_box;
    fill(&mut img, tb, [255, 255, 255]);
    outline(&mut img, tb, 3, if w.focused { [0, 90, 200] } else { [120, 120, 120] });
    let shown: String = w.text.chars().rev().take(48).collect::<Vec<_>>().into_iter().rev().collect();
    if shown.is_empty() {
        letters(&mut img, tb.0 + 8, tb.1 + 18, "Type a message", [160, 160, 160]);
    } else {
        letters(&mut img, tb.0 + 8, tb.1 + 18, &shown, [0, 0, 0]);
    }
    for b in &w.buttons {
        fill(&mut img, b.bbox, [40, 120, 220]);
        outline(&mut img, b.bbox, 2, [20, 60, 120]);
        letters(&mut img, b.bbox.0 + 12, b.bbox.1 + 18, &b.label, [255, 255, 255]);
    }
    for (i, line) in w.log.iter().rev().take(4).rev().enumerate() {
        letters(&mut img, 260, 60 + 18 * i as i32, line, [60, 60, 60]);
    }
    if let Some(t) = w.clock {
        letters(&mut img, w.width as i32 - 60, 15, &format!("{:02}:{:02}", t / 60 % 60, t % 60), [255, 255, 255]);
    }
    if w.draw_pointer {
        arrow(&mut img, w.pointer);
    }
    let mut out = Vec::with_capacity(64 * 1024);
    image::codecs::jpeg::JpegEncoder::new_with_quality(&mut out, 80)
        .encode_image(&img)
        .expect("JPEG encode");
    Bytes::from(out)
}

pub type SharedWorld = Arc<Mutex<World>>;

/// Frames of the world at a fixed rate, newest first, like the board.
pub struct SimFrames {
    world: SharedWorld,
    rx: watch::Receiver<Option<Frame>>,
    task: Mutex<Option<JoinHandle<()>>>,
}

impl SimFrames {
    /// Starts capturing at once (needs a tokio runtime).
    pub fn new(world: SharedWorld, fps: f64) -> Arc<SimFrames> {
        let (tx, rx) = watch::channel(None);
        let w = world.clone();
        let task = tokio::spawn(async move {
            let period = Duration::from_secs_f64(1.0 / fps.max(0.1));
            let mut next = tokio::time::Instant::now();
            let mut cache: Option<(u64, Bytes, u32)> = None;
            let mut seq = 0u32;
            let started = Instant::now();
            loop {
                tokio::time::sleep_until(next).await;
                next += period;
                let snapshot = {
                    let mut w = w.lock().unwrap();
                    // The clock ticks five times a second here, so a short test sees it move.
                    if let Some(t) = w.clock {
                        let now = (started.elapsed().as_millis() / 200) as u32;
                        if now != t {
                            w.clock = Some(now);
                            w.version += 1;
                        }
                    }
                    w.clone()
                };
                let captured = Instant::now();
                if cache.as_ref().map(|c| c.0) != Some(snapshot.version) {
                    let version = snapshot.version;
                    let jpeg = tokio::task::spawn_blocking(move || render(&snapshot)).await.expect("render");
                    let crc = crc32fast::hash(&jpeg);
                    cache = Some((version, jpeg, crc));
                }
                let (_, jpeg, crc) = cache.clone().expect("rendered");
                seq += 1;
                let (width, height) = {
                    let g = w.lock().unwrap();
                    (g.width, g.height)
                };
                if tx.send(Some(Frame { jpeg, width, height, seq, captured, crc })).is_err() {
                    break;
                }
            }
        });
        Arc::new(SimFrames { world, rx, task: Mutex::new(Some(task)) })
    }

    pub fn world(&self) -> &SharedWorld {
        &self.world
    }
}

impl Drop for SimFrames {
    fn drop(&mut self) {
        if let Some(t) = self.task.lock().unwrap().take() {
            t.abort();
        }
    }
}

#[async_trait]
impl FrameSource for SimFrames {
    async fn start(&self) -> anyhow_like::Result<()> {
        Ok(())
    }
    async fn stop(&self) {
        if let Some(t) = self.task.lock().unwrap().take() {
            t.abort();
        }
    }
    async fn next_frame(&self, after: Option<Instant>, timeout: Duration) -> Option<Frame> {
        let mut rx = self.rx.clone();
        let wait = async {
            loop {
                if let Some(f) = rx.borrow_and_update().as_ref() {
                    if after.is_none_or(|a| f.captured > a) {
                        return Some(f.clone());
                    }
                }
                if rx.changed().await.is_err() {
                    return None;
                }
            }
        };
        tokio::time::timeout(timeout, wait).await.ok().flatten()
    }
    fn features(&self) -> Value {
        let w = self.world.lock().unwrap();
        json!({"source": "sim", "width": w.width, "height": w.height})
    }
}

/// Hands that act on the world.
pub struct SimHands {
    world: SharedWorld,
    held: Mutex<BTreeSet<String>>,
    lines: Mutex<Vec<String>>,
    pub releases: AtomicU32,
}

impl SimHands {
    pub fn new(world: SharedWorld) -> Arc<SimHands> {
        Arc::new(SimHands { world, held: Mutex::new(BTreeSet::new()), lines: Mutex::new(Vec::new()), releases: AtomicU32::new(0) })
    }
    /// Every line that reached the hands, in order.
    pub fn lines(&self) -> Vec<String> {
        self.lines.lock().unwrap().clone()
    }
    pub fn held(&self) -> Vec<String> {
        self.held.lock().unwrap().iter().cloned().collect()
    }
    pub fn releases(&self) -> u32 {
        self.releases.load(Ordering::SeqCst)
    }
}

#[async_trait]
impl InputSink for SimHands {
    async fn start(&self) -> anyhow_like::Result<()> {
        Ok(())
    }
    async fn stop(&self) {}
    async fn run(&self, cmd: &Command, size: (u32, u32), mode: Mode, _bound: Option<&Frame>) -> ActResult {
        match &cmd.kind {
            Kind::Element { .. } | Kind::Open { .. } => {
                return ActResult::fail("unsupported: HID input can't reach the target's accessibility tree")
            }
            Kind::Noop { .. } | Kind::Wait { .. } => return ActResult::ok(0),
            _ => {}
        }
        self.lines.lock().unwrap().push(cmd.line.clone());
        if mode == Mode::DryRun {
            return ActResult::ok(0);
        }
        let mut w = self.world.lock().unwrap();
        let scale = |x: i32, y: i32, w: &World| {
            let sx = x as f64 * w.width as f64 / size.0.max(1) as f64;
            let sy = y as f64 * w.height as f64 / size.1.max(1) as f64;
            (sx.round() as i32, sy.round() as i32)
        };
        match &cmd.kind {
            Kind::Click { x, y, .. } => {
                let (x, y) = scale(*x, *y, &w);
                w.click(x, y);
            }
            Kind::Move { x, y } => {
                let (x, y) = scale(*x, *y, &w);
                w.point(x, y);
            }
            Kind::Type { text } => text.chars().for_each(|c| w.key(c)),
            Kind::Press { keys } => {
                let mods = keys.iter().any(|k| matches!(k.as_str(), "ctrl" | "alt" | "win" | "gui" | "cmd"));
                if !mods && keys.iter().any(|k| k == "enter") {
                    w.key('\n');
                }
            }
            Kind::Hold { key } => {
                self.held.lock().unwrap().insert(key.clone());
            }
            Kind::Release { key } => {
                let mut h = self.held.lock().unwrap();
                if key == "all" {
                    h.clear();
                } else {
                    h.remove(key);
                }
            }
            _ => {}
        }
        ActResult::ok(1)
    }
    async fn release_all(&self) -> anyhow_like::Result<Vec<String>> {
        self.releases.fetch_add(1, Ordering::SeqCst);
        Ok(std::mem::take(&mut *self.held.lock().unwrap()).into_iter().collect())
    }
}

/// The approval key a real gate node and the nodes adapter share.
pub const NODE_KEY: &[u8] = b"pocket-test-approval-key";

/// Stands in for a gate node plus the nodes adapter: answers every ask with a
/// MAC made from `key`; the adapter side checks it against `NODE_KEY` and
/// publishes the answer only when it holds.
pub struct TestNode {
    pub asks: Arc<Mutex<Vec<Ask>>>,
    /// Answers whose MAC did not check out (nothing was published).
    pub rejected: Arc<AtomicU32>,
    task: JoinHandle<()>,
}

impl Drop for TestNode {
    fn drop(&mut self) {
        self.task.abort();
    }
}

impl TestNode {
    pub fn spawn(bus: &Bus, key: &[u8], ok: bool, delay: Duration) -> TestNode {
        let asks = Arc::new(Mutex::new(Vec::new()));
        let rejected = Arc::new(AtomicU32::new(0));
        let mut rx = bus.subscribe();
        let (bus, key, a2, r2) = (bus.clone(), key.to_vec(), asks.clone(), rejected.clone());
        let task = tokio::spawn(async move {
            while let Ok(e) = rx.recv().await {
                let Event::Ask(a) = e else { continue };
                a2.lock().unwrap().push(a.clone());
                let (bus, key, r2) = (bus.clone(), key.clone(), r2.clone());
                tokio::spawn(async move {
                    tokio::time::sleep(delay).await;
                    let shown = ask_digest(&a.code, &a.line, &a.why); // the node hashes what it shows
                    let mac = answer_mac(&key, &a.id, ok, &shown);
                    if verify_answer(NODE_KEY, &a.id, ok, &shown, &mac) {
                        bus.publish(Event::Answer { id: a.id, ok, source: "node-mac".into(), digest: shown });
                    } else {
                        r2.fetch_add(1, Ordering::SeqCst);
                    }
                });
            }
        });
        TestNode { asks, rejected, task }
    }

    pub fn asks(&self) -> Vec<Ask> {
        self.asks.lock().unwrap().clone()
    }
}

/// A journal that keeps everything in memory.
#[derive(Default)]
pub struct MemJournal {
    pub rows: Mutex<Vec<(String, Option<Status>, String)>>,
    pub traces: Mutex<Vec<Value>>,
    pub frames: Mutex<Vec<String>>,
}

impl MemJournal {
    pub fn traces(&self) -> Vec<Value> {
        self.traces.lock().unwrap().clone()
    }
    /// Everything written, as one text, to search for leaks.
    pub fn all_text(&self) -> String {
        let rows = self.rows.lock().unwrap();
        let mut s: String = rows.iter().map(|r| format!("{} {}\n", r.0, r.2)).collect();
        for t in self.traces.lock().unwrap().iter() {
            s.push_str(&t.to_string());
            s.push('\n');
        }
        s
    }
}

impl JournalSink for MemJournal {
    fn before(&self, cmd: &Command, _frame: Option<&Frame>) -> i64 {
        let mut r = self.rows.lock().unwrap();
        r.push((cmd.masked(), None, String::new()));
        r.len() as i64 - 1
    }
    fn after(&self, row: i64, status: Status, error: &str) {
        if let Some(r) = self.rows.lock().unwrap().get_mut(row as usize) {
            r.1 = Some(status);
            r.2 = error.to_string();
        }
    }
    fn frame(&self, _frame: &Frame, tag: &str, _point: Option<(i32, i32)>) {
        self.frames.lock().unwrap().push(tag.to_string());
    }
    fn trace(&self, record: Value) {
        self.traces.lock().unwrap().push(record);
    }
}

/// How a rig is set up.
#[derive(Clone, Debug)]
pub struct RigOptions {
    pub fps: f64,
    pub autonomous: bool,
    pub timeout_s: f64,
    pub verify_s: f64,
    pub mode: Mode,
    /// Read the screen's own words, as Pocket does by default.
    pub reader: bool,
    /// A gate node: (signs with the right key, answers yes, delay).
    pub node: Option<(bool, bool, Duration)>,
}

impl Default for RigOptions {
    fn default() -> Self {
        RigOptions { fps: 40.0, autonomous: true, timeout_s: 2.0, verify_s: 0.6, mode: Mode::Drive, reader: true, node: Some((true, true, Duration::from_millis(50))) }
    }
}

/// One text reader for every rig: loading its models takes a moment.
pub fn reader() -> Arc<pocket_read::Reader> {
    static READER: std::sync::OnceLock<Arc<pocket_read::Reader>> = std::sync::OnceLock::new();
    READER.get_or_init(|| Arc::new(pocket_read::Reader::embedded().expect("the built-in text models"))).clone()
}

/// Everything a brain needs, on the simulated PC.
pub struct Rig {
    pub world: SharedWorld,
    pub frames: Arc<SimFrames>,
    pub hands: Arc<SimHands>,
    pub bus: Bus,
    pub session: Arc<Session>,
    pub eyes: Arc<Eyes>,
    pub gate: Arc<Gate>,
    pub actor: Arc<Actor>,
    pub journal: Arc<MemJournal>,
    pub node: Option<TestNode>,
}

impl Rig {
    /// Needs a tokio runtime.
    pub fn new(o: RigOptions) -> Rig {
        let world: SharedWorld = Arc::new(Mutex::new(World::default()));
        let frames = SimFrames::new(world.clone(), o.fps);
        let hands = SimHands::new(world.clone());
        let bus = Bus::new();
        let session = Session::new(bus.clone());
        let eyes = Arc::new(Eyes::new(frames.clone(), EyesOptions::default()));
        let gate = Gate::new(
            hands.clone(),
            Arc::new(AllowAll),
            bus.clone(),
            session.clone(),
            Some(eyes.clone()),
            GateOptions { autonomous: o.autonomous, timeout_s: o.timeout_s, ..Default::default() },
        );
        if o.reader {
            gate.set_screen(Screen { reader: Some(reader()), second: None });
        }
        let journal = Arc::new(MemJournal::default());
        let actor = Arc::new(Actor::new(
            gate.clone(),
            eyes.clone(),
            Some(journal.clone() as Arc<dyn JournalSink>),
            o.mode,
            ActOptions { verify_s: o.verify_s, ..Default::default() },
        ));
        let node = o.node.map(|(right, ok, delay)| {
            let key: &[u8] = if right { NODE_KEY } else { b"someone-else's key" };
            TestNode::spawn(&bus, key, ok, delay)
        });
        Rig { world, frames, hands, bus, session, eyes, gate, actor, journal, node }
    }

    pub fn parts(&self) -> Parts {
        Parts {
            session: self.session.clone(),
            bus: self.bus.clone(),
            eyes: self.eyes.clone(),
            gate: self.gate.clone(),
            actor: self.actor.clone(),
            journal: Some(self.journal.clone() as Arc<dyn JournalSink>),
        }
    }
}

/// Ask a brain for a task and wait until the session ends (done, error or idle).
pub async fn run_task(brain: &dyn Brain, bus: &Bus, session: &Session, text: &str, timeout: Duration) -> State {
    let mut rx = bus.subscribe();
    brain.ask(text).await;
    let wait = async {
        let mut working = false;
        loop {
            match rx.recv().await {
                Ok(Event::State(s, _)) => {
                    if s.working() {
                        working = true;
                    } else if working && s.ended() {
                        return s;
                    }
                }
                Ok(_) => {}
                Err(tokio::sync::broadcast::error::RecvError::Lagged(_)) => {}
                Err(_) => return session.state().await,
            }
        }
    };
    match tokio::time::timeout(timeout, wait).await {
        Ok(s) => s,
        Err(_) => session.state().await,
    }
}

/// A model that plays the "send hello" task sensibly: it reads the simulated
/// screen, names targets in words and gives their boxes. Answers every role
/// of both loops.
pub fn send_hello_model(world: SharedWorld) -> Arc<ScriptFn> {
    Arc::new(move |role: &str, _model: &str, prompt: &str, _images: &[Bytes]| {
        let w = world.lock().unwrap().clone();
        match role {
            "act" => {
                if w.status.starts_with("sent") {
                    json!({"actions": [], "done": true, "evidence": format!("the status bar says {}", w.status), "note": "finished"})
                } else if w.text.contains("hello") {
                    let send = w.find("Send").expect("send button");
                    json!({"actions": [{"click": "the blue Send button", "box_2d": w.box_2d(send)}], "note": "sending", "finishes": true, "done": false})
                } else {
                    json!({
                        "plan": ["write hello in the message box", "press Send"],
                        "actions": [{"click": "the message text box", "box_2d": w.box_2d(w.text_box)}, {"type": "hello"}],
                        "note": "typing", "done": false
                    })
                }
            }
            "planner" => json!({"steps": [
                {"do": "write hello in the message box", "done_when": "the box shows hello"},
                {"do": "press Send", "done_when": "the status says sent"}]}),
            "executor" => {
                if prompt.contains("message box") {
                    json!({"actions": [{"click": "the message text box"}, {"type": "hello"}], "note": "typing"})
                } else {
                    json!({"actions": [{"click": "the blue Send button"}], "note": "sending"})
                }
            }
            "grounder" => {
                let label = prompt
                    .split_once("Find this on the screenshot:")
                    .map(|(_, r)| r.split('\n').next().unwrap_or("").trim())
                    .unwrap_or("");
                match w.find(label) {
                    Some(b) => json!({"found": true, "box_2d": w.box_2d(b)}),
                    None => json!({"found": false}),
                }
            }
            // Fast mode's check at the end: judged on the screen alone.
            "checker" if prompt.starts_with("Judge whether") => {
                let done = w.status.starts_with("sent");
                json!({"done": done, "evidence": format!("the status bar says {}", w.status), "missing": if done { "" } else { "nothing was sent" }})
            }
            "look" => json!({"what": "a text box", "risky": false}),
            "checker" => {
                if prompt.contains("status says sent") {
                    json!({"status": if w.status.starts_with("sent") { "done" } else { "retry" }, "evidence": w.status})
                } else {
                    json!({"status": if w.text.contains("hello") { "done" } else { "retry" }, "evidence": w.text})
                }
            }
            other => panic!("unexpected role {other}"),
        }
    })
}
