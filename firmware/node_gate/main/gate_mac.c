#include "gate_mac.h"
#include <stdio.h>
#include <string.h>
#include "esp_log.h"
#include "mbedtls/md.h"
#include "sdkconfig.h"

esp_err_t gate_answer_mac(const uint8_t key[32], const char *id, bool ok, const char *digest,
                          char out[GATE_MAC_HEX_LEN + 1]) {
    char msg[96];
    int n = snprintf(msg, sizeof msg, "pocket-v3/answer|%s|%s|%s", id, ok ? "yes" : "no", digest);
    if (n < 0 || n >= (int)sizeof msg) return ESP_ERR_INVALID_ARG;
    const mbedtls_md_info_t *md = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    if (!md) return ESP_FAIL;
    uint8_t mac[32];
    if (mbedtls_md_hmac(md, key, 32, (const uint8_t *)msg, (size_t)n, mac) != 0) return ESP_FAIL;
    static const char hex[] = "0123456789abcdef";
    for (int i = 0; i < 32; i++) {
        out[i * 2] = hex[mac[i] >> 4];
        out[i * 2 + 1] = hex[mac[i] & 15];
    }
    out[GATE_MAC_HEX_LEN] = 0;
    memset(mac, 0, sizeof mac);
    return ESP_OK;
}

#if CONFIG_GATE_HMAC_SELFTEST
static const char *TAG = "gate-mac";

// Keys: k0 = bytes 0x00..0x1f, k1 = 32 x 0xff. Printed by host_check/answer_mac.py.
static const struct {
    int key;
    const char *id;
    bool ok;
    const char *digest;
    const char *mac;
} VECTORS[] = {
#include "gate_mac_vectors.inc"
};

bool gate_mac_selftest(void) {
    uint8_t keys[2][32];
    for (int i = 0; i < 32; i++) { keys[0][i] = (uint8_t)i; keys[1][i] = 0xFF; }
    bool all = true;
    for (size_t i = 0; i < sizeof VECTORS / sizeof *VECTORS; i++) {
        char got[GATE_MAC_HEX_LEN + 1];
        bool ok = gate_answer_mac(keys[VECTORS[i].key], VECTORS[i].id, VECTORS[i].ok, VECTORS[i].digest, got) == ESP_OK &&
                  !strcmp(got, VECTORS[i].mac);
        if (!ok) ESP_LOGE(TAG, "vector %u failed", (unsigned)i);
        all &= ok;
    }
    ESP_LOGI(TAG, "self-test %s (%u vectors)", all ? "passed" : "FAILED", (unsigned)(sizeof VECTORS / sizeof *VECTORS));
    return all;
}
#else
bool gate_mac_selftest(void) {
    return true;
}
#endif
