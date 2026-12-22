// Everything that changes between setups lives in flash (NVS namespace "pocket"), never in
// code. Kconfig only gives first-boot pin defaults. tools/make_settings.py writes the CSV.
#pragma once
#include <stdbool.h>
#include <stdint.h>

#define GATE_PIN_NONE 0xFF
#define GATE_KEY_LEN 32
#define GATE_MIN_TOKEN 32       // shortest WebSocket token the host accepts

typedef struct {
    char ssid[33], pass[65];
    char url[128];              // wss://host:port/ (ws:// only with allow_plain)
    char *host_cert;            // the host's self-signed certificate (PEM): the only one wss trusts
    bool allow_plain;           // let ws:// through (off by default: the link carries approvals)
    char token[97];             // bearer token the host checks
    char hostname[33];
    uint8_t key[GATE_KEY_LEN];  // approval key, signs every answer
    bool key_ok;                // false: the node shows asks but can approve nothing
    uint8_t sda, scl, button, led;  // led may be GATE_PIN_NONE
    uint8_t oled_addr;
    bool flip;                  // rotate the picture 180 degrees
} gate_settings_t;

// Load, then check every value; a bad value in flash falls back to its default and never crashes.
void gate_settings_load(gate_settings_t *s);
// Wi-Fi, host URL and token present and sane, and the link can be trusted.
bool gate_settings_net_ok(const gate_settings_t *s);
// Why the node stays offline, in a few words for the screen; NULL when gate_settings_net_ok.
const char *gate_settings_net_problem(const gate_settings_t *s);
