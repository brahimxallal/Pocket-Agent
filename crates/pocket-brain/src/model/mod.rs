//! Model providers. A provider takes one prompt plus screenshots and returns
//! one JSON object, or streams it: each complete item of a top-level array as
//! soon as it arrives, then the whole object.
//!
//! - `gemini`: the Gemini API over one pooled HTTP/2 connection.
//! - `scripted`: answers from a Rust function, for tests and benchmarks.

pub mod gemini;
pub mod jsonstream;

use std::collections::HashMap;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use async_trait::async_trait;
use bytes::Bytes;
use serde_json::Value;
use tokio::sync::mpsc;
use tokio::task::JoinHandle;
use pocket_wire::toml;

pub use gemini::{Gemini, GeminiOptions};
pub use jsonstream::ItemStream;

/// A model call that failed: transport, HTTP status, or an unreadable reply.
#[derive(Clone, Debug, PartialEq, Eq, thiserror::Error)]
#[error("{0}")]
pub struct ModelError(pub String);

/// One piece of a streamed reply.
#[derive(Clone, Debug)]
pub enum Streamed {
    /// A complete item of the watched array.
    Item(Value),
    /// The whole reply, parsed. Always the last piece of a good stream.
    Whole(Value),
    /// The call failed; nothing more follows.
    Failed(ModelError),
}

/// A reply in flight. Dropping it cancels the call.
pub struct Reply {
    pub rx: mpsc::Receiver<Streamed>,
    task: Option<JoinHandle<()>>,
}

impl Reply {
    pub fn new(rx: mpsc::Receiver<Streamed>, task: JoinHandle<()>) -> Reply {
        Reply { rx, task: Some(task) }
    }
    /// The next piece, or None when the producer is gone.
    pub async fn next(&mut self) -> Option<Streamed> {
        self.rx.recv().await
    }
    /// Wait for the whole reply, skipping items.
    pub async fn whole(mut self) -> Result<Value, ModelError> {
        while let Some(p) = self.rx.recv().await {
            match p {
                Streamed::Item(_) => {}
                Streamed::Whole(v) => return Ok(v),
                Streamed::Failed(e) => return Err(e),
            }
        }
        Err(ModelError("the model's stream ended without a reply".into()))
    }
}

impl Drop for Reply {
    fn drop(&mut self) {
        if let Some(t) = self.task.take() {
            t.abort();
        }
    }
}

#[async_trait]
pub trait Model: Send + Sync + 'static {
    /// One prompt with images in, one JSON object out.
    async fn json(&self, role: &str, model: &str, prompt: &str, images: &[Bytes]) -> Result<Value, ModelError>;

    /// The same call, streamed: items of the top-level array `key` as they
    /// complete, then the whole object. The default waits for `json`.
    fn stream(self: Arc<Self>, role: &str, model: &str, prompt: &str, images: &[Bytes], key: &str) -> Reply {
        let (tx, rx) = mpsc::channel(64);
        let (role, model, prompt, images, key) =
            (role.to_string(), model.to_string(), prompt.to_string(), images.to_vec(), key.to_string());
        let task = tokio::spawn(async move {
            match self.json(&role, &model, &prompt, &images).await {
                Ok(v) => {
                    if let Some(items) = v.get(&key).and_then(Value::as_array) {
                        for it in items {
                            if tx.send(Streamed::Item(it.clone())).await.is_err() {
                                return;
                            }
                        }
                    }
                    let _ = tx.send(Streamed::Whole(v)).await;
                }
                Err(e) => {
                    let _ = tx.send(Streamed::Failed(e)).await;
                }
            }
        });
        Reply::new(rx, task)
    }

    /// Open the connection ahead of the first real call. Errors are ignored.
    async fn warm(&self) {}
}

/// Parse a reply's text into a JSON object, forgiving code fences and chatter
/// around it.
pub fn loose_json(text: &str) -> Result<Value, ModelError> {
    let t = text.trim();
    let (start, end) = (t.find('{'), t.rfind('}'));
    let (Some(s), Some(e)) = (start, end) else {
        return Err(ModelError(format!("model reply is not a JSON object: {:?}", first(t, 120))));
    };
    if e < s {
        return Err(ModelError(format!("model reply is not a JSON object: {:?}", first(t, 120))));
    }
    serde_json::from_str(&t[s..=e]).map_err(|err| ModelError(format!("model reply is not valid JSON: {err}")))
}

pub(crate) fn first(s: &str, n: usize) -> &str {
    match s.char_indices().nth(n) {
        Some((i, _)) => &s[..i],
        None => s,
    }
}

/// The function a scripted model answers from: (role, model, prompt, images).
/// A `Value::String` is taken as raw reply text and parsed like a real reply.
pub type ScriptFn = dyn Fn(&str, &str, &str, &[Bytes]) -> Value + Send + Sync;

/// A deterministic model for tests: answers from a function after a set delay.
pub struct Scripted {
    f: Arc<ScriptFn>,
    /// Time before the first byte of each reply.
    pub latency: Duration,
    /// Streamed replies come in pieces of this many characters.
    pub chunk: usize,
    /// Pause between streamed pieces.
    pub gap: Duration,
    calls: Mutex<Vec<String>>,
}

impl Scripted {
    pub fn new(f: Arc<ScriptFn>, latency: Duration) -> Scripted {
        Scripted { f, latency, chunk: 16, gap: Duration::ZERO, calls: Mutex::new(Vec::new()) }
    }
    /// Every call so far, by role, in order.
    pub fn calls(&self) -> Vec<String> {
        self.calls.lock().unwrap().clone()
    }
    pub fn calls_by_role(&self) -> HashMap<String, usize> {
        let mut m = HashMap::new();
        for r in self.calls() {
            *m.entry(r).or_insert(0) += 1;
        }
        m
    }
    fn answer(&self, role: &str, model: &str, prompt: &str, images: &[Bytes]) -> String {
        self.calls.lock().unwrap().push(role.to_string());
        match (self.f)(role, model, prompt, images) {
            Value::String(s) => s,
            v => v.to_string(),
        }
    }
}

#[async_trait]
impl Model for Scripted {
    async fn json(&self, role: &str, model: &str, prompt: &str, images: &[Bytes]) -> Result<Value, ModelError> {
        let text = self.answer(role, model, prompt, images);
        tokio::time::sleep(self.latency).await;
        loose_json(&text)
    }

    fn stream(self: Arc<Self>, role: &str, model: &str, prompt: &str, images: &[Bytes], key: &str) -> Reply {
        let text = self.answer(role, model, prompt, images);
        let (tx, rx) = mpsc::channel(64);
        let key = key.to_string();
        let me = self.clone();
        let task = tokio::spawn(async move {
            tokio::time::sleep(me.latency).await;
            let mut parser = ItemStream::new(&key);
            let chars: Vec<char> = text.chars().collect();
            for piece in chars.chunks(me.chunk.max(1)) {
                let piece: String = piece.iter().collect();
                for it in parser.feed(&piece) {
                    if tx.send(Streamed::Item(it)).await.is_err() {
                        return;
                    }
                }
                if !me.gap.is_zero() {
                    tokio::time::sleep(me.gap).await;
                }
            }
            let last = match loose_json(parser.text()) {
                Ok(v) => Streamed::Whole(v),
                Err(e) => Streamed::Failed(e),
            };
            let _ = tx.send(last).await;
        });
        Reply::new(rx, task)
    }
}

/// Build a provider by name. `scripted` needs a function, so it is only made
/// in code (see [`Scripted::new`]); here it is refused with a clear message.
pub fn make(provider: &str, options: &toml::Table) -> Result<Arc<dyn Model>, ModelError> {
    match provider {
        "gemini" => {
            let o: GeminiOptions = toml::Value::Table(options.clone())
                .try_into()
                .map_err(|e| ModelError(format!("[brain] provider_options: {e}")))?;
            Ok(Arc::new(Gemini::new(o)?))
        }
        "scripted" => Err(ModelError("the scripted model is made in code: Scripted::new(function, latency)".into())),
        other => Err(ModelError(format!("unknown model provider {other:?}; use gemini or scripted"))),
    }
}
