//! Wi-Fi station plus one WebSocket client to the host. Both reconnect on their own with backoff.
//! Each time the link to the host comes up or goes down the "epoch" moves on; anything queued on
//! an older epoch is never sent, so an approval can't go out late on a new connection.

use core::ffi::c_void;
use core::sync::atomic::{AtomicBool, AtomicPtr, AtomicU32, Ordering};
use core::time::Duration;
use std::sync::mpsc::{self, Receiver, RecvTimeoutError, SyncSender};
use std::sync::{Mutex, OnceLock};
use std::time::Instant;

use esp_idf_svc::eventloop::{EspSubscription, EspSystemEventLoop, System};
use esp_idf_svc::handle::RawHandle;
use esp_idf_svc::hal::modem::Modem;
use esp_idf_svc::hal::task::thread::ThreadSpawnConfiguration;
use esp_idf_svc::netif::IpEvent;
use esp_idf_svc::sys;
use esp_idf_svc::tls::X509;
use esp_idf_svc::wifi::{
    AuthMethod, ClientConfiguration, Configuration, EspWifi, PmfConfiguration, ScanMethod, WifiEvent,
};
use esp_idf_svc::ws::client::{
    EspWebSocketClient, EspWebSocketClientConfig, EspWebSocketTransport, WebSocketEvent, WebSocketEventType,
};
use esp_idf_svc::ws::FrameType;

use crate::proto::{self, Envelope, Msg};
use crate::settings::Settings;

const TAG: &str = "gate-net";

const WIFI_BACKOFF_MIN_MS: u32 = 500;
const WIFI_BACKOFF_MAX_MS: u32 = 30_000;
const WS_BACKOFF_MIN_MS: u32 = 1000;
const WS_BACKOFF_MAX_MS: u32 = 30_000;
const OUT_MAX: usize = 192;
const SEND_TIMEOUT: Duration = Duration::from_millis(1000);

pub type Sink = fn(Envelope);

struct Link {
    up: bool,
    epoch: u32,
}

struct Shared {
    sink: Sink,
    link: Mutex<Link>,
    wifi_up: AtomicBool,
    pin_failed: AtomicBool,
    ws_backoff: AtomicU32,
    ws: AtomicPtr<c_void>, // the raw esp_websocket_client handle, for stop/start and the timeout
    client: Mutex<Option<EspWebSocketClient<'static>>>,
    out: SyncSender<Out>,
    cmd: SyncSender<Cmd>,
}

static NET: OnceLock<Shared> = OnceLock::new();

struct Out {
    epoch: u32,
    text: String,
}

enum Cmd {
    WifiUp,
    WifiDown,
    WsClosed,
}

pub fn wifi_up() -> bool {
    NET.get().is_some_and(|n| n.wifi_up.load(Ordering::Relaxed))
}

/// The last TLS handshake failed on the pinned certificate (cleared by the next good connection).
pub fn pin_failed() -> bool {
    NET.get().is_some_and(|n| n.pin_failed.load(Ordering::Relaxed))
}

/// Queue a JSON text frame for the host. Dropped if the link's epoch has moved on by send time.
pub fn send(json: &str, epoch: u32) -> bool {
    let Some(n) = NET.get() else { return false };
    if json.len() >= OUT_MAX {
        return false;
    }
    n.out.try_send(Out { epoch, text: json.to_owned() }).is_ok()
}

fn link_set(n: &Shared, up: bool) {
    let epoch = {
        let mut l = n.link.lock().unwrap();
        if l.up == up {
            return;
        }
        l.up = up;
        l.epoch = l.epoch.wrapping_add(1);
        l.epoch
    };
    (n.sink)(Envelope { epoch, msg: if up { Msg::LinkUp } else { Msg::LinkDown } });
    log::info!(target: TAG, "host link {}", if up { "up" } else { "down" });
}

fn command(n: &Shared, c: Cmd) {
    let _ = n.cmd.try_send(c);
}

fn ws_handle(n: &Shared) -> sys::esp_websocket_client_handle_t {
    n.ws.load(Ordering::Acquire) as sys::esp_websocket_client_handle_t
}

fn set_reconnect(n: &Shared, ms: u32) {
    let h = ws_handle(n);
    if !h.is_null() {
        // SAFETY: the handle belongs to a client that is never destroyed.
        unsafe { sys::esp_websocket_client_set_reconnect_timeout(h, ms as _) };
    }
}

/// Reassembles text messages that arrive in chunks, up to the frame limit.
struct Rx {
    buf: Vec<u8>,
    active: bool,
    drop: bool,
}

fn on_ws_event(n: &Shared, rx: &mut Rx, ev: &Result<WebSocketEvent<'_>, esp_idf_svc::io::EspIOError>) {
    let down = |closed: bool| {
        link_set(n, false);
        let b = n.ws_backoff.load(Ordering::Relaxed);
        set_reconnect(n, b);
        n.ws_backoff.store((b * 2).min(WS_BACKOFF_MAX_MS), Ordering::Relaxed);
        if closed {
            // The host closed the socket; the client task has ended and needs a fresh start.
            command(n, Cmd::WsClosed);
        }
    };
    match ev {
        Ok(e) => match &e.event_type {
            WebSocketEventType::Connected => {
                n.ws_backoff.store(WS_BACKOFF_MIN_MS, Ordering::Relaxed);
                n.pin_failed.store(false, Ordering::Relaxed);
                set_reconnect(n, WS_BACKOFF_MIN_MS);
                rx.active = false;
                link_set(n, true);
            }
            WebSocketEventType::Disconnected => {
                rx.active = false;
                down(false);
            }
            WebSocketEventType::Closed => {
                rx.active = false;
                down(true);
            }
            WebSocketEventType::Text(m) => {
                if m.is_first() {
                    // a text frame starts a new message
                    rx.active = true;
                    rx.drop = false;
                    rx.buf.clear();
                }
                if !rx.active {
                    return;
                }
                let d = m.data();
                if rx.buf.len() + d.len() > proto::FRAME_MAX {
                    rx.drop = true;
                } else {
                    rx.buf.extend_from_slice(d);
                }
                if m.is_last() {
                    rx.active = false;
                    if rx.drop {
                        log::warn!(target: TAG, "frame over {} bytes dropped", proto::FRAME_MAX);
                        return;
                    }
                    let epoch = n.link.lock().unwrap().epoch;
                    if proto::parse(&rx.buf, epoch, n.sink) == 0 {
                        log::debug!(target: TAG, "frame ignored");
                    }
                }
            }
            WebSocketEventType::Binary(_) => rx.active = false, // not ours
            _ => {}
        },
        // WEBSOCKET_EVENT_ERROR comes as ESP_FAIL; its details (401, certificate) are read by
        // `on_ws_error`. Other codes are events the wrapper doesn't name (BEGIN, FINISH): ignored.
        Err(e) if e.0.code() == sys::ESP_FAIL => {
            rx.active = false;
            down(false);
        }
        Err(_) => {}
    }
}

/// A second handler on the client's ERROR event, for what the safe wrapper doesn't pass on:
/// the HTTP status of the handshake and the certificate verification flags.
extern "C" fn on_ws_error(_arg: *mut c_void, _base: sys::esp_event_base_t, _id: i32, data: *mut c_void) {
    let Some(n) = NET.get() else { return };
    // SAFETY: the client passes its esp_websocket_event_data_t (or null) with every event.
    let Some(d) = (unsafe { (data as *const sys::esp_websocket_event_data_t).as_ref() }) else { return };
    if d.error_handle.esp_ws_handshake_status_code == 401 {
        log::warn!(target: TAG, "host refused the token (401)");
    }
    if d.error_handle.esp_tls_cert_verify_flags != 0 {
        // Whoever answered doesn't hold the pinned certificate: a new host cert, or not our host.
        n.pin_failed.store(true, Ordering::Relaxed);
        log::warn!(target: TAG, "host certificate is not the pinned one (flags 0x{:x})",
            d.error_handle.esp_tls_cert_verify_flags as u32);
    }
}

fn ws_start(n: &'static Shared, s: &Settings, headers: &str) {
    let tls = s.tls();
    // wss: the host's own self-signed certificate is the only trust anchor (no CA bundle), and
    // mbedtls accepts it only as an exact byte-for-byte match. The name check is skipped because
    // the pin is exact: the certificate names the PC's LAN IP, which DHCP can change, and a
    // changed IP only needs a new URL, not a new certificate. Nothing else can pass the pin.
    let cert: Option<X509<'static>> = match (&s.host_cert, tls) {
        (Some(pem), true) => Some(X509::pem_until_nul(Box::leak(pem.clone().into_boxed_slice()))),
        _ => None,
    };
    let cfg = EspWebSocketClientConfig {
        headers: Some(headers),
        reconnect_timeout_ms: Duration::from_millis(WS_BACKOFF_MIN_MS as u64),
        network_timeout_ms: Duration::from_millis(5000),
        ping_interval_sec: Duration::from_secs(5),
        pingpong_timeout_sec: Duration::from_secs(12), // a silent host is noticed within ~12 s
        buffer_size: 1024,
        task_stack: if tls { 8192 } else { 5120 },
        task_prio: 5,
        transport: if tls { EspWebSocketTransport::TransportOverSSL } else { EspWebSocketTransport::TransportOverTCP },
        server_cert: cert,
        skip_cert_common_name_check: tls,
        ..Default::default()
    };
    let mut rx = Rx { buf: Vec::with_capacity(proto::FRAME_MAX), active: false, drop: false };
    match EspWebSocketClient::new(&s.url, &cfg, SEND_TIMEOUT, move |ev| on_ws_event(n, &mut rx, ev)) {
        Ok(client) => {
            let h = client.handle();
            n.ws.store(h as *mut c_void, Ordering::Release);
            // SAFETY: a live client handle and a plain extern "C" handler that only reads the data.
            let e = unsafe {
                sys::esp_websocket_register_events(
                    h,
                    sys::esp_websocket_event_id_t_WEBSOCKET_EVENT_ERROR,
                    Some(on_ws_error),
                    core::ptr::null_mut(),
                )
            };
            if e != sys::ESP_OK {
                log::warn!(target: TAG, "certificate error handler not registered ({e})");
            }
            *n.client.lock().unwrap() = Some(client);
            // The URL may carry a private address; the token is never logged.
            log::info!(target: TAG, "connecting to host over {}",
                if tls { "TLS, pinned certificate" } else { "plain ws (allow_plain)" });
        }
        Err(e) => log::error!(target: TAG, "websocket init failed: {e:?}"),
    }
}

fn sender(n: &'static Shared, rx: Receiver<Out>) {
    while let Ok(m) = rx.recv() {
        let ok = {
            let l = n.link.lock().unwrap();
            l.up && m.epoch == l.epoch
        };
        let mut client = n.client.lock().unwrap();
        let Some(c) = client.as_mut().filter(|_| ok) else {
            log::warn!(target: TAG, "link changed, frame not sent");
            continue;
        };
        if c.send(FrameType::Text(false), m.text.as_bytes()).is_err() {
            log::warn!(target: TAG, "send failed");
        }
    }
}

/// Owns the retry timing: Wi-Fi reconnects with backoff, the WebSocket is started once Wi-Fi has
/// an address, restarted after a short drop and after the host closes the socket.
fn supervisor(n: &'static Shared, s: &'static Settings, cmds: Receiver<Cmd>) {
    let headers = format!("Authorization: Bearer {}\r\n", s.token);
    let mut wifi_backoff = WIFI_BACKOFF_MIN_MS;
    let mut wifi_retry: Option<Instant> = None;
    let mut ws_restart: Option<Instant> = None;
    loop {
        let next = [wifi_retry, ws_restart].into_iter().flatten().min();
        let wait = next.map_or(Duration::from_secs(3600), |t| t.saturating_duration_since(Instant::now()));
        match cmds.recv_timeout(wait) {
            Ok(Cmd::WifiDown) => {
                wifi_retry = Some(Instant::now() + Duration::from_millis(wifi_backoff as u64));
                wifi_backoff = (wifi_backoff * 2).min(WIFI_BACKOFF_MAX_MS);
            }
            Ok(Cmd::WifiUp) => {
                wifi_backoff = WIFI_BACKOFF_MIN_MS;
                wifi_retry = None;
                let h = ws_handle(n);
                if h.is_null() {
                    ws_start(n, s, &headers);
                } else if unsafe { sys::esp_websocket_client_is_connected(h) } {
                    // TCP outlived a short drop, but the open ask was dropped with the link.
                    // Reconnect, so the host sends the ask again on the new connection.
                    unsafe {
                        sys::esp_websocket_client_stop(h);
                        sys::esp_websocket_client_start(h);
                    }
                }
            }
            Ok(Cmd::WsClosed) => {
                let b = n.ws_backoff.load(Ordering::Relaxed);
                ws_restart = Some(Instant::now() + Duration::from_millis(b as u64));
            }
            Err(RecvTimeoutError::Timeout) => {}
            Err(RecvTimeoutError::Disconnected) => return,
        }
        let now = Instant::now();
        if wifi_retry.is_some_and(|t| t <= now) {
            wifi_retry = None;
            // SAFETY: Wi-Fi is initialised and started before this thread runs.
            unsafe { sys::esp_wifi_connect() };
        }
        if ws_restart.is_some_and(|t| t <= now) {
            ws_restart = None;
            let h = ws_handle(n);
            if !h.is_null() && n.wifi_up.load(Ordering::Relaxed) {
                // SAFETY: a live client handle. Start refuses a client that is still running.
                unsafe { sys::esp_websocket_client_start(h) };
            }
        }
    }
}

fn spawn(name: &'static core::ffi::CStr, stack: usize, prio: u8, f: impl FnOnce() + Send + 'static) {
    let _ = ThreadSpawnConfiguration { name: Some(name), stack_size: stack, priority: prio, ..Default::default() }.set();
    if let Err(e) = std::thread::Builder::new().stack_size(stack).spawn(f) {
        log::error!(target: TAG, "thread {name:?} not started: {e}");
    }
    let _ = ThreadSpawnConfiguration::default().set();
}

/// Everything the network keeps alive for the life of the program.
pub struct NetHandles {
    _wifi: EspWifi<'static>,
    _subs: [EspSubscription<'static, System>; 2],
}

pub fn start(s: &'static Settings, sink: Sink, modem: Modem<'static>, sysloop: EspSystemEventLoop)
    -> Result<NetHandles, sys::EspError> {
    let (out_tx, out_rx) = mpsc::sync_channel::<Out>(4);
    let (cmd_tx, cmd_rx) = mpsc::sync_channel::<Cmd>(8);
    let n: &'static Shared = NET.get_or_init(|| Shared {
        sink,
        link: Mutex::new(Link { up: false, epoch: 0 }),
        wifi_up: AtomicBool::new(false),
        pin_failed: AtomicBool::new(false),
        ws_backoff: AtomicU32::new(WS_BACKOFF_MIN_MS),
        ws: AtomicPtr::new(core::ptr::null_mut()),
        client: Mutex::new(None),
        out: out_tx,
        cmd: cmd_tx,
    });
    spawn(c"gate_send", 4096, 5, move || sender(n, out_rx));
    spawn(c"gate_net", 6144, 5, move || supervisor(n, s, cmd_rx));

    // No NVS for the Wi-Fi driver: credentials stay in our own namespace only (RAM storage).
    let mut wifi = EspWifi::new(modem, sysloop.clone(), None)?;
    let host = std::ffi::CString::new(s.hostname.as_str()).unwrap_or_default();
    // SAFETY: the station netif exists once EspWifi is up; the name is copied by esp_netif.
    sys::esp!(unsafe { sys::esp_netif_set_hostname(wifi.sta_netif().handle(), host.as_ptr()) })?;
    // Tunisia: channels 1-13, never 14, whatever the access point announces.
    let cc = sys::wifi_country_t {
        cc: [b'T' as _, b'N' as _, 0],
        schan: 1,
        nchan: 13,
        policy: sys::wifi_country_policy_t_WIFI_COUNTRY_POLICY_MANUAL,
        ..Default::default()
    };
    // SAFETY: Wi-Fi is initialised by EspWifi::new.
    sys::esp!(unsafe { sys::esp_wifi_set_country(&cc) })?;

    let wifi_sub = sysloop.subscribe::<WifiEvent, _>(move |e| match e {
        WifiEvent::StaStarted => {
            unsafe { sys::esp_wifi_connect() };
        }
        WifiEvent::StaDisconnected(_) => {
            n.wifi_up.store(false, Ordering::Relaxed);
            link_set(n, false); // don't wait for the ping timeout to drop an open ask
            command(n, Cmd::WifiDown);
        }
        _ => {}
    })?;
    let ip_sub = sysloop.subscribe::<IpEvent, _>(move |e| {
        if let IpEvent::DhcpIpAssigned(a) = e {
            log::info!(target: TAG, "address {}", a.ip());
            n.wifi_up.store(true, Ordering::Relaxed);
            command(n, Cmd::WifiUp);
        }
    })?;

    let conf = ClientConfiguration {
        ssid: s.ssid.as_str().try_into().unwrap_or_default(),
        password: s.pass.as_str().try_into().unwrap_or_default(),
        auth_method: if s.pass.is_empty() { AuthMethod::None } else { AuthMethod::WPA2Personal },
        scan_method: ScanMethod::FastScan,
        pmf_cfg: PmfConfiguration::new_pmf_optional(),
        ..Default::default()
    };
    wifi.set_configuration(&Configuration::Client(conf))?;
    wifi.start()?;
    Ok(NetHandles { _wifi: wifi, _subs: [wifi_sub, ip_sub] })
}
