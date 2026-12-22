#include "gate_ui.h"
#include <stdio.h>
#include <string.h>
#include <strings.h>
#include "driver/gpio.h"
#include "esp_log.h"
#include "esp_random.h"
#include "esp_task_wdt.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "gate_button.h"
#include "gate_mac.h"
#include "gate_net.h"
#include "gfx.h"
#include "sdkconfig.h"
#include "sh1106.h"

static const char *TAG = "gate-ui";

#define TICK_MS 10
#define RENDER_EVERY 4              // draw every 40 ms (25 frames a second)
#define RESULT_SHOW_MS 1500
#define SENT_GRACE_MS 5000          // after answering, wait this long past the deadline for ask_end
#define PANEL_RETRY_MS 2000
#define SLOW_TICK_US 20000

typedef enum { ASK_NONE, ASK_OPEN, ASK_SENT } ask_phase_t;

typedef struct {
    ask_phase_t phase;
    char id[GATE_ID_LEN + 1];
    char code[GATE_CODE_LEN + 1];
    char line[GATE_LINE_MAX + 1];
    char why[GATE_WHY_MAX + 1];
    char digest[GATE_DIGEST_LEN + 1];
    int64_t opened, deadline;
    bool answered_ok;
} ask_t;

static const gate_settings_t *s_set;
static bool s_can_approve, s_net_ready;
static QueueHandle_t s_in;
static TaskHandle_t s_ui_task, s_disp_task;
static esp_timer_handle_t s_frame_timer;
static portMUX_TYPE s_fb_lock = portMUX_INITIALIZER_UNLOCKED;
static gfx_fb_t s_front;            // last finished frame, read by the display task
static gfx_fb_t s_draw;             // frame being drawn by the UI task

// UI state, touched only by the UI task.
static bool s_link_up;
static uint32_t s_link_epoch;
static gate_state_t s_state = GATE_ST_IDLE;
static char s_detail[GATE_DETAIL_MAX + 1];
static char s_say[GATE_SAY_MAX + 1];
static int64_t s_say_until;
static ask_t s_ask;
static char s_last_id[GATE_ID_LEN + 1];
static char s_flash[24];
static int64_t s_flash_until;
static int64_t s_hint_until;
static char s_echo[12];
static int64_t s_echo_until;

// Eyes for the idle screen.
static int64_t s_next_blink, s_blink_at, s_next_look;
static int s_look, s_look_target;

static int64_t now_ms(void) {
    return esp_timer_get_time() / 1000;
}

void gate_ui_post(const gate_msg_t *m) {
    if (!s_in || xQueueSend(s_in, m, 0) != pdTRUE) ESP_LOGW(TAG, "UI queue full, message %d dropped", m->kind);
}

static void flash(const char *word, int64_t t) {
    snprintf(s_flash, sizeof s_flash, "%s", word);
    s_flash_until = t + RESULT_SHOW_MS;
}

static void ask_close(int64_t t, const char *word) {
    if (s_ask.phase != ASK_NONE) memcpy(s_last_id, s_ask.id, sizeof s_last_id);
    memset(&s_ask, 0, sizeof s_ask);
    gate_button_reset();
    if (word) flash(word, t);
}

// ---------------------------------------------------------------- host messages

static void apply(const gate_msg_t *m, int64_t t) {
    if (m->kind == MSG_LINK_UP) {
        s_link_up = true;
        s_link_epoch = m->epoch;
        return;
    }
    if (m->kind == MSG_LINK_DOWN) {
        s_link_up = false;
        s_link_epoch = m->epoch;
        if (s_ask.phase != ASK_NONE) {
            ESP_LOGW(TAG, "link lost, ask dropped");
            ask_close(t, NULL);         // nothing can be approved on a link that is gone
        }
        s_last_id[0] = 0;
        return;
    }
    if (!s_link_up || m->epoch != s_link_epoch) return;     // from a link that has since dropped

    switch (m->kind) {
    case MSG_STATE:
        s_state = m->st.state;
        memcpy(s_detail, m->st.detail, sizeof s_detail);
        break;
    case MSG_SAY: {
        memcpy(s_say, m->say, sizeof s_say);
        int len = (int)strlen(s_say);
        int ms = 2500 + 60 * len;
        s_say_until = t + (ms > 8000 ? 8000 : ms);
        break;
    }
    case MSG_ASK:
        if (s_ask.phase != ASK_NONE) ESP_LOGW(TAG, "new ask replaces the open one");
        memset(&s_ask, 0, sizeof s_ask);
        s_ask.phase = ASK_OPEN;
        memcpy(s_ask.id, m->ask.id, sizeof s_ask.id);
        memcpy(s_ask.code, m->ask.code, sizeof s_ask.code);
        memcpy(s_ask.line, m->ask.line, sizeof s_ask.line);
        memcpy(s_ask.why, m->ask.why, sizeof s_ask.why);
        memcpy(s_ask.digest, m->ask.digest, sizeof s_ask.digest);
        s_ask.opened = t;
        s_ask.deadline = t + (int64_t)m->ask.timeout_s * 1000;
        s_say_until = 0;
        s_flash_until = 0;
        gate_button_reset();            // a press that began before the prompt counts for nothing
        ESP_LOGI(TAG, "ask %s opened, %u s", s_ask.id, m->ask.timeout_s);
        break;
    case MSG_ASK_END:
        if (s_ask.phase != ASK_NONE && !strcasecmp(m->end.id, s_ask.id)) {
            ask_close(t, gate_end_word(m->end.result));
        } else if (s_last_id[0] && !strcasecmp(m->end.id, s_last_id)) {
            flash(gate_end_word(m->end.result), t);
            s_last_id[0] = 0;
        }
        break;
    default:
        break;
    }
}

// ---------------------------------------------------------------- button

static void answer(bool ok, int64_t t) {
    if (!s_can_approve) {
        ask_close(t, "NO KEY");         // the host hears nothing, which it reads as no
        return;
    }
    char mac[GATE_MAC_HEX_LEN + 1], json[160];
    if (gate_answer_mac(s_set->key, s_ask.id, ok, s_ask.digest, mac) != ESP_OK) { ask_close(t, "MAC ERROR"); return; }
    snprintf(json, sizeof json, "{\"answer\":{\"id\":\"%s\",\"ok\":%s,\"mac\":\"%s\"}}", s_ask.id,
             ok ? "true" : "false", mac);
    memset(mac, 0, sizeof mac);
    if (!s_link_up || !gate_net_send(json, s_link_epoch)) { ask_close(t, "NOT SENT"); return; }
    s_ask.phase = ASK_SENT;
    s_ask.answered_ok = ok;
    ESP_LOGI(TAG, "ask %s answered %s", s_ask.id, ok ? "yes" : "no");
}

static void on_gesture(gate_gesture_t g, int64_t t) {
    // A long press is a stop: it goes out whatever the ask is doing, open or answered.
    if (s_ask.phase == ASK_OPEN && g != GESTURE_LONG) {
        if (g == GESTURE_HOLD) answer(true, t);
        else if (g == GESTURE_DOUBLE) answer(false, t);
        else if (g == GESTURE_SINGLE) s_hint_until = t + 1500;   // a lone click never answers
        return;
    }
    if (g == GESTURE_NONE || !s_link_up) return;
    if (s_ask.phase == ASK_SENT && g != GESTURE_LONG) return;
    char json[32];
    snprintf(json, sizeof json, "{\"press\":\"%s\"}", gate_gesture_name(g));
    gate_net_send(json, s_link_epoch);
    snprintf(s_echo, sizeof s_echo, "%s", gate_gesture_name(g));
    s_echo_until = t + 800;
}

// ---------------------------------------------------------------- drawing

static void draw_eyes(gfx_fb_t *fb, int64_t t) {
    if (t >= s_next_blink) { s_blink_at = t; s_next_blink = t + 2500 + esp_random() % 3000; }
    if (t >= s_next_look) { s_look_target = (int)(esp_random() % 3) * 7 - 7; s_next_look = t + 1500 + esp_random() % 3500; }
    if (s_look < s_look_target) s_look++;
    else if (s_look > s_look_target) s_look--;
    const int w = 26, full = 22, y_mid = 18;
    int h = full;
    int64_t b = t - s_blink_at;
    if (b < 160) {                      // close then open again over 160 ms
        int k = (int)(b < 80 ? 80 - b : b - 80);
        h = 2 + (full - 2) * k / 80;
    }
    for (int side = -1; side <= 1; side += 2) {
        int cx = 64 + side * 24 + s_look;
        gfx_round_fill(fb, cx - w / 2, y_mid - h / 2, w, h, h > 10 ? 6 : 1);
    }
}

static void draw_lines(gfx_fb_t *fb, const char *text, int y, int max_lines, int step) {
    char lines[6][22];
    if (max_lines > 6) max_lines = 6;
    int n = gfx_wrap(text, 21, lines, max_lines);
    for (int i = 0; i < n; i++) gfx_text_center(fb, y + i * step, lines[i], 1);
}

static void draw_ask(gfx_fb_t *fb, int64_t t) {
    long left_ms = (long)(s_ask.deadline - t);
    if (left_ms < 0) left_ms = 0;
    char secs[16];
    snprintf(secs, sizeof secs, "%ds", (int)((left_ms + 999) / 1000));
    gfx_text(fb, 0, 0, s_ask.phase == ASK_OPEN ? "ALLOW?" : "SENT", 1);
    gfx_text_right(fb, 0, secs, 1);
    gfx_text_center(fb, 10, s_ask.code, 3);

    char lines[2][22];
    int n = gfx_wrap(s_ask.line, 21, lines, 2);
    if (n == 1 && s_ask.why[0]) n += gfx_wrap(s_ask.why, 21, &lines[1], 1);
    for (int i = 0; i < n; i++) gfx_text_center(fb, 34 + i * 9, lines[i], 1);

    if (s_ask.phase == ASK_SENT) {
        gfx_text_center(fb, 53, s_ask.answered_ok ? "allowed, waiting" : "declined, waiting", 1);
    } else if (!s_can_approve) {
        gfx_text_center(fb, 53, "no key: can't allow", 1);
    } else {
        int held = gate_button_press_ms(t);
        if (held > 0) {                 // filling bar while the hold builds up to approval
            int w = held >= GATE_HOLD_MS ? 124 : 124 * held / GATE_HOLD_MS;
            gfx_frame(fb, 0, 52, 128, 7);
            gfx_fill(fb, 2, 54, w, 3, true);
        } else {
            gfx_text_center(fb, 52, t < s_hint_until ? "hold it to allow" : "hold:yes  2x:no", 1);
        }
    }
    int64_t total = s_ask.deadline - s_ask.opened;
    int bar = total > 0 ? (int)(128 * left_ms / total) : 0;
    gfx_fill(fb, 0, 61, bar, 3, true);
}

static void draw_state(gfx_fb_t *fb, int64_t t) {
    if (s_state == GATE_ST_IDLE) {
        draw_eyes(fb, t);
        draw_lines(fb, s_detail[0] ? s_detail : "idle", 44, 2, 10);
    } else {
        gfx_text_center(fb, 4, gate_state_word(s_state), 2);
        bool busy = s_state == GATE_ST_LISTENING || s_state == GATE_ST_THINKING || s_state == GATE_ST_ACTING;
        if (busy) {                     // a small block sweeping under the word shows it is alive
            int x = (int)((t / 20) % 140) - 12;
            gfx_fill(fb, x, 21, 12, 2, true);
        }
        draw_lines(fb, s_detail, 27, 4, 9);
    }
    if (t < s_echo_until) {
        gfx_fill(fb, 128 - gfx_text_width(s_echo, 1) - 4, 54, gfx_text_width(s_echo, 1) + 4, 10, false);
        gfx_text_right(fb, 56, s_echo, 1);
    }
}

static void render(gfx_fb_t *fb, int64_t t) {
    gfx_clear(fb);
    if (!s_net_ready) {
        gfx_text_center(fb, 6, "SETUP", 2);
        const char *why = gate_settings_net_problem(s_set);
        draw_lines(fb, why ? why : "No settings in flash. Run tools/make_settings.py (see README).", 28, 4, 9);
    } else if (s_ask.phase != ASK_NONE) {
        draw_ask(fb, t);
    } else if (t < s_flash_until) {
        gfx_text_center(fb, 25, s_flash, 2);
    } else if (!s_link_up) {
        gfx_text_center(fb, 8, "OFFLINE", 2);
        const char *why = !gate_net_wifi_up() ? "joining Wi-Fi" : gate_net_pin_failed() ? "host cert mismatch"
                                                                                        : "host not answering";
        gfx_text_center(fb, 32, why, 1);
        char dots[4] = "   ";
        for (int i = 0; i < (int)((t / 400) % 4) && i < 3; i++) dots[i] = '.';
        gfx_text_center(fb, 44, dots, 1);
    } else if (t < s_say_until) {
        draw_lines(fb, s_say, 2, 6, 10);
    } else {
        draw_state(fb, t);
    }
}

// ---------------------------------------------------------------- tasks

static void led_update(int64_t t) {
    if (s_set->led == GATE_PIN_NONE) return;
    bool on = s_ask.phase == ASK_SENT || (s_ask.phase == ASK_OPEN && (t / 125) % 2 == 0);
    gpio_set_level(s_set->led, on ? 0 : 1);     // active low
}

static void frame_tick(void *arg) {
    xTaskNotifyGive(s_ui_task);
}

static void ui_task(void *arg) {
    esp_task_wdt_add(NULL);
    unsigned ticks = 0;
    int64_t slow_logged = 0;
    for (;;) {
        ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(100));
        esp_task_wdt_reset();
        int64_t t0 = esp_timer_get_time();
        int64_t t = t0 / 1000;

        gate_msg_t m;
        for (int i = 0; i < 4 && xQueueReceive(s_in, &m, 0) == pdTRUE; i++) apply(&m, t);

        gate_gesture_t g = gate_button_poll(t, s_ask.phase == ASK_OPEN);
        if (s_ask.phase == ASK_OPEN && t >= s_ask.deadline) {
            ESP_LOGI(TAG, "ask %s timed out, nothing sent", s_ask.id);
            ask_close(t, "TIMED OUT");  // silence is a no; the host doesn't need a word from us
        } else if (s_ask.phase == ASK_SENT && t >= s_ask.deadline + SENT_GRACE_MS) {
            ask_close(t, NULL);
        } else if (g != GESTURE_NONE) {
            on_gesture(g, t);
        }
        led_update(t);

        if (++ticks % RENDER_EVERY == 0) {
            render(&s_draw, t);
            taskENTER_CRITICAL(&s_fb_lock);
            memcpy(&s_front, &s_draw, sizeof s_front);
            taskEXIT_CRITICAL(&s_fb_lock);
            xTaskNotifyGive(s_disp_task);
        }
        int64_t took = esp_timer_get_time() - t0;
        if (took > SLOW_TICK_US && t - slow_logged > 5000) {
            ESP_LOGW(TAG, "UI tick took %lld us", (long long)took);
            slow_logged = t;
        }
    }
}

static void display_task(void *arg) {
    static gfx_fb_t local;
    esp_task_wdt_add(NULL);
    int64_t next_try = 0;
    for (;;) {
        ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(500));
        esp_task_wdt_reset();
        if (!sh1106_ready()) {
            int64_t t = now_ms();
            if (t < next_try) continue;
            next_try = t + PANEL_RETRY_MS;
            esp_err_t e = sh1106_init(s_set->sda, s_set->scl, s_set->oled_addr, CONFIG_GATE_I2C_HZ, s_set->flip);
            if (e != ESP_OK) { ESP_LOGW(TAG, "no panel (%s), retrying", esp_err_to_name(e)); continue; }
        }
        taskENTER_CRITICAL(&s_fb_lock);
        memcpy(&local, &s_front, sizeof local);
        taskEXIT_CRITICAL(&s_fb_lock);
        if (sh1106_flush(local.px) != ESP_OK) ESP_LOGW(TAG, "panel write failed, will re-init");
    }
}

void gate_ui_start(const gate_settings_t *s, bool can_approve, bool net_ready) {
    s_set = s;
    s_can_approve = can_approve;
    s_net_ready = net_ready;
    s_in = xQueueCreate(12, sizeof(gate_msg_t));
    gate_button_init(s->button);
    if (s->led != GATE_PIN_NONE) {
        gpio_reset_pin(s->led);
        gpio_set_direction(s->led, GPIO_MODE_OUTPUT);
        gpio_set_level(s->led, 1);
    }
    xTaskCreate(display_task, "gate_disp", 3072, NULL, 3, &s_disp_task);
    xTaskCreate(ui_task, "gate_ui", 4096, NULL, 6, &s_ui_task);
    const esp_timer_create_args_t ta = {.callback = frame_tick, .name = "gate_frame"};
    ESP_ERROR_CHECK(esp_timer_create(&ta, &s_frame_timer));
    ESP_ERROR_CHECK(esp_timer_start_periodic(s_frame_timer, TICK_MS * 1000));
}
