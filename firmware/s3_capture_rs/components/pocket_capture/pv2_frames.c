#include "pv2_frames.h"
#include <string.h>
#include "esp_heap_caps.h"
#include "esp_rom_crc.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "sdkconfig.h"

#define MAX_SLOTS 6
#define MAX_WAITERS 4
_Static_assert(CONFIG_PV2_STREAM_CLIENTS + 1 <= MAX_WAITERS, "one waiter per stream client and one for /v2/frame");
_Static_assert(CONFIG_PV2_STREAM_CLIENTS + 3 <= MAX_SLOTS, "slots: one written, one newest, one per reader");

typedef struct { uint8_t *data; pv2_frame_info_t info; int refs; } slot_t;

static slot_t slots[MAX_SLOTS];
static int nslots, latest = -1, writing = -1;
static size_t limit;
static uint32_t seq, published, dropped;
// Readers wait on semaphores that live forever (never on task handles), so a publish
// racing with a reader that leaves or ends can never touch a freed task.
static SemaphoreHandle_t wake_sem[MAX_WAITERS];
static bool claimed[MAX_WAITERS], waiting[MAX_WAITERS];
static portMUX_TYPE mux = portMUX_INITIALIZER_UNLOCKED;   // held only to move indexes and counts, never for a copy

// Seqs are consecutive (only a published frame takes one), so a run is first..last.
typedef struct { uint32_t first, last, crc; int64_t first_us, last_us; } run_t;
static run_t runs[PV2_FRAME_RUNS];
static int newest_run = -1;

// Publish times and sizes of the last frames, for the measured rate in /v2/features.
#define RATE_RING 32
#define RATE_WINDOW_US 2000000
static struct { int64_t at; uint32_t len; } rate_ring[RATE_RING];
static unsigned rate_next;

void pv2_frames_init(size_t max_bytes, int readers) {
    limit = max_bytes;
    nslots = readers + 2;                    // one being written, one newest, one per reader
    if (nslots > MAX_SLOTS) nslots = MAX_SLOTS;
    for (int i = 0; i < nslots; i++) {
        slots[i].data = heap_caps_malloc(limit, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
        configASSERT(slots[i].data);
    }
    for (int i = 0; i < MAX_WAITERS; i++) {
        wake_sem[i] = xSemaphoreCreateBinary();
        configASSERT(wake_sem[i]);
    }
}

size_t pv2_frames_max(void) { return limit; }

void pv2_frames_publish(const uint8_t *jpeg, size_t len, unsigned width, unsigned height) {
    if (len > limit || len < 4 || jpeg[0] != 0xff || jpeg[1] != 0xd8) { dropped++; return; }
    int s = -1;
    taskENTER_CRITICAL(&mux);
    for (int i = 0; i < nslots && s < 0; i++)
        if (i != latest && slots[i].refs == 0) s = i;
    writing = s;
    taskEXIT_CRITICAL(&mux);
    if (s < 0) { dropped++; return; }        // every slot is lent out: never stall the USB side
    memcpy(slots[s].data, jpeg, len);        // the one copy: out of the driver's buffer
    pv2_frame_info_t info = {.len = len, .width = width, .height = height,
                             .crc = esp_rom_crc32_le(0, slots[s].data, len), .captured_us = esp_timer_get_time()};
    bool wake[MAX_WAITERS];
    taskENTER_CRITICAL(&mux);
    info.seq = ++seq;
    if (newest_run >= 0 && runs[newest_run].crc == info.crc) {
        runs[newest_run].last = info.seq;
        runs[newest_run].last_us = info.captured_us;
    } else {
        newest_run = (newest_run + 1) % PV2_FRAME_RUNS;
        runs[newest_run] = (run_t){info.seq, info.seq, info.crc, info.captured_us, info.captured_us};
    }
    slots[s].info = info;
    rate_ring[rate_next % RATE_RING].at = info.captured_us;
    rate_ring[rate_next % RATE_RING].len = (uint32_t)len;
    rate_next++;
    latest = s;
    writing = -1;
    published++;
    memcpy(wake, waiting, sizeof wake);
    memset(waiting, 0, sizeof waiting);
    taskEXIT_CRITICAL(&mux);
    for (int i = 0; i < MAX_WAITERS; i++) if (wake[i]) xSemaphoreGive(wake_sem[i]);
}

bool pv2_frames_acquire(uint32_t after_seq, uint32_t timeout_ms, pv2_frame_ref_t *out) {
    int64_t deadline = esp_timer_get_time() + (int64_t)timeout_ms * 1000;
    int me = -1;
    bool ok = false;
    for (;;) {
        taskENTER_CRITICAL(&mux);
        if (latest >= 0 && slots[latest].info.seq != after_seq) {
            slots[latest].refs++;
            out->slot = latest;
            out->info = slots[latest].info;
            out->data = slots[latest].data;
            ok = true;
        } else {
            if (me < 0)
                for (int i = 0; i < MAX_WAITERS && me < 0; i++) if (!claimed[i]) { claimed[i] = true; me = i; }
            if (me >= 0) waiting[me] = true;
        }
        taskEXIT_CRITICAL(&mux);
        int64_t left = deadline - esp_timer_get_time();
        if (ok || left <= 0) break;
        if (me < 0) vTaskDelay(pdMS_TO_TICKS(5));                 // every waiter slot taken: poll
        else xSemaphoreTake(wake_sem[me], pdMS_TO_TICKS(left / 1000 + 1));   // woken by the next publish
    }
    if (me >= 0) {
        taskENTER_CRITICAL(&mux);
        waiting[me] = claimed[me] = false;
        taskEXIT_CRITICAL(&mux);
        xSemaphoreTake(wake_sem[me], 0);                         // drop a give that came too late
    }
    return ok;
}

void pv2_frames_release(pv2_frame_ref_t *ref) {
    if (ref->slot < 0) return;
    taskENTER_CRITICAL(&mux);
    slots[ref->slot].refs--;
    taskEXIT_CRITICAL(&mux);
    ref->slot = -1;
    ref->data = NULL;
}

void pv2_frames_counts(uint32_t *p, uint32_t *d) {
    taskENTER_CRITICAL(&mux);
    *p = published; *d = dropped;
    taskEXIT_CRITICAL(&mux);
}

void pv2_frames_count_drop(void) {
    taskENTER_CRITICAL(&mux);
    dropped++;
    taskEXIT_CRITICAL(&mux);
}

void pv2_frames_newest_size(unsigned *width, unsigned *height) {
    taskENTER_CRITICAL(&mux);
    *width = latest >= 0 ? slots[latest].info.width : 0;
    *height = latest >= 0 ? slots[latest].info.height : 0;
    taskEXIT_CRITICAL(&mux);
}

void pv2_frames_rate(uint32_t *fps_x100, uint32_t *bytes_per_s) {
    int64_t now = esp_timer_get_time(), newest = 0, oldest = 0;
    uint64_t bytes = 0;
    unsigned n = 0;
    taskENTER_CRITICAL(&mux);
    for (unsigned i = 1; i <= RATE_RING && i <= rate_next; i++) {      // newest first
        int64_t at = rate_ring[(rate_next - i) % RATE_RING].at;
        if (now - at > RATE_WINDOW_US) break;
        if (n == 0) newest = at;
        else bytes += rate_ring[(rate_next - i + 1) % RATE_RING].len;   // n frames span n-1 gaps
        oldest = at;
        n++;
    }
    taskEXIT_CRITICAL(&mux);
    int64_t span = newest - oldest;
    *fps_x100 = n >= 2 && span > 0 ? (uint32_t)((int64_t)(n - 1) * 100000000 / span) : 0;
    *bytes_per_s = n >= 2 && span > 0 ? (uint32_t)(bytes * 1000000 / (uint64_t)span) : 0;
}

bool pv2_frames_seen(uint32_t want, uint32_t *crc, int64_t *captured_us, uint32_t *newest_seq, uint32_t *newest_crc) {
    bool found = false;
    taskENTER_CRITICAL(&mux);
    *newest_seq = seq;
    *newest_crc = newest_run >= 0 ? runs[newest_run].crc : 0;
    for (int i = 0; newest_run >= 0 && i < PV2_FRAME_RUNS && !found; i++) {
        const run_t *u = &runs[(newest_run + PV2_FRAME_RUNS - i) % PV2_FRAME_RUNS];   // newest first
        if (!u->first || want < u->first || want > u->last) continue;
        // Only a run's ends have exact times; frames between them came at a steady rate.
        int64_t step_us = u->last == u->first ? 0 : (u->last_us - u->first_us) / (int64_t)(u->last - u->first);
        *captured_us = u->first_us + step_us * (int64_t)(want - u->first);
        *crc = u->crc;
        found = true;
    }
    taskEXIT_CRITICAL(&mux);
    return found;
}

uint32_t pv2_frames_newest_seq(void) {
    taskENTER_CRITICAL(&mux);
    uint32_t n = seq;
    taskEXIT_CRITICAL(&mux);
    return n;
}
