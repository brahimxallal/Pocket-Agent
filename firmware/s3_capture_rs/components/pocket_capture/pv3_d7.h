// The MS2109 "D7" HDMI dongle on Full Speed: a RAM hook that makes it send 1280x720 or 1920x1080
// MJPEG where its Full Speed firmware only offers 640x480. A C port of V1's d7_trial.cpp, which
// reached 3.7 FPS at 1080p and 5.0 FPS at 720p on the bench.
//
// Only one dongle is touched: 345f:2109, chip revision D7.10.9A, with the stock EEPROM (its
// SHA-256 is checked). Only RAM is written, every byte is read back, and a USB power cycle of
// the dongle always brings back the factory state. Nothing here writes the EEPROM.
//
// Every function runs on the capture supervisor task, so all control transfers come from one place.
#pragma once
#include <stdbool.h>
#include "usb/uvc_host.h"

typedef struct { unsigned width, height, usb_fps, raster; } pv3_d7_mode_t;

// Install the hook for `m` on an open, streaming 640x480 stream. If an earlier boot left our hook
// in the dongle, it is checked and taken out first. True once the hook is in and the new rate
// is running; false leaves the dongle on stock VGA (or says power_cycle_required in the phase).
bool pv3_d7_apply(uvc_host_stream_hdl_t s, const pv3_d7_mode_t *m);
// Undo pv3_d7_apply and go back to stock VGA. False: the dongle needs a USB power cycle.
bool pv3_d7_restore(uvc_host_stream_hdl_t s);
// For the vga profile on a D7: take out a hook that an earlier boot left in RAM. True when the
// dongle is stock (it was, or the hook came out cleanly).
bool pv3_d7_release_if_owned(uvc_host_stream_hdl_t s);
// The dongle went away: its RAM went with it, so there is nothing left to restore.
void pv3_d7_forget(void);

bool pv3_d7_installed(void);          // our redirect may be live in the dongle
bool pv3_d7_quiet(void);              // mid-change: frames now are not trustworthy, drop them
const char *pv3_d7_phase(void);
void pv3_d7_set_phase(const char *phase);
// What the dongle reported 500 ms after the hook: its output size and whether the hook ran.
void pv3_d7_output(unsigned *width, unsigned *height, bool *hook_ran);
