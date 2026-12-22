//! Adapters with no hardware, for tests and dry runs: the second adapter for
//! the frames and input seams.

use std::path::Path;
use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use async_trait::async_trait;
use bytes::Bytes;
use image::{Rgb, RgbImage};
use pocket_types::{anyhow_like, ActResult, Command, Frame, FrameSource, InputSink, Mode};
use pocket_wire::config::ConfigError;
use pocket_wire::hid::load_layout;
use pocket_wire::{Compiler, Timing};
use serde::Deserialize;
use serde_json::{json, Value};

use crate::{font, sim};

fn d_width() -> u32 {
    1280
}
fn d_height() -> u32 {
    720
}
fn d_fps() -> f64 {
    5.0
}

/// [frames] use = "fake".
#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FakeFramesOptions {
    #[serde(default = "d_width")]
    pub width: u32,
    #[serde(default = "d_height")]
    pub height: u32,
    #[serde(default = "d_fps")]
    pub fps: f64,
}

impl Default for FakeFramesOptions {
    fn default() -> Self {
        FakeFramesOptions { width: d_width(), height: d_height(), fps: d_fps() }
    }
}

/// [frames] use = "fake": one still screen, at `fps`.
pub struct FakeFrames {
    o: FakeFramesOptions,
    jpeg: Bytes,
    crc: u32,
    seq: AtomicU32,
}

impl FakeFrames {
    pub fn new(o: FakeFramesOptions) -> Result<Self, ConfigError> {
        if o.width == 0 || o.height == 0 || o.width > 8192 || o.height > 8192 {
            return Err(ConfigError("fake: width and height must be 1..8192".into()));
        }
        if !(o.fps > 0.0 && o.fps.is_finite()) {
            return Err(ConfigError("fake: fps must be above 0".into()));
        }
        let mut img = RgbImage::from_pixel(o.width, o.height, Rgb([32, 36, 40]));
        font::draw(&mut img, 20, 20, "Pocket V3 fake screen", [230, 230, 230], 2);
        let jpeg = Bytes::from(sim::jpeg(&img, 70));
        let crc = crc32fast::hash(&jpeg);
        Ok(FakeFrames { o, jpeg, crc, seq: AtomicU32::new(0) })
    }
}

#[async_trait]
impl FrameSource for FakeFrames {
    async fn start(&self) -> anyhow_like::Result<()> {
        Ok(())
    }
    async fn stop(&self) {}
    async fn next_frame(&self, _after: Option<Instant>, _timeout: Duration) -> Option<Frame> {
        tokio::time::sleep(Duration::from_secs_f64(1.0 / self.o.fps)).await;
        let seq = self.seq.fetch_add(1, Ordering::Relaxed) + 1;
        Some(Frame { jpeg: self.jpeg.clone(), width: self.o.width, height: self.o.height, seq, captured: Instant::now(), crc: self.crc })
    }
    fn features(&self) -> Value {
        json!({"source": "fake", "width": self.o.width, "height": self.o.height, "fps": self.o.fps})
    }
}

/// [input] use = "fake".
#[derive(Clone, Debug, Default, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FakeInputOptions {
    #[serde(default)]
    pub layout_file: Option<String>,
}

/// [input] use = "fake": compiles commands exactly like the real hands and records them.
pub struct FakeInput {
    compiler: Mutex<Compiler>,
    log: Mutex<Vec<(String, usize)>>,
    releases: AtomicU32,
}

impl FakeInput {
    pub fn new(o: FakeInputOptions) -> Result<Self, ConfigError> {
        let layout = load_layout(o.layout_file.as_deref().map(Path::new)).map_err(|e| ConfigError(e.to_string()))?;
        Ok(FakeInput { compiler: Mutex::new(Compiler::new(layout, Timing::default())), log: Mutex::default(), releases: AtomicU32::new(0) })
    }
    /// (line, steps) for every command it took.
    pub fn log(&self) -> Vec<(String, usize)> {
        self.log.lock().unwrap().clone()
    }
    pub fn releases(&self) -> u32 {
        self.releases.load(Ordering::Relaxed)
    }
}

#[async_trait]
impl InputSink for FakeInput {
    async fn start(&self) -> anyhow_like::Result<()> {
        Ok(())
    }
    async fn stop(&self) {}
    async fn run(&self, cmd: &Command, frame_size: (u32, u32), mode: Mode, _bound: Option<&Frame>) -> ActResult {
        let steps = {
            let mut c = self.compiler.lock().unwrap();
            let r = if mode == Mode::DryRun { c.clone().compile(cmd, frame_size) } else { c.compile(cmd, frame_size) };
            match r {
                Ok(s) => s.len(),
                Err(e) => return ActResult::fail(format!("unsupported: {e}")),
            }
        };
        self.log.lock().unwrap().push((cmd.line.clone(), steps));
        ActResult::ok(if mode == Mode::DryRun { 0 } else { steps as u32 })
    }
    async fn release_all(&self) -> anyhow_like::Result<Vec<String>> {
        let mut c = self.compiler.lock().unwrap();
        let names = c.held();
        c.release_all();
        self.releases.fetch_add(1, Ordering::Relaxed);
        Ok(names)
    }
}
