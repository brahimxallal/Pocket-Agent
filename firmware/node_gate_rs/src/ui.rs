//! The screen, the button and the ask logic. One UI thread ticks every 10 ms: it polls the
//! button, applies host messages and draws into a framebuffer every 40 ms; a separate display
//! thread pushes the changed pages over I2C, so a slow or missing panel never holds up the
//! button or the timing.

use core::time::Duration;
use std::sync::mpsc::{self, Receiver, SyncSender, TrySendError};
use std::sync::{Arc, Mutex, OnceLock};

use esp_idf_svc::hal::gpio::{AnyIOPin, Input, Output, PinDriver, Pull};
use esp_idf_svc::hal::i2c::{I2cConfig, I2cDriver, I2C0};
use esp_idf_svc::hal::task::thread::ThreadSpawnConfiguration;
use esp_idf_svc::hal::units::Hertz;
use esp_idf_svc::sys;

use crate::button::{Gesture, Gestures, HOLD_MS};
use crate::gfx::{self, Fb, Line};
use crate::proto::{Envelope, Msg, State};
use crate::settings::{Settings, I2C_HZ, PIN_NONE};
use crate::sh1106::Sh1106;
use crate::{mac, net};

const TAG: &str = "gate-ui";

const TICK_MS: i64 = 10;
const RENDER_EVERY: u32 = 4; // draw every 40 ms (25 frames a second)
const RESULT_SHOW_MS: i64 = 1500;
const SENT_GRACE_MS: i64 = 5000; // after answering, wait this long past the deadline for ask_end
const PANEL_RETRY_MS: i64 = 2000;
const SLOW_TICK_US: i64 = 20_000;
const NO_SETTINGS: &str = "No settings in flash. Run tools/make_settings.py (see README).";

static INBOX: OnceLock<SyncSender<Envelope>> = OnceLock::new();

/// Hand a message to the UI thread. Safe from any task; never blocks.
pub fn post(e: Envelope) {
    let Some(tx) = INBOX.get() else { return };
    if let Err(TrySendError::Full(e)) = tx.try_send(e) {
        log::warn!(target: TAG, "UI queue full, message {:?} dropped", core::mem::discriminant(&e.msg));
    }
}

fn now_us() -> i64 {
    // SAFETY: plain read of the system timer.
    unsafe { sys::esp_timer_get_time() }
}

fn now_ms() -> i64 {
    now_us() / 1000
}

fn random() -> u32 {
    // SAFETY: hardware RNG read.
    unsafe { sys::esp_random() }
}

#[derive(PartialEq, Eq, Clone, Copy)]
enum Phase {
    None,
    Open,
    Sent,
}

struct Ask {
    phase: Phase,
    id: String,
    code: String,
    line: String,
    why: String,
    digest: String,
    opened: i64,
    deadline: i64,
    answered_ok: bool,
}

impl Ask {
    const fn none() -> Self {
        Self {
            phase: Phase::None,
            id: String::new(),
            code: String::new(),
            line: String::new(),
            why: String::new(),
            digest: String::new(),
            opened: 0,
            deadline: 0,
            answered_ok: false,
        }
    }
}

struct Ui {
    set: &'static Settings,
    can_approve: bool,
    net_ready: bool,
    button: PinDriver<'static, Input>,
    gestures: Gestures,
    led: Option<PinDriver<'static, Output>>,

    link_up: bool,
    link_epoch: u32,
    state: State,
    detail: String,
    say: String,
    say_until: i64,
    ask: Ask,
    last_id: String,
    flash: &'static str,
    flash_until: i64,
    hint_until: i64,
    echo: &'static str,
    echo_until: i64,

    // Eyes for the idle screen.
    next_blink: i64,
    blink_at: i64,
    next_look: i64,
    look: i32,
    look_target: i32,
}

impl Ui {
    fn flash(&mut self, word: &'static str, t: i64) {
        self.flash = word;
        self.flash_until = t + RESULT_SHOW_MS;
    }

    fn ask_close(&mut self, t: i64, word: Option<&'static str>) {
        if self.ask.phase != Phase::None {
            self.last_id = core::mem::take(&mut self.ask.id);
        }
        self.ask = Ask::none();
        self.gestures.reset();
        if let Some(w) = word {
            self.flash(w, t);
        }
    }

    // ------------------------------------------------------------ host messages

    fn apply(&mut self, e: Envelope, t: i64) {
        match e.msg {
            Msg::LinkUp => {
                self.link_up = true;
                self.link_epoch = e.epoch;
                return;
            }
            Msg::LinkDown => {
                self.link_up = false;
                self.link_epoch = e.epoch;
                if self.ask.phase != Phase::None {
                    log::warn!(target: TAG, "link lost, ask dropped");
                    self.ask_close(t, None); // nothing can be approved on a link that is gone
                }
                self.last_id.clear();
                return;
            }
            _ => {}
        }
        if !self.link_up || e.epoch != self.link_epoch {
            return; // from a link that has since dropped
        }
        match e.msg {
            Msg::State { state, detail } => {
                self.state = state;
                self.detail = detail;
            }
            Msg::Say(s) => {
                let ms = 2500 + 60 * s.len() as i64;
                self.say = s;
                self.say_until = t + ms.min(8000);
            }
            Msg::Ask(a) => {
                if self.ask.phase != Phase::None {
                    log::warn!(target: TAG, "new ask replaces the open one");
                }
                log::info!(target: TAG, "ask {} opened, {} s", a.id, a.timeout_s);
                self.ask = Ask {
                    phase: Phase::Open,
                    id: a.id,
                    code: a.code,
                    line: a.line,
                    why: a.why,
                    digest: a.digest,
                    opened: t,
                    deadline: t + a.timeout_s as i64 * 1000,
                    answered_ok: false,
                };
                self.say_until = 0;
                self.flash_until = 0;
                self.gestures.reset(); // a press that began before the prompt counts for nothing
            }
            Msg::AskEnd { id, result } => {
                if self.ask.phase != Phase::None && id.eq_ignore_ascii_case(&self.ask.id) {
                    self.ask_close(t, Some(result.word()));
                } else if !self.last_id.is_empty() && id.eq_ignore_ascii_case(&self.last_id) {
                    self.flash(result.word(), t);
                    self.last_id.clear();
                }
            }
            Msg::LinkUp | Msg::LinkDown => {}
        }
    }

    // ------------------------------------------------------------ button

    fn answer(&mut self, ok: bool, t: i64) {
        if !self.can_approve {
            self.ask_close(t, Some("NO KEY")); // the host hears nothing, which it reads as no
            return;
        }
        let Some(m) = mac::answer_mac(&self.set.key, &self.ask.id, ok, &self.ask.digest) else {
            self.ask_close(t, Some("MAC ERROR"));
            return;
        };
        let json = format!("{{\"answer\":{{\"id\":\"{}\",\"ok\":{},\"mac\":\"{}\"}}}}", self.ask.id, ok, m);
        if !self.link_up || !net::send(&json, self.link_epoch) {
            self.ask_close(t, Some("NOT SENT"));
            return;
        }
        self.ask.phase = Phase::Sent;
        self.ask.answered_ok = ok;
        log::info!(target: TAG, "ask {} answered {}", self.ask.id, if ok { "yes" } else { "no" });
    }

    fn on_gesture(&mut self, g: Gesture, t: i64) {
        // A long press is a stop: it goes out whatever the ask is doing, open or answered.
        if self.ask.phase == Phase::Open && g != Gesture::Long {
            match g {
                Gesture::Hold => self.answer(true, t),
                Gesture::Double => self.answer(false, t),
                Gesture::Single => self.hint_until = t + 1500, // a lone click never answers
                _ => {}
            }
            return;
        }
        if g == Gesture::None || !self.link_up {
            return;
        }
        if self.ask.phase == Phase::Sent && g != Gesture::Long {
            return;
        }
        net::send(&format!("{{\"press\":\"{}\"}}", g.name()), self.link_epoch);
        self.echo = g.name();
        self.echo_until = t + 800;
    }

    // ------------------------------------------------------------ drawing

    fn draw_eyes(&mut self, fb: &mut Fb, t: i64) {
        if t >= self.next_blink {
            self.blink_at = t;
            self.next_blink = t + 2500 + (random() % 3000) as i64;
        }
        if t >= self.next_look {
            self.look_target = (random() % 3) as i32 * 7 - 7;
            self.next_look = t + 1500 + (random() % 3500) as i64;
        }
        if self.look < self.look_target {
            self.look += 1;
        } else if self.look > self.look_target {
            self.look -= 1;
        }
        const W: i32 = 26;
        const FULL: i32 = 22;
        const Y_MID: i32 = 18;
        let mut h = FULL;
        let b = t - self.blink_at;
        if b < 160 {
            // close then open again over 160 ms
            let k = if b < 80 { 80 - b } else { b - 80 } as i32;
            h = 2 + (FULL - 2) * k / 80;
        }
        for side in [-1, 1] {
            let cx = 64 + side * 24 + self.look;
            fb.round_fill(cx - W / 2, Y_MID - h / 2, W, h, if h > 10 { 6 } else { 1 });
        }
    }

    fn draw_ask(&self, fb: &mut Fb, t: i64) {
        let left_ms = (self.ask.deadline - t).max(0);
        let secs = format!("{}s", (left_ms + 999) / 1000);
        fb.text(0, 0, if self.ask.phase == Phase::Open { "ALLOW?" } else { "SENT" }, 1);
        fb.text_right(0, &secs, 1);
        fb.text_center(10, &self.ask.code, 3);

        let mut lines = [Line::default(); 2];
        let mut n = gfx::wrap(&self.ask.line, 21, &mut lines);
        if n == 1 && !self.ask.why.is_empty() {
            n += gfx::wrap(&self.ask.why, 21, &mut lines[1..]);
        }
        for (i, l) in lines[..n].iter().enumerate() {
            fb.text_center(34 + i as i32 * 9, l.as_str(), 1);
        }

        if self.ask.phase == Phase::Sent {
            fb.text_center(53, if self.ask.answered_ok { "allowed, waiting" } else { "declined, waiting" }, 1);
        } else if !self.can_approve {
            fb.text_center(53, "no key: can't allow", 1);
        } else {
            let held = self.gestures.press_ms(t);
            if held > 0 {
                // filling bar while the hold builds up to approval
                let w = if held >= HOLD_MS { 124 } else { (124 * held / HOLD_MS) as i32 };
                fb.frame(0, 52, 128, 7);
                fb.fill(2, 54, w, 3, true);
            } else {
                fb.text_center(52, if t < self.hint_until { "hold it to allow" } else { "hold:yes  2x:no" }, 1);
            }
        }
        let total = self.ask.deadline - self.ask.opened;
        let bar = if total > 0 { (128 * left_ms / total) as i32 } else { 0 };
        fb.fill(0, 61, bar, 3, true);
    }

    fn draw_state(&mut self, fb: &mut Fb, t: i64) {
        if self.state == State::Idle {
            self.draw_eyes(fb, t);
            let d = if self.detail.is_empty() { "idle" } else { self.detail.as_str() };
            draw_lines(fb, d, 44, 2, 10);
        } else {
            fb.text_center(4, self.state.word(), 2);
            if matches!(self.state, State::Listening | State::Thinking | State::Acting) {
                // a small block sweeping under the word shows it is alive
                let x = ((t / 20) % 140) as i32 - 12;
                fb.fill(x, 21, 12, 2, true);
            }
            draw_lines(fb, &self.detail, 27, 4, 9);
        }
        if t < self.echo_until {
            let w = gfx::text_width(self.echo, 1);
            fb.fill(128 - w - 4, 54, w + 4, 10, false);
            fb.text_right(56, self.echo, 1);
        }
    }

    fn render(&mut self, fb: &mut Fb, t: i64) {
        fb.clear();
        if !self.net_ready {
            fb.text_center(6, "SETUP", 2);
            draw_lines(fb, self.set.net_problem().unwrap_or(NO_SETTINGS), 28, 4, 9);
        } else if self.ask.phase != Phase::None {
            self.draw_ask(fb, t);
        } else if t < self.flash_until {
            fb.text_center(25, self.flash, 2);
        } else if !self.link_up {
            fb.text_center(8, "OFFLINE", 2);
            let why = if !net::wifi_up() {
                "joining Wi-Fi"
            } else if net::pin_failed() {
                "host cert mismatch"
            } else {
                "host not answering"
            };
            fb.text_center(32, why, 1);
            let dots = ["   ", ".  ", ".. ", "..."][((t / 400) % 4) as usize];
            fb.text_center(44, dots, 1);
        } else if t < self.say_until {
            draw_lines(fb, &self.say, 2, 6, 10);
        } else {
            self.draw_state(fb, t);
        }
    }

    fn led_update(&mut self, t: i64) {
        let on = self.ask.phase == Phase::Sent || (self.ask.phase == Phase::Open && (t / 125) % 2 == 0);
        if let Some(led) = self.led.as_mut() {
            let _ = if on { led.set_low() } else { led.set_high() }; // active low
        }
    }

    fn run(mut self, inbox: Receiver<Envelope>, front: Arc<Mutex<Fb>>, kick: SyncSender<()>) {
        // SAFETY: subscribes this thread to the task watchdog (5 s, set in sdkconfig).
        unsafe { sys::esp_task_wdt_add(core::ptr::null_mut()) };
        let mut draw = Fb::default();
        let mut ticks: u32 = 0;
        let mut slow_logged = 0;
        let mut next = now_us();
        loop {
            next += TICK_MS * 1000;
            let wait = next - now_us();
            if wait > 0 {
                std::thread::sleep(Duration::from_micros(wait as u64));
            } else if wait < -100_000 {
                next = now_us(); // fell far behind (a long stall): don't race to catch up
            }
            // SAFETY: this thread is subscribed above.
            unsafe { sys::esp_task_wdt_reset() };
            let t0 = now_us();
            let t = t0 / 1000;

            for _ in 0..4 {
                match inbox.try_recv() {
                    Ok(e) => self.apply(e, t),
                    Err(_) => break,
                }
            }

            let pressed = self.button.is_low(); // active low
            let g = self.gestures.poll(pressed, t, self.ask.phase == Phase::Open);
            if self.ask.phase == Phase::Open && t >= self.ask.deadline {
                log::info!(target: TAG, "ask {} timed out, nothing sent", self.ask.id);
                self.ask_close(t, Some("TIMED OUT")); // silence is a no; the host doesn't need a word from us
            } else if self.ask.phase == Phase::Sent && t >= self.ask.deadline + SENT_GRACE_MS {
                self.ask_close(t, None);
            } else if g != Gesture::None {
                self.on_gesture(g, t);
            }
            self.led_update(t);

            ticks = ticks.wrapping_add(1);
            if ticks % RENDER_EVERY == 0 {
                self.render(&mut draw, t);
                front.lock().unwrap().px.copy_from_slice(&draw.px);
                let _ = kick.try_send(());
            }
            let took = now_us() - t0;
            if took > SLOW_TICK_US && t - slow_logged > 5000 {
                log::warn!(target: TAG, "UI tick took {took} us");
                slow_logged = t;
            }
        }
    }
}

fn draw_lines(fb: &mut Fb, text: &str, y: i32, max_lines: usize, step: i32) {
    let mut lines = [Line::default(); 6];
    let n = gfx::wrap(text, 21, &mut lines[..max_lines.min(6)]);
    for (i, l) in lines[..n].iter().enumerate() {
        fb.text_center(y + i as i32 * step, l.as_str(), 1);
    }
}

fn display(set: &'static Settings, i2c: I2C0<'static>, front: Arc<Mutex<Fb>>, kick: Receiver<()>) {
    // SAFETY: subscribes this thread to the task watchdog.
    unsafe { sys::esp_task_wdt_add(core::ptr::null_mut()) };
    // SAFETY: the pins come from checked settings and nothing else drives them.
    let (sda, scl) = unsafe { (AnyIOPin::steal(set.sda), AnyIOPin::steal(set.scl)) };
    let cfg = I2cConfig::new()
        .baudrate(Hertz(I2C_HZ))
        .sda_enable_pullup(true) // most OLED boards carry their own 4.7k too
        .scl_enable_pullup(true);
    let mut panel = match I2cDriver::new(i2c, sda, scl, &cfg) {
        Ok(d) => Sh1106::new(d, set.oled_addr, set.flip),
        Err(e) => {
            log::error!(target: TAG, "I2C setup failed ({e}): no screen");
            unsafe { sys::esp_task_wdt_delete(core::ptr::null_mut()) };
            return;
        }
    };
    let mut local = Fb::default();
    let mut next_try = 0;
    loop {
        let _ = kick.recv_timeout(Duration::from_millis(500));
        // SAFETY: this thread is subscribed above.
        unsafe { sys::esp_task_wdt_reset() };
        if !panel.ready() {
            let t = now_ms();
            if t < next_try {
                continue;
            }
            next_try = t + PANEL_RETRY_MS;
            if let Err(e) = panel.init() {
                log::warn!(target: TAG, "no panel ({e}), retrying");
                continue;
            }
        }
        local.px.copy_from_slice(&front.lock().unwrap().px);
        if panel.flush(&local.px).is_err() {
            log::warn!(target: TAG, "panel write failed, will re-init");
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

pub fn start(set: &'static Settings, can_approve: bool, net_ready: bool, i2c: I2C0<'static>) {
    let (tx, inbox) = mpsc::sync_channel::<Envelope>(12);
    let _ = INBOX.set(tx);

    // SAFETY: the button pin comes from checked settings and nothing else drives it.
    let button = match PinDriver::input(unsafe { AnyIOPin::steal(set.button) }, Pull::Up) {
        Ok(b) => b,
        Err(e) => {
            log::error!(target: TAG, "button pin {} unusable ({e})", set.button);
            return;
        }
    };
    let led = if set.led == PIN_NONE {
        None
    } else {
        // SAFETY: as above; the settings keep the LED off every other pin.
        PinDriver::output(unsafe { AnyIOPin::steal(set.led) }).ok().map(|mut l| {
            let _ = l.set_high(); // active low: off
            l
        })
    };

    let ui = Ui {
        set,
        can_approve,
        net_ready,
        button,
        gestures: Gestures::default(),
        led,
        link_up: false,
        link_epoch: 0,
        state: State::Idle,
        detail: String::new(),
        say: String::new(),
        say_until: 0,
        ask: Ask::none(),
        last_id: String::new(),
        flash: "",
        flash_until: 0,
        hint_until: 0,
        echo: "",
        echo_until: 0,
        next_blink: 0,
        blink_at: -1000,
        next_look: 0,
        look: 0,
        look_target: 0,
    };
    let front = Arc::new(Mutex::new(Fb::default()));
    let (kick_tx, kick_rx) = mpsc::sync_channel::<()>(1);
    let f2 = front.clone();
    spawn(c"gate_disp", 4096, 3, move || display(set, i2c, f2, kick_rx));
    spawn(c"gate_ui", 6144, 6, move || ui.run(inbox, front, kick_tx));
}
