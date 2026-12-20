#pragma once
#include "esp_http_server.h"
#include <stdint.h>
// 4096-byte format list, 640-byte D7 data and bounded health/counter fields.
constexpr size_t VIDEO_STATUS_CAPACITY=6144;
void video_init();
esp_err_t video_snapshot(httpd_req_t *req);
void video_status(char *out, size_t capacity);

// Atomic accessors: callers never acquire the other subsystem's mutex.
uint64_t video_frame_id();
int64_t wireless_input_at();
esp_err_t video_metadata(httpd_req_t *req);
// Camera-task only. Never holds the frame mutex across a USB operation.
void video_reconfigure(bool active);
void video_health_tick();
