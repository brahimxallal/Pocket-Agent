// What the Rust application sees of the C capture path (bindgen reads this header):
//   pv2_frames_init / pv2_capture_start          bring the USB host and the UVC driver up
//   pv2_frames_acquire / pv2_frames_release      borrow the newest JPEG by reference, no copy
//   pv2_frames_counts / _rate / _seen / ...      counters and the PV3I guard's frame memory
//   pv2_capture_status / _state / _reconfigure   what /v2/features reports, /v2/config changes
#pragma once
#include "pv2_settings.h"
#include "pv2_capture.h"
#include "pv2_frames.h"
