//! Everything that changes between setups lives in flash (NVS namespace "pocket"), never in
//! code. The keys are the C firmware's, so tools/make_settings.py from node_gate works as is.

use esp_idf_svc::handle::RawHandle;
use esp_idf_svc::nvs::{EspDefaultNvsPartition, EspNvs, NvsDefault};
use esp_idf_svc::sys;

use crate::mac::KEY_LEN;

const TAG: &str = "gate-set";

pub const PIN_NONE: u8 = 0xFF;

// First-boot defaults (the C firmware's Kconfig defaults). The values in flash win.
pub const DEFAULT_SDA: u8 = 8; // the first prototype; newer boards use 6
pub const DEFAULT_SCL: u8 = 9; // newer boards use 7
pub const DEFAULT_BUTTON: u8 = 3;
pub const DEFAULT_LED: u8 = PIN_NONE; // the SuperMini's LED is GPIO8, the prototype's SDA
pub const DEFAULT_OLED_ADDR: u8 = 0x3C;
pub const I2C_HZ: u32 = 400_000;
/// Shortest WebSocket token the host accepts.
pub const MIN_TOKEN: usize = 32;

/// The pinned host certificate: one PEM certificate, nothing else (no key, no chain).
const HOST_CERT_MAX: usize = 4000; // an NVS string's limit; a P-256 certificate is about 700 bytes
const PEM_BEGIN: &[u8] = b"-----BEGIN CERTIFICATE-----";
const PEM_END: &[u8] = b"-----END CERTIFICATE-----";

pub struct Settings {
    pub ssid: String,
    pub pass: String,
    pub url: String,                // wss://host:port/ (ws:// only with allow_plain)
    pub host_cert: Option<Vec<u8>>, // PEM with its closing NUL: the only certificate wss trusts
    pub allow_plain: bool,          // let ws:// through (off by default: the link carries approvals)
    pub token: String,              // bearer token the host checks
    pub hostname: String,
    pub key: [u8; KEY_LEN], // approval key, signs every answer
    pub key_ok: bool,       // false: the node shows asks but can approve nothing
    pub sda: u8,
    pub scl: u8,
    pub button: u8,
    pub led: u8, // PIN_NONE for none
    pub oled_addr: u8,
    pub flip: bool, // rotate the picture 180 degrees
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            ssid: String::new(),
            pass: String::new(),
            url: String::new(),
            host_cert: None,
            allow_plain: false,
            token: String::new(),
            hostname: "pocket-gate".into(),
            key: [0; KEY_LEN],
            key_ok: false,
            sda: DEFAULT_SDA,
            scl: DEFAULT_SCL,
            button: DEFAULT_BUTTON,
            led: DEFAULT_LED,
            oled_addr: DEFAULT_OLED_ADDR,
            flip: false,
        }
    }
}

fn find(hay: &[u8], needle: &[u8], from: usize) -> Option<usize> {
    hay.get(from..)?.windows(needle.len()).position(|w| w == needle).map(|p| p + from)
}

/// Read a string key as raw bytes (NUL included), at most `max` bytes with the NUL.
fn get_raw_str(nvs: &EspNvs<NvsDefault>, key: &str, max: usize) -> Option<Vec<u8>> {
    let ckey = std::ffi::CString::new(key).ok()?;
    let mut len: usize = 0;
    // SAFETY: a valid open handle and a NUL-terminated key; a null buffer asks for the length.
    let e = unsafe { sys::nvs_get_str(nvs.handle(), ckey.as_ptr(), core::ptr::null_mut(), &mut len) };
    if e != sys::ESP_OK || len == 0 || len > max {
        return None;
    }
    let mut buf = vec![0u8; len];
    // SAFETY: buf holds len bytes, which is what the call may write.
    let e = unsafe { sys::nvs_get_str(nvs.handle(), ckey.as_ptr(), buf.as_mut_ptr().cast(), &mut len) };
    if e != sys::ESP_OK {
        return None;
    }
    buf.truncate(len);
    Some(buf)
}

/// A string key cut to `cap - 1` characters like the C buffers did; a longer value reads as
/// empty, since nvs_get_str fails on a buffer that is too small.
fn get_str(nvs: &EspNvs<NvsDefault>, key: &str, cap: usize) -> String {
    match get_raw_str(nvs, key, cap) {
        Some(mut b) => {
            if b.last() == Some(&0) {
                b.pop();
            }
            if let Some(p) = b.iter().position(|&c| c == 0) {
                b.truncate(p);
            }
            String::from_utf8(b).unwrap_or_default()
        }
        None => String::new(),
    }
}

fn load_cert(nvs: &EspNvs<NvsDefault>) -> Option<Vec<u8>> {
    let p = get_raw_str(nvs, "host_cert", HOST_CERT_MAX)?;
    if p.len() < PEM_BEGIN.len() + 1 || p.last() != Some(&0) {
        return None;
    }
    let text = &p[..p.len() - 1];
    if text.contains(&0) {
        return None;
    }
    let begin = find(text, PEM_BEGIN, 0);
    let end = find(text, PEM_END, 0);
    // Exactly one certificate: a second BEGIN would be a chain or a bundle, which a pin isn't.
    match (begin, end) {
        (Some(b), Some(e)) if e >= b && find(text, PEM_BEGIN, b + 1).is_none() => Some(p),
        _ => {
            log::warn!(target: TAG, "host_cert is not one PEM certificate: ignored");
            None
        }
    }
}

fn printable(s: &str) -> bool {
    s.bytes().all(|c| (0x21..=0x7E).contains(&c))
}

/// Pins a SuperMini brings out. 18/19 are the USB pair and 11-17 the flash, so neither is
/// allowed. 2, 8 and 9 are strapping pins: allowed (the prototype runs I2C on 8/9).
fn pin_ok(p: u8) -> bool {
    p <= 10 || p == 20 || p == 21
}

impl Settings {
    fn check_pins(&mut self) {
        if !pin_ok(self.sda)
            || !pin_ok(self.scl)
            || !pin_ok(self.button)
            || self.sda == self.scl
            || self.button == self.sda
            || self.button == self.scl
        {
            log::warn!(target: TAG, "pins {}/{}/{} not usable, back to {}/{}/{}",
                self.sda, self.scl, self.button, DEFAULT_SDA, DEFAULT_SCL, DEFAULT_BUTTON);
            self.sda = DEFAULT_SDA;
            self.scl = DEFAULT_SCL;
            self.button = DEFAULT_BUTTON;
        }
        if self.led != PIN_NONE
            && (!pin_ok(self.led) || self.led == self.sda || self.led == self.scl || self.led == self.button)
        {
            self.led = PIN_NONE; // shares a pin with something that matters more: no LED
        }
        if self.oled_addr != 0x3C && self.oled_addr != 0x3D {
            self.oled_addr = DEFAULT_OLED_ADDR;
        }
    }

    /// Load, then check every value; a bad value in flash falls back to its default and never
    /// crashes.
    pub fn load(part: Option<EspDefaultNvsPartition>) -> Self {
        let mut s = Settings::default();
        let nvs = part.and_then(|p| EspNvs::new(p, "pocket", false).ok());
        let Some(nvs) = nvs else {
            log::warn!(target: TAG, "no settings in flash");
            s.check_pins();
            return s;
        };
        s.ssid = get_str(&nvs, "ssid", 33);
        s.pass = get_str(&nvs, "pass", 65);
        s.url = get_str(&nvs, "url", 128);
        s.token = get_str(&nvs, "token", 97);
        let host = get_str(&nvs, "hostname", 33);
        if !host.is_empty() && printable(&host) {
            s.hostname = host;
        }
        s.host_cert = load_cert(&nvs);
        s.allow_plain = matches!(nvs.get_u8("allow_plain"), Ok(Some(1)));
        let mut key = [0u8; KEY_LEN];
        s.key_ok = matches!(nvs.blob_len("appr_key"), Ok(Some(KEY_LEN)))
            && matches!(nvs.get_blob("appr_key", &mut key), Ok(Some(b)) if b.len() == KEY_LEN);
        if s.key_ok {
            s.key = key;
        }
        let u8_or = |k: &str, d: u8| nvs.get_u8(k).ok().flatten().unwrap_or(d);
        s.sda = u8_or("sda", s.sda);
        s.scl = u8_or("scl", s.scl);
        s.button = u8_or("button", s.button);
        s.led = u8_or("led", s.led);
        s.oled_addr = u8_or("oled_addr", s.oled_addr);
        s.flip = u8_or("flip", 0) != 0;
        s.check_pins();
        if !printable(&s.token) {
            s.token.clear(); // a CR or LF here would let it write extra headers
        }
        log::info!(target: TAG, "sda {} scl {} button {} led {} key {} host cert {}{}",
            s.sda, s.scl, s.button, if s.led == PIN_NONE { "none" } else { "set" },
            if s.key_ok { "loaded" } else { "MISSING" },
            if s.host_cert.is_some() { "pinned" } else { "none" },
            if s.allow_plain { ", plain ws allowed" } else { "" });
        s
    }

    /// Why the node stays offline, in a few words for the screen; None when the link can start.
    pub fn net_problem(&self) -> Option<&'static str> {
        let plain = self.url.starts_with("ws://");
        let tls = self.url.starts_with("wss://");
        if self.ssid.is_empty() || !(plain || tls) || !printable(&self.url) || self.token.is_empty() {
            return Some("No settings in flash. Run tools/make_settings.py (see README).");
        }
        // The host refuses a token under 32 characters, so don't try with one.
        if self.token.len() < MIN_TOKEN {
            return Some("Token under 32 characters. Rerun tools/make_settings.py.");
        }
        // Approvals and the token travel on this link: plain ws:// only when asked for in so many words.
        if plain && !self.allow_plain {
            return Some("ws:// refused. Use wss:// with --host-cert, or set allow_plain.");
        }
        if tls && self.host_cert.is_none() {
            return Some("wss:// needs the host certificate. Run make_settings.py --host-cert.");
        }
        None
    }

    pub fn net_ok(&self) -> bool {
        self.net_problem().is_none()
    }

    pub fn tls(&self) -> bool {
        self.url.starts_with("wss://")
    }
}
