// The newest captured JPEG, shared without copies: the capture side writes into a
// free slot, readers borrow the newest slot by reference and give it back.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct { uint32_t seq, crc; int64_t captured_us; size_t len; unsigned width, height; } pv2_frame_info_t;
typedef struct { const uint8_t *data; pv2_frame_info_t info; int slot; } pv2_frame_ref_t;

void pv2_frames_init(size_t max_bytes, int readers);
size_t pv2_frames_max(void);
// From the UVC frame callback. Never blocks: with no free slot the frame is dropped.
void pv2_frames_publish(const uint8_t *jpeg, size_t len, unsigned width, unsigned height);
// Borrow the newest frame newer than `after_seq`, waiting up to `timeout_ms`.
// False on timeout. Every borrowed frame must be given back with pv2_frames_release.
bool pv2_frames_acquire(uint32_t after_seq, uint32_t timeout_ms, pv2_frame_ref_t *out);
void pv2_frames_release(pv2_frame_ref_t *ref);
void pv2_frames_counts(uint32_t *published, uint32_t *dropped);
// A frame the capture side refused before publishing (torn JPEG, wrong size): counted as dropped.
void pv2_frames_count_drop(void);
// Measured over the frames published in the last 2 s: frames per second x100 and JPEG bytes per
// second (about the USB payload rate). Both 0 when nothing came in that window.
void pv2_frames_rate(uint32_t *fps_x100, uint32_t *bytes_per_s);
// Size of the newest published frame, 0x0 before the first one.
void pv2_frames_newest_size(unsigned *width, unsigned *height);

// The PV3I guard's memory: every published seq, kept as runs of frames with one CRC, so a
// still screen stays known however long the host plans. Seqs here are the X-Seq values the
// host sees, "same" parts and heartbeats included. False when `seq` has left the memory.
#define PV2_FRAME_RUNS 32
bool pv2_frames_seen(uint32_t seq, uint32_t *crc, int64_t *captured_us, uint32_t *newest_seq, uint32_t *newest_crc);
uint32_t pv2_frames_newest_seq(void);
