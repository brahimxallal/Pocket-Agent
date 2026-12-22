// Everything that changes between setups lives in flash (NVS namespace "pv2"),
// never in code. Kconfig only gives the first-boot defaults.
#pragma once
#include <stdbool.h>
#include <stdint.h>

// How the dongle is driven. "vga" is the V2/V3 path: any UVC device, the mode in width/height/fps.
// "720p" and "1080p" use the MS2109 "D7" RAM hook (pv3_d7.c) and the 700-byte isochronous endpoint.
typedef enum { PV3_PROFILE_VGA = 0, PV3_PROFILE_720P = 1, PV3_PROFILE_1080P = 2 } pv3_profile_t;
const char *pv3_profile_name(pv3_profile_t p);
bool pv3_profile_parse(const char *name, pv3_profile_t *out);

typedef struct {
    char ssid[33], pass[65], hostname[33];
    char token[65];             // bearer token the host must send
    char *cert_pem, *key_pem;   // TLS identity, provisioned once
    pv3_profile_t profile;      // capture profile, see above
    uint8_t d7_usb_fps;         // D7 profiles: USB frame interval (5, 10, 15, 20); 0 = the profile's default
    uint8_t d7_raster;          // D7 profiles: the dongle's raster timing (2, 5, 10, 15, 20); 0 = default
    uint16_t width, height;     // MJPEG mode asked from the dongle (vga profile, or a non-D7 dongle)
    uint8_t fps;                // USB frame interval asked from the dongle
    uint8_t stream_max_fps;     // cap on frames pushed per second
    bool skip_unchanged;        // drop frames whose CRC matches the previous one
    uint8_t uart_tx, uart_rx;
    uint32_t uart_baud;
    uint16_t hold_timeout_ms;   // release held keys after this long without word from the host
} pv2_settings_t;

// Load, then clamp every number to its allowed range: a bad value in flash never crashes the board.
void pv2_settings_load(pv2_settings_t *s);
bool pv2_settings_provisioned(const pv2_settings_t *s);
// Apply the JSON object's known numeric/bool fields, store them, and say which changed.
// Secrets are never read back or changed over the network.
bool pv2_settings_update_json(pv2_settings_t *s, const char *json, bool *capture_changed);
// The D7 timing a profile runs with, after its defaults are filled in.
unsigned pv3_d7_usb_fps(const pv2_settings_t *s);
unsigned pv3_d7_raster(const pv2_settings_t *s);
int pv2_settings_to_json(const pv2_settings_t *s, char *out, int n);
