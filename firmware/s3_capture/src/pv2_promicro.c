#include "pv2_promicro.h"
#include <stdatomic.h>
#include <string.h>
#include "driver/uart.h"
#include "esp_log.h"
#include "esp_random.h"
#include "esp_task_wdt.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "sdkconfig.h"

#define PORT UART_NUM_1
#define ACK_MS 60
#define SLICE_MS 10            // a stop is noticed within this long during a pause
#define REOPEN_AFTER 3         // failed exchanges in a row before the link is opened again

static const char *TAG = "pv2-promicro";
static SemaphoreHandle_t lock;
static uint32_t session, seq;
static const pv2_settings_t *settings;     // hold_timeout_ms can change at run time
static bool opened, absolute, held;
static int failures;
static atomic_uint stop_gen;                  // bumped by every stop; a batch ends when it changes
static _Atomic int64_t last_alive_us;

static void note_link(bool ok) {
    failures = ok ? 0 : failures + 1;
    if (failures >= REOPEN_AFTER && opened) {
        opened = false;                       // the Pro Micro may have reset with the target PC
        ESP_LOGW(TAG, "Pro Micro stopped answering; opening the link again");
    }
}

static bool exchange(uint8_t op, const uint8_t data[12], uint8_t *status, uint8_t reply[12]) {
    uint8_t out[PV2_PM_SIZE], in[PV2_PM_SIZE];
    uint32_t s = ++seq;
    pv2_pm_encode(op, session, s, data, out);
    for (int attempt = 0; attempt < 2; attempt++) {      // one identical resend: the Pro Micro dedupes by seq
        uart_flush_input(PORT);
        if (uart_write_bytes(PORT, out, sizeof out) != sizeof out) continue;
        int64_t until = esp_timer_get_time() + ACK_MS * 1000;
        size_t got = 0;
        while (esp_timer_get_time() < until) {
            int r = uart_read_bytes(PORT, in + got, PV2_PM_SIZE - got, pdMS_TO_TICKS(5));
            if (r <= 0) continue;
            got += r;
            // Resync: drop bytes until the buffer starts with the 0xAA 0x55 preamble.
            size_t start = 0;
            while (start < got && !(in[start] == 0xaa && (start + 1 == got || in[start + 1] == 0x55))) start++;
            if (start) { memmove(in, in + start, got - start); got -= start; }
            if (got == PV2_PM_SIZE) {
                if (pv2_pm_ack(in, op, session, s, status, reply)) { note_link(true); return true; }
                memmove(in, in + 1, --got);
            }
        }
    }
    note_link(false);
    return false;
}

static bool release_locked(void) {
    uint8_t zero[12] = {0}, status = 1;
    bool ok = opened && exchange(PV2_PM_RELEASE, zero, &status, NULL) && status == 0;
    if (ok) held = false;                     // only an acknowledged release counts
    return ok;
}

static void open_link(void) {
    uint8_t zero[12] = {0}, status = 1, reply[12];
    session = esp_random() | 1;
    seq = 0;
    failures = 0;
    opened = exchange(PV2_PM_OPEN, zero, &status, reply) && status == 0;
    absolute = opened && pv2_pm_absolute(reply);
    if (opened && held) release_locked();     // a new session must not trust that the old one let go
    ESP_LOGI(TAG, "Pro Micro %s, absolute pointer %s", opened ? "ready" : "not answering", absolute ? "yes" : "no");
}

static void watchdog(void *arg) {
    ESP_ERROR_CHECK(esp_task_wdt_add(NULL));
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(50));
        esp_task_wdt_reset();
        if (xSemaphoreTake(lock, pdMS_TO_TICKS(20)) != pdTRUE) continue;   // a batch is running: it is active input
        if (!opened) open_link();
        else if (held && esp_timer_get_time() - atomic_load(&last_alive_us) > (int64_t)settings->hold_timeout_ms * 1000) {
            // The host went quiet while something is pressed: let go before the OS starts auto-repeat.
            if (release_locked()) ESP_LOGW(TAG, "host went quiet; released what was held");
        }
        xSemaphoreGive(lock);
    }
}

void pv2_promicro_start(const pv2_settings_t *s) {
    uart_config_t cfg = {.baud_rate = (int)s->uart_baud, .data_bits = UART_DATA_8_BITS, .parity = UART_PARITY_DISABLE,
                         .stop_bits = UART_STOP_BITS_1, .flow_ctrl = UART_HW_FLOWCTRL_DISABLE, .source_clk = UART_SCLK_DEFAULT};
    ESP_ERROR_CHECK(uart_driver_install(PORT, 512, 0, 0, NULL, 0));
    ESP_ERROR_CHECK(uart_param_config(PORT, &cfg));
    if (uart_set_pin(PORT, s->uart_tx, s->uart_rx, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE) != ESP_OK) {
        ESP_LOGE(TAG, "UART pins %u/%u refused; using the defaults", s->uart_tx, s->uart_rx);
        ESP_ERROR_CHECK(uart_set_pin(PORT, CONFIG_PV2_UART_TX, CONFIG_PV2_UART_RX, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE));
    }
    settings = s;
    lock = xSemaphoreCreateMutex();
    configASSERT(lock);
    xSemaphoreTake(lock, portMAX_DELAY);
    open_link();
    xSemaphoreGive(lock);
    xTaskCreate(watchdog, "pm-watchdog", 3072, NULL, 6, NULL);
}

bool pv2_promicro_absolute(void) { return absolute; }

void pv2_promicro_alive(void) { atomic_store(&last_alive_us, esp_timer_get_time()); }

unsigned pv2_promicro_stop_gen(void) { return atomic_load(&stop_gen); }

size_t pv2_promicro_run(const pv2_step_t *steps, size_t n, unsigned gen, pv2_still_wanted_fn still_wanted,
                        void *ctx, const char **error) {
    *error = "";
    size_t done = 0;
    xSemaphoreTake(lock, portMAX_DELAY);
    for (; done < n; done++) {
        const pv2_step_t *s = &steps[done];
        if (atomic_load(&stop_gen) != gen) { *error = "stopped"; break; }
        if (still_wanted && !still_wanted(ctx)) { *error = "host_gone"; break; }
        if (!opened) { *error = "promicro_not_ready"; break; }
        if (s->op == PV2_ABSOLUTE && !absolute) { *error = "absolute_unsupported"; break; }
        uint8_t status = 1;
        // Assume the report landed until an ACK says exactly what is pressed: an ACK
        // lost on the way back must never leave a pressed key unknown to the watchdog.
        if (s->op == PV2_REPORT) held = held || pv2_report_held(s->data);
        if (!exchange(s->op, s->data, &status, NULL) || status != 0) { *error = "no_ack"; break; }
        if (s->op == PV2_REPORT) held = pv2_report_held(s->data);   // absolute moves don't change what is pressed
        pv2_promicro_alive();
        for (uint32_t left = s->delay_ms; left && atomic_load(&stop_gen) == gen;) {
            uint32_t slice = left < SLICE_MS ? left : SLICE_MS;
            vTaskDelay(pdMS_TO_TICKS(slice));
            left -= slice;
        }
    }
    if (done < n && held) release_locked();   // a cut batch leaves nothing pressed
    xSemaphoreGive(lock);
    return done;
}

bool pv2_promicro_stop(void) {
    atomic_fetch_add(&stop_gen, 1);           // the running batch ends at its next slice
    xSemaphoreTake(lock, portMAX_DELAY);
    bool ok = release_locked();
    xSemaphoreGive(lock);
    return ok;
}
