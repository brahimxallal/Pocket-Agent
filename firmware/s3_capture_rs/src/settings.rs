//! Everything that changes between setups lives in flash (NVS namespace "pv2"), never in code.
//! The keys are the C firmware's, so tools/make_settings.py from s3_capture works as is.
//! Kconfig (components/pocket_capture/Kconfig) only gives the first-boot defaults.

use esp_idf_svc::handle::RawHandle;
use esp_idf_svc::nvs::{EspDefaultNvsPartition, EspNvs, NvsDefault};
use esp_idf_svc::sys;
use serde_json::Value;

const TAG: &str = "pv2";
const NS: &str = "pv2";

/// The NVS partition, kept for /v2/config writes (it can only be taken once).
static PART: std::sync::OnceLock<EspDefaultNvsPartition> = std::sync::OnceLock::new();

pub const DEFAULT_PROFILE: u8 = sys::CONFIG_PV3_DEFAULT_PROFILE as u8;
pub const DEFAULT_WIDTH: u16 = sys::CONFIG_PV2_DEFAULT_WIDTH as u16;
pub const DEFAULT_HEIGHT: u16 = sys::CONFIG_PV2_DEFAULT_HEIGHT as u16;
pub const DEFAULT_FPS: u8 = sys::CONFIG_PV2_DEFAULT_FPS as u8;
pub const DEFAULT_STREAM_MAX_FPS: u8 = sys::CONFIG_PV2_DEFAULT_STREAM_MAX_FPS as u8;
pub const DEFAULT_UART_TX: u8 = sys::CONFIG_PV2_UART_TX as u8;
pub const DEFAULT_UART_RX: u8 = sys::CONFIG_PV2_UART_RX as u8;
pub const DEFAULT_UART_BAUD: u32 = sys::CONFIG_PV2_UART_BAUD;
pub const DEFAULT_HOLD_MS: u16 = sys::CONFIG_PV2_HOLD_TIMEOUT_MS as u16;

/// How the dongle is driven. "vga" is the V2/V3 path: any UVC device, the mode in
/// width/height/fps. "720p" and "1080p" use the MS2109 "D7" RAM hook and the 700-byte endpoint.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Profile {
    Vga = 0,
    P720 = 1,
    P1080 = 2,
}

impl Profile {
    pub fn name(self) -> &'static str {
        match self {
            Profile::P720 => "720p",
            Profile::P1080 => "1080p",
            Profile::Vga => "vga",
        }
    }

    fn from_u8(v: u8) -> Option<Self> {
        match v {
            0 => Some(Profile::Vga),
            1 => Some(Profile::P720),
            2 => Some(Profile::P1080),
            _ => None,
        }
    }

    fn parse(name: &str) -> Option<Self> {
        [Profile::Vga, Profile::P720, Profile::P1080].into_iter().find(|p| p.name() == name)
    }
}

#[derive(Clone)]
pub struct Settings {
    pub ssid: String,
    pub pass: String,
    pub hostname: String,
    pub token: String,             // bearer token the host must send
    pub cert_pem: Option<Vec<u8>>, // TLS identity, provisioned once (with the closing NUL)
    pub key_pem: Option<Vec<u8>>,
    pub profile: Profile,
    pub d7_usb_fps: u8, // D7 profiles: USB frame interval (5, 10, 15, 20); 0 = the profile's default
    pub d7_raster: u8,  // D7 profiles: the dongle's raster timing (2, 5, 10, 15, 20); 0 = default
    pub width: u16,     // MJPEG mode asked from the dongle (vga profile, or a non-D7 dongle)
    pub height: u16,
    pub fps: u8,            // USB frame interval asked from the dongle
    pub stream_max_fps: u8, // cap on frames pushed per second
    pub skip_unchanged: bool,
    pub uart_tx: u8,
    pub uart_rx: u8,
    pub uart_baud: u32,
    pub hold_timeout_ms: u16, // release held keys after this long without word from the host
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            ssid: String::new(),
            pass: String::new(),
            hostname: "pocket-capture".into(),
            token: String::new(),
            cert_pem: None,
            key_pem: None,
            profile: Profile::from_u8(DEFAULT_PROFILE).unwrap_or(Profile::P720),
            d7_usb_fps: 0,
            d7_raster: 0,
            width: DEFAULT_WIDTH,
            height: DEFAULT_HEIGHT,
            fps: DEFAULT_FPS,
            stream_max_fps: DEFAULT_STREAM_MAX_FPS,
            skip_unchanged: true,
            uart_tx: DEFAULT_UART_TX,
            uart_rx: DEFAULT_UART_RX,
            uart_baud: DEFAULT_UART_BAUD,
            hold_timeout_ms: DEFAULT_HOLD_MS,
        }
    }
}

// The rates the D7 hook knows (V1's d7_request_mode). 0 means "the profile's default".
fn d7_usb_ok(v: i64) -> bool {
    matches!(v, 0 | 5 | 10 | 15 | 20)
}

fn d7_raster_ok(v: i64) -> bool {
    matches!(v, 0 | 2 | 5 | 10 | 15 | 20)
}

/// Free GPIOs on an N16R8 module. Left out: 0/3/45/46 (strapping: a Pro Micro TX idling high on
/// 45 would set the flash voltage to 1.8 V), 19/20 (USB to the dongle), 22-25 (don't exist),
/// 26-37 (flash and octal PSRAM), 43/44 (the console UART).
fn pin_ok(p: u8) -> bool {
    const OK: [u8; 25] = [1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 21, 38, 39, 40, 41, 42, 47, 48];
    OK.contains(&p)
}

/// Read a string key as raw bytes, NUL included; None if absent, empty or over `max` bytes.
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

/// A string key cut like the C buffers: a value longer than `cap - 1` characters reads as empty.
fn get_str(nvs: &EspNvs<NvsDefault>, key: &str, cap: usize) -> String {
    let Some(mut b) = get_raw_str(nvs, key, cap) else { return String::new() };
    if let Some(p) = b.iter().position(|&c| c == 0) {
        b.truncate(p);
    }
    String::from_utf8(b).unwrap_or_default()
}

/// A PEM kept whole with its closing NUL, the way the TLS server wants it.
fn get_pem(nvs: &EspNvs<NvsDefault>, key: &str) -> Option<Vec<u8>> {
    let b = get_raw_str(nvs, key, usize::MAX)?;
    (b.last() == Some(&0)).then_some(b)
}

impl Settings {
    fn clamp(&mut self) {
        if !d7_usb_ok(self.d7_usb_fps as i64) {
            self.d7_usb_fps = 0;
        }
        if !d7_raster_ok(self.d7_raster as i64) {
            self.d7_raster = 0;
        }
        if !(160..=1920).contains(&self.width) {
            self.width = DEFAULT_WIDTH;
        }
        if !(120..=1080).contains(&self.height) {
            self.height = DEFAULT_HEIGHT;
        }
        if !(1..=60).contains(&self.fps) {
            self.fps = DEFAULT_FPS;
        }
        if !(1..=60).contains(&self.stream_max_fps) {
            self.stream_max_fps = DEFAULT_STREAM_MAX_FPS;
        }
        if !(9600..=2_000_000).contains(&self.uart_baud) {
            self.uart_baud = DEFAULT_UART_BAUD;
        }
        if !(300..=2000).contains(&self.hold_timeout_ms) {
            self.hold_timeout_ms = DEFAULT_HOLD_MS;
        }
        if !pin_ok(self.uart_tx) || !pin_ok(self.uart_rx) || self.uart_tx == self.uart_rx {
            self.uart_tx = DEFAULT_UART_TX;
            self.uart_rx = DEFAULT_UART_RX;
        }
    }

    /// Load, then clamp every number to its allowed range: a bad value in flash never crashes
    /// the board.
    pub fn load(part: Option<EspDefaultNvsPartition>) -> Self {
        let mut s = Settings::default();
        if let Some(p) = &part {
            let _ = PART.set(p.clone());
        }
        let Some(nvs) = part.and_then(|p| EspNvs::new(p, NS, false).ok()) else { return s };
        s.ssid = get_str(&nvs, "ssid", 33);
        s.pass = get_str(&nvs, "pass", 65);
        s.token = get_str(&nvs, "token", 65);
        let host = get_str(&nvs, "hostname", 33);
        if !host.is_empty() {
            s.hostname = host;
        }
        s.cert_pem = get_pem(&nvs, "cert");
        s.key_pem = get_pem(&nvs, "key");
        if let Ok(Some(p)) = nvs.get_u8("profile") {
            // An unknown number falls back to the first-boot profile, as in the C firmware.
            s.profile = Profile::from_u8(p).unwrap_or(Settings::default().profile);
        }
        let u8_or = |k: &str, d: u8| nvs.get_u8(k).ok().flatten().unwrap_or(d);
        let u16_or = |k: &str, d: u16| nvs.get_u16(k).ok().flatten().unwrap_or(d);
        s.d7_usb_fps = u8_or("d7_fps", s.d7_usb_fps);
        s.d7_raster = u8_or("d7_raster", s.d7_raster);
        s.width = u16_or("width", s.width);
        s.height = u16_or("height", s.height);
        s.fps = u8_or("fps", s.fps);
        s.stream_max_fps = u8_or("max_fps", s.stream_max_fps);
        if let Ok(Some(skip)) = nvs.get_u8("skip") {
            s.skip_unchanged = skip != 0;
        }
        s.uart_tx = u8_or("uart_tx", s.uart_tx);
        s.uart_rx = u8_or("uart_rx", s.uart_rx);
        s.uart_baud = nvs.get_u32("baud").ok().flatten().unwrap_or(s.uart_baud);
        s.hold_timeout_ms = u16_or("hold_ms", s.hold_timeout_ms);
        s.clamp();
        s
    }

    pub fn provisioned(&self) -> bool {
        !self.ssid.is_empty() && self.token.len() >= 32 && self.cert_pem.is_some() && self.key_pem.is_some()
    }

    /// The D7 timing a profile runs with, after its defaults are filled in.
    pub fn d7_usb_fps_eff(&self) -> u32 {
        if self.d7_usb_fps != 0 { self.d7_usb_fps as u32 } else { 10 }
    }

    pub fn d7_raster_eff(&self) -> u32 {
        if self.d7_raster != 0 {
            self.d7_raster as u32
        } else if self.profile == Profile::P1080 {
            2
        } else {
            10
        }
    }

    /// The capture side's view, for the C capture path.
    pub fn capture_view(&self) -> sys::pv2_settings_t {
        sys::pv2_settings_t {
            profile: self.profile as sys::pv3_profile_t,
            d7_usb_fps: self.d7_usb_fps,
            d7_raster: self.d7_raster,
            width: self.width,
            height: self.height,
            fps: self.fps,
        }
    }

    pub fn to_json(&self) -> String {
        format!(
            "{{\"hostname\":\"{}\",\"capture_profile\":\"{}\",\"d7_usb_fps\":{},\"d7_raster\":{},\
             \"width\":{},\"height\":{},\"fps\":{},\"stream_max_fps\":{},\
             \"skip_unchanged\":{},\"uart_baud\":{},\"hold_timeout_ms\":{}}}",
            self.hostname,
            self.profile.name(),
            self.d7_usb_fps_eff(),
            self.d7_raster_eff(),
            self.width,
            self.height,
            self.fps,
            self.stream_max_fps,
            self.skip_unchanged,
            self.uart_baud,
            self.hold_timeout_ms
        )
    }

    /// Apply the JSON object's known numeric/bool fields, store them, and say whether the
    /// capture mode changed (Some) or the update was refused (None). Secrets and pins are never
    /// read back or changed over the network.
    pub fn update_json(&mut self, json: &[u8]) -> Option<bool> {
        // The first JSON value counts and anything after it is ignored, as cJSON_Parse did.
        let first = serde_json::Deserializer::from_slice(json).into_iter::<Value>().next();
        let Some(Ok(Value::Object(root))) = first else { return None };
        const KNOWN: [&str; 9] = [
            "width", "height", "fps", "stream_max_fps", "skip_unchanged", "hold_timeout_ms",
            "capture_profile", "d7_usb_fps", "d7_raster",
        ];
        if root.keys().any(|k| !KNOWN.contains(&k.as_str())) {
            return None;
        }
        // Some(Ok(v)): set and in range, None: absent, Some(Err): present but wrong.
        let num = |name: &str, lo: i64, hi: i64| -> Option<Result<i64, ()>> {
            let v = root.get(name)?;
            Some(match v.as_f64() {
                Some(f) if f == f.trunc() && f >= lo as f64 && f <= hi as f64 => Ok(f as i64),
                _ => Err(()),
            })
        };
        let mut n = self.clone();
        let mut bad = false;
        macro_rules! field {
            ($name:literal, $lo:expr, $hi:expr, $set:expr) => {
                match num($name, $lo, $hi) {
                    Some(Ok(v)) => $set(&mut n, v),
                    Some(Err(())) => bad = true,
                    None => {}
                }
            };
        }
        field!("width", 160, 1920, |n: &mut Settings, v| n.width = v as u16);
        field!("height", 120, 1080, |n: &mut Settings, v| n.height = v as u16);
        field!("fps", 1, 60, |n: &mut Settings, v| n.fps = v as u8);
        field!("stream_max_fps", 1, 60, |n: &mut Settings, v| n.stream_max_fps = v as u8);
        field!("hold_timeout_ms", 300, 2000, |n: &mut Settings, v| n.hold_timeout_ms = v as u16); // above the host keep-alive
        match num("d7_usb_fps", 0, 20) {
            Some(Ok(v)) if d7_usb_ok(v) => n.d7_usb_fps = v as u8,
            None => {}
            _ => bad = true,
        }
        match num("d7_raster", 0, 20) {
            Some(Ok(v)) if d7_raster_ok(v) => n.d7_raster = v as u8,
            None => {}
            _ => bad = true,
        }
        if let Some(p) = root.get("capture_profile") {
            match p.as_str().and_then(Profile::parse) {
                Some(p) => n.profile = p,
                None => bad = true,
            }
        }
        match root.get("skip_unchanged") {
            Some(Value::Bool(b)) => n.skip_unchanged = *b,
            Some(_) => bad = true,
            None => {}
        }
        if bad {
            return None;
        }
        let capture_changed = n.width != self.width
            || n.height != self.height
            || n.fps != self.fps
            || n.profile != self.profile
            || n.d7_usb_fps != self.d7_usb_fps
            || n.d7_raster != self.d7_raster;
        let changed = capture_changed
            || n.stream_max_fps != self.stream_max_fps
            || n.skip_unchanged != self.skip_unchanged
            || n.hold_timeout_ms != self.hold_timeout_ms;
        if !changed {
            return Some(false); // don't wear the flash for nothing
        }
        let nvs = EspNvs::new(PART.get()?.clone(), NS, true).ok()?;
        let h = nvs.handle();
        let ok = (|| -> Result<(), sys::EspError> {
            let k = |s: &core::ffi::CStr| s.as_ptr();
            // SAFETY: an open read-write handle and NUL-terminated keys.
            unsafe {
                sys::esp!(sys::nvs_set_u16(h, k(c"width"), n.width))?;
                sys::esp!(sys::nvs_set_u16(h, k(c"height"), n.height))?;
                sys::esp!(sys::nvs_set_u8(h, k(c"fps"), n.fps))?;
                sys::esp!(sys::nvs_set_u8(h, k(c"max_fps"), n.stream_max_fps))?;
                sys::esp!(sys::nvs_set_u8(h, k(c"skip"), n.skip_unchanged as u8))?;
                sys::esp!(sys::nvs_set_u16(h, k(c"hold_ms"), n.hold_timeout_ms))?;
                sys::esp!(sys::nvs_set_u8(h, k(c"profile"), n.profile as u8))?;
                sys::esp!(sys::nvs_set_u8(h, k(c"d7_fps"), n.d7_usb_fps))?;
                sys::esp!(sys::nvs_set_u8(h, k(c"d7_raster"), n.d7_raster))?;
                sys::esp!(sys::nvs_commit(h))
            }
        })();
        if let Err(e) = ok {
            log::warn!(target: TAG, "settings not stored: {e}");
            return None;
        }
        *self = n;
        Some(capture_changed)
    }
}
