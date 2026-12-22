//! Freefall as the brain (`use = "freefall"`). Pocket joins a Freefall server
//! as one more client over its v1 WebSocket protocol, like Freefall's own
//! Windows client: Pocket sends frames and runs the command lines Freefall
//! plans, through the gate.
//!
//! The safety rules follow Freefall's Rust client (clients/core/src/session.rs
//! and safety.rs):
//! - a command whose mode differs from the session's is refused;
//! - a stop refuses everything still queued and cuts the running command;
//! - a failed or partial batch lets go of every key and button;
//! - a command without its own frame mapping is refused rather than aimed at
//!   a guessed screen size;
//! - a confirmation that times out is a denial;
//! - every command runs through the Actor, bound to the frame Freefall planned
//!   it on: the journal write-ahead, the stale-frame guard, the gate's review
//!   and its post-approval recheck all apply, as for Pocket's own brain.

use std::collections::BTreeMap;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use async_trait::async_trait;
use futures_util::stream::{SplitSink, SplitStream};
use futures_util::{SinkExt, StreamExt};
use pocket_gate::{plan_rect, Actor, Planned};
use pocket_types::{Event, Frame, FrameSource, InputSink, Kind, Mode, Session, State, Status};
use serde::Deserialize;
use serde_json::{json, Value};
use tokio::net::TcpStream;
use tokio::sync::{watch, Notify};
use tokio::task::JoinHandle;
use tokio_tungstenite::tungstenite::Message;
use tokio_tungstenite::{MaybeTlsStream, WebSocketStream};

use crate::{Brain, BrainError, Parts};

/// Media kind of a screen frame.
pub const SCREEN_FRAME: u8 = 1;

/// 13-byte header (kind u8, ts f64, seq u32, big endian), then the payload.
pub fn media(kind: u8, ts: f64, seq: u32, payload: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(13 + payload.len());
    out.push(kind);
    out.extend_from_slice(&ts.to_be_bytes());
    out.extend_from_slice(&seq.to_be_bytes());
    out.extend_from_slice(payload);
    out
}

fn d_url() -> String {
    "ws://127.0.0.1:8765/v1/session".into()
}
fn d_platform() -> String {
    "windows".into()
}
fn d_fps() -> f64 {
    2.0
}
fn d_client() -> String {
    "pocket-v3/0.3".into()
}
fn d_connect() -> f64 {
    10.0
}
fn d_settle() -> f64 {
    0.25
}

/// `[brain]` with `use = "freefall"`.
#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FreefallOptions {
    #[serde(default = "d_url")]
    pub url: String,
    #[serde(default = "d_platform")]
    pub platform: String,
    /// Changed frames the planner sees; more costs tokens, not speed.
    #[serde(default = "d_fps")]
    pub max_fps: f64,
    #[serde(default = "d_client")]
    pub client: String,
    #[serde(default = "d_connect")]
    pub connect_timeout_s: f64,
    /// Allow a plain ws:// address on another machine. The screen then crosses the network unencrypted.
    #[serde(default)]
    pub unsafe_plain_ws: bool,
    /// Longest wait for a frame taken after an input batch.
    #[serde(default = "d_settle")]
    pub settle_s: f64,
}

impl Default for FreefallOptions {
    fn default() -> Self {
        toml::Value::Table(toml::Table::new()).try_into().expect("defaults")
    }
}

use pocket_wire::toml;

type Ws = WebSocketStream<MaybeTlsStream<TcpStream>>;

#[derive(Default)]
struct Wire {
    session_id: Option<String>,
    ids: u64,
    /// The frames Freefall was sent, by seq (the last 32): commands are bound to them.
    frames: BTreeMap<u32, Frame>,
    last_seq: u32,
    pending_confirm: Option<String>,
    running: Vec<String>,
    stopped: bool,
    input_done_at: Option<Instant>,
}

struct Ff {
    o: FreefallOptions,
    mode: Mode,
    session: Arc<Session>,
    bus: pocket_types::Bus,
    frames: Arc<dyn FrameSource>,
    hands: Arc<dyn InputSink>,
    /// Runs each command: journal, stale guard, gate review, recheck.
    actor: Arc<Actor>,
    out: tokio::sync::Mutex<Option<SplitSink<Ws, Message>>>,
    w: Mutex<Wire>,
    t0: Instant,
    wake: Notify,
    /// Bumped by each stop; a running batch watches it.
    cut: watch::Sender<u64>,
    batch: tokio::sync::Mutex<Option<JoinHandle<()>>>,
    confirm_timer: Mutex<Option<JoinHandle<()>>>,
    tasks: Mutex<Vec<JoinHandle<()>>>,
}

/// Pocket as a Freefall client.
pub struct FreefallBrain {
    ff: Arc<Ff>,
}

fn mode_name(m: Mode) -> &'static str {
    match m {
        Mode::DryRun => "dry-run",
        Mode::Drive => "drive",
    }
}

impl FreefallBrain {
    pub fn new(o: FreefallOptions, mode: Mode, parts: Parts) -> Result<FreefallBrain, BrainError> {
        if o.max_fps <= 0.0 || o.settle_s <= 0.0 {
            return Err(BrainError("max_fps and settle_s must be above 0".into()));
        }
        // Everything on the screen goes down this line, and commands come back.
        let host = o.url.strip_prefix("ws://").map(|r| r.split(['/', '?']).next().unwrap_or("").rsplit('@').next().unwrap_or(""));
        let here = |h: &str| h.starts_with("127.") || h.starts_with("localhost") || h.starts_with("[::1]");
        if host.is_some_and(|h| !here(h)) && !o.unsafe_plain_ws {
            return Err(BrainError("[brain] url is plain ws:// to another machine, so the screen would cross the network unencrypted; use wss://, or add unsafe_plain_ws = true".into()));
        }
        let (cut, _) = watch::channel(0);
        Ok(FreefallBrain {
            ff: Arc::new(Ff {
                o,
                mode,
                session: parts.session,
                bus: parts.bus,
                frames: parts.eyes.frames.clone(),
                hands: parts.gate, // releases go through the gate
                actor: parts.actor, // every command goes through the actor and its gate
                out: tokio::sync::Mutex::new(None),
                w: Mutex::new(Wire::default()),
                t0: Instant::now(),
                wake: Notify::new(),
                cut,
                batch: tokio::sync::Mutex::new(None),
                confirm_timer: Mutex::new(None),
                tasks: Mutex::new(Vec::new()),
            }),
        })
    }

    /// The session id Freefall gave, once connected.
    pub fn session_id(&self) -> Option<String> {
        self.ff.w.lock().unwrap().session_id.clone()
    }
}

impl Ff {
    fn now(&self) -> f64 {
        self.t0.elapsed().as_secs_f64()
    }

    async fn send_raw(&self, m: Message) -> Result<(), String> {
        let mut out = self.out.lock().await;
        let Some(sink) = out.as_mut() else { return Err("not connected".into()) };
        sink.send(m).await.map_err(|e| e.to_string())
    }

    async fn send(&self, kind: &str, data: Value) -> Result<(), String> {
        let msg = {
            let mut w = self.w.lock().unwrap();
            w.ids += 1;
            json!({"type": kind, "id": format!("evt_{:016x}", w.ids), "session": w.session_id, "ts": self.now(), "data": data})
        };
        self.send_raw(Message::Text(msg.to_string())).await
    }

    async fn send_frame(&self, f: &Frame) -> Result<(), String> {
        let seq = {
            let mut w = self.w.lock().unwrap();
            w.last_seq += 1;
            let seq = w.last_seq;
            w.frames.insert(seq, f.clone());
            w.frames.retain(|s, _| *s + 32 >= seq);
            seq
        };
        self.send_raw(Message::Binary(media(SCREEN_FRAME, self.now(), seq, &f.jpeg))).await?;
        let captured = f.captured.saturating_duration_since(self.t0).as_secs_f64();
        self.send(
            "media.frame.meta",
            json!({"seq": seq, "width": f.width, "height": f.height, "display": 1, "scale": 1, "changed_rect": [], "captured": captured}),
        )
        .await
    }

    /// Move the session, through Thinking when the direct move isn't allowed.
    async fn enter(&self, s: State, detail: &str) {
        let cur = self.session.state().await;
        if s != cur && !cur.can_go(s) {
            self.session.try_to(State::Thinking, "").await;
        }
        self.session.try_to(s, detail).await;
    }

    async fn release(&self) -> Vec<String> {
        match self.hands.release_all().await {
            Ok(names) => names,
            Err(e) => {
                self.bus.publish(Event::Say(format!("I could not confirm that the keys were released: {e}")));
                Vec::new()
            }
        }
    }

    /// Cut the running batch (it reports its own results), then let go.
    async fn halt_input(&self) -> Vec<String> {
        self.cut.send_modify(|n| *n += 1);
        let batch = self.batch.lock().await.take();
        if let Some(b) = batch {
            let _ = b.await;
        }
        self.release().await
    }

    fn clear_confirm(&self) {
        self.w.lock().unwrap().pending_confirm = None;
        if let Some(t) = self.confirm_timer.lock().unwrap().take() {
            t.abort();
        }
    }

    async fn answer(&self, approved: bool) {
        let cid = self.w.lock().unwrap().pending_confirm.take();
        let Some(cid) = cid else { return };
        self.clear_confirm();
        let _ = self.send("confirm.reply", json!({"confirm_id": cid, "approved": approved})).await;
        self.enter(State::Thinking, "").await;
    }

    async fn fail(&self, text: String) {
        self.w.lock().unwrap().stopped = true;
        self.halt_input().await;
        self.bus.publish(Event::Error(text));
    }

    fn refuse(&self, cmd: &Value) -> Option<String> {
        if self.w.lock().unwrap().stopped {
            return Some("bad_command: stopped by the user".into());
        }
        match cmd.get("mode").and_then(Value::as_str) {
            Some(m) if m != mode_name(self.mode) => Some(format!("bad_command: mode {m} in a {} session", mode_name(self.mode))),
            _ => None,
        }
    }

    async fn run_one(&self, cmd: &Value, batch_seq: Option<u64>, cut: &mut watch::Receiver<u64>) -> Value {
        let cid = cmd.get("cmd_id").cloned().unwrap_or(Value::Null);
        let fail = |e: String| json!({"cmd_id": cid, "ok": false, "at": self.now(), "error": e});
        if let Some(r) = self.refuse(cmd) {
            return fail(r);
        }
        let line = cmd.get("line").and_then(Value::as_str).unwrap_or("");
        let command = match pocket_wire::parse(line) {
            Ok(c) => c,
            Err(e) => return fail(format!("bad_command: {e}")),
        };
        let noop = json!({"cmd_id": cid, "ok": true, "at": self.now(), "observed": {"via": "noop"}});
        match command.kind {
            Kind::Noop { .. } => return noop,
            Kind::Element { .. } | Kind::Open { .. } => {
                return fail("unsupported: HID input can't reach the target's accessibility tree".into())
            }
            Kind::Wait { ms } => {
                // On the host, so a stop cuts it at once.
                tokio::select! {
                    _ = tokio::time::sleep(Duration::from_millis(ms as u64)) => return noop,
                    _ = cut.changed() => return fail("bad_command: stopped by the user".into()),
                }
            }
            _ => {}
        }
        let seq = [cmd.get("frame_seq"), cmd.get("seq")]
            .into_iter()
            .flatten()
            .find_map(Value::as_u64)
            .or(batch_seq);
        let frame = seq.and_then(|s| self.w.lock().unwrap().frames.get(&(s as u32)).cloned());
        let Some(frame) = frame else { return fail("no_frame_mapping".into()) };
        let id = cid.as_str().unwrap_or("").to_string();
        self.w.lock().unwrap().running.push(id.clone());
        let rect = plan_rect(&command, &frame);
        let batch = [Planned::new(command).rect(rect)];
        let result = tokio::select! {
            r = self.actor.run_as(&batch, &frame, self.mode) => Some(r),
            _ = cut.changed() => None,
        };
        self.w.lock().unwrap().running.retain(|r| *r != id);
        match result {
            None => fail("bad_command: stopped by the user".into()),
            Some(r) if r.ok => {
                let status = r.outcomes.first().map(|o| o.status).unwrap_or(Status::Sent);
                json!({"cmd_id": cid, "ok": true, "at": self.now(), "observed": {"via": "hid", "status": status.as_str()}})
            }
            Some(r) => fail(if r.error.is_empty() { "failed".into() } else { r.error }),
        }
    }

    async fn run_commands(self: Arc<Self>, data: Value) {
        let cmds: Vec<Value> = data.get("cmds").and_then(Value::as_array).cloned().unwrap_or_default();
        let batch_seq = data.get("frame_seq").and_then(Value::as_u64);
        let mut cut = self.cut.subscribe();
        cut.mark_unchanged();
        let mut results: Vec<Value> = Vec::new();
        let mut failed = false;
        self.enter(State::Acting, "").await;
        for c in &cmds {
            let entry = self.run_one(c, batch_seq, &mut cut).await;
            let ok = entry.get("ok").and_then(Value::as_bool) == Some(true);
            results.push(entry);
            if !ok && self.mode != Mode::DryRun {
                failed = true;
                break; // the rest was planned for a screen that didn't happen
            }
        }
        let stopped = self.w.lock().unwrap().stopped;
        let why = if stopped { "bad_command: stopped by the user" } else { "bad_command: an earlier line failed" };
        for c in cmds.iter().skip(results.len()) {
            results.push(json!({"cmd_id": c.get("cmd_id"), "ok": false, "at": self.now(), "error": why}));
        }
        if failed && !stopped {
            self.release().await; // halt releases on its own path
        }
        let _ = self.send("computer.command.results", json!({"results": results})).await;
        self.w.lock().unwrap().input_done_at = Some(Instant::now());
        self.wake.notify_one(); // the pump sends the first frame taken after this
        if self.session.state().await == State::Acting {
            self.session.try_to(State::Thinking, "").await;
        }
    }

    async fn on_message(self: &Arc<Self>, msg: Value) {
        let kind = msg.get("type").and_then(Value::as_str).unwrap_or("");
        let data = msg.get("data").cloned().unwrap_or(Value::Null);
        let text = |k: &str| data.get(k).and_then(Value::as_str).unwrap_or("").to_string();
        match kind {
            "computer.commands" => {
                let mut b = self.batch.lock().await;
                if let Some(prev) = b.take() {
                    let _ = prev.await;
                }
                *b = Some(tokio::spawn(self.clone().run_commands(data)));
            }
            "task.updated" => match text("state").as_str() {
                s @ ("done" | "stopped") => {
                    self.halt_input().await; // nothing stays held when a task ends
                    self.clear_confirm();
                    self.enter(if s == "done" { State::Done } else { State::Idle }, &text("title")).await;
                }
                "active" if !self.session.state().await.working() => self.enter(State::Thinking, &text("title")).await,
                _ => {}
            },
            "say" => self.bus.publish(Event::Say(text("text"))),
            "confirm.request" => {
                self.clear_confirm();
                let cid = text("confirm_id");
                let secs = data.get("countdown_s").and_then(Value::as_f64).unwrap_or(60.0).max(0.0);
                self.w.lock().unwrap().pending_confirm = Some(cid.clone());
                let me = self.clone();
                *self.confirm_timer.lock().unwrap() = Some(tokio::spawn(async move {
                    tokio::time::sleep(Duration::from_secs_f64(secs)).await;
                    let still = me.w.lock().unwrap().pending_confirm.as_deref() == Some(cid.as_str());
                    if still {
                        me.confirm_timer.lock().unwrap().take(); // don't let answer() abort this task
                        me.answer(false).await; // the protocol says a timeout is a denial
                    }
                }));
                let summary = text("summary");
                self.enter(State::Asking, &summary).await;
                self.bus.publish(Event::Say(format!("Allow: {summary}?")));
            }
            "error" => {
                let d = &data;
                self.bus.publish(Event::Error(format!("{}: {}", d.get("code").unwrap_or(&Value::Null), d.get("message").unwrap_or(&Value::Null))));
            }
            _ => {}
        }
    }

    async fn read(self: Arc<Self>, mut rx: SplitStream<Ws>) -> Result<(), String> {
        while let Some(m) = rx.next().await {
            match m.map_err(|e| e.to_string())? {
                Message::Text(t) => {
                    let v: Value = serde_json::from_str(&t).map_err(|e| format!("bad message: {e}"))?;
                    self.on_message(v).await;
                }
                Message::Close(_) => break,
                _ => {} // voice audio: no speaker on the Pocket yet
            }
        }
        Ok(())
    }

    /// Send changed frames, at most max_fps. After an input batch, send the
    /// first frame taken after it at once, changed or not.
    async fn pump(self: Arc<Self>) -> Result<(), String> {
        let min_gap = Duration::from_secs_f64(1.0 / self.o.max_fps);
        let settle = Duration::from_secs_f64(self.o.settle_s);
        let mut last_captured: Option<Instant> = None;
        let mut last_crc: Option<u32> = None;
        let mut last_sent = Instant::now() - min_gap;
        loop {
            let after_input = self.w.lock().unwrap().input_done_at.take();
            if let Some(t) = after_input {
                if let Some(f) = self.frames.next_frame(Some(t), settle).await {
                    self.send_frame(&f).await?;
                    (last_captured, last_crc, last_sent) = (Some(f.captured), Some(f.crc), Instant::now());
                }
                continue;
            }
            let wait = min_gap.saturating_sub(last_sent.elapsed());
            if !wait.is_zero() && tokio::time::timeout(wait, self.wake.notified()).await.is_ok() {
                continue; // input finished: take the post-input path
            }
            let f = self.frames.next_frame(last_captured, min_gap * 4).await;
            let Some(f) = f else { continue };
            if self.w.lock().unwrap().input_done_at.is_some() {
                continue;
            }
            last_captured = Some(f.captured);
            if f.crc != 0 && Some(f.crc) == last_crc {
                continue; // same pixels: costs tokens, tells the brain nothing
            }
            self.send_frame(&f).await?;
            (last_crc, last_sent) = (Some(f.crc), Instant::now());
        }
    }

    fn spawn_loop<F>(self: &Arc<Self>, name: &'static str, fut: F) -> JoinHandle<()>
    where
        F: std::future::Future<Output = Result<(), String>> + Send + 'static,
    {
        let me = self.clone();
        tokio::spawn(async move {
            if let Err(e) = fut.await {
                // A dead loop must not leave keys held or the session waiting forever.
                me.fail(format!("{name} stopped: {e}")).await;
            }
        })
    }
}

#[async_trait]
impl Brain for FreefallBrain {
    async fn start(&self) -> Result<(), BrainError> {
        let ff = &self.ff;
        let connect = Duration::from_secs_f64(ff.o.connect_timeout_s);
        let first = ff.frames.next_frame(None, connect).await;
        let first = first
            .filter(|f| f.width > 0 && f.height > 0)
            .ok_or_else(|| BrainError("no usable frame from the frame source; is the capture streaming?".into()))?;
        let (ws, _) = tokio::time::timeout(connect, tokio_tungstenite::connect_async(ff.o.url.as_str()))
            .await
            .map_err(|_| BrainError("Freefall did not answer the connection".into()))?
            .map_err(|e| BrainError(format!("Freefall: {e}")))?;
        let (sink, mut stream) = ws.split();
        *ff.out.lock().await = Some(sink);
        let mode = mode_name(ff.mode);
        let modes: Vec<&str> = if ff.mode == Mode::DryRun { vec!["dry-run"] } else { vec!["dry-run", mode] };
        let mut create = json!({
            "client": ff.o.client, "modes": modes, "mode": mode,
            "displays": [{"id": 1, "width_pt": first.width, "height_pt": first.height, "scale": 1, "origin": [0, 0]}],
            "input_backend": if ff.mode == Mode::DryRun { "dry-run" } else { "hid-events" },
            "capabilities": [], "platform": ff.o.platform,
        });
        if ff.mode == Mode::Drive {
            create["drive_consent"] = json!(true); // chosen by the user in pocket.toml
        }
        ff.send("session.create", create).await.map_err(BrainError)?;
        let deadline = Instant::now() + connect;
        let mut refusal = String::new();
        while ff.w.lock().unwrap().session_id.is_none() {
            let left = deadline.saturating_duration_since(Instant::now());
            let Ok(Some(Ok(Message::Text(t)))) = tokio::time::timeout(left.max(Duration::from_millis(50)), stream.next()).await else {
                if Instant::now() >= deadline {
                    break;
                }
                continue;
            };
            let Ok(msg) = serde_json::from_str::<Value>(&t) else { continue };
            match msg.get("type").and_then(Value::as_str) {
                Some("session.created") => {
                    let id = msg.pointer("/data/session").and_then(Value::as_str).map(str::to_string);
                    ff.w.lock().unwrap().session_id = id.or(Some(String::new()));
                }
                Some("error") => {
                    let d = msg.get("data").cloned().unwrap_or(Value::Null);
                    refusal = format!("{}: {}", d.get("code").unwrap_or(&Value::Null), d.get("message").unwrap_or(&Value::Null));
                }
                _ => {}
            }
        }
        if ff.w.lock().unwrap().session_id.is_none() {
            if let Some(mut s) = ff.out.lock().await.take() {
                let _ = s.close().await;
            }
            return Err(BrainError(if refusal.is_empty() {
                "Freefall did not answer session.create".into()
            } else {
                format!("Freefall refused the session ({refusal})")
            }));
        }
        ff.send_frame(&first).await.map_err(BrainError)?;
        let reader = ff.spawn_loop("reader", ff.clone().read(stream));
        let pump = ff.spawn_loop("frame pump", ff.clone().pump());
        *ff.tasks.lock().unwrap() = vec![reader, pump];
        Ok(())
    }

    async fn stop(&self) {
        self.ff.halt_input().await;
        self.ff.clear_confirm();
        for t in self.ff.tasks.lock().unwrap().drain(..) {
            t.abort();
        }
        if let Some(mut s) = self.ff.out.lock().await.take() {
            let _ = s.close().await;
        }
    }

    async fn ask(&self, text: &str) {
        self.ff.w.lock().unwrap().stopped = false;
        self.ff.enter(State::Thinking, text).await;
        let _ = self.ff.send("input.text.append", json!({"text": text})).await;
    }

    /// Esc-twice: refuse what is queued, cut the running batch, let go first, then tell the brain.
    async fn halt(&self) {
        let ff = &self.ff;
        let cmd_ids = {
            let mut w = ff.w.lock().unwrap();
            w.stopped = true;
            w.running.clone()
        };
        let released = ff.halt_input().await;
        let _ = ff.send("computer.input.nack", json!({"scope": "escape", "cmd_ids": cmd_ids, "released": released})).await;
        ff.clear_confirm();
        ff.enter(State::Idle, "stopped").await;
    }

    async fn answer(&self, approved: bool) {
        self.ff.answer(approved).await;
    }
}
