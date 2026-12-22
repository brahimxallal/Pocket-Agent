//! The eyes node (USB serial) and the gate nodes (Wi-Fi, wss://).
//!
//! Both speak one line protocol, so a node can move from serial to Wi-Fi
//! without host changes:
//!
//! ```text
//! host -> node   {"state": "thinking", "detail": "..."}   or {"say": "..."}
//!                {"ask": {"id", "code", "line", "why", "timeout_s"}}   {"ask_end": {"id", "result"}}
//! node -> host   {"press": "single" | "double" | "hold" | "long"}
//!                {"answer": {"id", "ok", "mac"}}
//! ```
//!
//! An answer counts only when its mac is HMAC-SHA256(approval key,
//! "pocket-v3/answer|<id>|yes|no|<digest>") with the key only the gate nodes
//! hold. The WebSocket token lets a node in; it is not enough to approve.
//! A wired eyes node has no key, so its yes/no presses count only where the
//! gate lists "serial-press" in its approvers. Presses over Wi-Fi never answer.

use std::collections::HashMap;
use std::net::SocketAddr;
use std::path::Path;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex as StdMutex};
use std::time::Duration;

use async_trait::async_trait;
use futures_util::{SinkExt, StreamExt};
use pocket_gate::verify_answer;
use pocket_types::{anyhow_like, Bus, Event, Indicator, Intent};
use pocket_wire::config::ConfigError;
use serde::Deserialize;
use serde_json::{json, Value};
use subtle::ConstantTimeEq;
use tokio::io::{AsyncRead, AsyncWrite};
use tokio::net::{TcpListener, TcpStream};
use tokio::sync::{broadcast, mpsc};
use tokio::task::{JoinHandle, JoinSet};
use tokio_rustls::TlsAcceptor;
use tokio_tungstenite::tungstenite::handshake::server::{ErrorResponse, Request, Response};
use tokio_tungstenite::tungstenite::protocol::WebSocketConfig;
use tokio_tungstenite::tungstenite::{http, Message};

use crate::tls;

/// Biggest frame a node may send (the node drops anything over 1024 bytes itself).
pub const MAX_NODE_FRAME: usize = 4096;

fn first_chars(s: &str, n: usize) -> String {
    s.chars().take(n).collect()
}

fn is_ask_id(s: &str) -> bool {
    s.len() == 16 && s.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

/// What kind of line a bus event became.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum LineKind {
    State,
    Say,
    Ask,
    AskEnd,
}

/// The line protocol, shared by the serial and Wi-Fi links.
pub struct Lines {
    /// The approval key; None means this link can't approve.
    key: Option<Vec<u8>>,
    /// "serial-press" or "ws-press".
    press_source: &'static str,
    gestures: HashMap<String, Intent>,
    /// (id, digest) of the ask the nodes were last shown.
    open: StdMutex<Option<(String, String)>>,
    bus: Bus,
}

impl Lines {
    pub fn new(bus: Bus, gestures: HashMap<String, Intent>, key: Option<Vec<u8>>, press_source: &'static str) -> Self {
        Lines { key, press_source, gestures, open: StdMutex::new(None), bus }
    }

    /// One line from a node.
    pub fn on_line(&self, raw: &str) {
        let Ok(Value::Object(msg)) = serde_json::from_str::<Value>(raw.trim()) else { return };
        if let Some(ans) = msg.get("answer") {
            if ans.is_object() {
                self.on_answer(ans);
                return;
            }
        }
        let intent = msg.get("press").and_then(Value::as_str).and_then(|p| self.gestures.get(p)).copied();
        let Some(intent) = intent else { return };
        let yes_no = matches!(intent, Intent::Yes | Intent::No);
        if yes_no && self.press_source == "ws-press" {
            return; // over Wi-Fi only a MAC'd answer decides anything
        }
        if yes_no {
            let open = self.open.lock().unwrap().clone();
            if let Some((id, _)) = open {
                // A plain press during an ask: counts only where the gate trusts this source.
                self.bus.publish(Event::Answer {
                    id,
                    ok: intent == Intent::Yes,
                    source: self.press_source.into(),
                    digest: String::new(),
                });
                return;
            }
        }
        self.bus.publish(Event::Intent(intent));
    }

    fn on_answer(&self, ans: &Value) {
        let Some(key) = &self.key else { return };
        let (Some(id), Some(ok), Some(mac)) =
            (ans.get("id").and_then(Value::as_str), ans.get("ok").and_then(Value::as_bool), ans.get("mac").and_then(Value::as_str))
        else {
            return;
        };
        let open = self.open.lock().unwrap().clone();
        let Some((open_id, digest)) = open else { return };
        if !is_ask_id(id) || id != open_id {
            return;
        }
        if verify_answer(key, id, ok, &digest, &mac.to_ascii_lowercase()) {
            self.bus.publish(Event::Answer { id: open_id, ok, source: "node-mac".into(), digest });
        }
    }

    /// The line a bus event sends to the nodes, if any. Tracks the open ask.
    pub fn line_for(&self, e: &Event) -> Option<(LineKind, String)> {
        Some(match e {
            Event::State(s, detail) => {
                (LineKind::State, json!({"state": s.as_str(), "detail": first_chars(detail, 60)}).to_string())
            }
            Event::Say(text) => (LineKind::Say, json!({"say": first_chars(text, 120)}).to_string()),
            Event::Ask(a) => {
                *self.open.lock().unwrap() = Some((a.id.clone(), a.digest.clone()));
                let ask = json!({"id": a.id, "code": a.code, "line": a.line, "why": a.why, "timeout_s": a.timeout_s});
                (LineKind::Ask, json!({ "ask": ask }).to_string())
            }
            Event::AskEnd { id, result } => {
                let mut open = self.open.lock().unwrap();
                if open.as_ref().is_some_and(|(o, _)| o == id) {
                    *open = None;
                }
                (LineKind::AskEnd, json!({"ask_end": {"id": id, "result": result}}).to_string())
            }
            _ => return None,
        })
    }
}

fn load_key(key_env: &str) -> Result<Option<Vec<u8>>, String> {
    let raw = std::env::var(key_env).unwrap_or_default();
    if raw.is_empty() {
        tracing::warn!("{key_env} is not set: no node can approve, so every ask will time out as a no");
        return Ok(None);
    }
    let mut key = vec![0u8; 32];
    if raw.len() != 64 || hex::decode_to_slice(&raw, &mut key).is_err() {
        return Err(format!("{key_env} must be 64 hex characters (the gate nodes' approval key)"));
    }
    Ok(Some(key))
}

// ---------------------------------------------------------------------------
// Wi-Fi nodes

fn d_listen() -> String {
    "127.0.0.1".into()
}
fn d_ws_port() -> u16 {
    8790
}
fn d_node_token() -> String {
    "POCKET_NODE_TOKEN".into()
}
fn d_node_key() -> String {
    "POCKET_NODE_KEY".into()
}

/// [[indicators]] use = "nodes-ws".
#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct NodesWsOptions {
    /// Set the PC's LAN address to let the Wi-Fi nodes in.
    #[serde(default = "d_listen")]
    pub listen: String,
    #[serde(default = "d_ws_port")]
    pub port: u16,
    #[serde(default = "d_node_token")]
    pub token_env: String,
    /// 64 hex: the approval key flashed into the gate nodes.
    #[serde(default = "d_node_key")]
    pub key_env: String,
    /// The host certificate (PEM) from node_gate/tools/make_host_cert.py.
    #[serde(default)]
    pub tls_cert: Option<String>,
    /// Its private key (PEM).
    #[serde(default)]
    pub tls_key: Option<String>,
    /// Serve plain ws:// when no certificate is set. Off by default.
    #[serde(default)]
    pub allow_plain: bool,
}

impl Default for NodesWsOptions {
    fn default() -> Self {
        NodesWsOptions {
            listen: d_listen(),
            port: d_ws_port(),
            token_env: d_node_token(),
            key_env: d_node_key(),
            tls_cert: None,
            tls_key: None,
            allow_plain: false,
        }
    }
}

struct Hub {
    lines: Lines,
    clients: StdMutex<HashMap<u64, mpsc::Sender<String>>>,
    /// The line a node that joins now must see: the open ask, else the last state.
    last: StdMutex<Option<(LineKind, String)>>,
    next_id: AtomicU64,
}

impl Hub {
    fn broadcast(&self, kind: LineKind, line: String) {
        let mut last = self.last.lock().unwrap();
        let ask_open = last.as_ref().is_some_and(|(k, _)| *k == LineKind::Ask);
        match kind {
            LineKind::Ask => *last = Some((kind, line.clone())),
            LineKind::AskEnd if ask_open => *last = None,
            LineKind::State if !ask_open => *last = Some((kind, line.clone())),
            _ => {}
        }
        // A slow or gone node must not hold up the agent: it is dropped.
        self.clients.lock().unwrap().retain(|_, tx| tx.try_send(line.clone()).is_ok());
    }

    fn join(&self, tx: mpsc::Sender<String>) -> u64 {
        let last = self.last.lock().unwrap();
        if let Some((_, line)) = last.as_ref() {
            let _ = tx.try_send(line.clone()); // a node that joins mid-ask still sees it
        }
        let id = self.next_id.fetch_add(1, Ordering::Relaxed);
        self.clients.lock().unwrap().insert(id, tx);
        id
    }

    fn leave(&self, id: u64) {
        self.clients.lock().unwrap().remove(&id);
    }
}

/// [[indicators]] use = "nodes-ws": the Wi-Fi gate nodes connect here.
pub struct NodesWebSocket {
    o: NodesWsOptions,
    tls: Option<Arc<rustls::ServerConfig>>,
    running: StdMutex<Option<(SocketAddr, Vec<JoinHandle<()>>)>>,
}

impl NodesWebSocket {
    pub fn new(o: NodesWsOptions) -> Result<Self, ConfigError> {
        let tls = match (&o.tls_cert, &o.tls_key) {
            (Some(c), Some(k)) => Some(tls::server_config(Path::new(c), Path::new(k)).map_err(ConfigError)?),
            (None, None) if o.allow_plain => None,
            (None, None) => {
                return Err(ConfigError(
                    "nodes-ws: set tls_cert and tls_key (node_gate/tools/make_host_cert.py), \
                     or allow_plain = true to serve plain ws://"
                        .into(),
                ))
            }
            _ => return Err(ConfigError("nodes-ws: set both tls_cert and tls_key".into())),
        };
        Ok(NodesWebSocket { o, tls, running: StdMutex::new(None) })
    }

    /// Where it listens, once started (port 0 picks a free one).
    pub fn local_addr(&self) -> Option<SocketAddr> {
        self.running.lock().unwrap().as_ref().map(|(a, _)| *a)
    }
}

async fn serve_ws<S>(hub: Arc<Hub>, stream: S, expected: Arc<Vec<u8>>)
where
    S: AsyncRead + AsyncWrite + Unpin,
{
    let check = move |req: &Request, resp: Response| -> Result<Response, ErrorResponse> {
        let got = req.headers().get("authorization").map(|v| v.as_bytes()).unwrap_or(b"");
        if bool::from(got.ct_eq(expected.as_slice())) {
            Ok(resp)
        } else {
            let mut r = http::Response::new(Some("bad token".to_string()));
            *r.status_mut() = http::StatusCode::UNAUTHORIZED;
            Err(r)
        }
    };
    let cfg = WebSocketConfig::default().max_message_size(Some(MAX_NODE_FRAME)).max_frame_size(Some(MAX_NODE_FRAME));
    let accept = tokio_tungstenite::accept_hdr_async_with_config(stream, check, Some(cfg));
    let Ok(Ok(ws)) = tokio::time::timeout(Duration::from_secs(10), accept).await else { return };
    let (mut sink, mut source) = ws.split();
    let (tx, mut rx) = mpsc::channel::<String>(32);
    let id = hub.join(tx);
    let writer = async {
        while let Some(line) = rx.recv().await {
            match tokio::time::timeout(Duration::from_millis(500), sink.send(Message::Text(line.into()))).await {
                Ok(Ok(())) => {}
                _ => break,
            }
        }
    };
    let reader = async {
        while let Some(msg) = source.next().await {
            match msg {
                Ok(Message::Text(t)) => hub.lines.on_line(t.as_str()),
                Ok(Message::Close(_)) | Err(_) => break,
                Ok(_) => {}
            }
        }
    };
    tokio::select! {
        _ = writer => {}
        _ = reader => {}
    }
    hub.leave(id);
}

async fn serve_conn(hub: Arc<Hub>, tls: Option<TlsAcceptor>, tcp: TcpStream, expected: Arc<Vec<u8>>) {
    let _ = tcp.set_nodelay(true);
    match tls {
        Some(acc) => {
            if let Ok(Ok(s)) = tokio::time::timeout(Duration::from_secs(10), acc.accept(tcp)).await {
                serve_ws(hub, s, expected).await;
            }
        }
        None => serve_ws(hub, tcp, expected).await,
    }
}

async fn forward(hub: Arc<Hub>, mut rx: broadcast::Receiver<Event>) {
    loop {
        match rx.recv().await {
            Ok(e) => {
                if let Some((kind, line)) = hub.lines.line_for(&e) {
                    hub.broadcast(kind, line);
                }
            }
            Err(broadcast::error::RecvError::Lagged(_)) => continue,
            Err(broadcast::error::RecvError::Closed) => break,
        }
    }
}

#[async_trait]
impl Indicator for NodesWebSocket {
    async fn start(&self, bus: Bus, gestures: HashMap<String, Intent>) -> anyhow_like::Result<()> {
        let key = load_key(&self.o.key_env)?;
        let token = std::env::var(&self.o.token_env).unwrap_or_default();
        if token.chars().count() < 32 {
            // A node press can stop the agent, so nobody gets in without the token.
            return Err(format!("set a node token (32+ characters) in the {} environment variable", self.o.token_env).into());
        }
        if self.tls.is_none() {
            tracing::warn!("nodes-ws serves plain ws://: the token and every approval travel unencrypted");
        }
        let expected = Arc::new(format!("Bearer {token}").into_bytes());
        let listener = TcpListener::bind((self.o.listen.as_str(), self.o.port)).await?;
        let addr = listener.local_addr()?;
        let hub = Arc::new(Hub {
            lines: Lines::new(bus.clone(), gestures, key, "ws-press"),
            clients: StdMutex::new(HashMap::new()),
            last: StdMutex::new(None),
            next_id: AtomicU64::new(0),
        });
        let forwarder = tokio::spawn(forward(hub.clone(), bus.subscribe()));
        let acceptor = self.tls.clone().map(TlsAcceptor::from);
        let accept = tokio::spawn(async move {
            let mut conns = JoinSet::new(); // dropped with this task: every connection ends
            loop {
                let Ok((tcp, _)) = listener.accept().await else {
                    tokio::time::sleep(Duration::from_millis(50)).await;
                    continue;
                };
                while conns.try_join_next().is_some() {}
                conns.spawn(serve_conn(hub.clone(), acceptor.clone(), tcp, expected.clone()));
            }
        });
        let old = self.running.lock().unwrap().replace((addr, vec![forwarder, accept]));
        if let Some((_, tasks)) = old {
            tasks.iter().for_each(JoinHandle::abort);
        }
        Ok(())
    }

    async fn stop(&self) {
        if let Some((_, tasks)) = self.running.lock().unwrap().take() {
            tasks.iter().for_each(JoinHandle::abort);
        }
    }
}

// ---------------------------------------------------------------------------
// The wired eyes node

fn d_baud() -> u32 {
    115200
}

/// [[indicators]] use = "eyes-serial".
#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct EyesSerialOptions {
    pub port: String,
    #[serde(default = "d_baud")]
    pub baud: u32,
}

/// The reader thread's stop flag and the tasks of a running link.
#[cfg(feature = "serial")]
type SerialRun = (Arc<std::sync::atomic::AtomicBool>, Vec<JoinHandle<()>>);

/// [[indicators]] use = "eyes-serial": the eyes node over USB serial.
#[cfg(feature = "serial")]
pub struct EyesSerial {
    o: EyesSerialOptions,
    running: StdMutex<Option<SerialRun>>,
}

#[cfg(feature = "serial")]
impl EyesSerial {
    pub fn new(o: EyesSerialOptions) -> Result<Self, ConfigError> {
        if o.port.is_empty() {
            return Err(ConfigError("eyes-serial: set port".into()));
        }
        Ok(EyesSerial { o, running: StdMutex::new(None) })
    }
}

#[cfg(feature = "serial")]
#[async_trait]
impl Indicator for EyesSerial {
    async fn start(&self, bus: Bus, gestures: HashMap<String, Intent>) -> anyhow_like::Result<()> {
        use std::io::{BufRead, Write};
        use std::sync::atomic::AtomicBool;

        let port = serialport::new(&self.o.port, self.o.baud).timeout(Duration::from_millis(200)).open()?;
        let read_port = port.try_clone()?;
        let write_port = Arc::new(StdMutex::new(port));
        let lines = Arc::new(Lines::new(bus.clone(), gestures, None, "serial-press"));
        let stop = Arc::new(AtomicBool::new(false));

        // Reading blocks, so it gets its own thread; whole lines go to the task.
        let (tx, mut rx) = mpsc::channel::<String>(64);
        let stop_r = stop.clone();
        std::thread::Builder::new().name("pocket-eyes-serial".into()).spawn(move || {
            let mut r = std::io::BufReader::new(read_port);
            let mut buf = Vec::new();
            while !stop_r.load(Ordering::Relaxed) {
                match r.read_until(b'\n', &mut buf) {
                    Ok(0) => std::thread::sleep(Duration::from_millis(50)),
                    Ok(_) if buf.ends_with(b"\n") => {
                        let line = String::from_utf8_lossy(&buf).into_owned();
                        buf.clear();
                        if tx.blocking_send(line).is_err() {
                            break;
                        }
                    }
                    Ok(_) => {}
                    Err(e) if e.kind() == std::io::ErrorKind::TimedOut => {}
                    Err(_) => std::thread::sleep(Duration::from_millis(200)),
                }
                if buf.len() > 4096 {
                    buf.clear();
                }
            }
        })?;
        let lines_in = lines.clone();
        let reader = tokio::spawn(async move {
            while let Some(line) = rx.recv().await {
                lines_in.on_line(&line);
            }
        });
        let mut events = bus.subscribe();
        let writer = tokio::spawn(async move {
            loop {
                let e = match events.recv().await {
                    Ok(e) => e,
                    Err(broadcast::error::RecvError::Lagged(_)) => continue,
                    Err(broadcast::error::RecvError::Closed) => break,
                };
                let Some((_, line)) = lines.line_for(&e) else { continue };
                let port = write_port.clone();
                // One line at a time, never interleaved.
                let _ = tokio::task::spawn_blocking(move || {
                    let mut p = port.lock().unwrap();
                    p.write_all(format!("{line}\n").as_bytes()).and_then(|_| p.flush())
                })
                .await;
            }
        });
        if let Some((s, tasks)) = self.running.lock().unwrap().replace((stop, vec![reader, writer])) {
            s.store(true, Ordering::Relaxed);
            tasks.iter().for_each(JoinHandle::abort);
        }
        Ok(())
    }

    async fn stop(&self) {
        if let Some((s, tasks)) = self.running.lock().unwrap().take() {
            s.store(true, Ordering::Relaxed);
            tasks.iter().for_each(JoinHandle::abort);
        }
    }
}

// ---------------------------------------------------------------------------
// The log

fn d_prefix() -> String {
    "pocket".into()
}

/// [[indicators]] use = "log".
#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct LogOptions {
    #[serde(default = "d_prefix")]
    pub prefix: String,
}

impl Default for LogOptions {
    fn default() -> Self {
        LogOptions { prefix: d_prefix() }
    }
}

/// [[indicators]] use = "log": prints states and spoken replies; stands in
/// for the eyes and OLEDs.
pub struct LogIndicator {
    o: LogOptions,
    seen: Arc<StdMutex<Vec<String>>>,
    task: StdMutex<Option<JoinHandle<()>>>,
}

impl LogIndicator {
    pub fn new(o: LogOptions) -> Self {
        LogIndicator { o, seen: Arc::default(), task: StdMutex::new(None) }
    }
    /// The states printed so far.
    pub fn seen(&self) -> Vec<String> {
        self.seen.lock().unwrap().clone()
    }
}

#[async_trait]
impl Indicator for LogIndicator {
    async fn start(&self, bus: Bus, _gestures: HashMap<String, Intent>) -> anyhow_like::Result<()> {
        let mut rx = bus.subscribe();
        let (prefix, seen) = (self.o.prefix.clone(), self.seen.clone());
        let task = tokio::spawn(async move {
            loop {
                match rx.recv().await {
                    Ok(Event::State(s, detail)) => {
                        seen.lock().unwrap().push(s.as_str().into());
                        if detail.is_empty() {
                            println!("[{prefix}] {}", s.as_str());
                        } else {
                            println!("[{prefix}] {}: {detail}", s.as_str());
                        }
                    }
                    Ok(Event::Say(text)) => println!("[{prefix}] says: {text}"),
                    Ok(_) | Err(broadcast::error::RecvError::Lagged(_)) => {}
                    Err(broadcast::error::RecvError::Closed) => break,
                }
            }
        });
        if let Some(old) = self.task.lock().unwrap().replace(task) {
            old.abort();
        }
        Ok(())
    }

    async fn stop(&self) {
        if let Some(t) = self.task.lock().unwrap().take() {
            t.abort();
        }
    }
}
