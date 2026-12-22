// HTTPS endpoints. All need "Authorization: Bearer <token>".
//   GET  /v2/features         what this board can do (the host picks adapters from it)
//   GET  /v2/config           settings that are safe to read
//   POST /v2/config           change width/height/fps/stream_max_fps/skip_unchanged/hold_timeout_ms,
//                             capture_profile/d7_usb_fps/d7_raster (vga <-> 720p/1080p restarts the board)
//   GET  /v2/stream           push stream, multipart/x-mixed-replace, newest frame only
//   GET  /v2/frame?after=N    one frame newer than N, waiting at most 50 ms
//   POST /v2/input            a PV2I or PV3I batch of HID steps, relayed to the Pro Micro
//                             (PV3I first checks the frame it was planned on: 409 stale_frame / screen_changed)
//   POST /v2/input/stop       cut the running batch and release everything
//   POST /v2/input/alive      "I still mean what I hold" (postpones the hold watchdog)
//
// The httpd task only routes. The stream and the input batches run on their own
// tasks, so a stop is answered while a batch is still running.
#include "pv2_http.h"
#include <errno.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "esp_https_server.h"
#include "esp_system.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "lwip/sockets.h"
#include "pv2_capture.h"
#include "pv2_frames.h"
#include "pv2_promicro.h"
#include "pv2_wire.h"
#include "sdkconfig.h"

#if CONFIG_HTTPD_VALIDATE_REQ
#error "CONFIG_HTTPD_VALIDATE_REQ breaks the async stream and input tasks: turn it off"
#endif

static const char *TAG = "pv2-http";

typedef struct { httpd_req_t *req; unsigned stop_gen; } input_job_t;
static pv2_settings_t *cfg;
static esp_timer_handle_t restart_timer;

static void restart_now(void *arg) { esp_restart(); }
static QueueHandle_t input_jobs;
static atomic_int streams;

static bool authorized(httpd_req_t *req) {
    char got[80] = {0};
    if (httpd_req_get_hdr_value_str(req, "Authorization", got, sizeof got) != ESP_OK) return false;
    char want[80];
    snprintf(want, sizeof want, "Bearer %s", cfg->token);
    size_t n = strlen(want);
    if (strlen(got) != n) return false;
    unsigned diff = 0;
    for (size_t i = 0; i < n; i++) diff |= (unsigned char)(got[i] ^ want[i]);   // constant time
    return diff == 0;
}

static esp_err_t deny(httpd_req_t *req) {
    httpd_resp_set_status(req, "401 Unauthorized");
    return httpd_resp_sendstr(req, "{\"error\":\"token\"}");
}

static esp_err_t json(httpd_req_t *req, const char *body) {
    httpd_resp_set_type(req, "application/json");
    return httpd_resp_sendstr(req, body);
}

static esp_err_t fail(httpd_req_t *req, const char *status, const char *body) {
    httpd_resp_set_status(req, status);
    return json(req, body);
}

// Read the whole body: one recv can return part of it when TLS splits records.
static bool recv_all(httpd_req_t *req, uint8_t *buf, size_t len) {
    for (size_t got = 0, tries = 0; got < len;) {
        int r = httpd_req_recv(req, (char *)buf + got, len - got);
        if (r == HTTPD_SOCK_ERR_TIMEOUT && ++tries < 3) continue;
        if (r <= 0) return false;
        got += r;
    }
    return true;
}

static esp_err_t features(httpd_req_t *req) {
    if (!authorized(req)) return deny(req);
    uint32_t published, dropped, fps_x100, bytes_per_s;
    pv2_frames_counts(&published, &dropped);
    pv2_frames_rate(&fps_x100, &bytes_per_s);
    pv2_capture_status_t c;
    pv2_capture_status(&c);
    unsigned last_w, last_h;
    pv2_frames_newest_size(&last_w, &last_h);
    char out[1024];
    int n = snprintf(out, sizeof out,
             "{\"api\":\"pv2/2\",\"proto\":3,\"board\":\"esp32s3\",\"capture\":{\"codec\":\"mjpeg\","
             "\"profile\":\"%s\",\"restart_required\":%s,\"width\":%u,\"height\":%u,\"fps\":%u,"
             "\"frame_width\":%u,\"frame_height\":%u,\"measured_fps\":%lu.%02lu,\"measured_bytes_per_s\":%lu,\"usb_mps\":%u,"
             "\"state\":\"%s\",\"published\":%lu,\"dropped\":%lu,"
             "\"d7\":{\"found\":%s,\"phase\":\"%s\",\"hook\":%s,\"hook_ran\":%s,\"output_w\":%u,"
             "\"output_h\":%u,\"hd_frames\":%u,\"usb_fps\":%u,\"raster\":%u}},"
             "\"input\":{\"hid\":\"promicro-uart\",\"absolute\":%s,\"max_batch_ms\":%d,"
             "\"wire\":[\"PV2I\",\"PV3I\"],\"frame_runs\":%d},"
             "\"stream\":{\"push\":true,\"max_fps\":%u,\"same_parts\":true,\"skip_unchanged\":%s}}",
             c.profile, c.restart_required ? "true" : "false", c.target_w, c.target_h,
             strcmp(c.profile, "vga") ? c.d7_usb_fps : cfg->fps, last_w, last_h,
             (unsigned long)(fps_x100 / 100), (unsigned long)(fps_x100 % 100), (unsigned long)bytes_per_s, c.usb_mps,
             pv2_capture_state(), (unsigned long)published, (unsigned long)dropped,
             c.d7 ? "true" : "false", c.d7_phase, c.d7_hook ? "true" : "false", c.d7_hook_ran ? "true" : "false",
             c.d7_out_w, c.d7_out_h, c.hd_frames, c.d7_usb_fps, c.d7_raster,
             pv2_promicro_absolute() ? "true" : "false", PV2_MAX_BATCH_MS, PV2_FRAME_RUNS,
             cfg->stream_max_fps, cfg->skip_unchanged ? "true" : "false");
    if (n < 0 || n >= (int)sizeof out) return fail(req, "500 Internal Server Error", "{\"error\":\"features\"}");
    return json(req, out);
}

static esp_err_t config_get(httpd_req_t *req) {
    if (!authorized(req)) return deny(req);
    char out[384];
    pv2_settings_to_json(cfg, out, sizeof out);
    return json(req, out);
}

static esp_err_t config_post(httpd_req_t *req) {
    if (!authorized(req)) return deny(req);
    char body[256];
    if (req->content_len >= sizeof body || !recv_all(req, (uint8_t *)body, req->content_len))
        return fail(req, "400 Bad Request", "{\"error\":\"body\"}");
    body[req->content_len] = 0;
    bool capture_changed = false;
    if (!pv2_settings_update_json(cfg, body, &capture_changed))
        return fail(req, "400 Bad Request", "{\"error\":\"settings\"}");
    if (capture_changed && pv2_capture_needs_restart(cfg)) {
        // vga <-> 720p/1080p changes the USB FIFO split, which is set when the USB host starts.
        // The new profile is already in flash: let go of every key, answer, then restart.
        pv2_promicro_stop();
        esp_err_t r = json(req, "{\"restart\":true}");
        esp_timer_start_once(restart_timer, 500 * 1000);
        return r;
    }
    if (capture_changed) pv2_capture_reconfigure(cfg);
    return config_get(req);
}

// -- stream ------------------------------------------------------------------
// Written straight to the socket (no chunked framing), each part as two writes:
// its header (which also ends the part before) and the JPEG from the shared slot.
static bool send_all(httpd_req_t *req, const char *p, size_t n) {
    int fd = httpd_req_to_sockfd(req);
    for (int tries = 0; n;) {
        int r = httpd_socket_send(req->handle, fd, p, n, 0);
        if (r == HTTPD_SOCK_ERR_TIMEOUT && ++tries < 3) continue;
        if (r <= 0) return false;
        p += r;
        n -= (size_t)r;
    }
    return true;
}

static void stream_task(void *arg) {
    httpd_req_t *req = arg;
    static const char head[] = "HTTP/1.1 200 OK\r\nContent-Type: multipart/x-mixed-replace; boundary=frame\r\n"
                               "Cache-Control: no-store\r\nConnection: close\r\n\r\n";
    bool ok = send_all(req, head, sizeof head - 1);
    uint32_t last_seq = 0, last_crc = 0;
    bool sent_any = false;
    int64_t next_us = 0;
    char part[256];
    while (ok) {
        // Wait out the rate limit first, then take the newest frame: never send an old one.
        int64_t now = esp_timer_get_time();
        if (now < next_us) vTaskDelay(pdMS_TO_TICKS((next_us - now) / 1000 + 1));
        pv2_frame_ref_t f = {.slot = -1};
        if (!pv2_frames_acquire(last_seq, 1000, &f)) {
            // No new frame for a second: a heartbeat proves the link and says "still the same".
            if (sent_any) {
                size_t h = pv2_part_header(part, sizeof part, 0, last_seq, last_crc, esp_timer_get_time(), 0, 0, true);
                ok = h && send_all(req, part, h);
            }
            continue;
        }
        unsigned fps = cfg->stream_max_fps ? cfg->stream_max_fps : 1;
        next_us = esp_timer_get_time() + 1000000 / fps;
        last_seq = f.info.seq;
        bool same = sent_any && cfg->skip_unchanged && f.info.crc == last_crc;
        size_t h = pv2_part_header(part, sizeof part, f.info.len, f.info.seq, f.info.crc, f.info.captured_us,
                                   f.info.width, f.info.height, same);
        ok = h && send_all(req, part, h) && (same || send_all(req, (const char *)f.data, f.info.len));
        uint32_t crc = f.info.crc;
        pv2_frames_release(&f);
        if (ok && !same) { last_crc = crc; sent_any = true; }
    }
    // Close while the session is still ours, so the fd can't already belong to a new client.
    httpd_sess_trigger_close(req->handle, httpd_req_to_sockfd(req));
    httpd_req_async_handler_complete(req);
    atomic_fetch_sub(&streams, 1);
    vTaskDelete(NULL);
}

static esp_err_t stream(httpd_req_t *req) {
    if (!authorized(req)) return deny(req);
    if (atomic_fetch_add(&streams, 1) >= CONFIG_PV2_STREAM_CLIENTS) {
        atomic_fetch_sub(&streams, 1);
        return fail(req, "503 Service Unavailable", "{\"error\":\"too_many_streams\"}");
    }
    httpd_req_t *copy = NULL;
    if (httpd_req_async_handler_begin(req, &copy) != ESP_OK) {
        atomic_fetch_sub(&streams, 1);
        return ESP_FAIL;
    }
    if (xTaskCreate(stream_task, "pv2-stream", 6144, copy, 4, NULL) != pdPASS) {
        atomic_fetch_sub(&streams, 1);
        fail(copy, "503 Service Unavailable", "{\"error\":\"no_memory\"}");
        httpd_req_async_handler_complete(copy);
        return ESP_OK;
    }
    return ESP_OK;
}

static esp_err_t frame(httpd_req_t *req) {
    if (!authorized(req)) return deny(req);
    char q[32] = {0}, v[16] = {0};
    uint32_t after = 0;
    if (httpd_req_get_url_query_str(req, q, sizeof q) == ESP_OK && httpd_query_key_value(q, "after", v, sizeof v) == ESP_OK)
        after = strtoul(v, NULL, 10);
    pv2_frame_ref_t f = {.slot = -1};
    if (!pv2_frames_acquire(after, 50, &f))       // short: this runs on the httpd task
        return fail(req, "503 Service Unavailable", "{\"error\":\"no_new_frame\"}");
    char seq[12], crc[12], at[24], w[8], h[8];
    snprintf(seq, sizeof seq, "%lu", (unsigned long)f.info.seq);
    snprintf(crc, sizeof crc, "%08lx", (unsigned long)f.info.crc);
    snprintf(at, sizeof at, "%lld", (long long)f.info.captured_us);
    snprintf(w, sizeof w, "%u", f.info.width);
    snprintf(h, sizeof h, "%u", f.info.height);
    httpd_resp_set_type(req, "image/jpeg");
    httpd_resp_set_hdr(req, "X-Seq", seq);
    httpd_resp_set_hdr(req, "X-Crc", crc);
    httpd_resp_set_hdr(req, "X-Captured-Us", at);
    httpd_resp_set_hdr(req, "X-Width", w);
    httpd_resp_set_hdr(req, "X-Height", h);
    esp_err_t r = httpd_resp_send(req, (const char *)f.data, f.info.len);
    pv2_frames_release(&f);
    return r;
}

// -- input -------------------------------------------------------------------
// The host waits for the reply in silence, so anything readable on the socket
// mid-batch (a TLS close, a reset) means it has given up: stop typing.
static bool host_still_waiting(void *ctx) {
    int fd = httpd_req_to_sockfd((httpd_req_t *)ctx);
    char b;
    int r = recv(fd, &b, 1, MSG_PEEK | MSG_DONTWAIT);
    return r < 0 && (errno == EAGAIN || errno == EWOULDBLOCK);
}

// PV3I: is the frame the host planned on still known, fresh enough and (if asked) still on screen?
static pv3_guard_t frame_guard(const pv3_head_t *head, uint32_t *newest_seq) {
    pv3_seen_t seen = {0};
    seen.known = pv2_frames_seen(head->planned_seq, &seen.crc, &seen.captured_us, newest_seq, &seen.newest_crc);
    return pv3_guard(head, &seen, esp_timer_get_time());
}

static void input_task(void *arg) {
    static uint8_t body[PV3_HEAD_BYTES + PV2_MAX_STEPS * PV2_STEP_BYTES + 4];
    static pv2_step_t steps[PV2_MAX_STEPS];
    for (;;) {
        input_job_t job;
        xQueueReceive(input_jobs, &job, portMAX_DELAY);
        httpd_req_t *req = job.req;
        char out[160];
        size_t len = req->content_len, n = 0;
        if (len > sizeof body || !recv_all(req, body, len)) {
            // The body wasn't read: close, or its bytes would be parsed as the next request.
            httpd_sess_trigger_close(req->handle, httpd_req_to_sockfd(req));
            fail(req, "400 Bad Request", "{\"done\":0,\"total\":0,\"error\":\"bad_length\"}");
        } else {
            pv3_head_t head;
            bool v3 = len >= 4 && !memcmp(body, "PV3I", 4);
            pv2_err_t err = v3 ? pv2_input_parse_v3(body, len, steps, PV2_MAX_STEPS, &n, &head)
                               : pv2_input_parse(body, len, steps, PV2_MAX_STEPS, &n);
            uint32_t newest = 0;
            pv3_guard_t guard = err == PV2_OK && v3 ? frame_guard(&head, &newest) : PV3_FRESH;
            if (err != PV2_OK) {
                snprintf(out, sizeof out, "{\"done\":0,\"total\":0,\"error\":\"%s\"}", pv2_err_name(err));
                fail(req, "400 Bad Request", out);
            } else if (guard != PV3_FRESH) {
                // Nothing was sent: the host looks again and plans on the newest frame.
                snprintf(out, sizeof out, "{\"done\":0,\"total\":%u,\"error\":\"%s\",\"newest_seq\":%lu}",
                         (unsigned)n, guard == PV3_STALE_FRAME ? "stale_frame" : "screen_changed",
                         (unsigned long)newest);
                fail(req, "409 Conflict", out);
            } else {
                const char *why;
                size_t done = pv2_promicro_run(steps, n, job.stop_gen, host_still_waiting, req, &why);
                snprintf(out, sizeof out, "{\"done\":%u,\"total\":%u,\"error\":\"%s\",\"newest_seq\":%lu}",
                         (unsigned)done, (unsigned)n, why, (unsigned long)pv2_frames_newest_seq());
                json(req, out);
            }
        }
        httpd_req_async_handler_complete(req);
    }
}

static esp_err_t input(httpd_req_t *req) {
    if (!authorized(req)) return deny(req);
    if (uxQueueSpacesAvailable(input_jobs) == 0)
        return fail(req, "409 Conflict", "{\"done\":0,\"total\":0,\"error\":\"busy\"}");
    // Read the stop count here, on the httpd task, where /v2/input/stop also runs: a stop
    // that arrives after this batch was accepted cancels it, even before it starts.
    input_job_t job = {.req = NULL, .stop_gen = pv2_promicro_stop_gen()};
    if (httpd_req_async_handler_begin(req, &job.req) != ESP_OK) return ESP_FAIL;
    if (xQueueSend(input_jobs, &job, 0) != pdTRUE) {
        fail(job.req, "409 Conflict", "{\"done\":0,\"total\":0,\"error\":\"busy\"}");
        httpd_req_async_handler_complete(job.req);
    }
    return ESP_OK;
}

static esp_err_t input_stop(httpd_req_t *req) {
    if (!authorized(req)) return deny(req);
    return json(req, pv2_promicro_stop() ? "{\"released\":true}" : "{\"released\":false}");
}

static esp_err_t input_alive(httpd_req_t *req) {
    if (!authorized(req)) return deny(req);
    pv2_promicro_alive();
    return json(req, "{\"released\":false,\"alive\":true}");
}

void pv2_http_start(pv2_settings_t *s) {
    cfg = s;
    const esp_timer_create_args_t ta = {.callback = restart_now, .name = "pv3-restart"};
    ESP_ERROR_CHECK(esp_timer_create(&ta, &restart_timer));
    input_jobs = xQueueCreate(1, sizeof(input_job_t));
    configASSERT(input_jobs);
    xTaskCreate(input_task, "pv2-input", 6144, NULL, 6, NULL);
    httpd_ssl_config_t conf = HTTPD_SSL_CONFIG_DEFAULT();
    conf.servercert = (const uint8_t *)s->cert_pem;
    conf.servercert_len = strlen(s->cert_pem) + 1;
    conf.prvtkey_pem = (const uint8_t *)s->key_pem;
    conf.prvtkey_len = strlen(s->key_pem) + 1;
    // Streams + the host's batch link + its control link + one spare for the next connect.
    conf.httpd.max_open_sockets = CONFIG_PV2_STREAM_CLIENTS + 3;
    conf.httpd.lru_purge_enable = true;
    conf.httpd.max_uri_handlers = 10;
    conf.httpd.send_wait_timeout = 2;     // a slow /v2/frame client can't hold the httpd task (and a stop) long
    if (conf.httpd.stack_size < 10240) conf.httpd.stack_size = 10240;   // the TLS handshake runs on this stack
    httpd_handle_t server = NULL;
    ESP_ERROR_CHECK(httpd_ssl_start(&server, &conf));
    const httpd_uri_t routes[] = {
        {.uri = "/v2/features", .method = HTTP_GET, .handler = features},
        {.uri = "/v2/config", .method = HTTP_GET, .handler = config_get},
        {.uri = "/v2/config", .method = HTTP_POST, .handler = config_post},
        {.uri = "/v2/stream", .method = HTTP_GET, .handler = stream},
        {.uri = "/v2/frame", .method = HTTP_GET, .handler = frame},
        {.uri = "/v2/input", .method = HTTP_POST, .handler = input},
        {.uri = "/v2/input/stop", .method = HTTP_POST, .handler = input_stop},
        {.uri = "/v2/input/alive", .method = HTTP_POST, .handler = input_alive},
    };
    for (size_t i = 0; i < sizeof routes / sizeof *routes; i++) httpd_register_uri_handler(server, &routes[i]);
    ESP_LOGI(TAG, "HTTPS up");
}
