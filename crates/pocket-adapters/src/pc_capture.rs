//! The PC captures its own screen (the fast path on a PC you own).
//!
//! The screen is read on the machine itself, so a fresh frame costs
//! milliseconds instead of a trip through HDMI and the S3's USB. The Pocket
//! still does the hands, the eyes and the buttons. An unchanged screen reuses
//! the last JPEG with a new time, so nothing is encoded twice.

use std::sync::mpsc as std_mpsc;
use std::sync::Mutex;
use std::time::{Duration, Instant};

use async_trait::async_trait;
use bytes::Bytes;
use image::{imageops, RgbImage};
use pocket_types::{anyhow_like, Frame, FrameSource};
use pocket_wire::config::ConfigError;
use serde::Deserialize;
use serde_json::{json, Value};
use tokio::sync::oneshot;

use crate::sim;

fn d_monitor() -> usize {
    1
}
fn d_fps() -> f64 {
    15.0
}
fn d_max_width() -> u32 {
    1920
}
fn d_quality() -> u8 {
    75
}

/// [frames] use = "pc-capture".
#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PcCaptureOptions {
    /// 1 is the first monitor; 0 the primary one.
    #[serde(default = "d_monitor")]
    pub monitor: usize,
    #[serde(default = "d_fps")]
    pub fps: f64,
    #[serde(default = "d_max_width")]
    pub max_width: u32,
    /// JPEG quality, 1..100.
    #[serde(default = "d_quality")]
    pub quality: u8,
}

impl Default for PcCaptureOptions {
    fn default() -> Self {
        PcCaptureOptions { monitor: d_monitor(), fps: d_fps(), max_width: d_max_width(), quality: d_quality() }
    }
}

type Reply = oneshot::Sender<Result<Frame, String>>;

struct Running {
    tx: std_mpsc::Sender<Reply>,
    size: (u32, u32),
}

/// [frames] use = "pc-capture": this PC's own screen.
pub struct PcCapture {
    o: PcCaptureOptions,
    running: Mutex<Option<Running>>,
}

impl PcCapture {
    pub fn new(o: PcCaptureOptions) -> Result<Self, ConfigError> {
        if !(1..=100).contains(&o.quality) {
            return Err(ConfigError("pc-capture: quality must be 1..100".into()));
        }
        if o.max_width < 16 || o.fps.is_nan() || o.fps <= 0.0 {
            return Err(ConfigError("pc-capture: max_width must be 16 or more and fps above 0".into()));
        }
        Ok(PcCapture { o, running: Mutex::new(None) })
    }
}

fn pick(index: usize) -> Result<xcap::Monitor, String> {
    let all = xcap::Monitor::all().map_err(|e| format!("pc-capture: {e}"))?;
    let m = if index == 0 {
        all.iter().find(|m| m.is_primary().unwrap_or(false)).or(all.first()).cloned()
    } else {
        all.get(index - 1).cloned()
    };
    m.ok_or_else(|| format!("pc-capture: no monitor {index} ({} found)", all.len()))
}

/// One thread owns the capture handle; every grab runs on it.
fn capture_thread(o: PcCaptureOptions, ready: oneshot::Sender<Result<(u32, u32), String>>, rx: std_mpsc::Receiver<Reply>) {
    let monitor = match pick(o.monitor) {
        Ok(m) => m,
        Err(e) => {
            let _ = ready.send(Err(e));
            return;
        }
    };
    let size = (monitor.width().unwrap_or(0), monitor.height().unwrap_or(0));
    let _ = ready.send(Ok(size));
    let mut last: Option<Frame> = None;
    let mut seq = 0u32;
    while let Ok(reply) = rx.recv() {
        let captured = Instant::now();
        let shot = match monitor.capture_image() {
            Ok(s) => s,
            Err(e) => {
                let _ = reply.send(Err(format!("pc-capture: {e}")));
                continue;
            }
        };
        seq = seq.wrapping_add(1);
        // The whole frame: one typed character must count as a change.
        let crc = crc32fast::hash(shot.as_raw());
        if let Some(l) = last.as_ref().filter(|l| l.crc == crc) {
            let _ = reply.send(Ok(Frame { seq, captured, ..l.clone() }));
            continue;
        }
        let (w, h) = shot.dimensions();
        let mut rgb = RgbImage::new(w, h);
        for (d, s) in rgb.as_mut().chunks_exact_mut(3).zip(shot.as_raw().chunks_exact(4)) {
            d.copy_from_slice(&s[..3]);
        }
        if w > o.max_width {
            let nh = ((h as f64) * o.max_width as f64 / w as f64).round().max(1.0) as u32;
            rgb = imageops::resize(&rgb, o.max_width, nh, imageops::FilterType::Triangle);
        }
        let frame = Frame {
            jpeg: Bytes::from(sim::jpeg(&rgb, o.quality)),
            width: rgb.width(),
            height: rgb.height(),
            seq,
            captured,
            crc,
        };
        last = Some(frame.clone());
        let _ = reply.send(Ok(frame));
    }
}

impl PcCapture {
    async fn grab(&self) -> Option<Frame> {
        let tx = self.running.lock().unwrap().as_ref()?.tx.clone();
        let (reply, rx) = oneshot::channel();
        tx.send(reply).ok()?;
        match rx.await {
            Ok(Ok(f)) => Some(f),
            Ok(Err(e)) => {
                tracing::warn!("{e}");
                None
            }
            Err(_) => None,
        }
    }
}

#[async_trait]
impl FrameSource for PcCapture {
    async fn start(&self) -> anyhow_like::Result<()> {
        let (tx, rx) = std_mpsc::channel();
        let (ready_tx, ready) = oneshot::channel();
        let o = self.o.clone();
        std::thread::Builder::new().name("pocket-capture".into()).spawn(move || capture_thread(o, ready_tx, rx))?;
        let size = ready.await.map_err(|_| "pc-capture: the capture thread ended")??;
        *self.running.lock().unwrap() = Some(Running { tx, size });
        Ok(())
    }

    async fn stop(&self) {
        // Dropping the sender ends the thread after its current grab.
        self.running.lock().unwrap().take();
    }

    /// A frame taken after `after`. Unchanged frames come back too (same JPEG,
    /// new time); the brain's pump decides whether one is worth sending.
    async fn next_frame(&self, after: Option<Instant>, timeout: Duration) -> Option<Frame> {
        let deadline = Instant::now() + timeout;
        loop {
            if let Some(a) = after {
                if Instant::now() < a {
                    tokio::time::sleep(a - Instant::now()).await;
                }
            }
            let frame = self.grab().await?;
            if after.is_none_or(|a| frame.captured > a) {
                return Some(frame);
            }
            if Instant::now() >= deadline {
                return None;
            }
        }
    }

    fn features(&self) -> Value {
        let size = self.running.lock().unwrap().as_ref().map(|r| r.size);
        json!({
            "source": "pc-capture",
            "width": size.map(|s| s.0),
            "height": size.map(|s| s.1),
            "fps": self.o.fps,
        })
    }
}
