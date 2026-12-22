//! The Gemini API over REST, built for latency.
//!
//! - One shared client: a connection pool with HTTP/2 (ALPN over rustls),
//!   TCP_NODELAY, TCP and HTTP/2 keep-alive, so every call after the first
//!   reuses an open TLS connection.
//! - `warm()` opens that connection at start-up, so the first real call
//!   doesn't pay DNS + TCP + TLS.
//! - `json()` calls `generateContent` with `responseMimeType: application/json`.
//! - `stream()` calls `streamGenerateContent?alt=sse` and yields each complete
//!   action object as soon as its closing brace arrives.
//!
//! The API key is read from an environment variable at each call, sent only in
//! the `x-goog-api-key` header, and scrubbed from every error message.

use std::sync::Arc;
use std::time::Duration;

use async_trait::async_trait;
use base64::Engine;
use bytes::Bytes;
use futures_util::StreamExt;
use serde::Deserialize;
use serde_json::{json, Value};
use tokio::sync::mpsc;

use super::{first, loose_json, ItemStream, Model, ModelError, Reply, Streamed};

fn d_key_env() -> String {
    "GEMINI_API_KEY".into()
}
fn d_endpoint() -> String {
    "https://generativelanguage.googleapis.com/v1beta/models".into()
}
fn d_timeout() -> f64 {
    30.0
}
fn d_connect() -> f64 {
    5.0
}
fn d_thinking() -> Option<String> {
    // gemini-3.8-flash refuses "minimal"; "low" is its fastest level.
    Some("low".into())
}
fn d_true() -> bool {
    true
}

/// `[brain] provider_options` for `provider = "gemini"`.
#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct GeminiOptions {
    /// The environment variable that holds the API key.
    #[serde(default = "d_key_env")]
    pub key_env: String,
    #[serde(default = "d_endpoint")]
    pub endpoint: String,
    /// The longest a whole call may take.
    #[serde(default = "d_timeout")]
    pub timeout_s: f64,
    #[serde(default = "d_connect")]
    pub connect_timeout_s: f64,
    /// thinkingConfig.thinkingLevel; "" leaves the model's default.
    #[serde(default = "d_thinking")]
    pub thinking_level: Option<String>,
    /// Gemini 3 models ignore or refuse temperature; leave unset for them.
    #[serde(default)]
    pub temperature: Option<f64>,
    #[serde(default)]
    pub max_output_tokens: Option<u32>,
    /// Open the connection at start-up.
    #[serde(default = "d_true")]
    pub warm: bool,
    /// A PEM file with an extra root certificate (a company proxy).
    #[serde(default)]
    pub ca_file: Option<String>,
    /// The model `warm()` touches.
    #[serde(default)]
    pub warm_model: Option<String>,
}

impl Default for GeminiOptions {
    fn default() -> Self {
        GeminiOptions {
            key_env: d_key_env(),
            endpoint: d_endpoint(),
            timeout_s: d_timeout(),
            connect_timeout_s: d_connect(),
            thinking_level: d_thinking(),
            temperature: None,
            max_output_tokens: None,
            warm: true,
            ca_file: None,
            warm_model: None,
        }
    }
}

pub struct Gemini {
    o: GeminiOptions,
    client: reqwest::Client,
}

impl std::fmt::Debug for Gemini {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Gemini").field("endpoint", &self.o.endpoint).field("key_env", &self.o.key_env).finish()
    }
}

impl Gemini {
    pub fn new(o: GeminiOptions) -> Result<Gemini, ModelError> {
        let mut b = reqwest::Client::builder()
            .use_rustls_tls()
            .tcp_nodelay(true)
            .tcp_keepalive(Duration::from_secs(30))
            .pool_idle_timeout(Duration::from_secs(300))
            .pool_max_idle_per_host(8)
            .http2_keep_alive_interval(Duration::from_secs(20))
            .http2_keep_alive_timeout(Duration::from_secs(10))
            .http2_keep_alive_while_idle(true)
            .http2_adaptive_window(true)
            .connect_timeout(Duration::from_secs_f64(o.connect_timeout_s.max(0.1)));
        if let Some(path) = &o.ca_file {
            let pem = std::fs::read(path).map_err(|e| ModelError(format!("ca_file {path}: {e}")))?;
            let cert = reqwest::Certificate::from_pem(&pem).map_err(|e| ModelError(format!("ca_file {path}: {e}")))?;
            b = b.add_root_certificate(cert);
        }
        let client = b.build().map_err(|e| ModelError(format!("HTTP client: {e}")))?;
        Ok(Gemini { o, client })
    }

    fn key(&self) -> Result<String, ModelError> {
        match std::env::var(&self.o.key_env) {
            Ok(k) if !k.trim().is_empty() => Ok(k.trim().to_string()),
            _ => Err(ModelError(format!("set your Gemini API key in the {} environment variable", self.o.key_env))),
        }
    }

    /// The request body for one prompt with images.
    pub fn body(&self, prompt: &str, images: &[Bytes]) -> Value {
        let b64 = base64::engine::general_purpose::STANDARD;
        let mut parts: Vec<Value> = images
            .iter()
            .map(|i| json!({"inline_data": {"mime_type": "image/jpeg", "data": b64.encode(i)}}))
            .collect();
        parts.push(json!({"text": prompt}));
        let mut config = json!({"responseMimeType": "application/json"});
        if let Some(level) = self.o.thinking_level.as_deref().filter(|l| !l.is_empty()) {
            config["thinkingConfig"] = json!({"thinkingLevel": level});
        }
        if let Some(t) = self.o.temperature {
            config["temperature"] = json!(t);
        }
        if let Some(n) = self.o.max_output_tokens {
            config["maxOutputTokens"] = json!(n);
        }
        json!({"contents": [{"role": "user", "parts": parts}], "generationConfig": config})
    }

    async fn post(&self, url: String, body: &Value) -> Result<reqwest::Response, ModelError> {
        let key = self.key()?;
        let data = serde_json::to_vec(body).map_err(|e| ModelError(e.to_string()))?;
        let resp = self
            .client
            .post(url)
            .header("content-type", "application/json")
            .header("x-goog-api-key", &key)
            .timeout(Duration::from_secs_f64(self.o.timeout_s.max(0.1)))
            .body(data)
            .send()
            .await
            .map_err(|e| ModelError(scrub(&format!("Gemini: {e}"), &key)))?;
        let status = resp.status();
        if !status.is_success() {
            let text = resp.text().await.unwrap_or_default();
            // Google wraps the reason in JSON; the reason is what a person needs.
            let said = serde_json::from_str::<Value>(&text).ok().and_then(|v| v.pointer("/error/message")?.as_str().map(str::to_string));
            return Err(ModelError(scrub(&format!("Gemini {}: {}", status.as_u16(), first(said.as_deref().unwrap_or(&text), 300)), &key)));
        }
        Ok(resp)
    }
}

/// Never let the key into a message, even if a server echoes it.
fn scrub(text: &str, key: &str) -> String {
    if key.len() >= 8 {
        text.replace(key, "***")
    } else {
        text.to_string()
    }
}

/// The answer text of one response (or one streamed chunk), thoughts left out.
pub fn reply_text(reply: &Value) -> Result<String, ModelError> {
    if let Some(reason) = reply.pointer("/promptFeedback/blockReason").and_then(Value::as_str) {
        return Err(ModelError(format!("Gemini blocked the prompt: {reason}")));
    }
    let Some(cand) = reply.pointer("/candidates/0") else {
        return Err(ModelError(format!("Gemini gave no answer: {}", first(&reply.to_string(), 300))));
    };
    let mut out = String::new();
    if let Some(parts) = cand.pointer("/content/parts").and_then(Value::as_array) {
        for p in parts {
            if p.get("thought").and_then(Value::as_bool) == Some(true) {
                continue;
            }
            if let Some(t) = p.get("text").and_then(Value::as_str) {
                out.push_str(t);
            }
        }
    }
    Ok(out)
}

/// Splits an SSE byte stream into the `data:` payload of each event.
#[derive(Default)]
pub struct SseLines {
    buf: Vec<u8>,
}

impl SseLines {
    pub fn feed(&mut self, chunk: &[u8]) -> Vec<String> {
        self.buf.extend_from_slice(chunk);
        let mut out = Vec::new();
        loop {
            let end = find_event_end(&self.buf);
            let Some((at, len)) = end else { break };
            let event: Vec<u8> = self.buf.drain(..at + len).collect();
            let text = String::from_utf8_lossy(&event[..at]);
            let data: Vec<&str> = text
                .lines()
                .filter_map(|l| l.strip_prefix("data:"))
                .map(|d| d.strip_prefix(' ').unwrap_or(d))
                .collect();
            if !data.is_empty() {
                out.push(data.join("\n"));
            }
        }
        out
    }
    /// What is left when the stream ends (a last event with no blank line).
    pub fn finish(&mut self) -> Vec<String> {
        if self.buf.is_empty() {
            return Vec::new();
        }
        self.buf.extend_from_slice(b"\n\n");
        self.feed(&[])
    }
}

fn find_event_end(b: &[u8]) -> Option<(usize, usize)> {
    let lf = b.windows(2).position(|w| w == b"\n\n").map(|i| (i, 2));
    let crlf = b.windows(4).position(|w| w == b"\r\n\r\n").map(|i| (i, 4));
    match (lf, crlf) {
        (Some(a), Some(c)) => Some(if a.0 <= c.0 { a } else { c }),
        (a, c) => a.or(c),
    }
}

#[async_trait]
impl Model for Gemini {
    async fn json(&self, _role: &str, model: &str, prompt: &str, images: &[Bytes]) -> Result<Value, ModelError> {
        let url = format!("{}/{}:generateContent", self.o.endpoint, model);
        let resp = self.post(url, &self.body(prompt, images)).await?;
        let raw = resp.bytes().await.map_err(|e| ModelError(format!("Gemini: {e}")))?;
        let reply: Value = serde_json::from_slice(&raw).map_err(|e| ModelError(format!("Gemini sent bad JSON: {e}")))?;
        loose_json(&reply_text(&reply)?)
    }

    fn stream(self: Arc<Self>, _role: &str, model: &str, prompt: &str, images: &[Bytes], key: &str) -> Reply {
        let (tx, rx) = mpsc::channel(64);
        let url = format!("{}/{}:streamGenerateContent?alt=sse", self.o.endpoint, model);
        let body = self.body(prompt, images);
        let key = key.to_string();
        let task = tokio::spawn(async move {
            let last = match self.stream_into(&url, &body, &key, &tx).await {
                Ok(v) => Streamed::Whole(v),
                Err(e) => Streamed::Failed(e),
            };
            let _ = tx.send(last).await;
        });
        Reply::new(rx, task)
    }

    async fn warm(&self) {
        if !self.o.warm {
            return;
        }
        let model = self.o.warm_model.clone().unwrap_or_else(|| "gemini-3.8-flash".into());
        let mut req = self.client.get(format!("{}/{}", self.o.endpoint, model)).timeout(Duration::from_secs(10));
        if let Ok(key) = self.key() {
            req = req.header("x-goog-api-key", key);
        }
        // Any answer, even 403, leaves an open TLS connection in the pool.
        if let Ok(r) = req.send().await {
            let _ = r.bytes().await;
        }
    }
}

impl Gemini {
    async fn stream_into(
        &self,
        url: &str,
        body: &Value,
        key: &str,
        tx: &mpsc::Sender<Streamed>,
    ) -> Result<Value, ModelError> {
        let resp = self.post(url.to_string(), body).await?;
        let mut bytes = resp.bytes_stream();
        let mut sse = SseLines::default();
        let mut items = ItemStream::new(key);
        let handle = |data: String, items: &mut ItemStream| -> Result<Vec<Value>, ModelError> {
            let chunk: Value =
                serde_json::from_str(&data).map_err(|e| ModelError(format!("Gemini sent a bad stream chunk: {e}")))?;
            if chunk.get("candidates").is_none() && chunk.get("promptFeedback").is_none() {
                return Ok(Vec::new()); // usage-only chunk
            }
            Ok(items.feed(&reply_text(&chunk)?))
        };
        while let Some(part) = bytes.next().await {
            let part = part.map_err(|e| ModelError(format!("Gemini stream: {e}")))?;
            for data in sse.feed(&part) {
                for it in handle(data, &mut items)? {
                    if tx.send(Streamed::Item(it)).await.is_err() {
                        return Err(ModelError("cancelled".into()));
                    }
                }
            }
        }
        for data in sse.finish() {
            for it in handle(data, &mut items)? {
                let _ = tx.send(Streamed::Item(it)).await;
            }
        }
        loose_json(items.text())
    }
}
