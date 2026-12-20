// Reads lines "seq cmd payload_hex bridge_frame_hex" and checks each bridge frame against the
// firmware's own frame builder (make_frame, verbatim from tests/native/firmware_contracts.cpp)
// and against the firmware's STOP detector. Prints one result line per input line.
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#include "stop_preemption.h"

static size_t make_frame(uint8_t *out, uint16_t seq, uint8_t cmd, const uint8_t *payload,
                         uint8_t len) {
    out[0] = SYNC_0;
    out[1] = SYNC_1;
    out[2] = static_cast<uint8_t>(seq >> 8);
    out[3] = static_cast<uint8_t>(seq & 0xFF);
    out[4] = cmd;
    out[5] = len;
    if (len > 0) std::memcpy(&out[6], payload, len);
    const uint32_t crc = crc32_ieee(out, 6 + static_cast<size_t>(len));
    out[6 + len] = static_cast<uint8_t>(crc >> 24);
    out[6 + len + 1] = static_cast<uint8_t>(crc >> 16);
    out[6 + len + 2] = static_cast<uint8_t>(crc >> 8);
    out[6 + len + 3] = static_cast<uint8_t>(crc);
    return 6 + static_cast<size_t>(len) + 4;
}

static std::vector<uint8_t> unhex(const char *s) {
    std::vector<uint8_t> out;
    if (std::strcmp(s, "-") == 0) return out;
    for (size_t i = 0; s[i] && s[i + 1]; i += 2) {
        unsigned v = 0;
        std::sscanf(s + i, "%2x", &v);
        out.push_back(static_cast<uint8_t>(v));
    }
    return out;
}

int main() {
    char payload_hex[1024], frame_hex[1200];
    unsigned seq = 0, cmd = 0;
    int bad = 0, n = 0;
    while (std::scanf("%u %u %1023s %1199s", &seq, &cmd, payload_hex, frame_hex) == 4) {
        const std::vector<uint8_t> payload = unhex(payload_hex);
        const std::vector<uint8_t> bridge = unhex(frame_hex);
        uint8_t ref[pockethid_stop::kDatagramBytes];
        const size_t len = make_frame(ref, static_cast<uint16_t>(seq), static_cast<uint8_t>(cmd),
                                      payload.data(), static_cast<uint8_t>(payload.size()));
        const bool same = len == bridge.size() && std::memcmp(ref, bridge.data(), len) == 0;
        const bool header = pockethid_stop::has_frame_header(bridge.data(), bridge.size());
        const bool stop = pockethid_stop::is_stop_frame(bridge.data(), bridge.size());
        const bool want_stop = cmd == CMD_EMERGENCY_STOP || cmd == CMD_EMERGENCY_STOP_LEGACY;
        const bool seq_ok = pockethid_stop::frame_seq(bridge.data()) == seq;
        const bool ok = same && header && stop == want_stop && seq_ok;
        bad += ok ? 0 : 1;
        n++;
        std::printf("%s seq=%u cmd=0x%02X same=%d header=%d stop=%d\n", ok ? "PASS" : "FAIL", seq, cmd,
                    same, header, stop);
    }
    std::printf("%d frames, %d failures\n", n, bad);
    return bad ? 1 : 0;
}
