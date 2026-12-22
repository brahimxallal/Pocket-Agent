#include "pv2_wire.h"
#include <stdio.h>
#include <string.h>

uint32_t pv2_crc32(const uint8_t *p, size_t n) {
    uint32_t v = 0xffffffffu;
    while (n--) { v ^= *p++; for (int i = 0; i < 8; i++) v = (v >> 1) ^ ((v & 1) ? 0xedb88320u : 0); }
    return ~v;
}

static uint32_t get32(const uint8_t *p) { return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3]; }
static void put32(uint8_t *p, uint32_t v) { for (int i = 3; i >= 0; i--) { p[i] = (uint8_t)v; v >>= 8; } }

const char *pv2_err_name(pv2_err_t e) {
    static const char *names[] = {"ok", "bad_length", "bad_magic", "bad_crc", "bad_count", "bad_step", "bad_duration", "bad_header"};
    return (unsigned)e < sizeof names / sizeof *names ? names[e] : "bad";
}

static bool valid_report(const uint8_t *d) {
    if (d[1] || (d[8] & ~7) || d[9] == 0x80 || d[10] == 0x80 || d[11] == 0x80) return false;
    for (int i = 2; i < 8; i++) {
        if (d[i] && (d[i] < 4 || d[i] > 0x73)) return false;
        for (int j = 2; j < i; j++) if (d[i] && d[i] == d[j]) return false;
    }
    return true;
}

static bool valid_absolute(const uint8_t *d) {
    if ((d[0] & 0x80) || (d[2] & 0x80)) return false;
    for (int i = 4; i < 12; i++) if (d[i]) return false;
    return true;
}

static uint16_t get16(const uint8_t *p) { return (uint16_t)(p[0] << 8 | p[1]); }

// Shared by PV2I and PV3I: the count, the length, the CRC, then every step, before any runs.
static pv2_err_t parse_steps(const uint8_t *buf, size_t len, size_t head, pv2_step_t *steps, size_t max,
                             size_t *count) {
    size_t n = get16(buf + head - 2);
    if (n == 0 || n > PV2_MAX_STEPS || n > max) return PV2_BAD_COUNT;
    if (len != head + n * PV2_STEP_BYTES + 4) return PV2_BAD_LENGTH;
    if (pv2_crc32(buf, len - 4) != get32(buf + len - 4)) return PV2_BAD_CRC;
    const uint8_t *p = buf + head;
    uint32_t total_ms = 0;
    for (size_t i = 0; i < n; i++, p += PV2_STEP_BYTES) {
        pv2_step_t s = {.op = p[0], .delay_ms = get16(p + 1)};
        memcpy(s.data, p + 3, 12);
        total_ms += s.delay_ms;
        if (total_ms > PV2_MAX_BATCH_MS) return PV2_BAD_DURATION;
        bool ok = s.delay_ms <= PV2_MAX_STEP_MS &&
                  ((s.op == PV2_REPORT && valid_report(s.data)) || (s.op == PV2_ABSOLUTE && valid_absolute(s.data)));
        if (!ok) return PV2_BAD_STEP;
        steps[i] = s;
    }
    *count = n;
    return PV2_OK;
}

pv2_err_t pv2_input_parse(const uint8_t *buf, size_t len, pv2_step_t *steps, size_t max, size_t *count) {
    *count = 0;
    if (len < 10) return PV2_BAD_LENGTH;
    if (memcmp(buf, "PV2I", 4)) return PV2_BAD_MAGIC;
    return parse_steps(buf, len, 6, steps, max, count);
}

pv2_err_t pv2_input_parse_v3(const uint8_t *buf, size_t len, pv2_step_t *steps, size_t max, size_t *count,
                             pv3_head_t *head) {
    *count = 0;
    if (len < PV3_HEAD_BYTES + 4) return PV2_BAD_LENGTH;
    if (memcmp(buf, "PV3I", 4)) return PV2_BAD_MAGIC;
    pv2_err_t err = parse_steps(buf, len, PV3_HEAD_BYTES, steps, max, count);
    if (err != PV2_OK) return err;
    // Unknown flags or a used reserved byte: a newer host, refuse rather than half-honour it.
    if ((buf[10] & ~PV3_REQUIRE_UNCHANGED) || buf[11]) { *count = 0; return PV2_BAD_HEADER; }
    *head = (pv3_head_t){.planned_seq = get32(buf + 4), .max_age_ms = get16(buf + 8), .flags = buf[10]};
    return PV2_OK;
}

pv3_guard_t pv3_guard(const pv3_head_t *head, const pv3_seen_t *seen, int64_t now_us) {
    if (!seen->known) return PV3_STALE_FRAME;
    if (head->max_age_ms && now_us - seen->captured_us > (int64_t)head->max_age_ms * 1000) return PV3_STALE_FRAME;
    if ((head->flags & PV3_REQUIRE_UNCHANGED) && seen->newest_crc != seen->crc) return PV3_SCREEN_CHANGED;
    return PV3_FRESH;
}

void pv2_pm_encode(uint8_t op, uint32_t session, uint32_t seq, const uint8_t data[12], uint8_t out[PV2_PM_SIZE]) {
    out[0] = 0xaa; out[1] = 0x55; out[2] = 2; out[3] = op;
    put32(out + 4, session); put32(out + 8, seq);
    memcpy(out + 12, data, 12);
    put32(out + 24, pv2_crc32(out, 24));
}

bool pv2_pm_ack(const uint8_t pkt[PV2_PM_SIZE], uint8_t op, uint32_t session, uint32_t seq,
                uint8_t *status, uint8_t data[12]) {
    if (pkt[0] != 0xaa || pkt[1] != 0x55 || pkt[2] != 2) return false;
    if (pv2_crc32(pkt, 24) != get32(pkt + 24)) return false;
    if (pkt[3] != (uint8_t)(op | 0x80) || get32(pkt + 4) != session || get32(pkt + 8) != seq) return false;
    if (status) *status = pkt[12];
    if (data) memcpy(data, pkt + 12, 12);
    return true;
}

bool pv2_report_held(const uint8_t d[12]) {
    if (d[0] || (d[8] & 7)) return true;
    for (int i = 2; i < 8; i++) if (d[i]) return true;
    return false;
}

bool pv2_pm_absolute(const uint8_t d[12]) {
    if (d[0] != 0 || d[1] != 1 || (d[2] & ~1)) return false;
    for (int i = 3; i < 12; i++) if (d[i]) return false;
    return d[2] & 1;
}

size_t pv2_part_header(char *out, size_t n, size_t jpeg_len, uint32_t seq, uint32_t crc,
                       int64_t captured_us, unsigned width, unsigned height, bool same) {
    // Starts with the CRLF that ends the previous part, so a part is two writes: this and the JPEG.
    int w = same
        ? snprintf(out, n,
                   "\r\n--frame\r\nContent-Type: image/jpeg\r\nContent-Length: 0\r\nX-Same: 1\r\nX-Seq: %lu\r\n"
                   "X-Crc: %08lx\r\nX-Captured-Us: %lld\r\n\r\n",
                   (unsigned long)seq, (unsigned long)crc, (long long)captured_us)
        : snprintf(out, n,
                   "\r\n--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %u\r\nX-Seq: %lu\r\nX-Crc: %08lx\r\n"
                   "X-Captured-Us: %lld\r\nX-Width: %u\r\nX-Height: %u\r\n\r\n",
                   (unsigned)jpeg_len, (unsigned long)seq, (unsigned long)crc, (long long)captured_us, width, height);
    return w < 0 || (size_t)w >= n ? 0 : (size_t)w;
}
