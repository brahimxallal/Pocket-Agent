// Pure wire formats, no ESP-IDF: built into the firmware and into the host test.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define PV2_MAX_STEPS 256           // the host cuts longer input into batches
#define PV2_STEP_BYTES 15
#define PV2_MAX_STEP_MS 1000        // longest pause after one report (waits run on the host)
#define PV2_MAX_BATCH_MS 3000       // longest batch: a stop never waits behind more than this
#define PV2_REPORT 2
#define PV2_ABSOLUTE 4

typedef struct { uint8_t op; uint16_t delay_ms; uint8_t data[12]; } pv2_step_t;

typedef enum { PV2_OK = 0, PV2_BAD_LENGTH, PV2_BAD_MAGIC, PV2_BAD_CRC, PV2_BAD_COUNT, PV2_BAD_STEP,
               PV2_BAD_DURATION, PV2_BAD_HEADER } pv2_err_t;

uint32_t pv2_crc32(const uint8_t *p, size_t n);
const char *pv2_err_name(pv2_err_t e);

// Parse a /v2/input body: "PV2I", u16 count, count x (op u8, delay u16, report[12]), CRC-32. Big endian.
// Every step is validated before the caller may send the first one.
pv2_err_t pv2_input_parse(const uint8_t *buf, size_t len, pv2_step_t *steps, size_t max, size_t *count);

// PV3I: the same steps, bound to the frame the host planned them on.
// "PV3I", u32 planned_seq, u16 max_age_ms, u8 flags, u8 reserved (0), u16 count, steps, CRC-32. Big endian.
#define PV3_HEAD_BYTES 14
#define PV3_REQUIRE_UNCHANGED 0x01    // refuse if the newest frame's CRC differs from the planned one's
typedef struct { uint32_t planned_seq; uint16_t max_age_ms; uint8_t flags; } pv3_head_t;
pv2_err_t pv2_input_parse_v3(const uint8_t *buf, size_t len, pv2_step_t *steps, size_t max, size_t *count,
                             pv3_head_t *head);

// What the board knows about the planned frame when a PV3I batch arrives.
typedef struct { bool known; uint32_t crc; int64_t captured_us; uint32_t newest_crc; } pv3_seen_t;
typedef enum { PV3_FRESH = 0, PV3_STALE_FRAME, PV3_SCREEN_CHANGED } pv3_guard_t;
// max_age_ms 0 skips the age check. Decided before the first step is sent.
pv3_guard_t pv3_guard(const pv3_head_t *head, const pv3_seen_t *seen, int64_t now_us);

// The Pro Micro's 28-byte UART packet (unchanged from the flashed Pro Micro firmware).
enum { PV2_PM_OPEN = 1, PV2_PM_REPORT = 2, PV2_PM_RELEASE = 3, PV2_PM_ABSOLUTE = 4 };
#define PV2_PM_SIZE 28
void pv2_pm_encode(uint8_t op, uint32_t session, uint32_t seq, const uint8_t data[12], uint8_t out[PV2_PM_SIZE]);
// True when `pkt` is a valid ACK for (op, session, seq); *status gets its result byte, *data its payload.
bool pv2_pm_ack(const uint8_t pkt[PV2_PM_SIZE], uint8_t op, uint32_t session, uint32_t seq,
                uint8_t *status, uint8_t data[12]);
// Does this REPORT leave anything pressed (a modifier, any of the six keys, a button)?
bool pv2_report_held(const uint8_t report[12]);
// From an OPEN ACK: does this Pro Micro take absolute pointer reports?
bool pv2_pm_absolute(const uint8_t ack_data[12]);

// Headers of one multipart part on /v2/stream. `same` makes an empty part that says
// "the screen is unchanged since the JPEG with this CRC": a heartbeat, a few bytes.
size_t pv2_part_header(char *out, size_t n, size_t jpeg_len, uint32_t seq, uint32_t crc,
                       int64_t captured_us, unsigned width, unsigned height, bool same);
