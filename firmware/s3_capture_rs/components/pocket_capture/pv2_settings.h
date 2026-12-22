// The capture side's view of the settings. The Rust application owns the full settings (NVS,
// /v2/config, secrets) and fills this struct for pv2_capture_start / pv2_capture_reconfigure.
// The field names and the three helpers are the C firmware's, so pv2_capture.c is unchanged.
#pragma once
#include <stdbool.h>
#include <stdint.h>

// How the dongle is driven. "vga" is the V2/V3 path: any UVC device, the mode in width/height/fps.
// "720p" and "1080p" use the MS2109 "D7" RAM hook (pv3_d7.c) and the 700-byte isochronous endpoint.
typedef enum { PV3_PROFILE_VGA = 0, PV3_PROFILE_720P = 1, PV3_PROFILE_1080P = 2 } pv3_profile_t;

typedef struct {
    pv3_profile_t profile;
    uint8_t d7_usb_fps;         // D7 profiles: USB frame interval (5, 10, 15, 20); 0 = the profile's default
    uint8_t d7_raster;          // D7 profiles: the dongle's raster timing (2, 5, 10, 15, 20); 0 = default
    uint16_t width, height;     // MJPEG mode asked from the dongle (vga profile, or a non-D7 dongle)
    uint8_t fps;                // USB frame interval asked from the dongle
} pv2_settings_t;

const char *pv3_profile_name(pv3_profile_t p);
// The D7 timing a profile runs with, after its defaults are filled in.
unsigned pv3_d7_usb_fps(const pv2_settings_t *s);
unsigned pv3_d7_raster(const pv2_settings_t *s);
