//! A small simulated PC screen, to run Pocket V3 end to end with no hardware.
//!
//! The screen has a text box, Send / Clear / Open settings buttons and a
//! status line. SimInput feeds the same HID compiler the real hands use and
//! applies the absolute pointer, clicks and keys to the world, which SimFrames
//! draws with a 5x7 bitmap font. Both adapters share one world by name, so a
//! config can pair them. Rendering is deterministic: the same world gives the
//! same JPEG bytes.

use std::collections::HashMap;
use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::{Duration, Instant};

use async_trait::async_trait;
use bytes::Bytes;
use image::codecs::jpeg::JpegEncoder;
use image::{Rgb, RgbImage};
use pocket_types::{anyhow_like, ActResult, Command, Frame, FrameSource, InputSink, Mode};
use pocket_wire::config::ConfigError;
use pocket_wire::hid::{us_layout, ABSOLUTE};
use pocket_wire::{Compiler, Timing};
use serde::Deserialize;
use serde_json::{json, Value};

use crate::font;

/// Keys the layout reverse map may miss.
const KEY_CHARS: [(u8, char); 5] = [(0x2C, ' '), (0x28, '\n'), (0x2D, '-'), (0x37, '.'), (0x36, ',')];

pub type Rect = (i32, i32, i32, i32);

#[derive(Clone, Debug, PartialEq)]
pub struct Button {
    pub label: String,
    /// x0, y0, x1, y1 in screen pixels, inclusive.
    pub rect: Rect,
    pub clicks: u32,
}

#[derive(Clone, Debug, PartialEq)]
pub struct World {
    pub width: u32,
    pub height: u32,
    pub text: String,
    pub focused: bool,
    pub status: String,
    pub pointer: (i32, i32),
    pub buttons: Vec<Button>,
    pub text_box: Rect,
    /// Goes up on every visible change.
    pub version: u64,
    pub log: Vec<String>,
}

impl Default for World {
    fn default() -> Self {
        let b = |label: &str, rect| Button { label: label.into(), rect, clicks: 0 };
        World {
            width: 640,
            height: 480,
            text: String::new(),
            focused: false,
            status: "ready".into(),
            pointer: (0, 0),
            buttons: vec![
                b("Send", (460, 200, 600, 250)),
                b("Clear", (460, 270, 600, 320)),
                b("Open settings", (40, 380, 240, 430)),
            ],
            text_box: (40, 200, 420, 250),
            version: 0,
            log: Vec::new(),
        }
    }
}

fn inside(r: Rect, x: i32, y: i32) -> bool {
    r.0 <= x && x <= r.2 && r.1 <= y && y <= r.3
}

impl World {
    pub fn click(&mut self, x: i32, y: i32) {
        self.focused = inside(self.text_box, x, y);
        for i in 0..self.buttons.len() {
            if !inside(self.buttons[i].rect, x, y) {
                continue;
            }
            self.buttons[i].clicks += 1;
            let label = self.buttons[i].label.clone();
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
        self.version += 1;
    }

    pub fn key(&mut self, c: char) {
        if self.focused {
            self.text.push(c);
            self.version += 1;
        }
    }

    /// The box of a button or the text box a label names.
    pub fn find(&self, label: &str) -> Option<Rect> {
        let low = label.to_lowercase();
        if let Some(b) = self.buttons.iter().find(|b| low.contains(&b.label.to_lowercase())) {
            return Some(b.rect);
        }
        ["text", "box", "field", "message"].iter().any(|w| low.contains(w)).then_some(self.text_box)
    }

    /// The screen as RGB pixels.
    pub fn draw(&self) -> RgbImage {
        let (w, h) = (self.width as i32, self.height as i32);
        let mut img = RgbImage::from_pixel(self.width, self.height, Rgb([245, 245, 245]));
        let fill = |img: &mut RgbImage, r: Rect, c: [u8; 3]| {
            for y in r.1.max(0)..=r.3.min(h - 1) {
                for x in r.0.max(0)..=r.2.min(w - 1) {
                    img.put_pixel(x as u32, y as u32, Rgb(c));
                }
            }
        };
        let outline = |img: &mut RgbImage, r: Rect, c: [u8; 3], t: i32| {
            fill(img, (r.0, r.1, r.2, r.1 + t - 1), c);
            fill(img, (r.0, r.3 - t + 1, r.2, r.3), c);
            fill(img, (r.0, r.1, r.0 + t - 1, r.3), c);
            fill(img, (r.2 - t + 1, r.1, r.2, r.3), c);
        };
        fill(&mut img, (0, 0, w - 1, 40), [30, 60, 110]);
        font::draw(&mut img, 12, 12, &format!("Sim PC  |  {}", self.status), [255, 255, 255], 2);
        let tb = self.text_box;
        fill(&mut img, tb, [255, 255, 255]);
        outline(&mut img, tb, if self.focused { [0, 90, 200] } else { [120, 120, 120] }, 3);
        let chars: Vec<char> = self.text.chars().collect();
        let shown: String = chars[chars.len().saturating_sub(48)..].iter().map(|&c| if c == '\n' { ' ' } else { c }).collect();
        if shown.is_empty() {
            font::draw(&mut img, tb.0 + 8, tb.1 + 18, "Type a message", [160, 160, 160], 1);
        } else {
            font::draw(&mut img, tb.0 + 8, tb.1 + 18, &shown, [0, 0, 0], 1);
        }
        for b in &self.buttons {
            fill(&mut img, b.rect, [40, 120, 220]);
            outline(&mut img, b.rect, [20, 60, 120], 2);
            font::draw(&mut img, b.rect.0 + 12, b.rect.1 + 18, &b.label, [255, 255, 255], 1);
        }
        let from = self.log.len().saturating_sub(4);
        for (i, line) in self.log[from..].iter().enumerate() {
            font::draw(&mut img, 260, 60 + 18 * i as i32, line, [60, 60, 60], 1);
        }
        img
    }

    /// The screen as a JPEG at quality 80.
    pub fn render(&self) -> Vec<u8> {
        jpeg(&self.draw(), 80)
    }
}

/// Encode RGB pixels as a baseline JPEG.
pub fn jpeg(img: &RgbImage, quality: u8) -> Vec<u8> {
    let mut out = Vec::with_capacity(32 * 1024);
    JpegEncoder::new_with_quality(&mut out, quality).encode_image(img).expect("JPEG into a Vec cannot fail");
    out
}

pub type SharedWorld = Arc<Mutex<World>>;

fn worlds() -> &'static Mutex<HashMap<String, SharedWorld>> {
    static WORLDS: OnceLock<Mutex<HashMap<String, SharedWorld>>> = OnceLock::new();
    WORLDS.get_or_init(Default::default)
}

/// The world of that name, made on first use.
pub fn world(name: &str) -> SharedWorld {
    worlds().lock().unwrap().entry(name.to_string()).or_default().clone()
}

/// Forget a world (the next use of the name starts fresh).
pub fn forget_world(name: &str) {
    worlds().lock().unwrap().remove(name);
}

fn d_world() -> String {
    "default".into()
}
fn d_fps() -> f64 {
    10.0
}

/// [frames] use = "sim".
#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SimFramesOptions {
    #[serde(default = "d_world")]
    pub world: String,
    #[serde(default = "d_fps")]
    pub fps: f64,
}

impl Default for SimFramesOptions {
    fn default() -> Self {
        SimFramesOptions { world: d_world(), fps: d_fps() }
    }
}

/// [frames] use = "sim": draws the world; encodes only when it changed.
pub struct SimFrames {
    w: SharedWorld,
    period: Duration,
    seq: AtomicU32,
    cache: Mutex<Option<(u64, Bytes, u32)>>,
}

impl SimFrames {
    pub fn new(o: SimFramesOptions) -> Result<Self, ConfigError> {
        if !(o.fps > 0.0 && o.fps.is_finite()) {
            return Err(ConfigError("sim: fps must be above 0".into()));
        }
        Ok(SimFrames {
            w: world(&o.world),
            period: Duration::from_secs_f64(1.0 / o.fps),
            seq: AtomicU32::new(0),
            cache: Mutex::new(None),
        })
    }

    pub fn world(&self) -> SharedWorld {
        self.w.clone()
    }

    /// The current screen as a frame, with no wait.
    pub fn grab(&self) -> Frame {
        let (version, width, height) = {
            let w = self.w.lock().unwrap();
            (w.version, w.width, w.height)
        };
        let (jpeg, crc) = {
            let mut c = self.cache.lock().unwrap();
            match c.as_ref() {
                Some((v, j, crc)) if *v == version => (j.clone(), *crc),
                _ => {
                    let snapshot = self.w.lock().unwrap().clone();
                    let j = Bytes::from(snapshot.render());
                    let crc = crc32fast::hash(&j);
                    *c = Some((snapshot.version, j.clone(), crc));
                    (j, crc)
                }
            }
        };
        let seq = self.seq.fetch_add(1, Ordering::Relaxed) + 1;
        Frame { jpeg, width, height, seq, captured: Instant::now(), crc }
    }
}

#[async_trait]
impl FrameSource for SimFrames {
    async fn start(&self) -> anyhow_like::Result<()> {
        Ok(())
    }
    async fn stop(&self) {}
    async fn next_frame(&self, _after: Option<Instant>, _timeout: Duration) -> Option<Frame> {
        tokio::time::sleep(self.period).await;
        Some(self.grab())
    }
    fn features(&self) -> Value {
        let w = self.w.lock().unwrap();
        json!({"source": "sim", "width": w.width, "height": w.height})
    }
}

/// [input] use = "sim".
#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SimInputOptions {
    #[serde(default = "d_world")]
    pub world: String,
}

impl Default for SimInputOptions {
    fn default() -> Self {
        SimInputOptions { world: d_world() }
    }
}

struct Hands {
    compiler: Compiler,
    buttons: u8,
    keys: Vec<u8>,
}

/// [input] use = "sim": compiles like the real hands and plays the reports on the world.
pub struct SimInput {
    w: SharedWorld,
    hands: Mutex<Hands>,
    plain: HashMap<u8, char>,
    shifted: HashMap<u8, char>,
    lines: Mutex<Vec<String>>,
    releases: AtomicU32,
}

impl SimInput {
    pub fn new(o: SimInputOptions) -> Self {
        let layout = us_layout();
        let (mut plain, mut shifted) = (HashMap::new(), HashMap::new());
        let mut chars: Vec<_> = layout.iter().collect();
        chars.sort(); // the same reverse map every run
        for (ch, (code, shift)) in chars {
            (if *shift { &mut shifted } else { &mut plain }).entry(*code).or_insert(*ch);
        }
        SimInput {
            w: world(&o.world),
            hands: Mutex::new(Hands { compiler: Compiler::new(layout, Timing { hold_ms: 0, gap_ms: 0, click_hold_ms: 0 }), buttons: 0, keys: Vec::new() }),
            plain,
            shifted,
            lines: Mutex::new(Vec::new()),
            releases: AtomicU32::new(0),
        }
    }

    pub fn world(&self) -> SharedWorld {
        self.w.clone()
    }
    /// Every command line it took.
    pub fn lines(&self) -> Vec<String> {
        self.lines.lock().unwrap().clone()
    }
    pub fn releases(&self) -> u32 {
        self.releases.load(Ordering::Relaxed)
    }
}

#[async_trait]
impl InputSink for SimInput {
    async fn start(&self) -> anyhow_like::Result<()> {
        Ok(())
    }
    async fn stop(&self) {}

    async fn run(&self, cmd: &Command, frame_size: (u32, u32), mode: Mode, _bound: Option<&Frame>) -> ActResult {
        let mut hands = self.hands.lock().unwrap();
        let compiled = if mode == Mode::DryRun { hands.compiler.clone().compile(cmd, frame_size) } else { hands.compiler.compile(cmd, frame_size) };
        let steps = match compiled {
            Ok(s) => s,
            Err(e) => return ActResult::fail(format!("unsupported: {e}")),
        };
        self.lines.lock().unwrap().push(cmd.line.clone());
        if mode == Mode::DryRun {
            return ActResult::ok(0);
        }
        let mut w = self.w.lock().unwrap();
        for s in &steps {
            if s.op == ABSOLUTE {
                let ax = u16::from_be_bytes([s.data[0], s.data[1]]) as f64;
                let ay = u16::from_be_bytes([s.data[2], s.data[3]]) as f64;
                w.pointer = (
                    (ax / 32767.0 * (w.width - 1) as f64).round_ties_even() as i32,
                    (ay / 32767.0 * (w.height - 1) as f64).round_ties_even() as i32,
                );
                continue;
            }
            let (mods, buttons) = (s.data[0], s.data[8]);
            let keys: Vec<u8> = s.data[2..8].iter().copied().filter(|k| *k != 0).collect();
            if buttons & 1 != 0 && hands.buttons & 1 == 0 {
                let (x, y) = w.pointer;
                w.click(x, y);
            }
            hands.buttons = buttons;
            for k in &keys {
                if hands.keys.contains(k) {
                    continue;
                }
                let table = if mods & 0x02 != 0 { &self.shifted } else { &self.plain };
                let ch = table.get(k).copied().or_else(|| KEY_CHARS.iter().find(|(c, _)| c == k).map(|(_, ch)| *ch));
                if let Some(ch) = ch {
                    if mods & 0x0D == 0 {
                        w.key(ch);
                    }
                }
            }
            hands.keys = keys;
        }
        ActResult::ok(steps.len() as u32)
    }

    async fn release_all(&self) -> anyhow_like::Result<Vec<String>> {
        self.releases.fetch_add(1, Ordering::Relaxed);
        let mut hands = self.hands.lock().unwrap();
        let names = hands.compiler.held();
        hands.compiler.release_all();
        Ok(names)
    }
}
