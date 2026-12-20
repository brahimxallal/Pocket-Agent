#pragma once
#ifdef WK_D7_HD_TRIAL
#ifndef WK_D7_PACKET_TRACE
#define WK_D7_PACKET_TRACE 1
#endif
#include <atomic>
#include <cstddef>
#include "esp_http_server.h"
#include "usb/uvc_host.h"
void d7_test_stream(uvc_host_stream_hdl_t stream, const std::atomic<unsigned>& hd_frames,
                    const std::atomic<bool>& disconnected);
void d7_status(char *out, size_t capacity);
bool d7_request_mode(unsigned width, unsigned usb_fps, unsigned raster_fps);
bool d7_expected_frame(unsigned width, unsigned height);
bool d7_mode_pending();
bool d7_hook_installed();
#if WK_TAILNET
bool d7_hd_active();
#endif
#if WK_D7_PACKET_TRACE
esp_err_t d7_trace_snapshot(httpd_req_t *req);
#endif
#endif
