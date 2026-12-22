#include "pv2_capture.h"
#include <stdatomic.h>
#include "esp_log.h"
#include "esp_task_wdt.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "pv2_frames.h"
#include "pv3_d7.h"
#include "pv3_jpeg.h"
#include "sdkconfig.h"
#include "usb/usb_host.h"
#include "usb/uvc_host.h"

static const char *TAG = "pv2-capture";

// The D7 dongle, the only one the 720p/1080p hook is for.
#define D7_VID 0x345f
#define D7_PID 0x2109
// The 700-byte endpoint V1 measured at 679 KB/s. It needs the custom FIFO split below; with the
// stock split (bias IN) the driver stops at its own 596-byte cap.
#define HD_MPS_CAP 700
#define HD_RX_FIFO_LINES 180      // 720 bytes for RX, packet status words included
#define HD_NPTX_FIFO_LINES 20     // 80 bytes for control OUT
#define HD_PTX_FIFO_LINES 0       // no periodic OUT endpoint is claimed
_Static_assert(HD_MPS_CAP + 8 <= HD_RX_FIFO_LINES * 4, "the endpoint must fit the RX FIFO");
#define HD_NO_FRAME_GIVE_UP_US 12000000   // V1: back to VGA when a new hook shows nothing for 12 s
#define D7_LOOKS_BEFORE_ANY 3             // HD: look for the D7 alone this many times before any UVC device

static uvc_host_stream_hdl_t stream;
static atomic_bool gone, reopen;
static atomic_uintptr_t token;
static uintptr_t next_token;
static pv2_settings_t want, good;           // asked mode; last mode the dongle accepted
static bool have_good;
static int boot_failures;
static portMUX_TYPE want_mux = portMUX_INITIALIZER_UNLOCKED;
static const char *volatile state = "waiting_for_dongle";

static bool boot_hd;                        // the FIFO split chosen at boot (a restart changes it)
static atomic_uint mps_cap;                 // 0: the driver's own cap
static atomic_uint usb_mps;                 // the endpoint the driver picked, bytes per 1 ms frame
static volatile bool is_d7;                 // the open stream is a 345f:2109
static int d7_misses;
static bool d7_done;                        // the hook step ran for this stream (worked or not)
static atomic_uint frames_seen;             // frames on this stream, any size
static atomic_uint expect_w, expect_h;      // the hook's size; 0 while no hook is live
static atomic_uint hd_frames;
static int64_t opened_us, hd_last_us, hd_installed_us;
static unsigned hd_last_count;

// The UVC driver picks the largest endpoint up to a cap it hard-codes (596 bytes on the S3).
// The HD profiles raise that cap to 700 through a linker wrap (src/CMakeLists.txt), so neither
// ESP-IDF nor the usb_host_uvc component is edited. With the vga profile the cap passes through.
esp_err_t __real_uvc_desc_get_streaming_intf_and_ep(const usb_config_desc_t *cfg, uint8_t intf, uint16_t max_mps,
                                                    const usb_intf_desc_t **intf_ret, const usb_ep_desc_t **ep_ret);
esp_err_t __wrap_uvc_desc_get_streaming_intf_and_ep(const usb_config_desc_t *cfg, uint8_t intf, uint16_t max_mps,
                                                    const usb_intf_desc_t **intf_ret, const usb_ep_desc_t **ep_ret);
esp_err_t __wrap_uvc_desc_get_streaming_intf_and_ep(const usb_config_desc_t *cfg, uint8_t intf, uint16_t max_mps,
                                                    const usb_intf_desc_t **intf_ret, const usb_ep_desc_t **ep_ret) {
    unsigned cap = atomic_load(&mps_cap);
    esp_err_t r = __real_uvc_desc_get_streaming_intf_and_ep(cfg, intf, cap ? (uint16_t)cap : max_mps, intf_ret, ep_ret);
    if (r == ESP_OK)
        atomic_store(&usb_mps, (unsigned)USB_EP_DESC_GET_MPS(*ep_ret) * (USB_EP_DESC_GET_MULT(*ep_ret) + 1u));
    return r;
}

static bool on_frame(const uvc_host_frame_t *f, void *ctx) {
    if ((uintptr_t)ctx != atomic_load(&token)) return true;
    if (f->vs_format.format != UVC_VS_FORMAT_MJPEG) return true;
    atomic_fetch_add(&frames_seen, 1);
    if (pv3_d7_quiet()) return true;                     // mid-change: the dongle's output isn't settled
    unsigned w = f->vs_format.h_res, h = f->vs_format.v_res, jw, jh;
    // Under the hook the driver still believes 640x480: the JPEG's own header has the real size.
    if (pv3_jpeg_geometry(f->data, f->data_len, &jw, &jh)) { w = jw; h = jh; }
    unsigned ew = atomic_load(&expect_w);
    if (ew) {
        if (!pv3_jpeg_complete(f->data, f->data_len)) { pv2_frames_count_drop(); return true; }   // torn
        if (w == ew && h == atomic_load(&expect_h)) atomic_fetch_add(&hd_frames, 1);
    }
    pv2_frames_publish(f->data, f->data_len, w, h);
    return true;   // bytes copied into a frame slot; the buffer goes back to the driver
}

static void on_stream_event(const uvc_host_stream_event_data_t *e, void *ctx) {
    if ((uintptr_t)ctx != atomic_load(&token)) return;
    if (e->type == UVC_HOST_DEVICE_DISCONNECTED) atomic_store(&gone, true);
}

static void usb_events(void *arg) {
    for (;;) {
        uint32_t flags;
        usb_host_lib_handle_events(portMAX_DELAY, &flags);
        if (flags & USB_HOST_LIB_EVENT_FLAGS_NO_CLIENTS) usb_host_device_free_all();
    }
}

static bool hd_profile(const pv2_settings_t *m) { return m->profile != PV3_PROFILE_VGA; }

static pv2_settings_t wanted(void) {
    pv2_settings_t m;
    taskENTER_CRITICAL(&want_mux);
    m = want;
    taskEXIT_CRITICAL(&want_mux);
    return m;
}

static void open_stream(void) {
    pv2_settings_t m = wanted();
    // The D7's Full Speed firmware offers 640x480 only; the hook changes the size later. The
    // starting interval differs from the hook's, so the ROM sees a change when the hook goes in.
    const bool hd = hd_profile(&m) && boot_hd;
    const unsigned start_fps = pv3_d7_usb_fps(&m) == 10 ? 5 : 10;
    uvc_host_stream_config_t cfg = {
        .event_cb = on_stream_event,
        .frame_cb = on_frame,
        .user_ctx = (void *)(++next_token),
        .usb = {.vid = D7_VID, .pid = D7_PID, .uvc_stream_index = 0},
        .vs_format = {.h_res = hd ? 640 : m.width, .v_res = hd ? 480 : m.height, .fps = hd ? start_fps : m.fps,
                      .format = UVC_VS_FORMAT_MJPEG},
        .advanced = {.number_of_frame_buffers = 3, .frame_size = pv2_frames_max(),
                     .frame_heap_caps = MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT, .number_of_urbs = 3, .urb_size = 0},
    };
    atomic_store(&token, next_token);
    atomic_store(&frames_seen, 0);
    // The D7 first, by its IDs, so the hook only ever talks to that dongle. In HD the D7 gets a
    // few seconds to enumerate before any other UVC device is taken, so a slow D7 isn't missed.
    const bool d7_only = hd && d7_misses < D7_LOOKS_BEFORE_ANY;
    esp_err_t err = uvc_host_stream_open(&cfg, pdMS_TO_TICKS(d7_only ? 1000 : 50), &stream);
    const bool found_d7 = err != ESP_ERR_NOT_FOUND;
    if (!found_d7 && d7_only) {
        d7_misses++;
        state = "waiting_for_dongle";
        return;
    }
    if (!found_d7) {
        cfg.usb.vid = 0;
        cfg.usb.pid = 0;
        if (hd) {   // not a D7, so no hook: the vga settings say what to ask for
            cfg.vs_format.h_res = m.width; cfg.vs_format.v_res = m.height; cfg.vs_format.fps = m.fps;
        }
        err = uvc_host_stream_open(&cfg, pdMS_TO_TICKS(1000), &stream);
    }
    if (err == ESP_OK) {
        err = uvc_host_stream_start(stream);
        if (err != ESP_OK) uvc_host_stream_close(stream);   // opened but not started: give the device back
    }
    if (err != ESP_OK) {
        stream = NULL;
        ESP_LOGW(TAG, "open %ux%u@%u: %s", cfg.vs_format.h_res, cfg.vs_format.v_res, (unsigned)cfg.vs_format.fps,
                 esp_err_to_name(err));
        bool same = have_good && m.width == good.width && m.height == good.height && m.fps == good.fps;
        if (found_d7 && hd) {
            state = "open_failed";          // the D7's own 640x480 refused: no other mode to try
        } else if (have_good && !same && err != ESP_ERR_NOT_FOUND) {
            // The dongle refused the new mode: go back to the last one it took.
            taskENTER_CRITICAL(&want_mux);
            want.width = good.width; want.height = good.height; want.fps = good.fps;
            taskEXIT_CRITICAL(&want_mux);
            state = "mode_refused";
        } else if (!have_good && err != ESP_ERR_NOT_FOUND && ++boot_failures >= 3 &&
                   (m.width != CONFIG_PV2_DEFAULT_WIDTH || m.height != CONFIG_PV2_DEFAULT_HEIGHT ||
                    m.fps != CONFIG_PV2_DEFAULT_FPS)) {
            // A mode saved earlier that this dongle refuses: try the first-boot mode, so a bad
            // setting can't leave the board blind after every reboot.
            taskENTER_CRITICAL(&want_mux);
            want.width = CONFIG_PV2_DEFAULT_WIDTH; want.height = CONFIG_PV2_DEFAULT_HEIGHT;
            want.fps = CONFIG_PV2_DEFAULT_FPS;
            taskEXIT_CRITICAL(&want_mux);
            state = "mode_refused";
        } else {
            state = "open_failed";
        }
        return;
    }
    is_d7 = found_d7;
    if (!(is_d7 && hd)) { good = m; have_good = true; }
    d7_done = false;
    opened_us = esp_timer_get_time();
    state = "streaming";
    pv3_d7_set_phase(!hd_profile(&m) ? "off" : !boot_hd ? "restart_required" : is_d7 ? "waiting_for_frames" : "not_d7");
    ESP_LOGI(TAG, "streaming %ux%u@%u MJPEG from %s, endpoint %u bytes", cfg.vs_format.h_res, cfg.vs_format.v_res,
             (unsigned)cfg.vs_format.fps, is_d7 ? "the D7" : "a UVC device", atomic_load(&usb_mps));
}

static void stop_expecting(void) {
    atomic_store(&expect_w, 0);
    atomic_store(&expect_h, 0);
}

// The hook goes in once the stock stream has shown a few frames (or after 4 s of a blank input),
// then this watches that HD frames keep coming.
static void d7_step(void) {
    if (!stream || !is_d7) return;
    pv2_settings_t m = wanted();
    int64_t now = esp_timer_get_time();
    if (!hd_profile(&m) || !boot_hd) {
        if (!d7_done) {      // vga: a hook that an earlier boot left in the dongle comes out
            d7_done = true;
            if (!pv3_d7_release_if_owned(stream)) ESP_LOGW(TAG, "D7 check: %s", pv3_d7_phase());
            if (hd_profile(&m)) pv3_d7_set_phase("restart_required");
        }
        return;
    }
    if (!d7_done) {
        if (atomic_load(&frames_seen) < 3 && now - opened_us < 4000000) return;
        d7_done = true;
        pv3_d7_mode_t mode = {.width = m.profile == PV3_PROFILE_1080P ? 1920 : 1280,
                              .height = m.profile == PV3_PROFILE_1080P ? 1080 : 720,
                              .usb_fps = pv3_d7_usb_fps(&m), .raster = pv3_d7_raster(&m)};
        atomic_store(&hd_frames, 0);
        hd_last_count = 0;
        // Expect the new size before the rate change lets frames through again.
        atomic_store(&expect_h, mode.height);
        atomic_store(&expect_w, mode.width);
        if (!pv3_d7_apply(stream, &mode)) {
            stop_expecting();
            ESP_LOGW(TAG, "staying on the dongle's stock 640x480: %s", pv3_d7_phase());
            return;
        }
        hd_installed_us = hd_last_us = esp_timer_get_time();
        return;
    }
    if (!atomic_load(&expect_w)) return;                 // no hook live: nothing to watch
    unsigned count = atomic_load(&hd_frames);
    if (count != hd_last_count) {
        hd_last_count = count;
        hd_last_us = now;
        pv3_d7_set_phase("hd_frames");
        return;
    }
    unsigned ow, oh;
    bool ran;
    pv3_d7_output(&ow, &oh, &ran);
    bool verified = ran && ow == atomic_load(&expect_w) && oh == atomic_load(&expect_h);
    if (count || verified) {
        // HD worked here: a target that sleeps or loses HDMI sends nothing for a while, and that
        // must not drop the board to VGA for good. Say so and keep waiting.
        if (now - hd_last_us >= HD_NO_FRAME_GIVE_UP_US) pv3_d7_set_phase("hd_stalled");
    } else if (now - hd_installed_us >= HD_NO_FRAME_GIVE_UP_US) {
        // Not one HD frame, and the dongle didn't confirm the size: undo, stay on stock VGA.
        stop_expecting();
        if (pv3_d7_restore(stream)) pv3_d7_set_phase("hook_no_frames");
        ESP_LOGW(TAG, "no HD frame in 12 s: %s", pv3_d7_phase());
    }
}

static void close_stream(bool device_gone) {
    atomic_store(&token, 0);
    stop_expecting();
    if (device_gone) {                     // unplugged: the dongle's RAM is gone, hook and all
        pv3_d7_forget();
        d7_misses = 0;
    }
    else if (stream && pv3_d7_installed() && !pv3_d7_restore(stream))
        ESP_LOGE(TAG, "the D7 kept the hook (%s): power-cycle the dongle", pv3_d7_phase());
    if (stream) { uvc_host_stream_close(stream); stream = NULL; }
    is_d7 = false;
    state = "waiting_for_dongle";
}

static void supervisor(void *arg) {
    ESP_ERROR_CHECK(esp_task_wdt_add(NULL));
    for (;;) {
        esp_task_wdt_reset();
        bool device_gone = atomic_exchange(&gone, false);
        if (device_gone || atomic_exchange(&reopen, false)) close_stream(device_gone);
        if (!stream) open_stream();
        esp_task_wdt_reset();
        d7_step();
        vTaskDelay(pdMS_TO_TICKS(stream ? 250 : 1000));
    }
}

void pv2_capture_start(const pv2_settings_t *s) {
    want = *s;
    boot_hd = hd_profile(s);
    usb_host_config_t host = {.intr_flags = ESP_INTR_FLAG_LEVEL1};
    if (boot_hd) {
        host.fifo_settings_custom.rx_fifo_lines = HD_RX_FIFO_LINES;
        host.fifo_settings_custom.nptx_fifo_lines = HD_NPTX_FIFO_LINES;
        host.fifo_settings_custom.ptx_fifo_lines = HD_PTX_FIFO_LINES;
        atomic_store(&mps_cap, HD_MPS_CAP);
    }
    ESP_ERROR_CHECK(usb_host_install(&host));
    xTaskCreate(usb_events, "usb-events", 4096, NULL, 5, NULL);
    uvc_host_driver_config_t drv = {.driver_task_stack_size = 8192, .driver_task_priority = 5,
                                    .xCoreID = 1, .create_background_task = true};
    ESP_ERROR_CHECK(uvc_host_install(&drv));
    xTaskCreate(supervisor, "uvc-supervisor", 6144, NULL, 4, NULL);
    ESP_LOGI(TAG, "profile %s, %s USB FIFO split", pv3_profile_name(s->profile), boot_hd ? "700-byte" : "stock");
}

void pv2_capture_reconfigure(const pv2_settings_t *s) {
    taskENTER_CRITICAL(&want_mux);
    want = *s;
    taskEXIT_CRITICAL(&want_mux);
    atomic_store(&reopen, true);
}

bool pv2_capture_needs_restart(const pv2_settings_t *s) { return hd_profile(s) != boot_hd; }

const char *pv2_capture_state(void) { return state; }

void pv2_capture_status(pv2_capture_status_t *out) {
    pv2_settings_t m = wanted();
    out->profile = pv3_profile_name(m.profile);
    out->restart_required = hd_profile(&m) != boot_hd;
    out->usb_mps = atomic_load(&usb_mps);
    out->d7 = is_d7;
    out->d7_phase = pv3_d7_phase();
    out->d7_hook = pv3_d7_installed();
    pv3_d7_output(&out->d7_out_w, &out->d7_out_h, &out->d7_hook_ran);
    out->hd_frames = atomic_load(&hd_frames);
    out->d7_usb_fps = pv3_d7_usb_fps(&m);
    out->d7_raster = pv3_d7_raster(&m);
    out->target_w = hd_profile(&m) ? (m.profile == PV3_PROFILE_1080P ? 1920 : 1280) : m.width;
    out->target_h = hd_profile(&m) ? (m.profile == PV3_PROFILE_1080P ? 1080 : 720) : m.height;
}
