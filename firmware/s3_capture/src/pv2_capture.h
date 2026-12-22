// MJPEG from a UVC HDMI dongle on the S3's USB-OTG port (Full Speed only).
// The capture profile (pv2_settings_t.profile) picks plain VGA from any UVC device, or 720p /
// 1080p from the MS2109 "D7" dongle through its RAM hook (pv3_d7.h) and a 700-byte endpoint.
#pragma once
#include <stdbool.h>
#include "pv2_settings.h"

typedef struct {
    const char *profile;          // the profile asked for
    bool restart_required;        // vga <-> 720p/1080p changes the USB FIFO split: needs a restart
    unsigned target_w, target_h;  // the size that profile aims at
    unsigned usb_mps;             // isochronous bytes per 1 ms frame the driver picked
    bool d7;                      // the open dongle is the 345f:2109
    const char *d7_phase;
    bool d7_hook, d7_hook_ran;    // hook live in the dongle; the dongle confirmed it ran
    unsigned d7_out_w, d7_out_h;  // output size the dongle reported after the hook
    unsigned hd_frames;           // frames at the hook's size since it went in
    unsigned d7_usb_fps, d7_raster;
} pv2_capture_status_t;

void pv2_capture_start(const pv2_settings_t *s);
void pv2_capture_reconfigure(const pv2_settings_t *s);   // new settings from /v2/config
bool pv2_capture_needs_restart(const pv2_settings_t *s);
const char *pv2_capture_state(void);
void pv2_capture_status(pv2_capture_status_t *out);
