//! The hands: HID steps to the Pro Micro over UART, one acknowledgement per report.
//! One mutex owns the UART; a stop never waits more than one step for it.

use core::sync::atomic::{AtomicBool, AtomicU16, AtomicU32, Ordering};
use core::time::Duration;
use std::sync::{Mutex, OnceLock};

use esp_idf_svc::hal::delay::TickType;
use esp_idf_svc::hal::gpio::AnyIOPin;
use esp_idf_svc::hal::uart::{config::Config, UartDriver, UART1};
use esp_idf_svc::hal::units::Hertz;
use esp_idf_svc::sys;

use crate::settings::{Settings, DEFAULT_UART_RX, DEFAULT_UART_TX};
use crate::wire::{self, Step, PM_SIZE};

const TAG: &str = "pv2-promicro";
const ACK_MS: i64 = 60;
const SLICE_MS: u32 = 10; // a stop is noticed within this long during a pause
const REOPEN_AFTER: u32 = 3; // failed exchanges in a row before the link is opened again

struct Link {
    uart: UartDriver<'static>,
    session: u32,
    seq: u32,
    opened: bool,
    held: bool,
    failures: u32,
}

struct Shared {
    link: Mutex<Link>,
    absolute: AtomicBool,
    stop_gen: AtomicU32, // bumped by every stop; a batch ends when it changes
    last_alive_us: Mutex<i64>, // the S3 has no 64-bit atomics
    hold_ms: AtomicU16, // can change at run time through /v2/config
}

static PM: OnceLock<Shared> = OnceLock::new();

fn now_us() -> i64 {
    // SAFETY: plain read of the system timer.
    unsafe { sys::esp_timer_get_time() }
}

fn ticks(ms: u64) -> u32 {
    TickType::from(Duration::from_millis(ms)).ticks()
}

impl Link {
    fn note(&mut self, ok: bool) {
        self.failures = if ok { 0 } else { self.failures + 1 };
        if self.failures >= REOPEN_AFTER && self.opened {
            self.opened = false; // the Pro Micro may have reset with the target PC
            log::warn!(target: TAG, "Pro Micro stopped answering; opening the link again");
        }
    }

    /// One packet out, its ACK back. Some((status, payload)) on a valid ACK.
    fn exchange(&mut self, op: u8, data: &[u8; 12]) -> Option<(u8, [u8; 12])> {
        self.seq = self.seq.wrapping_add(1);
        let s = self.seq;
        let out = wire::pm_encode(op, self.session, s, data);
        let mut inb = [0u8; PM_SIZE];
        for _attempt in 0..2 {
            // one identical resend: the Pro Micro dedupes by seq
            let _ = self.uart.clear_rx();
            if self.uart.write(&out).ok() != Some(PM_SIZE) {
                continue;
            }
            let until = now_us() + ACK_MS * 1000;
            let mut got = 0usize;
            while now_us() < until {
                let r = self.uart.read(&mut inb[got..], ticks(5)).unwrap_or(0);
                if r == 0 {
                    continue;
                }
                got += r;
                // Resync: drop bytes until the buffer starts with the 0xAA 0x55 preamble.
                let mut start = 0;
                while start < got && !(inb[start] == 0xaa && (start + 1 == got || inb[start + 1] == 0x55)) {
                    start += 1;
                }
                if start > 0 {
                    inb.copy_within(start..got, 0);
                    got -= start;
                }
                if got == PM_SIZE {
                    if let Some(ack) = wire::pm_ack(&inb, op, self.session, s) {
                        self.note(true);
                        return Some(ack);
                    }
                    inb.copy_within(1..got, 0);
                    got -= 1;
                }
            }
        }
        self.note(false);
        None
    }

    fn release(&mut self) -> bool {
        let ok = self.opened && matches!(self.exchange(wire::PM_RELEASE, &[0; 12]), Some((0, _)));
        if ok {
            self.held = false; // only an acknowledged release counts
        }
        ok
    }

    fn open(&mut self, absolute: &AtomicBool) {
        // SAFETY: hardware RNG read.
        self.session = unsafe { sys::esp_random() } | 1;
        self.seq = 0;
        self.failures = 0;
        let reply = self.exchange(wire::PM_OPEN, &[0; 12]);
        self.opened = matches!(reply, Some((0, _)));
        let abs = self.opened && reply.is_some_and(|(_, d)| wire::pm_absolute(&d));
        absolute.store(abs, Ordering::Relaxed);
        if self.opened && self.held {
            self.release(); // a new session must not trust that the old one let go
        }
        log::info!(target: TAG, "Pro Micro {}, absolute pointer {}",
            if self.opened { "ready" } else { "not answering" }, if abs { "yes" } else { "no" });
    }
}

fn watchdog(pm: &'static Shared) {
    // SAFETY: subscribes this thread to the task watchdog.
    unsafe { sys::esp_task_wdt_add(core::ptr::null_mut()) };
    loop {
        std::thread::sleep(Duration::from_millis(50));
        // SAFETY: this thread is subscribed above.
        unsafe { sys::esp_task_wdt_reset() };
        // A batch is running: it is active input.
        let Ok(mut l) = pm.link.try_lock() else { continue };
        if !l.opened {
            l.open(&pm.absolute);
        } else if l.held
            && now_us() - *pm.last_alive_us.lock().unwrap() > pm.hold_ms.load(Ordering::Relaxed) as i64 * 1000
        {
            // The host went quiet while something is pressed: let go before the OS starts auto-repeat.
            if l.release() {
                log::warn!(target: TAG, "host went quiet; released what was held");
            }
        }
    }
}

pub fn start(s: &Settings, uart1: UART1<'static>) {
    let cfg = Config::new().baudrate(Hertz(s.uart_baud)).rx_fifo_size(512).tx_fifo_size(0).queue_size(0);
    // SAFETY: the pins come from checked settings and nothing else drives them.
    let pins = |tx: u8, rx: u8| unsafe { (AnyIOPin::steal(tx), AnyIOPin::steal(rx)) };
    let (tx, rx) = pins(s.uart_tx, s.uart_rx);
    let uart = match UartDriver::new(uart1, tx, rx, Option::<AnyIOPin>::None, Option::<AnyIOPin>::None, &cfg) {
        Ok(u) => u,
        Err(e) => {
            log::error!(target: TAG, "UART pins {}/{} refused ({e}); using the defaults", s.uart_tx, s.uart_rx);
            // SAFETY: the failed driver released UART1; this is the only other user.
            let uart1 = unsafe { UART1::steal() };
            let (tx, rx) = pins(DEFAULT_UART_TX, DEFAULT_UART_RX);
            match UartDriver::new(uart1, tx, rx, Option::<AnyIOPin>::None, Option::<AnyIOPin>::None, &cfg) {
                Ok(u) => u,
                Err(e) => {
                    log::error!(target: TAG, "UART unusable ({e}): no input relay");
                    return;
                }
            }
        }
    };
    let pm = PM.get_or_init(|| Shared {
        link: Mutex::new(Link { uart, session: 0, seq: 0, opened: false, held: false, failures: 0 }),
        absolute: AtomicBool::new(false),
        stop_gen: AtomicU32::new(0),
        last_alive_us: Mutex::new(0),
        hold_ms: AtomicU16::new(s.hold_timeout_ms),
    });
    pm.link.lock().unwrap().open(&pm.absolute);
    crate::spawn(c"pm-watchdog", 4096, 6, move || watchdog(pm));
}

pub fn absolute() -> bool {
    PM.get().is_some_and(|p| p.absolute.load(Ordering::Relaxed))
}

/// The host still means what it holds: postpones the hold watchdog.
pub fn alive() {
    if let Some(p) = PM.get() {
        *p.last_alive_us.lock().unwrap() = now_us();
    }
}

pub fn set_hold_timeout(ms: u16) {
    if let Some(p) = PM.get() {
        p.hold_ms.store(ms, Ordering::Relaxed);
    }
}

pub fn stop_gen() -> u32 {
    PM.get().map_or(0, |p| p.stop_gen.load(Ordering::SeqCst))
}

/// Send steps in order. Stops at the first step without an ACK, at a stop request, or when
/// `still_wanted` says the host is gone; then releases everything. Returns how many were
/// acknowledged and why it stopped ("" when all went). `gen` is `stop_gen()` read when the batch
/// was accepted, so a stop that lands between accepting the batch and running it still cancels it.
pub fn run(steps: &[Step], gen: u32, mut still_wanted: impl FnMut() -> bool) -> (usize, &'static str) {
    let Some(pm) = PM.get() else { return (0, "promicro_not_ready") };
    let mut why = "";
    let mut done = 0;
    let mut l = pm.link.lock().unwrap();
    while done < steps.len() {
        let s = &steps[done];
        if pm.stop_gen.load(Ordering::SeqCst) != gen {
            why = "stopped";
            break;
        }
        if !still_wanted() {
            why = "host_gone";
            break;
        }
        if !l.opened {
            why = "promicro_not_ready";
            break;
        }
        if s.op == wire::OP_ABSOLUTE && !pm.absolute.load(Ordering::Relaxed) {
            why = "absolute_unsupported";
            break;
        }
        // Assume the report landed until an ACK says exactly what is pressed: an ACK lost on
        // the way back must never leave a pressed key unknown to the watchdog.
        if s.op == wire::OP_REPORT {
            l.held = l.held || wire::report_held(&s.data);
        }
        if !matches!(l.exchange(s.op, &s.data), Some((0, _))) {
            why = "no_ack";
            break;
        }
        if s.op == wire::OP_REPORT {
            l.held = wire::report_held(&s.data); // absolute moves don't change what is pressed
        }
        alive();
        let mut left = s.delay_ms as u32;
        while left > 0 && pm.stop_gen.load(Ordering::SeqCst) == gen {
            let slice = left.min(SLICE_MS);
            std::thread::sleep(Duration::from_millis(slice as u64));
            left -= slice;
        }
        done += 1;
    }
    if done < steps.len() && l.held {
        l.release(); // a cut batch leaves nothing pressed
    }
    (done, why)
}

/// Cut any running batch and let go of every key and button. True once the Pro Micro
/// acknowledged.
pub fn stop() -> bool {
    let Some(pm) = PM.get() else { return false };
    pm.stop_gen.fetch_add(1, Ordering::SeqCst); // the running batch ends at its next slice
    let mut l = pm.link.lock().unwrap();
    l.release()
}
