//! The Pocket's S3 capture board (firmware/s3_capture).
//!
//! Frames come down one long-lived HTTPS response (multipart/x-mixed-replace):
//! the board pushes each new JPEG once. When the screen hasn't changed it sends
//! an empty "same" part instead: the host learns the screen is still current,
//! and the connection proves it is alive, for a few bytes.
//!
//! Input goes up as POSTs of HID steps, cut into short batches so a stop never
//! waits behind a long one. A second connection carries the stop and the
//! keep-alive that tells the board's watchdog a held key is still meant.

use std::io;
use std::path::Path;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex as StdMutex};
use std::time::{Duration, Instant};

use async_trait::async_trait;
use bytes::Bytes;
use pocket_types::{anyhow_like, ActResult, Command, Frame, FrameSource, InputSink, Mode};
use pocket_wire::config::ConfigError;
use pocket_wire::hid::{load_layout, Step};
use pocket_wire::{pack, pack_v3, Compiler, Timing};
use rustls::pki_types::ServerName;
use rustls::ClientConfig;
use serde::Deserialize;
use serde_json::{json, Map, Value};
use tokio::io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader};
use tokio::net::TcpStream;
use tokio::sync::{watch, Mutex};
use tokio::task::JoinHandle;
use tokio_rustls::client::TlsStream;
use tokio_rustls::TlsConnector;

use crate::multipart::{BoardClock, MultipartReader, Part};
use crate::tls;

// ---------------------------------------------------------------------------
// Options

fn d_port() -> u16 {
    443
}
fn d_token_env() -> String {
    "POCKET_BOARD_TOKEN".into()
}
fn d_io_timeout() -> f64 {
    2.0
}
fn d_stream_path() -> String {
    "/v2/stream".into()
}
fn d_reconnect() -> f64 {
    1.0
}
fn d_stall() -> f64 {
    3.0
}
fn d_input_path() -> String {
    "/v2/input".into()
}
fn d_hold() -> u32 {
    12
}
fn d_gap() -> u32 {
    8
}
fn d_click_hold() -> u32 {
    30
}
fn d_batch() -> u32 {
    1500
}
fn d_keepalive() -> u32 {
    150
}
fn d_wire() -> String {
    "auto".into()
}
fn d_max_age() -> u32 {
    4000
}

/// What both board adapters need to reach the board.
#[derive(Clone, Debug)]
pub struct BoardOptions {
    pub host: String,
    pub port: u16,
    pub token_env: String,
    pub cert_sha256: Option<String>,
    pub ca_file: Option<String>,
    pub io_timeout_s: f64,
}

impl BoardOptions {
    fn check(&self) -> Result<(), ConfigError> {
        if let Some(pin) = &self.cert_sha256 {
            tls::parse_pin(pin).map_err(ConfigError)?;
        }
        if self.cert_sha256.is_none() && self.ca_file.is_none() {
            return Err(ConfigError("set cert_sha256 (pin) or ca_file for the board's TLS".into()));
        }
        if self.cert_sha256.is_some() && self.ca_file.is_some() {
            return Err(ConfigError(tls::BOTH.into()));
        }
        if self.io_timeout_s.is_nan() || self.io_timeout_s <= 0.0 {
            return Err(ConfigError("io_timeout_s must be above 0".into()));
        }
        Ok(())
    }

    /// The board token from the environment: 32 characters or more.
    pub fn token(&self) -> io::Result<String> {
        let t = std::env::var(&self.token_env).unwrap_or_default();
        if t.chars().count() < 32 {
            return Err(io::Error::other(format!(
                "set the board token (32+ characters) in the {} environment variable",
                self.token_env
            )));
        }
        Ok(t)
    }

    fn io_timeout(&self) -> Duration {
        Duration::from_secs_f64(self.io_timeout_s)
    }
}

/// [frames] use = "s3-mjpeg".
#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct S3FramesOptions {
    pub host: String,
    #[serde(default = "d_port")]
    pub port: u16,
    #[serde(default = "d_token_env")]
    pub token_env: String,
    #[serde(default)]
    pub cert_sha256: Option<String>,
    #[serde(default)]
    pub ca_file: Option<String>,
    #[serde(default = "d_io_timeout")]
    pub io_timeout_s: f64,
    #[serde(default = "d_stream_path")]
    pub path: String,
    #[serde(default = "d_reconnect")]
    pub reconnect_s: f64,
    /// The board sends at least a heartbeat every second.
    #[serde(default = "d_stall")]
    pub stall_s: f64,
}

impl S3FramesOptions {
    pub fn new(host: &str) -> Self {
        S3FramesOptions {
            host: host.into(),
            port: d_port(),
            token_env: d_token_env(),
            cert_sha256: None,
            ca_file: None,
            io_timeout_s: d_io_timeout(),
            path: d_stream_path(),
            reconnect_s: d_reconnect(),
            stall_s: d_stall(),
        }
    }
    pub fn board(&self) -> BoardOptions {
        BoardOptions {
            host: self.host.clone(),
            port: self.port,
            token_env: self.token_env.clone(),
            cert_sha256: self.cert_sha256.clone(),
            ca_file: self.ca_file.clone(),
            io_timeout_s: self.io_timeout_s,
        }
    }
}

/// [input] use = "s3-promicro".
#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct S3InputOptions {
    pub host: String,
    #[serde(default = "d_port")]
    pub port: u16,
    #[serde(default = "d_token_env")]
    pub token_env: String,
    #[serde(default)]
    pub cert_sha256: Option<String>,
    #[serde(default)]
    pub ca_file: Option<String>,
    #[serde(default = "d_io_timeout")]
    pub io_timeout_s: f64,
    #[serde(default = "d_input_path")]
    pub path: String,
    #[serde(default)]
    pub layout_file: Option<String>,
    #[serde(default = "d_hold")]
    pub hold_ms: u32,
    #[serde(default = "d_gap")]
    pub gap_ms: u32,
    #[serde(default = "d_click_hold")]
    pub click_hold_ms: u32,
    /// Longest batch the board runs before the host can cut in.
    #[serde(default = "d_batch")]
    pub batch_ms: u32,
    /// Must stay well under the board's hold watchdog (400 ms).
    #[serde(default = "d_keepalive")]
    pub keepalive_ms: u32,
    /// "pv3": frame-bound batches, "pv2": the V2 board, "auto": ask the board.
    #[serde(default = "d_wire")]
    pub wire: String,
    /// The board refuses a batch planned on an older frame.
    #[serde(default = "d_max_age")]
    pub max_frame_age_ms: u32,
    /// True: also refuse when anything on screen changed (a clock tick counts).
    #[serde(default)]
    pub require_unchanged: bool,
}

impl S3InputOptions {
    pub fn new(host: &str) -> Self {
        S3InputOptions {
            host: host.into(),
            port: d_port(),
            token_env: d_token_env(),
            cert_sha256: None,
            ca_file: None,
            io_timeout_s: d_io_timeout(),
            path: d_input_path(),
            layout_file: None,
            hold_ms: d_hold(),
            gap_ms: d_gap(),
            click_hold_ms: d_click_hold(),
            batch_ms: d_batch(),
            keepalive_ms: d_keepalive(),
            wire: d_wire(),
            max_frame_age_ms: d_max_age(),
            require_unchanged: false,
        }
    }
    pub fn board(&self) -> BoardOptions {
        BoardOptions {
            host: self.host.clone(),
            port: self.port,
            token_env: self.token_env.clone(),
            cert_sha256: self.cert_sha256.clone(),
            ca_file: self.ca_file.clone(),
            io_timeout_s: self.io_timeout_s,
        }
    }
}

// ---------------------------------------------------------------------------
// The link

type Conn = BufReader<TlsStream<TcpStream>>;

/// How to reach the board: options plus the checked TLS setup.
#[derive(Clone)]
struct Board {
    o: BoardOptions,
    tls: Arc<ClientConfig>,
    name: ServerName<'static>,
}

impl Board {
    fn new(o: BoardOptions) -> Result<Self, ConfigError> {
        o.check()?;
        let (tls, name) =
            tls::client_config(&o.host, o.cert_sha256.as_deref(), o.ca_file.as_deref()).map_err(ConfigError)?;
        Ok(Board { o, tls, name })
    }

    /// TCP, then TLS: the pin is checked in the handshake, before any byte is sent.
    async fn connect(&self) -> io::Result<Conn> {
        let tcp = TcpStream::connect((self.o.host.as_str(), self.o.port)).await?;
        tcp.set_nodelay(true)?;
        let tls = TlsConnector::from(self.tls.clone()).connect(self.name.clone(), tcp).await?;
        Ok(BufReader::with_capacity(64 * 1024, tls))
    }
}

/// Read a response head, up to and including the blank line.
async fn read_head(conn: &mut Conn) -> io::Result<String> {
    let mut head = Vec::with_capacity(256);
    loop {
        let n = conn.read_until(b'\n', &mut head).await?;
        if n == 0 {
            return Err(io::Error::new(io::ErrorKind::UnexpectedEof, "board closed the connection"));
        }
        if head.ends_with(b"\r\n\r\n") {
            return Ok(head.iter().map(|&b| b as char).collect());
        }
        if head.len() > 16 * 1024 {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "response head over 16 KB"));
        }
    }
}

fn status_of(head: &str) -> u16 {
    head.split("\r\n").next().and_then(|l| l.split_whitespace().nth(1)).and_then(|s| s.parse().ok()).unwrap_or(0)
}

fn first_line(head: &str) -> &str {
    head.split("\r\n").next().unwrap_or("")
}

fn content_length(head: &str) -> Option<usize> {
    head.split("\r\n")
        .filter(|l| l.to_ascii_lowercase().starts_with("content-length"))
        .find_map(|l| l.split_once(':').and_then(|(_, v)| v.trim().parse().ok()))
}

/// A board reply. `refused`: the PV3I guard refused the batch and sent nothing.
#[derive(Debug, Clone)]
pub struct Reply {
    pub json: Value,
    pub refused: bool,
}

impl Reply {
    fn int(&self, k: &str) -> i64 {
        self.json.get(k).and_then(Value::as_i64).unwrap_or(0)
    }
    fn text(&self, k: &str) -> Option<String> {
        self.json.get(k).and_then(Value::as_str).map(str::to_string)
    }
}

/// One keep-alive HTTPS connection to the board, one request at a time.
struct Link {
    board: Board,
    conn: Mutex<Option<Conn>>,
}

impl Link {
    fn new(board: Board) -> Self {
        Link { board, conn: Mutex::new(None) }
    }

    async fn drop_conn(&self) {
        *self.conn.lock().await = None;
    }

    /// Send one request and read its JSON reply. The connection is put back
    /// only after a whole exchange: a cut request leaves it out of step, so
    /// any error, timeout or cancel drops it.
    async fn exchange(&self, request: Vec<u8>, path: &str, timeout: Duration) -> io::Result<(u16, String, Value)> {
        let mut slot = self.conn.lock().await;
        let taken = slot.take();
        let work = async {
            let mut conn = match taken {
                Some(c) => c,
                None => self.board.connect().await?,
            };
            conn.get_mut().write_all(&request).await?;
            conn.get_mut().flush().await?;
            let head = read_head(&mut conn).await?;
            let len = content_length(&head)
                .filter(|n| *n <= 65536)
                .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidData, format!("{path}: board reply without a sane Content-Length")))?;
            let mut body = vec![0u8; len];
            conn.read_exact(&mut body).await?;
            let v: Value = serde_json::from_slice(&body)
                .map_err(|e| io::Error::new(io::ErrorKind::InvalidData, format!("{path}: bad JSON: {e}")))?;
            Ok::<_, io::Error>((conn, head, v))
        };
        let (conn, head, v) = tokio::time::timeout(timeout, work)
            .await
            .map_err(|_| io::Error::new(io::ErrorKind::TimedOut, format!("{path}: no reply in time")))??;
        let status = status_of(&head);
        *slot = Some(conn);
        Ok((status, head, v))
    }

    async fn post(&self, path: &str, body: &[u8], timeout: Duration) -> io::Result<Reply> {
        let token = self.board.o.token()?;
        let mut req = format!(
            "POST {path} HTTP/1.1\r\nHost: {}\r\nAuthorization: Bearer {token}\r\n\
             Content-Type: application/octet-stream\r\nContent-Length: {}\r\n\r\n",
            self.board.o.host,
            body.len()
        )
        .into_bytes();
        req.extend_from_slice(body);
        let (status, head, json) = self.exchange(req, path, timeout).await?;
        let reply = Reply { json, refused: false };
        if (status == 409 || status == 400) && reply.json.get("done").and_then(Value::as_i64) == Some(0) {
            return Ok(Reply { refused: true, ..reply }); // PV3I guard: nothing was sent
        }
        if status != 200 {
            self.drop_conn().await;
            return Err(io::Error::other(format!(
                "board refused {path}: {} {}",
                first_line(&head),
                reply.text("error").unwrap_or_default()
            )));
        }
        Ok(reply)
    }

    /// GET a small JSON document (the board's /v2/features) on the same link.
    async fn get(&self, path: &str, timeout: Duration) -> io::Result<Value> {
        let token = self.board.o.token()?;
        let req = format!("GET {path} HTTP/1.1\r\nHost: {}\r\nAuthorization: Bearer {token}\r\n\r\n", self.board.o.host);
        let (status, _, json) = self.exchange(req.into_bytes(), path, timeout).await?;
        if status != 200 {
            self.drop_conn().await;
            return Err(io::Error::other(format!("board refused {path}")));
        }
        Ok(json)
    }
}

/// The board's features path next to `path` ("/v2/stream" -> "/v2/features").
fn features_path(path: &str) -> String {
    match path.rsplit_once('/') {
        Some((dir, _)) => format!("{dir}/features"),
        None => "/features".into(),
    }
}

// ---------------------------------------------------------------------------
// Frames

/// Counters for the stream.
#[derive(Default)]
pub struct S3Stats {
    pub received: AtomicU64,
    pub same: AtomicU64,
    pub reconnects: AtomicU64,
}

struct FramesInner {
    o: S3FramesOptions,
    board: Board,
    latest: watch::Sender<Option<Frame>>,
    features: StdMutex<Map<String, Value>>,
    stats: S3Stats,
}

/// [frames] use = "s3-mjpeg": the board's pushed JPEG stream.
pub struct S3Frames {
    inner: Arc<FramesInner>,
    tasks: StdMutex<Vec<JoinHandle<()>>>,
}

impl S3Frames {
    pub fn new(o: S3FramesOptions) -> Result<Self, ConfigError> {
        let board = Board::new(o.board())?;
        if !(o.stall_s > 0.0 && o.reconnect_s >= 0.0) {
            return Err(ConfigError("stall_s must be above 0 and reconnect_s 0 or more".into()));
        }
        let mut features = Map::new();
        features.insert("source".into(), json!("s3-mjpeg"));
        Ok(S3Frames {
            inner: Arc::new(FramesInner { o, board, latest: watch::channel(None).0, features: StdMutex::new(features), stats: S3Stats::default() }),
            tasks: StdMutex::new(Vec::new()),
        })
    }

    pub fn stats(&self) -> &S3Stats {
        &self.inner.stats
    }
}

impl FramesInner {
    async fn run(self: Arc<Self>) {
        loop {
            if let Err(e) = self.stream_once().await {
                tracing::debug!("s3 stream: {e}; reconnecting");
            }
            self.stats.reconnects.fetch_add(1, Ordering::Relaxed);
            tokio::time::sleep(Duration::from_secs_f64(self.o.reconnect_s)).await;
        }
    }

    async fn stream_once(&self) -> io::Result<()> {
        let o = &self.o;
        let stall = Duration::from_secs_f64(o.stall_s);
        let mut conn = tokio::time::timeout(self.board.o.io_timeout(), self.board.connect())
            .await
            .map_err(|_| io::Error::new(io::ErrorKind::TimedOut, "connect timed out"))??;
        let token = self.board.o.token()?;
        let req = format!(
            "GET {} HTTP/1.1\r\nHost: {}\r\nAuthorization: Bearer {token}\r\nConnection: keep-alive\r\n\r\n",
            o.path, o.host
        );
        conn.get_mut().write_all(req.as_bytes()).await?;
        conn.get_mut().flush().await?;
        let head = tokio::time::timeout(stall, read_head(&mut conn))
            .await
            .map_err(|_| io::Error::new(io::ErrorKind::TimedOut, "no stream head"))??;
        if status_of(&head) != 200 {
            return Err(io::Error::other(format!("stream refused: {}", first_line(&head))));
        }
        let boundary = head
            .split("boundary=")
            .nth(1)
            .map(|rest| rest.split(|c: char| c.is_whitespace() || c == ';' || c == '\r').next().unwrap_or(""))
            .filter(|b| !b.is_empty())
            .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidData, "stream without a multipart boundary"))?;
        let mut parser = MultipartReader::new(boundary);
        let mut clock = BoardClock::default();
        let mut buf = vec![0u8; 64 * 1024];
        loop {
            let n = tokio::time::timeout(stall, conn.read(&mut buf))
                .await
                .map_err(|_| io::Error::new(io::ErrorKind::TimedOut, "stream stalled"))??;
            if n == 0 {
                return Err(io::Error::new(io::ErrorKind::UnexpectedEof, "stream closed"));
            }
            let received = Instant::now();
            let parts = parser.feed(&buf[..n]).map_err(|e| io::Error::new(io::ErrorKind::InvalidData, e))?;
            for part in parts {
                self.take(part, received, &mut clock);
            }
        }
    }

    fn take(&self, (headers, body): Part, received: Instant, clock: &mut BoardClock) {
        let num = |k: &str| headers.get(k).and_then(|v| v.parse::<u64>().ok()).unwrap_or(0);
        let board_us = num("x-captured-us");
        let captured = if board_us != 0 { clock.host_time(board_us, received) } else { received };
        let crc = headers.get("x-crc").and_then(|v| u32::from_str_radix(v, 16).ok()).unwrap_or(0);
        let seq = num("x-seq") as u32;
        let frame = if body.is_empty() {
            // "same" part: the screen hasn't changed since the last JPEG (or a bare heartbeat).
            let latest = self.latest.borrow().clone();
            let Some(last) = latest else { return };
            if headers.get("x-same").map(String::as_str) != Some("1") || crc != last.crc {
                return;
            }
            self.stats.same.fetch_add(1, Ordering::Relaxed);
            Frame { captured, seq, ..last }
        } else {
            let (width, height) = (num("x-width") as u32, num("x-height") as u32);
            if width == 0 || height == 0 {
                return;
            }
            self.stats.received.fetch_add(1, Ordering::Relaxed);
            {
                let mut f = self.features.lock().unwrap();
                f.insert("width".into(), json!(width));
                f.insert("height".into(), json!(height));
            }
            Frame { jpeg: Bytes::from(body), width, height, seq, captured, crc }
        };
        self.latest.send_replace(Some(frame));
    }

    /// Keep the board's own report (capture profile, measured fps) in features().
    async fn watch_features(self: Arc<Self>) {
        let link = Link::new(self.board.clone());
        let path = features_path(&self.o.path);
        loop {
            if let Ok(v) = link.get(&path, self.board.o.io_timeout()).await {
                let mut f = self.features.lock().unwrap();
                if let Some(c) = v.get("capture") {
                    for (k, from) in [("profile", "profile"), ("measured_fps", "measured_fps"), ("board_fps", "fps")] {
                        if let Some(x) = c.get(from) {
                            f.insert(k.into(), x.clone());
                        }
                    }
                    f.insert("capture".into(), c.clone());
                }
                if let Some(s) = v.get("stream") {
                    f.insert("stream".into(), s.clone());
                }
            }
            tokio::time::sleep(Duration::from_secs(10)).await;
        }
    }
}

#[async_trait]
impl FrameSource for S3Frames {
    async fn start(&self) -> anyhow_like::Result<()> {
        self.inner.board.o.token()?;
        let mut tasks = self.tasks.lock().unwrap();
        if tasks.is_empty() {
            tasks.push(tokio::spawn(self.inner.clone().run()));
            tasks.push(tokio::spawn(self.inner.clone().watch_features()));
        }
        Ok(())
    }

    async fn stop(&self) {
        for t in self.tasks.lock().unwrap().drain(..) {
            t.abort();
        }
    }

    async fn next_frame(&self, after: Option<Instant>, timeout: Duration) -> Option<Frame> {
        let mut rx = self.inner.latest.subscribe();
        let wait = async move {
            let got = rx.wait_for(|f| f.as_ref().is_some_and(|f| after.is_none_or(|a| f.captured > a))).await;
            got.ok().and_then(|f| f.clone())
        };
        tokio::time::timeout(timeout, wait).await.ok().flatten()
    }

    /// source, width, height; once the board answered: profile, measured_fps,
    /// board_fps, and its whole capture and stream objects.
    fn features(&self) -> Value {
        Value::Object(self.inner.features.lock().unwrap().clone())
    }
}

// ---------------------------------------------------------------------------
// Input

struct InputInner {
    o: S3InputOptions,
    compiler: StdMutex<Compiler>,
    batches: Link,
    control: Link,
    v3: AtomicBool,
}

/// [input] use = "s3-promicro": HID batches to the board's Pro Micro.
pub struct S3Input {
    inner: Arc<InputInner>,
    keepalive: StdMutex<Option<JoinHandle<()>>>,
}

impl S3Input {
    pub fn new(o: S3InputOptions) -> Result<Self, ConfigError> {
        let board = Board::new(o.board())?;
        if !matches!(o.wire.as_str(), "auto" | "pv2" | "pv3") {
            return Err(ConfigError("wire must be auto, pv2 or pv3".into()));
        }
        if o.max_frame_age_ms > u16::MAX as u32 {
            return Err(ConfigError("max_frame_age_ms must be 65535 or less".into()));
        }
        if o.batch_ms == 0 || o.keepalive_ms == 0 {
            return Err(ConfigError("batch_ms and keepalive_ms must be above 0".into()));
        }
        let layout = load_layout(o.layout_file.as_deref().map(Path::new)).map_err(|e| ConfigError(e.to_string()))?;
        let compiler = Compiler::new(layout, Timing { hold_ms: o.hold_ms, gap_ms: o.gap_ms, click_hold_ms: o.click_hold_ms });
        Ok(S3Input {
            inner: Arc::new(InputInner {
                v3: AtomicBool::new(o.wire == "pv3"),
                o,
                compiler: StdMutex::new(compiler),
                batches: Link::new(board.clone()),
                control: Link::new(board),
            }),
            keepalive: StdMutex::new(None),
        })
    }

    /// True when batches go out as PV3I (bound to the planned frame).
    pub fn wire_v3(&self) -> bool {
        self.inner.v3.load(Ordering::Relaxed)
    }

    /// What the agent holds now.
    pub fn held(&self) -> Vec<String> {
        self.inner.compiler.lock().unwrap().held()
    }
}

/// Cut steps into batches of at most `batch_ms` and 256 steps.
pub fn chunks(steps: &[Step], batch_ms: u32) -> Vec<&[Step]> {
    let mut out = Vec::new();
    let (mut start, mut ms) = (0usize, 0u64);
    for (i, s) in steps.iter().enumerate() {
        if i > start && (ms + s.delay_ms as u64 > batch_ms as u64 || i - start == 256) {
            out.push(&steps[start..i]);
            start = i;
            ms = 0;
        }
        ms += s.delay_ms as u64;
    }
    if start < steps.len() {
        out.push(&steps[start..]);
    }
    out
}

fn failed(acted: u32, error: String) -> ActResult {
    ActResult { ok: false, acted, error, newest_seq: None }
}

impl InputInner {
    async fn keep_held(self: Arc<Self>) {
        let every = Duration::from_millis(self.o.keepalive_ms as u64);
        let path = format!("{}/alive", self.o.path);
        loop {
            tokio::time::sleep(every).await;
            if self.compiler.lock().unwrap().held().is_empty() {
                continue;
            }
            // On failure the board's watchdog releases on its own.
            let _ = self.control.post(&path, b"", self.control.board.o.io_timeout()).await;
        }
    }
}

#[async_trait]
impl InputSink for S3Input {
    async fn start(&self) -> anyhow_like::Result<()> {
        let inner = &self.inner;
        inner.o.board().token()?;
        if inner.o.wire == "auto" {
            let path = features_path(&inner.o.path);
            let v3 = match inner.control.get(&path, inner.control.board.o.io_timeout()).await {
                Ok(f) => {
                    let wires = f.pointer("/input/wire").and_then(Value::as_array).cloned().unwrap_or_default();
                    let v3 = wires.iter().any(|w| w.as_str() == Some("PV3I"));
                    if !v3 {
                        tracing::warn!("the board lists no PV3I: sending PV2I, so the board won't check frames");
                    }
                    v3
                }
                Err(e) => {
                    tracing::warn!("board features unreadable ({e}): sending PV2I, so the board won't check frames");
                    false
                }
            };
            inner.v3.store(v3, Ordering::Relaxed);
        }
        let mut k = self.keepalive.lock().unwrap();
        if k.is_none() {
            *k = Some(tokio::spawn(inner.clone().keep_held()));
        }
        Ok(())
    }

    async fn stop(&self) {
        if let Some(t) = self.keepalive.lock().unwrap().take() {
            t.abort();
        }
        self.inner.batches.drop_conn().await;
        self.inner.control.drop_conn().await;
    }

    async fn run(&self, cmd: &Command, frame_size: (u32, u32), mode: Mode, bound: Option<&Frame>) -> ActResult {
        let inner = &self.inner;
        if mode == Mode::DryRun {
            // A dry run must not change what is held.
            let mut scratch = inner.compiler.lock().unwrap().clone();
            return match scratch.compile(cmd, frame_size) {
                Ok(_) => ActResult::ok(0),
                Err(e) => ActResult::fail(format!("unsupported: {e}")),
            };
        }
        let (before, steps) = {
            let mut c = inner.compiler.lock().unwrap();
            let before = c.clone(); // restored if the board refuses the plan
            match c.compile(cmd, frame_size) {
                Ok(steps) => (before, steps),
                Err(e) => return ActResult::fail(format!("unsupported: {e}")),
            }
        };
        let restore = || *inner.compiler.lock().unwrap() = before.clone();
        let bound = bound.filter(|_| inner.v3.load(Ordering::Relaxed));
        let mut acted = 0u32;
        for (i, chunk) in chunks(&steps, inner.o.batch_ms).into_iter().enumerate() {
            let ms: u64 = chunk.iter().map(|s| s.delay_ms as u64).sum();
            let timeout = Duration::from_millis(ms) + inner.control.board.o.io_timeout();
            // Only the first chunk is bound to the planned frame: later chunks
            // follow input this same command already sent, which moves the screen.
            let body = match bound {
                Some(f) if i == 0 => pack_v3(chunk, f.seq, inner.o.max_frame_age_ms as u16, inner.o.require_unchanged),
                _ => pack(chunk),
            };
            let body = match body {
                Ok(b) => b,
                Err(e) => {
                    if i == 0 {
                        restore();
                    }
                    return failed(acted, format!("bad_batch: {e}"));
                }
            };
            let reply = match inner.batches.post(&inner.o.path, &body, timeout).await {
                Ok(r) => r,
                // Never resend blindly: some of it may have been typed.
                Err(e) => return failed(acted, format!("unknown_outcome: {e}")),
            };
            if reply.refused {
                // The board refused before sending anything: the plan is out of date.
                if i == 0 {
                    restore();
                }
                let newest = reply.json.get("newest_seq").and_then(Value::as_u64).map(|n| n as u32);
                let mut r = failed(acted, reply.text("error").unwrap_or_else(|| "stale_frame".into()));
                r.newest_seq = newest;
                return r;
            }
            let done = reply.int("done");
            acted += done.max(0) as u32;
            if done != chunk.len() as i64 {
                return failed(acted, reply.text("error").unwrap_or_else(|| "partial".into()));
            }
        }
        ActResult::ok(acted)
    }

    /// Cut any running batch on the board and let go of everything, over the
    /// control connection, so a stop never queues behind the batch it stops.
    async fn release_all(&self) -> anyhow_like::Result<Vec<String>> {
        let inner = &self.inner;
        let names = {
            let mut c = inner.compiler.lock().unwrap();
            let names = c.held();
            c.release_all();
            names
        };
        let reply = inner.control.post(&format!("{}/stop", inner.o.path), b"", inner.control.board.o.io_timeout()).await?;
        if reply.json.get("released").and_then(Value::as_bool) != Some(true) {
            return Err("board did not confirm the release".into());
        }
        Ok(names)
    }
}
