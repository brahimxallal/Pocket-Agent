//! Safe wrappers over the C capture path (components/pocket_capture): Espressif's usb_host_uvc,
//! the D7 hook and the frame slots. Frames are borrowed by reference: a `Frame` points into the
//! slot the C side filled and gives it back when dropped, so no JPEG is copied across the line.

use core::ffi::CStr;

use esp_idf_svc::sys;

pub const STREAM_CLIENTS: usize = sys::CONFIG_PV2_STREAM_CLIENTS as usize;
pub const FRAME_RUNS: u32 = sys::PV2_FRAME_RUNS;

/// Allocate the frame slots in PSRAM. Call once, before `start`.
pub fn init_frames() {
    // SAFETY: called once at boot, before any other capture call.
    unsafe { sys::pv2_frames_init(sys::CONFIG_PV2_FRAME_MAX_KB as usize * 1024, STREAM_CLIENTS as i32 + 1) }
    // + /v2/frame
}

/// Bring up the USB host (with the HD FIFO split when the profile needs it) and the UVC driver.
pub fn start(s: &sys::pv2_settings_t) {
    // SAFETY: the C side copies the settings; called once at boot.
    unsafe { sys::pv2_capture_start(s) }
}

/// New settings from /v2/config: the capture task reopens the stream with them.
pub fn reconfigure(s: &sys::pv2_settings_t) {
    // SAFETY: the C side copies the settings under its own lock.
    unsafe { sys::pv2_capture_reconfigure(s) }
}

/// vga <-> 720p/1080p changes the USB FIFO split, which is set when the USB host starts.
pub fn needs_restart(s: &sys::pv2_settings_t) -> bool {
    // SAFETY: reads the settings and a flag set at boot.
    unsafe { sys::pv2_capture_needs_restart(s) }
}

fn cstr(p: *const core::ffi::c_char) -> &'static str {
    if p.is_null() {
        return "";
    }
    // SAFETY: the capture code only hands out pointers to static string literals.
    unsafe { CStr::from_ptr(p) }.to_str().unwrap_or("?")
}

pub fn state() -> &'static str {
    // SAFETY: returns a pointer to a static string.
    cstr(unsafe { sys::pv2_capture_state() })
}

pub struct Status {
    pub profile: &'static str,
    pub restart_required: bool,
    pub target_w: u32,
    pub target_h: u32,
    pub usb_mps: u32,
    pub d7: bool,
    pub d7_phase: &'static str,
    pub d7_hook: bool,
    pub d7_hook_ran: bool,
    pub d7_out_w: u32,
    pub d7_out_h: u32,
    pub hd_frames: u32,
    pub d7_usb_fps: u32,
    pub d7_raster: u32,
}

pub fn status() -> Status {
    let mut c = sys::pv2_capture_status_t::default();
    // SAFETY: fills the struct; the strings it points to are static.
    unsafe { sys::pv2_capture_status(&mut c) };
    Status {
        profile: cstr(c.profile),
        restart_required: c.restart_required,
        target_w: c.target_w,
        target_h: c.target_h,
        usb_mps: c.usb_mps,
        d7: c.d7,
        d7_phase: cstr(c.d7_phase),
        d7_hook: c.d7_hook,
        d7_hook_ran: c.d7_hook_ran,
        d7_out_w: c.d7_out_w,
        d7_out_h: c.d7_out_h,
        hd_frames: c.hd_frames,
        d7_usb_fps: c.d7_usb_fps,
        d7_raster: c.d7_raster,
    }
}

/// A borrowed frame: the newest JPEG, in its slot. Given back when dropped.
pub struct Frame {
    r: sys::pv2_frame_ref_t,
}

// SAFETY: the slot stays reserved for this borrower until release, whichever task holds it.
unsafe impl Send for Frame {}

impl Frame {
    /// Borrow the newest frame newer than `after_seq`, waiting up to `timeout_ms`.
    pub fn acquire(after_seq: u32, timeout_ms: u32) -> Option<Frame> {
        let mut r = sys::pv2_frame_ref_t { slot: -1, ..Default::default() };
        // SAFETY: fills `r`; on success the slot is ours until pv2_frames_release.
        unsafe { sys::pv2_frames_acquire(after_seq, timeout_ms, &mut r) }.then_some(Frame { r })
    }

    pub fn data(&self) -> &[u8] {
        // SAFETY: the slot holds `len` valid bytes and isn't rewritten while it is lent out.
        unsafe { core::slice::from_raw_parts(self.r.data, self.r.info.len) }
    }

    pub fn seq(&self) -> u32 {
        self.r.info.seq
    }

    pub fn crc(&self) -> u32 {
        self.r.info.crc
    }

    pub fn captured_us(&self) -> i64 {
        self.r.info.captured_us
    }

    pub fn width(&self) -> u32 {
        self.r.info.width
    }

    pub fn height(&self) -> u32 {
        self.r.info.height
    }
}

impl Drop for Frame {
    fn drop(&mut self) {
        // SAFETY: gives back the slot acquire lent us, exactly once.
        unsafe { sys::pv2_frames_release(&mut self.r) }
    }
}

/// (published, dropped)
pub fn counts() -> (u32, u32) {
    let (mut p, mut d) = (0, 0);
    // SAFETY: plain reads under the frames lock.
    unsafe { sys::pv2_frames_counts(&mut p, &mut d) };
    (p, d)
}

/// (frames per second x100, JPEG bytes per second) over the last 2 s.
pub fn rate() -> (u32, u32) {
    let (mut f, mut b) = (0, 0);
    // SAFETY: plain reads under the frames lock.
    unsafe { sys::pv2_frames_rate(&mut f, &mut b) };
    (f, b)
}

/// Size of the newest published frame, 0x0 before the first one.
pub fn newest_size() -> (u32, u32) {
    let (mut w, mut h) = (0, 0);
    // SAFETY: plain reads under the frames lock.
    unsafe { sys::pv2_frames_newest_size(&mut w, &mut h) };
    (w, h)
}

pub fn newest_seq() -> u32 {
    // SAFETY: plain read under the frames lock.
    unsafe { sys::pv2_frames_newest_seq() }
}

/// The PV3I guard's memory. Returns (seen, newest_seq) for the planned `seq`.
pub fn seen(seq: u32) -> (crate::wire::Seen, u32) {
    let mut s = crate::wire::Seen::default();
    let mut newest = 0;
    // SAFETY: fills the outputs under the frames lock.
    s.known = unsafe { sys::pv2_frames_seen(seq, &mut s.crc, &mut s.captured_us, &mut newest, &mut s.newest_crc) };
    (s, newest)
}
