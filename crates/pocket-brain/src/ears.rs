//! Ears: speech (or typed lines) into text for Pocket.
//!
//! - `stdin`: typed lines, for trying Pocket without a microphone.
//! - `whisper` (cargo feature `whisper`, off by default): whisper.cpp on the
//!   host CPU through whisper-rs, the microphone through cpal. No audio leaves
//!   the PC. Speech is cut by loudness; transcribing starts 250 ms into a
//!   pause and the sentence is committed after 600 ms of quiet (the opensky
//!   and DeskDive timing). When the early text is already a whole command from
//!   the fast path ("scroll down"), it goes at once, without the rest of the wait.

use std::sync::Arc;

use async_trait::async_trait;
use serde::Deserialize;
use tokio::sync::{mpsc, Mutex};

use crate::BrainError;

#[async_trait]
pub trait Ears: Send + Sync {
    async fn start(&self) -> Result<(), BrainError>;
    async fn stop(&self);
    /// The next thing heard, or None when the ears are closed.
    async fn heard(&self) -> Option<String>;
    /// The word a request has to start with, so talk in the room isn't one. None: everything counts.
    fn wake(&self) -> Option<&str> {
        None
    }
}

/// Says whether a text is a whole command that can run as it is.
pub type Quick = Arc<dyn Fn(&str) -> bool + Send + Sync>;

fn d_prompt() -> String {
    "pocket> ".into()
}

/// `[ears] use = "stdin"`.
#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct StdinOptions {
    #[serde(default = "d_prompt")]
    pub prompt: String,
}

pub struct StdinEars {
    o: StdinOptions,
    rx: Mutex<Option<mpsc::Receiver<String>>>,
}

impl StdinEars {
    pub fn new(o: StdinOptions) -> StdinEars {
        StdinEars { o, rx: Mutex::new(None) }
    }
}

#[async_trait]
impl Ears for StdinEars {
    async fn start(&self) -> Result<(), BrainError> {
        let (tx, rx) = mpsc::channel(16);
        let prompt = self.o.prompt.clone();
        std::thread::spawn(move || {
            use std::io::{BufRead, Write};
            let stdin = std::io::stdin();
            loop {
                print!("{prompt}");
                let _ = std::io::stdout().flush();
                let mut line = String::new();
                match stdin.lock().read_line(&mut line) {
                    Ok(0) | Err(_) => break,
                    Ok(_) => {
                        let t = line.trim();
                        if !t.is_empty() && tx.blocking_send(t.to_string()).is_err() {
                            break;
                        }
                    }
                }
            }
        });
        *self.rx.lock().await = Some(rx);
        Ok(())
    }
    async fn stop(&self) {
        *self.rx.lock().await = None;
    }
    async fn heard(&self) -> Option<String> {
        self.rx.lock().await.as_mut()?.recv().await
    }
}

fn d_level() -> f32 {
    0.012
}
fn d_early() -> u32 {
    250
}
fn d_commit() -> u32 {
    600
}
fn d_max() -> f32 {
    15.0
}
fn d_rate() -> u32 {
    16_000
}

/// When speech starts and ends, by loudness.
#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct EndpointOptions {
    /// RMS above this counts as speech.
    #[serde(default = "d_level")]
    pub level: f32,
    /// Start transcribing after this much quiet.
    #[serde(default = "d_early")]
    pub early_ms: u32,
    /// End of sentence after this much quiet.
    #[serde(default = "d_commit")]
    pub commit_ms: u32,
    #[serde(default = "d_max")]
    pub max_s: f32,
    #[serde(default = "d_rate")]
    pub rate: u32,
}

impl Default for EndpointOptions {
    fn default() -> Self {
        EndpointOptions { level: d_level(), early_ms: d_early(), commit_ms: d_commit(), max_s: d_max(), rate: d_rate() }
    }
}

/// What the endpointer decided after a block of audio.
#[derive(Clone, Debug, PartialEq)]
pub enum Cut {
    /// A pause began: transcribe this audio now, ahead of the commit.
    Early(Vec<f32>),
    /// Speech came back: the early transcription is stale.
    CancelEarly,
    /// The sentence is over: this is all of it.
    Commit(Vec<f32>),
}

/// Finds the end of a sentence, block by block.
pub struct Endpointer {
    o: EndpointOptions,
    speech: Vec<f32>,
    quiet_ms: f32,
    early: bool,
}

impl Endpointer {
    pub fn new(o: EndpointOptions) -> Endpointer {
        Endpointer { o, speech: Vec::new(), quiet_ms: 0.0, early: false }
    }

    /// The sentence was taken early: start over with the next one.
    pub fn clear(&mut self) {
        self.speech.clear();
        self.quiet_ms = 0.0;
        self.early = false;
    }

    pub fn feed(&mut self, block: &[f32]) -> Vec<Cut> {
        let mut out = Vec::new();
        if block.is_empty() {
            return out;
        }
        let block_ms = block.len() as f32 * 1000.0 / self.o.rate as f32;
        let rms = (block.iter().map(|s| s * s).sum::<f32>() / block.len() as f32).sqrt();
        if rms > self.o.level {
            self.speech.extend_from_slice(block);
            self.quiet_ms = 0.0;
            if self.early {
                self.early = false;
                out.push(Cut::CancelEarly);
            }
            if self.speech.len() as f32 * 1000.0 / self.o.rate as f32 > self.o.max_s * 1000.0 {
                self.quiet_ms = self.o.commit_ms as f32;
            }
        } else if !self.speech.is_empty() {
            self.speech.extend_from_slice(block);
            self.quiet_ms += block_ms;
            if self.quiet_ms >= self.o.early_ms as f32 && !self.early && self.quiet_ms < self.o.commit_ms as f32 {
                self.early = true;
                out.push(Cut::Early(self.speech.clone()));
            }
        }
        if !self.speech.is_empty() && self.quiet_ms >= self.o.commit_ms as f32 {
            self.quiet_ms = 0.0;
            self.early = false;
            out.push(Cut::Commit(std::mem::take(&mut self.speech)));
        }
        out
    }
}

/// What was said after the wake word, or None when it wasn't said. The word may be
/// heard a letter off ("Pockett, copy that"), and "hey" may come before it.
pub fn after_wake(text: &str, wake: &str) -> Option<String> {
    let clean = |w: &str| w.chars().filter(|c| c.is_alphanumeric()).flat_map(char::to_lowercase).collect::<String>();
    let wake = clean(wake);
    if wake.is_empty() {
        return Some(text.trim().to_string());
    }
    let near = |w: &str| {
        let (a, b): (Vec<char>, Vec<char>) = (w.chars().collect(), wake.chars().collect());
        let head = a.iter().zip(&b).take_while(|(x, y)| x == y).count();
        let tail = a[head..].iter().rev().zip(b[head..].iter().rev()).take_while(|(x, y)| x == y).count();
        a.len().max(b.len()) - head - tail <= usize::from(b.len() >= 5)
    };
    let mut rest = text.trim();
    for _ in 0..2 {
        let (word, after) = rest.split_once(char::is_whitespace).unwrap_or((rest, ""));
        rest = after.trim();
        let w = clean(word);
        if near(&w) {
            return Some(rest.to_string()).filter(|r| !r.is_empty());
        }
        if !["hey", "ok", "okay", "hello", "salut", "dis"].contains(&w.as_str()) {
            return None;
        }
    }
    None
}

/// Build the ears an `[ears]` section names.
pub fn make(spec: &pocket_wire::config::AdapterSpec, quick: Quick) -> Result<Arc<dyn Ears>, BrainError> {
    let _ = &quick; // only spoken ears need it
    match spec.use_.as_str() {
        "stdin" => Ok(Arc::new(StdinEars::new(spec.options_as("ears").map_err(|e| BrainError(e.to_string()))?))),
        #[cfg(feature = "whisper")]
        "whisper" => Ok(Arc::new(whisper::WhisperEars::new(spec.options_as("ears").map_err(|e| BrainError(e.to_string()))?, quick))),
        #[cfg(not(feature = "whisper"))]
        "whisper" => Err(BrainError("whisper ears need the build feature: cargo build --features whisper".into())),
        other => Err(BrainError(format!("[ears] unknown use = {other:?}; use stdin or whisper"))),
    }
}

#[cfg(feature = "whisper")]
pub mod whisper {
    //! whisper.cpp ears. Needs a ggml model file (for example ggml-base.bin).

    use super::*;
    use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
    use whisper_rs::{FullParams, SamplingStrategy, WhisperContext, WhisperContextParameters, WhisperState};

    fn d_threads() -> i32 {
        4
    }
    fn d_wake() -> String {
        "pocket".into()
    }
    fn d_short() -> bool {
        true
    }

    /// `[ears] use = "whisper"`.
    #[derive(Clone, Debug, Deserialize)]
    #[serde(deny_unknown_fields)]
    pub struct WhisperOptions {
        /// Path to a ggml model file ("base" handles English and French).
        pub model: String,
        /// None: detect per sentence.
        #[serde(default)]
        pub language: Option<String>,
        /// Microphone name; None = the system default.
        #[serde(default)]
        pub device: Option<String>,
        #[serde(default = "d_threads")]
        pub threads: i32,
        /// Requests start with this word, unless Talk was pressed on a node just before.
        /// "" takes everything the microphone hears as a request.
        #[serde(default = "d_wake")]
        pub wake: String,
        /// Whisper works on 30 seconds of sound whatever was said. True: only on
        /// as much as there is, which is several times faster for a short command.
        #[serde(default = "d_short")]
        pub short_window: bool,
        #[serde(flatten)]
        pub cut: EndpointOptions,
    }

    pub struct WhisperEars {
        o: WhisperOptions,
        rx: Mutex<Option<mpsc::Receiver<String>>>,
        stop: Arc<std::sync::atomic::AtomicBool>,
        quick: Quick,
    }

    /// The model with one working state, kept between sentences.
    pub struct Listener {
        state: std::sync::Mutex<WhisperState>,
        o: WhisperOptions,
    }

    impl WhisperEars {
        pub fn new(o: WhisperOptions, quick: Quick) -> WhisperEars {
            WhisperEars { quick, o, rx: Mutex::new(None), stop: Arc::new(std::sync::atomic::AtomicBool::new(false)) }
        }
    }

    impl Listener {
        pub fn new(o: WhisperOptions) -> Result<Listener, BrainError> {
            let bad = |e: String| BrainError(format!("whisper model {}: {e}", o.model));
            let ctx = WhisperContext::new_with_params(&o.model, WhisperContextParameters::default()).map_err(|e| bad(e.to_string()))?;
            let state = ctx.create_state().map_err(|e| bad(e.to_string()))?;
            Ok(Listener { state: std::sync::Mutex::new(state), o })
        }

        /// 16 kHz mono sound to text.
        pub fn hear(&self, audio: &[f32]) -> String {
            let o = &self.o;
            let mut state = self.state.lock().unwrap_or_else(|e| e.into_inner());
            let mut p = FullParams::new(SamplingStrategy::Greedy { best_of: 1 });
            p.set_language(o.language.as_deref());
            p.set_no_context(true);
            p.set_n_threads(o.threads);
            p.set_print_progress(false);
            p.set_print_realtime(false);
            p.set_print_special(false);
            p.set_print_timestamps(false);
            if o.short_window {
                // 50 steps a second; with less than about 8 seconds of room it starts to make words up.
                let steps = audio.len() * 50 / 16_000 + 128;
                p.set_audio_ctx(steps.clamp(384, 1500) as i32);
            }
            // Whisper refuses less than a second of sound.
            let mut audio = std::borrow::Cow::Borrowed(audio);
            if audio.len() < 17_600 {
                audio.to_mut().resize(17_600, 0.0);
            }
            if state.full(p, &audio).is_err() {
                return String::new();
            }
            let n = state.full_n_segments().unwrap_or(0);
            let parts: Vec<String> =
                (0..n).filter_map(|i| state.full_get_segment_text_lossy(i).ok()).map(|s| s.trim().to_string()).collect();
            parts.join(" ").trim().to_string()
        }
    }

    /// Mono at `to` Hz from interleaved samples at `from` Hz (linear).
    fn mono_resample(data: &[f32], channels: usize, from: u32, to: u32) -> Vec<f32> {
        let mono: Vec<f32> = data.chunks(channels.max(1)).map(|c| c.iter().sum::<f32>() / c.len() as f32).collect();
        if from == to || mono.is_empty() {
            return mono;
        }
        let n = (mono.len() as u64 * to as u64 / from as u64) as usize;
        (0..n)
            .map(|i| {
                let pos = i as f64 * from as f64 / to as f64;
                let j = pos as usize;
                let f = (pos - j as f64) as f32;
                let a = mono[j.min(mono.len() - 1)];
                let b = mono[(j + 1).min(mono.len() - 1)];
                a + (b - a) * f
            })
            .collect()
    }

    #[async_trait]
    impl Ears for WhisperEars {
        async fn start(&self) -> Result<(), BrainError> {
            let ears = Arc::new(Listener::new(self.o.clone())?);
            let quick = self.quick.clone();
            let (tx, rx) = mpsc::channel(8);
            let (o, stop) = (self.o.clone(), self.stop.clone());
            let (ready_tx, ready_rx) = std::sync::mpsc::channel::<Result<(), String>>();
            // cpal streams are not Send: the microphone lives on its own thread.
            std::thread::spawn(move || {
                let host = cpal::default_host();
                let device = match &o.device {
                    Some(name) => host.input_devices().ok().and_then(|mut d| d.find(|d| d.name().ok().as_deref() == Some(name))),
                    None => host.default_input_device(),
                };
                let Some(device) = device else {
                    let _ = ready_tx.send(Err("no microphone".into()));
                    return;
                };
                let config = match device.default_input_config() {
                    Ok(c) => c,
                    Err(e) => {
                        let _ = ready_tx.send(Err(e.to_string()));
                        return;
                    }
                };
                let (from, channels) = (config.sample_rate().0, config.channels() as usize);
                let (atx, arx) = std::sync::mpsc::channel::<Vec<f32>>();
                let stream = device.build_input_stream(
                    &config.into(),
                    move |data: &[f32], _| {
                        let _ = atx.send(data.to_vec());
                    },
                    |_| {},
                    None,
                );
                let stream = match stream {
                    Ok(s) => s,
                    Err(e) => {
                        let _ = ready_tx.send(Err(e.to_string()));
                        return;
                    }
                };
                if let Err(e) = stream.play() {
                    let _ = ready_tx.send(Err(e.to_string()));
                    return;
                }
                let _ = ready_tx.send(Ok(()));
                let mut cut = Endpointer::new(o.cut.clone());
                let block = (o.cut.rate / 50) as usize; // 20 ms
                let mut pending: Vec<f32> = Vec::new();
                let mut early: Option<std::thread::JoinHandle<String>> = None;
                let mut ready: Option<String> = None;
                while !stop.load(std::sync::atomic::Ordering::SeqCst) {
                    let Ok(raw) = arx.recv_timeout(std::time::Duration::from_millis(200)) else { continue };
                    pending.extend(mono_resample(&raw, channels, from, o.cut.rate));
                    while pending.len() >= block {
                        let b: Vec<f32> = pending.drain(..block).collect();
                        // A whole command, heard early: don't wait for the rest of the pause.
                        if early.as_ref().is_some_and(|h| h.is_finished()) {
                            let text = early.take().and_then(|h| h.join().ok()).unwrap_or_default();
                            if quick(&text) {
                                cut.clear();
                                if tx.blocking_send(text).is_err() {
                                    return;
                                }
                            } else {
                                ready = Some(text);
                            }
                        }
                        for c in cut.feed(&b) {
                            match c {
                                Cut::Early(audio) => {
                                    let ears = ears.clone();
                                    early = Some(std::thread::spawn(move || ears.hear(&audio)));
                                }
                                Cut::CancelEarly => (early, ready) = (None, None),
                                Cut::Commit(audio) => {
                                    let text = match early.take() {
                                        _ if ready.is_some() => ready.take().unwrap_or_default(),
                                        Some(h) => h.join().unwrap_or_default(),
                                        None => ears.hear(&audio),
                                    };
                                    if !text.is_empty() && tx.blocking_send(text).is_err() {
                                        return;
                                    }
                                }
                            }
                        }
                    }
                }
                drop(stream);
            });
            match tokio::task::spawn_blocking(move || ready_rx.recv()).await {
                Ok(Ok(Ok(()))) => {
                    *self.rx.lock().await = Some(rx);
                    Ok(())
                }
                Ok(Ok(Err(e))) => Err(BrainError(format!("microphone: {e}"))),
                _ => Err(BrainError("microphone thread ended".into())),
            }
        }
        async fn stop(&self) {
            self.stop.store(true, std::sync::atomic::Ordering::SeqCst);
            *self.rx.lock().await = None;
        }
        async fn heard(&self) -> Option<String> {
            self.rx.lock().await.as_mut()?.recv().await
        }
        fn wake(&self) -> Option<&str> {
            Some(self.o.wake.as_str()).filter(|w| !w.is_empty())
        }
    }
}
