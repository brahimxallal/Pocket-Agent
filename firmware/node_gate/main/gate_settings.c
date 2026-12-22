#include "gate_settings.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "esp_log.h"
#include "nvs.h"
#include "sdkconfig.h"

static const char *TAG = "gate-set";

static void get_str(nvs_handle_t h, const char *key, char *out, size_t n) {
    size_t len = n;
    if (nvs_get_str(h, key, out, &len) != ESP_OK) out[0] = 0;
}

// Pins a SuperMini brings out. 18/19 are the USB pair and 11-17 the flash, so neither is allowed.
// 2, 8 and 9 are strapping pins: allowed (the prototype runs I2C on 8/9) but see the README.
static bool pin_ok(unsigned p) {
    return p <= 10 || p == 20 || p == 21;
}

// The pinned host certificate: one PEM certificate, nothing else (no key, no chain).
#define HOST_CERT_MAX 4000          // an NVS string's limit; a P-256 certificate is about 700 bytes
static const char PEM_BEGIN[] = "-----BEGIN CERTIFICATE-----";
static const char PEM_END[] = "-----END CERTIFICATE-----";

static char *load_cert(nvs_handle_t h) {
    size_t len = 0;
    if (nvs_get_str(h, "host_cert", NULL, &len) != ESP_OK || len < sizeof PEM_BEGIN || len > HOST_CERT_MAX) return NULL;
    char *p = malloc(len);
    if (!p) return NULL;
    if (nvs_get_str(h, "host_cert", p, &len) != ESP_OK) { free(p); return NULL; }
    const char *begin = strstr(p, PEM_BEGIN), *end = strstr(p, PEM_END);
    // Exactly one certificate: a second BEGIN would be a chain or a bundle, which a pin isn't.
    if (!begin || !end || end < begin || strstr(begin + 1, PEM_BEGIN)) {
        ESP_LOGW(TAG, "host_cert is not one PEM certificate: ignored");
        free(p);
        return NULL;
    }
    return p;
}

static bool printable(const char *s) {
    for (; *s; s++) if ((unsigned char)*s < 0x21 || (unsigned char)*s > 0x7E) return false;
    return true;
}

static void check_pins(gate_settings_t *s) {
    const uint8_t dsda = CONFIG_GATE_DEFAULT_SDA, dscl = CONFIG_GATE_DEFAULT_SCL, dbtn = CONFIG_GATE_DEFAULT_BUTTON;
    if (!pin_ok(s->sda) || !pin_ok(s->scl) || !pin_ok(s->button) ||
        s->sda == s->scl || s->button == s->sda || s->button == s->scl) {
        ESP_LOGW(TAG, "pins %u/%u/%u not usable, back to %u/%u/%u", s->sda, s->scl, s->button, dsda, dscl, dbtn);
        s->sda = dsda; s->scl = dscl; s->button = dbtn;
    }
    if (s->led != GATE_PIN_NONE &&
        (!pin_ok(s->led) || s->led == s->sda || s->led == s->scl || s->led == s->button)) {
        s->led = GATE_PIN_NONE;     // shares a pin with something that matters more: no LED
    }
    if (s->oled_addr != 0x3C && s->oled_addr != 0x3D) s->oled_addr = CONFIG_GATE_OLED_ADDR;
}

void gate_settings_load(gate_settings_t *s) {
    memset(s, 0, sizeof *s);
    s->sda = CONFIG_GATE_DEFAULT_SDA;
    s->scl = CONFIG_GATE_DEFAULT_SCL;
    s->button = CONFIG_GATE_DEFAULT_BUTTON;
    s->led = CONFIG_GATE_DEFAULT_LED < 0 ? GATE_PIN_NONE : (uint8_t)CONFIG_GATE_DEFAULT_LED;
    s->oled_addr = CONFIG_GATE_OLED_ADDR;
    snprintf(s->hostname, sizeof s->hostname, "pocket-gate");
    nvs_handle_t h;
    if (nvs_open("pocket", NVS_READONLY, &h) != ESP_OK) {
        ESP_LOGW(TAG, "no settings in flash");
        check_pins(s);
        return;
    }
    get_str(h, "ssid", s->ssid, sizeof s->ssid);
    get_str(h, "pass", s->pass, sizeof s->pass);
    get_str(h, "url", s->url, sizeof s->url);
    get_str(h, "token", s->token, sizeof s->token);
    char host[33];
    get_str(h, "hostname", host, sizeof host);
    if (host[0] && printable(host)) snprintf(s->hostname, sizeof s->hostname, "%s", host);
    s->host_cert = load_cert(h);
    uint8_t plain = 0;
    if (nvs_get_u8(h, "allow_plain", &plain) == ESP_OK) s->allow_plain = plain == 1;
    size_t klen = sizeof s->key;
    s->key_ok = nvs_get_blob(h, "appr_key", s->key, &klen) == ESP_OK && klen == GATE_KEY_LEN;
    if (!s->key_ok) memset(s->key, 0, sizeof s->key);
    nvs_get_u8(h, "sda", &s->sda);
    nvs_get_u8(h, "scl", &s->scl);
    nvs_get_u8(h, "button", &s->button);
    nvs_get_u8(h, "led", &s->led);
    nvs_get_u8(h, "oled_addr", &s->oled_addr);
    uint8_t flip = 0;
    if (nvs_get_u8(h, "flip", &flip) == ESP_OK) s->flip = flip != 0;
    nvs_close(h);
    check_pins(s);
    if (!printable(s->token)) s->token[0] = 0;   // a CR or LF here would let it write extra headers
    ESP_LOGI(TAG, "sda %u scl %u button %u led %s key %s host cert %s%s", s->sda, s->scl, s->button,
             s->led == GATE_PIN_NONE ? "none" : "set", s->key_ok ? "loaded" : "MISSING",
             s->host_cert ? "pinned" : "none", s->allow_plain ? ", plain ws allowed" : "");
}

const char *gate_settings_net_problem(const gate_settings_t *s) {
    bool plain = !strncmp(s->url, "ws://", 5), tls = !strncmp(s->url, "wss://", 6);
    if (!s->ssid[0] || !(plain || tls) || !printable(s->url) || !s->token[0])
        return "No settings in flash. Run tools/make_settings.py (see README).";
    // The host refuses a token under 32 characters, so don't try with one.
    if (strlen(s->token) < GATE_MIN_TOKEN) return "Token under 32 characters. Rerun tools/make_settings.py.";
    // Approvals and the token travel on this link: plain ws:// only when asked for in so many words.
    if (plain && !s->allow_plain) return "ws:// refused. Use wss:// with --host-cert, or set allow_plain.";
    if (tls && !s->host_cert) return "wss:// needs the host certificate. Run make_settings.py --host-cert.";
    return NULL;
}

bool gate_settings_net_ok(const gate_settings_t *s) { return gate_settings_net_problem(s) == NULL; }
