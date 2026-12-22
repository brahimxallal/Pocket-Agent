// The answer MAC: HMAC-SHA256(key = 32-byte approval key,
//                             msg = "pocket-v3/answer|" + id + "|" + ("yes" | "no") + "|" + digest),
// lowercase hex. digest is the ask's 16-hex text digest (gate_proto.h).
// host_check/answer_mac.py computes the same thing.
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"

#define GATE_MAC_HEX_LEN 64

esp_err_t gate_answer_mac(const uint8_t key[32], const char *id, bool ok, const char *digest,
                          char out[GATE_MAC_HEX_LEN + 1]);
// Known-answer check (the same vectors answer_mac.py prints). True when all match.
bool gate_mac_selftest(void);
