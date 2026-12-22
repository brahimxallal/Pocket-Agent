#include "pv2_settings.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "cJSON.h"
#include "nvs.h"
#include "sdkconfig.h"

static void get_str(nvs_handle_t h, const char *key, char *out, size_t n) {
    size_t len = n;
    if (nvs_get_str(h, key, out, &len) != ESP_OK) out[0] = 0;
}

static char *get_blob_str(nvs_handle_t h, const char *key) {
    size_t len = 0;
    if (nvs_get_str(h, key, NULL, &len) != ESP_OK || len == 0) return NULL;
    char *p = malloc(len);
    if (p && nvs_get_str(h, key, p, &len) != ESP_OK) { free(p); return NULL; }
    return p;
}

const char *pv3_profile_name(pv3_profile_t p) {
    return p == PV3_PROFILE_720P ? "720p" : p == PV3_PROFILE_1080P ? "1080p" : "vga";
}

bool pv3_profile_parse(const char *name, pv3_profile_t *out) {
    static const pv3_profile_t all[] = {PV3_PROFILE_VGA, PV3_PROFILE_720P, PV3_PROFILE_1080P};
    for (size_t i = 0; name && i < sizeof all / sizeof *all; i++)
        if (!strcmp(name, pv3_profile_name(all[i]))) { *out = all[i]; return true; }
    return false;
}

// The rates the D7 hook knows (V1's d7_request_mode). 0 means "the profile's default".
static bool d7_usb_ok(unsigned v) { return v == 0 || v == 5 || v == 10 || v == 15 || v == 20; }
static bool d7_raster_ok(unsigned v) { return v == 0 || v == 2 || v == 5 || v == 10 || v == 15 || v == 20; }

// 720p: USB interval 10 and raster 10, which the research picked as the agent default (about 8 FPS
// is what Full Speed carries at 720p). 1080p: the V1 profile measured on the board, USB 10 raster 2.
unsigned pv3_d7_usb_fps(const pv2_settings_t *s) { return s->d7_usb_fps ? s->d7_usb_fps : 10; }
unsigned pv3_d7_raster(const pv2_settings_t *s) {
    return s->d7_raster ? s->d7_raster : s->profile == PV3_PROFILE_1080P ? 2 : 10;
}

#define LIMIT(v, lo, hi, def) do { if ((v) < (lo) || (v) > (hi)) (v) = (def); } while (0)

// Free GPIOs on an N16R8 module. Left out: 0/3/45/46 (strapping: a Pro Micro TX idling
// high on 45 would set the flash voltage to 1.8 V), 19/20 (USB to the dongle), 22-25
// (don't exist), 26-37 (flash and octal PSRAM), 43/44 (the console UART).
static bool pin_ok(unsigned p) {
    static const uint8_t ok[] = {1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 21, 38, 39, 40, 41, 42, 47, 48};
    for (size_t i = 0; i < sizeof ok; i++) if (ok[i] == p) return true;
    return false;
}

static void clamp(pv2_settings_t *s) {
    if (s->profile > PV3_PROFILE_1080P) s->profile = CONFIG_PV3_DEFAULT_PROFILE;
    if (!d7_usb_ok(s->d7_usb_fps)) s->d7_usb_fps = 0;
    if (!d7_raster_ok(s->d7_raster)) s->d7_raster = 0;
    LIMIT(s->width, 160, 1920, CONFIG_PV2_DEFAULT_WIDTH);
    LIMIT(s->height, 120, 1080, CONFIG_PV2_DEFAULT_HEIGHT);
    LIMIT(s->fps, 1, 60, CONFIG_PV2_DEFAULT_FPS);
    LIMIT(s->stream_max_fps, 1, 60, CONFIG_PV2_DEFAULT_STREAM_MAX_FPS);
    LIMIT(s->uart_baud, 9600, 2000000, CONFIG_PV2_UART_BAUD);
    LIMIT(s->hold_timeout_ms, 300, 2000, CONFIG_PV2_HOLD_TIMEOUT_MS);
    if (!pin_ok(s->uart_tx) || !pin_ok(s->uart_rx) || s->uart_tx == s->uart_rx) {
        s->uart_tx = CONFIG_PV2_UART_TX;
        s->uart_rx = CONFIG_PV2_UART_RX;
    }
}

void pv2_settings_load(pv2_settings_t *s) {
    memset(s, 0, sizeof *s);
    s->profile = CONFIG_PV3_DEFAULT_PROFILE;
    s->width = CONFIG_PV2_DEFAULT_WIDTH; s->height = CONFIG_PV2_DEFAULT_HEIGHT;
    s->fps = CONFIG_PV2_DEFAULT_FPS; s->stream_max_fps = CONFIG_PV2_DEFAULT_STREAM_MAX_FPS;
    s->skip_unchanged = true;
    s->uart_tx = CONFIG_PV2_UART_TX; s->uart_rx = CONFIG_PV2_UART_RX; s->uart_baud = CONFIG_PV2_UART_BAUD;
    s->hold_timeout_ms = CONFIG_PV2_HOLD_TIMEOUT_MS;
    snprintf(s->hostname, sizeof s->hostname, "pocket-capture");
    nvs_handle_t h;
    if (nvs_open("pv2", NVS_READONLY, &h) != ESP_OK) return;
    get_str(h, "ssid", s->ssid, sizeof s->ssid);
    get_str(h, "pass", s->pass, sizeof s->pass);
    get_str(h, "token", s->token, sizeof s->token);
    char host[33];
    get_str(h, "hostname", host, sizeof host);
    if (host[0]) snprintf(s->hostname, sizeof s->hostname, "%s", host);
    s->cert_pem = get_blob_str(h, "cert");
    s->key_pem = get_blob_str(h, "key");
    uint8_t profile;
    if (nvs_get_u8(h, "profile", &profile) == ESP_OK) s->profile = (pv3_profile_t)profile;
    nvs_get_u8(h, "d7_fps", &s->d7_usb_fps);
    nvs_get_u8(h, "d7_raster", &s->d7_raster);
    nvs_get_u16(h, "width", &s->width);
    nvs_get_u16(h, "height", &s->height);
    nvs_get_u8(h, "fps", &s->fps);
    nvs_get_u8(h, "max_fps", &s->stream_max_fps);
    uint8_t skip;
    if (nvs_get_u8(h, "skip", &skip) == ESP_OK) s->skip_unchanged = skip;
    nvs_get_u8(h, "uart_tx", &s->uart_tx);
    nvs_get_u8(h, "uart_rx", &s->uart_rx);
    nvs_get_u32(h, "baud", &s->uart_baud);
    nvs_get_u16(h, "hold_ms", &s->hold_timeout_ms);
    nvs_close(h);
    clamp(s);
}

bool pv2_settings_provisioned(const pv2_settings_t *s) {
    return s->ssid[0] && strlen(s->token) >= 32 && s->cert_pem && s->key_pem;
}

// 1: set and in range, 0: absent, -1: present but wrong. A wrong value refuses the whole update.
static int num(cJSON *root, const char *name, int lo, int hi, int *out) {
    cJSON *v = cJSON_GetObjectItemCaseSensitive(root, name);
    if (!v) return 0;
    if (!cJSON_IsNumber(v) || v->valuedouble != (double)v->valueint || v->valueint < lo || v->valueint > hi) return -1;
    *out = v->valueint;
    return 1;
}

bool pv2_settings_update_json(pv2_settings_t *s, const char *json, bool *capture_changed) {
    cJSON *root = cJSON_Parse(json);
    if (!cJSON_IsObject(root)) { cJSON_Delete(root); return false; }
    static const char *known[] = {"width", "height", "fps", "stream_max_fps", "skip_unchanged", "hold_timeout_ms",
                                  "capture_profile", "d7_usb_fps", "d7_raster"};
    for (cJSON *it = root->child; it; it = it->next) {
        bool ok = false;
        for (size_t i = 0; i < sizeof known / sizeof *known; i++) ok |= it->string && !strcmp(it->string, known[i]);
        if (!ok) { cJSON_Delete(root); return false; }        // secrets and pins are not settable over the network
    }
    pv2_settings_t n = *s;
    int v, r = 0, bad = 0;
    if ((r = num(root, "width", 160, 1920, &v)) > 0) n.width = v; else bad |= r < 0;
    if ((r = num(root, "height", 120, 1080, &v)) > 0) n.height = v; else bad |= r < 0;
    if ((r = num(root, "fps", 1, 60, &v)) > 0) n.fps = v; else bad |= r < 0;
    if ((r = num(root, "stream_max_fps", 1, 60, &v)) > 0) n.stream_max_fps = v; else bad |= r < 0;
    if ((r = num(root, "hold_timeout_ms", 300, 2000, &v)   /* above the host keep-alive */) > 0) n.hold_timeout_ms = v; else bad |= r < 0;
    if ((r = num(root, "d7_usb_fps", 0, 20, &v)) > 0 && d7_usb_ok(v)) n.d7_usb_fps = v; else bad |= r != 0;
    if ((r = num(root, "d7_raster", 0, 20, &v)) > 0 && d7_raster_ok(v)) n.d7_raster = v; else bad |= r != 0;
    cJSON *prof = cJSON_GetObjectItemCaseSensitive(root, "capture_profile");
    if (prof && !(cJSON_IsString(prof) && pv3_profile_parse(prof->valuestring, &n.profile))) bad = 1;
    cJSON *skip = cJSON_GetObjectItemCaseSensitive(root, "skip_unchanged");
    if (skip && !cJSON_IsBool(skip)) bad = 1;
    if (cJSON_IsBool(skip)) n.skip_unchanged = cJSON_IsTrue(skip);
    cJSON_Delete(root);
    if (bad) return false;
    bool changed = n.width != s->width || n.height != s->height || n.fps != s->fps ||
                   n.stream_max_fps != s->stream_max_fps || n.skip_unchanged != s->skip_unchanged ||
                   n.hold_timeout_ms != s->hold_timeout_ms || n.profile != s->profile ||
                   n.d7_usb_fps != s->d7_usb_fps || n.d7_raster != s->d7_raster;
    *capture_changed = n.width != s->width || n.height != s->height || n.fps != s->fps ||
                       n.profile != s->profile || n.d7_usb_fps != s->d7_usb_fps || n.d7_raster != s->d7_raster;
    if (!changed) return true;                 // don't wear the flash for nothing
    nvs_handle_t h;
    if (nvs_open("pv2", NVS_READWRITE, &h) != ESP_OK) return false;
    nvs_set_u16(h, "width", n.width); nvs_set_u16(h, "height", n.height);
    nvs_set_u8(h, "fps", n.fps); nvs_set_u8(h, "max_fps", n.stream_max_fps);
    nvs_set_u8(h, "skip", n.skip_unchanged); nvs_set_u16(h, "hold_ms", n.hold_timeout_ms);
    nvs_set_u8(h, "profile", (uint8_t)n.profile);
    nvs_set_u8(h, "d7_fps", n.d7_usb_fps); nvs_set_u8(h, "d7_raster", n.d7_raster);
    bool ok = nvs_commit(h) == ESP_OK;
    nvs_close(h);
    if (!ok) return false;
    char *cert = s->cert_pem, *key = s->key_pem;
    *s = n; s->cert_pem = cert; s->key_pem = key;
    return true;
}

int pv2_settings_to_json(const pv2_settings_t *s, char *out, int n) {
    return snprintf(out, n,
                    "{\"hostname\":\"%s\",\"capture_profile\":\"%s\",\"d7_usb_fps\":%u,\"d7_raster\":%u,"
                    "\"width\":%u,\"height\":%u,\"fps\":%u,\"stream_max_fps\":%u,"
                    "\"skip_unchanged\":%s,\"uart_baud\":%lu,\"hold_timeout_ms\":%u}",
                    s->hostname, pv3_profile_name(s->profile), pv3_d7_usb_fps(s), pv3_d7_raster(s),
                    s->width, s->height, s->fps, s->stream_max_fps,
                    s->skip_unchanged ? "true" : "false", (unsigned long)s->uart_baud, s->hold_timeout_ms);
}
