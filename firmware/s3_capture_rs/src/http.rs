//! HTTPS endpoints. All need "Authorization: Bearer <token>".
//!   GET  /v2/features         what this board can do (the host picks adapters from it)
//!   GET  /v2/config           settings that are safe to read
//!   POST /v2/config           change width/height/fps/stream_max_fps/skip_unchanged/hold_timeout_ms,
//!                             capture_profile/d7_usb_fps/d7_raster (vga <-> 720p/1080p restarts the board)
//!   GET  /v2/stream           push stream, multipart/x-mixed-replace, newest frame only
//!   GET  /v2/frame?after=N    one frame newer than N, waiting at most 50 ms
//!   POST /v2/input            a PV2I or PV3I batch of HID steps, relayed to the Pro Micro
//!                             (PV3I first checks the frame it was planned on: 409 stale_frame / screen_changed)
//!   POST /v2/input/stop       cut the running batch and release everything
//!   POST /v2/input/alive      "I still mean what I hold" (postpones the hold watchdog)
//!
//! The server is ESP-IDF's esp_https_server, driven through its C API: the stream and the input
//! batches leave the httpd task as async requests (httpd_req_async_handler_begin) and run on
//! their own threads, so a stop is answered while a batch is still running, and every response
//! is byte for byte what the C firmware sent. The httpd task only routes.

use core::ffi::{c_char, c_int, c_void, CStr};
use core::sync::atomic::{AtomicI32, Ordering};
use core::time::Duration;
use std::sync::mpsc::{self, Receiver, SyncSender, TrySendError};
use std::sync::{Mutex, OnceLock};

use esp_idf_svc::sys::{self, esp_err_t, httpd_req_t};

use crate::capture::{self, Frame, FRAME_RUNS, STREAM_CLIENTS};
use crate::settings::Settings;
use crate::wire::{self, Guard, Step, BODY_MAX, MAX_BATCH_MS, MAX_STEPS};
use crate::{promicro, spawn};

#[cfg(esp_idf_httpd_validate_req)]
compile_error!("CONFIG_HTTPD_VALIDATE_REQ breaks the async stream and input tasks: turn it off");

const TAG: &str = "pv2-http";

struct Req(*mut httpd_req_t);
// SAFETY: an async request copy belongs to exactly one thread until it is completed.
unsafe impl Send for Req {}

struct Job {
    req: Req,
    stop_gen: u32,
}

struct App {
    cfg: Mutex<Settings>,
    token: String,
    streams: AtomicI32,
    input_jobs: SyncSender<Job>,
}

static APP: OnceLock<App> = OnceLock::new();

fn app() -> &'static App {
    APP.get().expect("http started")
}

fn now_us() -> i64 {
    // SAFETY: plain read of the system timer.
    unsafe { sys::esp_timer_get_time() }
}

fn authorized(req: *mut httpd_req_t) -> bool {
    let mut got = [0u8; 80];
    // SAFETY: a live request and a buffer of the size given.
    let e = unsafe { sys::httpd_req_get_hdr_value_str(req, c"Authorization".as_ptr(), got.as_mut_ptr().cast(), got.len()) };
    if e != sys::ESP_OK {
        return false;
    }
    let got = CStr::from_bytes_until_nul(&got).map(CStr::to_bytes).unwrap_or(&[]);
    let mut want = format!("Bearer {}", app().token);
    want.truncate(79); // the C firmware's 80-byte buffer
    let want = want.as_bytes();
    if got.len() != want.len() {
        return false;
    }
    got.iter().zip(want).fold(0u8, |d, (a, b)| d | (a ^ b)) == 0 // constant time
}

fn send_body(req: *mut httpd_req_t, body: &[u8]) -> esp_err_t {
    // SAFETY: a live request; the body is sent before this returns.
    unsafe { sys::httpd_resp_send(req, body.as_ptr().cast(), body.len() as _) }
}

fn json(req: *mut httpd_req_t, body: &str) -> esp_err_t {
    // SAFETY: a live request and a static type string.
    unsafe { sys::httpd_resp_set_type(req, c"application/json".as_ptr()) };
    send_body(req, body.as_bytes())
}

fn fail(req: *mut httpd_req_t, status: &'static CStr, body: &str) -> esp_err_t {
    // SAFETY: a live request and a static status string.
    unsafe { sys::httpd_resp_set_status(req, status.as_ptr()) };
    json(req, body)
}

fn deny(req: *mut httpd_req_t) -> esp_err_t {
    // SAFETY: as in `fail`; the plain-text 401 body has no content type, as in the C firmware.
    unsafe { sys::httpd_resp_set_status(req, c"401 Unauthorized".as_ptr()) };
    send_body(req, b"{\"error\":\"token\"}")
}

/// Read the whole body: one recv can return part of it when TLS splits records.
fn recv_all(req: *mut httpd_req_t, buf: &mut [u8]) -> bool {
    let (mut got, mut tries) = (0usize, 0);
    while got < buf.len() {
        // SAFETY: a live request and the unfilled rest of the buffer.
        let r = unsafe { sys::httpd_req_recv(req, buf[got..].as_mut_ptr().cast(), buf.len() - got) };
        if r == sys::HTTPD_SOCK_ERR_TIMEOUT {
            tries += 1;
            if tries < 3 {
                continue;
            }
        }
        if r <= 0 {
            return false;
        }
        got += r as usize;
    }
    true
}

fn content_len(req: *mut httpd_req_t) -> usize {
    // SAFETY: a live request.
    unsafe { (*req).content_len }
}

fn b(v: bool) -> &'static str {
    if v { "true" } else { "false" }
}

extern "C" fn features(req: *mut httpd_req_t) -> esp_err_t {
    if !authorized(req) {
        return deny(req);
    }
    let (published, dropped) = capture::counts();
    let (fps_x100, bytes_per_s) = capture::rate();
    let c = capture::status();
    let (last_w, last_h) = capture::newest_size();
    let (fps, max_fps, skip) = {
        let s = app().cfg.lock().unwrap();
        (s.fps, s.stream_max_fps, s.skip_unchanged)
    };
    let out = format!(
        "{{\"api\":\"pv2/2\",\"proto\":3,\"board\":\"esp32s3\",\"capture\":{{\"codec\":\"mjpeg\",\
         \"profile\":\"{}\",\"restart_required\":{},\"width\":{},\"height\":{},\"fps\":{},\
         \"frame_width\":{},\"frame_height\":{},\"measured_fps\":{}.{:02},\"measured_bytes_per_s\":{},\"usb_mps\":{},\
         \"state\":\"{}\",\"published\":{},\"dropped\":{},\
         \"d7\":{{\"found\":{},\"phase\":\"{}\",\"hook\":{},\"hook_ran\":{},\"output_w\":{},\
         \"output_h\":{},\"hd_frames\":{},\"usb_fps\":{},\"raster\":{}}}}},\
         \"input\":{{\"hid\":\"promicro-uart\",\"absolute\":{},\"max_batch_ms\":{},\
         \"wire\":[\"PV2I\",\"PV3I\"],\"frame_runs\":{}}},\
         \"stream\":{{\"push\":true,\"max_fps\":{},\"same_parts\":true,\"skip_unchanged\":{}}}}}",
        c.profile, b(c.restart_required), c.target_w, c.target_h,
        if c.profile != "vga" { c.d7_usb_fps } else { fps as u32 }, last_w, last_h,
        fps_x100 / 100, fps_x100 % 100, bytes_per_s, c.usb_mps,
        capture::state(), published, dropped,
        b(c.d7), c.d7_phase, b(c.d7_hook), b(c.d7_hook_ran),
        c.d7_out_w, c.d7_out_h, c.hd_frames, c.d7_usb_fps, c.d7_raster,
        b(promicro::absolute()), MAX_BATCH_MS, FRAME_RUNS,
        max_fps, b(skip)
    );
    if out.len() >= 1024 {
        return fail(req, c"500 Internal Server Error", "{\"error\":\"features\"}");
    }
    json(req, &out)
}

extern "C" fn config_get(req: *mut httpd_req_t) -> esp_err_t {
    if !authorized(req) {
        return deny(req);
    }
    let out = app().cfg.lock().unwrap().to_json();
    json(req, &out)
}

extern "C" fn config_post(req: *mut httpd_req_t) -> esp_err_t {
    if !authorized(req) {
        return deny(req);
    }
    let len = content_len(req);
    let mut body = [0u8; 256];
    if len >= body.len() || !recv_all(req, &mut body[..len]) {
        return fail(req, c"400 Bad Request", "{\"error\":\"body\"}");
    }
    // The C firmware read the body as a C string: it ends at the first NUL.
    let text = &body[..body[..len].iter().position(|&c| c == 0).unwrap_or(len)];
    let (capture_changed, view, hold) = {
        let mut s = app().cfg.lock().unwrap();
        let Some(changed) = s.update_json(text) else {
            return fail(req, c"400 Bad Request", "{\"error\":\"settings\"}");
        };
        (changed, s.capture_view(), s.hold_timeout_ms)
    };
    promicro::set_hold_timeout(hold);
    if capture_changed && capture::needs_restart(&view) {
        // vga <-> 720p/1080p changes the USB FIFO split, which is set when the USB host starts.
        // The new profile is already in flash: let go of every key, answer, then restart.
        promicro::stop();
        let r = json(req, "{\"restart\":true}");
        spawn(c"pv3-restart", 3072, 5, || {
            std::thread::sleep(Duration::from_millis(500));
            // SAFETY: a plain reboot.
            unsafe { sys::esp_restart() };
        });
        return r;
    }
    if capture_changed {
        capture::reconfigure(&view);
    }
    config_get(req)
}

// -- stream ------------------------------------------------------------------------------------
// Written straight to the socket (no chunked framing), each part as two writes: its header
// (which also ends the part before) and the JPEG from the shared slot.

fn send_all(req: *mut httpd_req_t, mut p: &[u8]) -> bool {
    // SAFETY: a live async request copy.
    let (hd, fd) = unsafe { ((*req).handle, sys::httpd_req_to_sockfd(req)) };
    let mut tries = 0;
    while !p.is_empty() {
        // SAFETY: the server's own send on this request's socket.
        let r = unsafe { sys::httpd_socket_send(hd, fd, p.as_ptr().cast(), p.len(), 0) };
        if r == sys::HTTPD_SOCK_ERR_TIMEOUT {
            tries += 1;
            if tries < 3 {
                continue;
            }
        }
        if r <= 0 {
            return false;
        }
        p = &p[r as usize..];
    }
    true
}

fn stream_loop(req: Req) {
    let req = req.0;
    const HEAD: &[u8] = b"HTTP/1.1 200 OK\r\nContent-Type: multipart/x-mixed-replace; boundary=frame\r\n\
                          Cache-Control: no-store\r\nConnection: close\r\n\r\n";
    let mut ok = send_all(req, HEAD);
    let (mut last_seq, mut last_crc) = (0u32, 0u32);
    let mut sent_any = false;
    let mut next_us: i64 = 0;
    while ok {
        // Wait out the rate limit first, then take the newest frame: never send an old one.
        let now = now_us();
        if now < next_us {
            std::thread::sleep(Duration::from_millis(((next_us - now) / 1000 + 1) as u64));
        }
        let Some(f) = Frame::acquire(last_seq, 1000) else {
            // No new frame for a second: a heartbeat proves the link and says "still the same".
            if sent_any {
                let h = wire::part_header(0, last_seq, last_crc, now_us(), 0, 0, true);
                ok = send_all(req, h.as_bytes());
            }
            continue;
        };
        let (max_fps, skip) = {
            let s = app().cfg.lock().unwrap();
            (s.stream_max_fps, s.skip_unchanged)
        };
        let fps = if max_fps != 0 { max_fps as i64 } else { 1 };
        next_us = now_us() + 1_000_000 / fps;
        last_seq = f.seq();
        let same = sent_any && skip && f.crc() == last_crc;
        let h = wire::part_header(f.data().len(), f.seq(), f.crc(), f.captured_us(), f.width(), f.height(), same);
        ok = send_all(req, h.as_bytes()) && (same || send_all(req, f.data()));
        let crc = f.crc();
        drop(f); // the slot goes back before the next wait
        if ok && !same {
            last_crc = crc;
            sent_any = true;
        }
    }
    // Close while the session is still ours, so the fd can't already belong to a new client.
    // SAFETY: the async copy is still ours; complete hands it back to the server.
    unsafe {
        sys::httpd_sess_trigger_close((*req).handle, sys::httpd_req_to_sockfd(req));
        sys::httpd_req_async_handler_complete(req);
    }
    app().streams.fetch_sub(1, Ordering::SeqCst);
}

extern "C" fn stream(req: *mut httpd_req_t) -> esp_err_t {
    if !authorized(req) {
        return deny(req);
    }
    let a = app();
    if a.streams.fetch_add(1, Ordering::SeqCst) >= STREAM_CLIENTS as i32 {
        a.streams.fetch_sub(1, Ordering::SeqCst);
        return fail(req, c"503 Service Unavailable", "{\"error\":\"too_many_streams\"}");
    }
    let mut copy: *mut httpd_req_t = core::ptr::null_mut();
    // SAFETY: a live request; the copy outlives this handler until completed.
    if unsafe { sys::httpd_req_async_handler_begin(req, &mut copy) } != sys::ESP_OK {
        a.streams.fetch_sub(1, Ordering::SeqCst);
        return sys::ESP_FAIL;
    }
    let r = Req(copy);
    if !spawn(c"pv2-stream", 6144, 4, move || stream_loop(r)) {
        a.streams.fetch_sub(1, Ordering::SeqCst);
        fail(copy, c"503 Service Unavailable", "{\"error\":\"no_memory\"}");
        // SAFETY: the copy was never handed to a thread.
        unsafe { sys::httpd_req_async_handler_complete(copy) };
    }
    sys::ESP_OK
}

/// strtoul(v, NULL, 10) on a 32-bit unsigned long: leading spaces, a sign, digits; saturates.
fn strtoul(v: &[u8]) -> u32 {
    let mut i = 0;
    while i < v.len() && (v[i] == b' ' || (b'\t'..=b'\r').contains(&v[i])) {
        i += 1;
    }
    let neg = i < v.len() && v[i] == b'-';
    if i < v.len() && (v[i] == b'+' || v[i] == b'-') {
        i += 1;
    }
    let mut n: u32 = 0;
    let mut over = false;
    while i < v.len() && v[i].is_ascii_digit() {
        match n.checked_mul(10).and_then(|x| x.checked_add((v[i] - b'0') as u32)) {
            Some(x) => n = x,
            None => over = true,
        }
        i += 1;
    }
    if over {
        u32::MAX
    } else if neg {
        n.wrapping_neg()
    } else {
        n
    }
}

extern "C" fn frame(req: *mut httpd_req_t) -> esp_err_t {
    if !authorized(req) {
        return deny(req);
    }
    let (mut q, mut v) = ([0u8; 32], [0u8; 16]);
    let mut after = 0;
    // SAFETY: a live request and buffers of the sizes given.
    unsafe {
        if sys::httpd_req_get_url_query_str(req, q.as_mut_ptr().cast(), q.len()) == sys::ESP_OK
            && sys::httpd_query_key_value(q.as_ptr().cast(), c"after".as_ptr(), v.as_mut_ptr().cast(), v.len())
                == sys::ESP_OK
        {
            let n = v.iter().position(|&c| c == 0).unwrap_or(v.len());
            after = strtoul(&v[..n]);
        }
    }
    // Short: this runs on the httpd task.
    let Some(f) = Frame::acquire(after, 50) else {
        return fail(req, c"503 Service Unavailable", "{\"error\":\"no_new_frame\"}");
    };
    // The header values must live until the response is sent.
    let cs = |s: String| std::ffi::CString::new(s).unwrap_or_default();
    let seq = cs(f.seq().to_string());
    let crc = cs(format!("{:08x}", f.crc()));
    let at = cs(f.captured_us().to_string());
    let w = cs(f.width().to_string());
    let h = cs(f.height().to_string());
    // SAFETY: a live request; every string above outlives httpd_resp_send.
    unsafe {
        sys::httpd_resp_set_type(req, c"image/jpeg".as_ptr());
        sys::httpd_resp_set_hdr(req, c"X-Seq".as_ptr(), seq.as_ptr());
        sys::httpd_resp_set_hdr(req, c"X-Crc".as_ptr(), crc.as_ptr());
        sys::httpd_resp_set_hdr(req, c"X-Captured-Us".as_ptr(), at.as_ptr());
        sys::httpd_resp_set_hdr(req, c"X-Width".as_ptr(), w.as_ptr());
        sys::httpd_resp_set_hdr(req, c"X-Height".as_ptr(), h.as_ptr());
    }
    send_body(req, f.data())
    // `f` drops here: the slot goes back after the send
}

// -- input -------------------------------------------------------------------------------------

/// The host waits for the reply in silence, so anything readable on the socket mid-batch
/// (a TLS close, a reset) means it has given up: stop typing.
fn host_still_waiting(req: *mut httpd_req_t) -> bool {
    // SAFETY: a live async request copy.
    let fd = unsafe { sys::httpd_req_to_sockfd(req) };
    let mut b = 0u8;
    // SAFETY: a one-byte peek that never blocks.
    let r = unsafe {
        sys::lwip_recv(fd, (&mut b as *mut u8).cast::<c_void>(), 1, (sys::MSG_PEEK | sys::MSG_DONTWAIT) as c_int)
    };
    // SAFETY: errno of this task.
    let errno = unsafe { *sys::__errno() };
    r < 0 && (errno == sys::EAGAIN as c_int || errno == sys::EWOULDBLOCK as c_int)
}

fn input_worker(jobs: Receiver<Job>) {
    let mut body = vec![0u8; BODY_MAX];
    let mut steps: Vec<Step> = Vec::with_capacity(MAX_STEPS);
    while let Ok(job) = jobs.recv() {
        let req = job.req.0;
        let len = content_len(req);
        if len > body.len() || !recv_all(req, &mut body[..len]) {
            // The body wasn't read: close, or its bytes would be parsed as the next request.
            // SAFETY: the async copy is ours.
            unsafe { sys::httpd_sess_trigger_close((*req).handle, sys::httpd_req_to_sockfd(req)) };
            fail(req, c"400 Bad Request", "{\"done\":0,\"total\":0,\"error\":\"bad_length\"}");
        } else {
            let buf = &body[..len];
            let v3 = len >= 4 && &buf[..4] == b"PV3I";
            let parsed = if v3 {
                wire::input_parse_v3(buf, &mut steps, MAX_STEPS).map(Some)
            } else {
                wire::input_parse(buf, &mut steps, MAX_STEPS).map(|_| None)
            };
            match parsed {
                Err(e) => {
                    fail(req, c"400 Bad Request", &format!("{{\"done\":0,\"total\":0,\"error\":\"{}\"}}", e.name()));
                }
                Ok(head) => {
                    // PV3I: is the frame the host planned on still known, fresh enough and
                    // (if asked) still on screen?
                    let (guard, newest) = match head {
                        Some(h) => {
                            let (seen, newest) = capture::seen(h.planned_seq);
                            (wire::guard(&h, &seen, now_us()), newest)
                        }
                        None => (Guard::Fresh, 0),
                    };
                    if guard != Guard::Fresh {
                        // Nothing was sent: the host looks again and plans on the newest frame.
                        let why = if guard == Guard::StaleFrame { "stale_frame" } else { "screen_changed" };
                        fail(req, c"409 Conflict", &format!(
                            "{{\"done\":0,\"total\":{},\"error\":\"{why}\",\"newest_seq\":{newest}}}", steps.len()));
                    } else {
                        let (done, why) = promicro::run(&steps, job.stop_gen, || host_still_waiting(req));
                        json(req, &format!(
                            "{{\"done\":{done},\"total\":{},\"error\":\"{why}\",\"newest_seq\":{}}}",
                            steps.len(), capture::newest_seq()));
                    }
                }
            }
        }
        // SAFETY: hands the async copy back to the server, exactly once.
        unsafe { sys::httpd_req_async_handler_complete(req) };
    }
}

extern "C" fn input(req: *mut httpd_req_t) -> esp_err_t {
    if !authorized(req) {
        return deny(req);
    }
    // Read the stop count here, on the httpd task, where /v2/input/stop also runs: a stop that
    // arrives after this batch was accepted cancels it, even before it starts.
    let stop_gen = promicro::stop_gen();
    let mut copy: *mut httpd_req_t = core::ptr::null_mut();
    // SAFETY: a live request; the copy outlives this handler until completed.
    if unsafe { sys::httpd_req_async_handler_begin(req, &mut copy) } != sys::ESP_OK {
        return sys::ESP_FAIL;
    }
    match app().input_jobs.try_send(Job { req: Req(copy), stop_gen }) {
        Ok(()) => {}
        Err(TrySendError::Full(j)) | Err(TrySendError::Disconnected(j)) => {
            fail(j.req.0, c"409 Conflict", "{\"done\":0,\"total\":0,\"error\":\"busy\"}");
            // SAFETY: the copy was never handed to the worker.
            unsafe { sys::httpd_req_async_handler_complete(j.req.0) };
        }
    }
    sys::ESP_OK
}

extern "C" fn input_stop(req: *mut httpd_req_t) -> esp_err_t {
    if !authorized(req) {
        return deny(req);
    }
    json(req, if promicro::stop() { "{\"released\":true}" } else { "{\"released\":false}" })
}

extern "C" fn input_alive(req: *mut httpd_req_t) -> esp_err_t {
    if !authorized(req) {
        return deny(req);
    }
    promicro::alive();
    json(req, "{\"released\":false,\"alive\":true}")
}

/// The PEM as the server wants it: up to and with its first NUL, kept for the program's life.
fn pem(p: &[u8]) -> (&'static [u8], usize) {
    let n = p.iter().position(|&c| c == 0).map_or(p.len(), |i| i + 1);
    let leaked: &'static [u8] = Box::leak(p[..n].to_vec().into_boxed_slice());
    (leaked, n)
}

pub fn start(s: &Settings) -> Result<(), sys::EspError> {
    let (tx, rx) = mpsc::sync_channel::<Job>(1);
    let _ = APP.set(App { cfg: Mutex::new(s.clone()), token: s.token.clone(), streams: AtomicI32::new(0), input_jobs: tx });
    spawn(c"pv2-input", 6144, 6, move || input_worker(rx));

    let (cert, cert_len) = pem(s.cert_pem.as_deref().unwrap_or(b"\0"));
    let (key, key_len) = pem(s.key_pem.as_deref().unwrap_or(b"\0"));
    // HTTPD_SSL_CONFIG_DEFAULT() (a C macro, so spelled out here), then the firmware's changes.
    let mut conf = sys::httpd_ssl_config_t::default();
    let h = &mut conf.httpd;
    h.task_priority = 5; // tskIDLE_PRIORITY + 5
    h.stack_size = 10240; // the TLS handshake runs on this stack
    h.core_id = 0x7FFF_FFFF; // tskNO_AFFINITY
    h.task_caps = sys::MALLOC_CAP_INTERNAL | sys::MALLOC_CAP_8BIT;
    h.max_req_hdr_len = sys::CONFIG_HTTPD_MAX_REQ_HDR_LEN as _;
    h.max_uri_len = sys::CONFIG_HTTPD_MAX_URI_LEN as _;
    h.server_port = 0;
    h.ctrl_port = (sys::ESP_HTTPD_DEF_CTRL_PORT + 1) as _;
    // Streams + the host's batch link + its control link + one spare for the next connect.
    h.max_open_sockets = (STREAM_CLIENTS + 3) as _;
    h.max_uri_handlers = 10;
    h.max_resp_headers = 8;
    h.backlog_conn = 5;
    h.lru_purge_enable = true;
    h.recv_wait_timeout = 5;
    h.send_wait_timeout = 2; // a slow /v2/frame client can't hold the httpd task (and a stop) long
    conf.servercert = cert.as_ptr();
    conf.servercert_len = cert_len;
    conf.prvtkey_pem = key.as_ptr();
    conf.prvtkey_len = key_len;
    conf.ecdsa_curve = sys::esp_tls_ecdsa_curve_t_ESP_TLS_ECDSA_CURVE_SECP256R1;
    conf.transport_mode = sys::httpd_ssl_transport_mode_t_HTTPD_SSL_TRANSPORT_SECURE;
    conf.port_secure = 443;
    conf.port_insecure = 80;

    let mut server: sys::httpd_handle_t = core::ptr::null_mut();
    // SAFETY: the config is complete; the certificate and key are leaked, so they outlive the server.
    sys::esp!(unsafe { sys::httpd_ssl_start(&mut server, &mut conf) })?;
    type Handler = extern "C" fn(*mut httpd_req_t) -> esp_err_t;
    let routes: [(&'static CStr, sys::httpd_method_t, Handler); 8] = [
        (c"/v2/features", sys::http_method_HTTP_GET, features),
        (c"/v2/config", sys::http_method_HTTP_GET, config_get),
        (c"/v2/config", sys::http_method_HTTP_POST, config_post),
        (c"/v2/stream", sys::http_method_HTTP_GET, stream),
        (c"/v2/frame", sys::http_method_HTTP_GET, frame),
        (c"/v2/input", sys::http_method_HTTP_POST, input),
        (c"/v2/input/stop", sys::http_method_HTTP_POST, input_stop),
        (c"/v2/input/alive", sys::http_method_HTTP_POST, input_alive),
    ];
    for (uri, method, handler) in routes {
        let u = sys::httpd_uri_t {
            uri: uri.as_ptr() as *const c_char,
            method,
            handler: Some(handler),
            user_ctx: core::ptr::null_mut(),
        };
        // SAFETY: a started server; the URI strings are static.
        unsafe { sys::httpd_register_uri_handler(server, &u) };
    }
    log::info!(target: TAG, "HTTPS up");
    Ok(())
}
