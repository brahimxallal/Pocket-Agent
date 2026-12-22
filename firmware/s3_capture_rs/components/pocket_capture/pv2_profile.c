// The three profile helpers pv2_capture.c calls (from the C firmware's pv2_settings.c).
// The Rust side has the same rules in src/settings.rs.
#include "pv2_settings.h"

const char *pv3_profile_name(pv3_profile_t p) {
    return p == PV3_PROFILE_720P ? "720p" : p == PV3_PROFILE_1080P ? "1080p" : "vga";
}

// 720p: USB interval 10 and raster 10 (about 8 FPS is what Full Speed carries at 720p).
// 1080p: the V1 profile measured on the board, USB 10 raster 2.
unsigned pv3_d7_usb_fps(const pv2_settings_t *s) { return s->d7_usb_fps ? s->d7_usb_fps : 10; }
unsigned pv3_d7_raster(const pv2_settings_t *s) {
    return s->d7_raster ? s->d7_raster : s->profile == PV3_PROFILE_1080P ? 2 : 10;
}
