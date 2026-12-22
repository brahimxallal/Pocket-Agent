#include "gate_net.h"
#include <stdio.h>
#include <string.h>
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_timer.h"
#include "esp_websocket_client.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"

static const char *TAG = "gate-net";

#define WIFI_BACKOFF_MIN_MS 500
#define WIFI_BACKOFF_MAX_MS 30000
#define WS_BACKOFF_MIN_MS 1000
#define WS_BACKOFF_MAX_MS 30000
#define OUT_MAX 192
#define SEND_TIMEOUT_MS 1000

typedef struct {
    uint32_t epoch;
    uint16_t len;
    char text[OUT_MAX];
} out_msg_t;

static const gate_settings_t *s_set;
static gate_msg_sink_t s_sink;
static portMUX_TYPE s_lock = portMUX_INITIALIZER_UNLOCKED;
static volatile bool s_wifi_up, s_link_up, s_pin_failed;
static uint32_t s_epoch;
static int s_wifi_backoff = WIFI_BACKOFF_MIN_MS, s_ws_backoff = WS_BACKOFF_MIN_MS;
static esp_timer_handle_t s_wifi_retry;
static esp_websocket_client_handle_t s_ws;
static QueueHandle_t s_out;
static char s_headers[128];

static char s_rx[GATE_FRAME_MAX + 1];
static int s_rx_len;
static bool s_rx_active, s_rx_drop;

bool gate_net_wifi_up(void) { return s_wifi_up; }
bool gate_net_link_up(void) { return s_link_up; }
bool gate_net_pin_failed(void) { return s_pin_failed; }

static void link_set(bool up) {
    uint32_t epoch;
    bool changed;
    taskENTER_CRITICAL(&s_lock);
    changed = s_link_up != up;
    if (changed) { s_link_up = up; s_epoch++; }
    epoch = s_epoch;
    taskEXIT_CRITICAL(&s_lock);
    if (!changed) return;
    gate_msg_t m = {.kind = up ? MSG_LINK_UP : MSG_LINK_DOWN, .epoch = epoch};
    s_sink(&m);
    ESP_LOGI(TAG, "host link %s", up ? "up" : "down");
}

static void wifi_retry(void *arg) {
    esp_wifi_connect();
}

static void ws_event(void *arg, esp_event_base_t base, int32_t id, void *data) {
    esp_websocket_event_data_t *d = data;
    switch (id) {
    case WEBSOCKET_EVENT_CONNECTED:
        s_ws_backoff = WS_BACKOFF_MIN_MS;
        s_pin_failed = false;
        esp_websocket_client_set_reconnect_timeout(s_ws, s_ws_backoff);
        s_rx_active = false;
        link_set(true);
        break;
    case WEBSOCKET_EVENT_DISCONNECTED:
    case WEBSOCKET_EVENT_ERROR:
    case WEBSOCKET_EVENT_CLOSED:
        if (id == WEBSOCKET_EVENT_ERROR && d && d->error_handle.esp_ws_handshake_status_code == 401)
            ESP_LOGW(TAG, "host refused the token (401)");
        if (id == WEBSOCKET_EVENT_ERROR && d && d->error_handle.esp_tls_cert_verify_flags) {
            // Whoever answered doesn't hold the pinned certificate: a new host cert, or not our host.
            s_pin_failed = true;
            ESP_LOGW(TAG, "host certificate is not the pinned one (flags 0x%x)", (unsigned)d->error_handle.esp_tls_cert_verify_flags);
        }
        link_set(false);
        s_rx_active = false;
        esp_websocket_client_set_reconnect_timeout(s_ws, s_ws_backoff);
        s_ws_backoff = s_ws_backoff * 2 > WS_BACKOFF_MAX_MS ? WS_BACKOFF_MAX_MS : s_ws_backoff * 2;
        break;
    case WEBSOCKET_EVENT_DATA: {
        if (!d) break;
        bool first = d->payload_offset == 0;
        if (first) {
            if (d->op_code == 0x1) {                    // a text frame starts a new message
                s_rx_active = true; s_rx_drop = false; s_rx_len = 0;
            } else if (d->op_code != 0x0) {             // binary, ping, pong, close: not ours
                if (d->op_code == 0x2) s_rx_active = false;
                break;
            }
        }
        if (!s_rx_active) break;
        if (d->data_len > 0) {
            if (s_rx_len + d->data_len > GATE_FRAME_MAX) s_rx_drop = true;
            else { memcpy(s_rx + s_rx_len, d->data_ptr, d->data_len); s_rx_len += d->data_len; }
        }
        bool frame_done = d->payload_offset + d->data_len >= d->payload_len;
        if (frame_done && d->fin) {
            s_rx_active = false;
            if (s_rx_drop) { ESP_LOGW(TAG, "frame over %d bytes dropped", GATE_FRAME_MAX); break; }
            uint32_t epoch;
            taskENTER_CRITICAL(&s_lock);
            epoch = s_epoch;
            taskEXIT_CRITICAL(&s_lock);
            s_rx[s_rx_len] = 0;
            if (!gate_proto_parse(s_rx, s_rx_len, epoch, s_sink)) ESP_LOGD(TAG, "frame ignored");
        }
        break;
    }
    default:
        break;
    }
}

static void ws_start(void) {
    snprintf(s_headers, sizeof s_headers, "Authorization: Bearer %s\r\n", s_set->token);
    bool tls = !strncmp(s_set->url, "wss://", 6);
    // wss: the host's own self-signed certificate is the only trust anchor (no CA bundle), and
    // mbedtls accepts it only as an exact byte-for-byte match. The name check is skipped because
    // the pin is exact: the certificate names the PC's LAN IP, which DHCP can change, and a
    // changed IP only needs a new URL, not a new certificate. Nothing else can pass the pin.
    esp_websocket_client_config_t c = {
        .uri = s_set->url,
        .headers = s_headers,
        .reconnect_timeout_ms = WS_BACKOFF_MIN_MS,
        .network_timeout_ms = 5000,
        .ping_interval_sec = 5,
        .pingpong_timeout_sec = 12,     // a silent host is noticed within ~12 s and any open ask dropped
        .enable_close_reconnect = true,
        .buffer_size = 1024,
        .task_stack = tls ? 8192 : 5120,
        .task_prio = 5,
        .cert_pem = tls ? s_set->host_cert : NULL,
        .skip_cert_common_name_check = tls,
    };
    s_ws = esp_websocket_client_init(&c);
    if (!s_ws) { ESP_LOGE(TAG, "websocket init failed"); return; }
    esp_websocket_register_events(s_ws, WEBSOCKET_EVENT_ANY, ws_event, NULL);
    esp_websocket_client_start(s_ws);
    ESP_LOGI(TAG, "connecting to host over %s", tls ? "TLS, pinned certificate" : "plain ws (allow_plain)");    // the URL may carry a private address; the token is never logged
}

static void wifi_event(void *arg, esp_event_base_t base, int32_t id, void *data) {
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_START) {
        esp_wifi_connect();
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
        s_wifi_up = false;
        link_set(false);                    // don't wait for the ping timeout to drop an open ask
        esp_timer_stop(s_wifi_retry);
        esp_timer_start_once(s_wifi_retry, (uint64_t)s_wifi_backoff * 1000);
        s_wifi_backoff = s_wifi_backoff * 2 > WIFI_BACKOFF_MAX_MS ? WIFI_BACKOFF_MAX_MS : s_wifi_backoff * 2;
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        ip_event_got_ip_t *e = data;
        ESP_LOGI(TAG, "address " IPSTR, IP2STR(&e->ip_info.ip));
        s_wifi_up = true;
        s_wifi_backoff = WIFI_BACKOFF_MIN_MS;
        if (!s_ws) ws_start();
        else if (esp_websocket_client_is_connected(s_ws)) {
            // TCP outlived a short drop, but the open ask was dropped with the link. Reconnect,
            // so the host sends the ask again on the new connection (it repeats the last line).
            esp_websocket_client_stop(s_ws);
            esp_websocket_client_start(s_ws);
        }
    }
}

static void sender_task(void *arg) {
    out_msg_t m;
    for (;;) {
        if (xQueueReceive(s_out, &m, portMAX_DELAY) != pdTRUE) continue;
        bool ok;
        taskENTER_CRITICAL(&s_lock);
        ok = s_link_up && m.epoch == s_epoch;
        taskEXIT_CRITICAL(&s_lock);
        if (!ok || !s_ws) { ESP_LOGW(TAG, "link changed, frame not sent"); continue; }
        if (esp_websocket_client_send_text(s_ws, m.text, m.len, pdMS_TO_TICKS(SEND_TIMEOUT_MS)) < 0)
            ESP_LOGW(TAG, "send failed");
    }
}

bool gate_net_send(const char *json, uint32_t epoch) {
    if (!s_out) return false;
    out_msg_t m = {.epoch = epoch};
    size_t n = strlen(json);
    if (n >= sizeof m.text) return false;
    memcpy(m.text, json, n + 1);
    m.len = (uint16_t)n;
    return xQueueSend(s_out, &m, 0) == pdTRUE;
}

void gate_net_start(const gate_settings_t *s, gate_msg_sink_t sink) {
    s_set = s;
    s_sink = sink;
    s_out = xQueueCreate(4, sizeof(out_msg_t));
    xTaskCreate(sender_task, "gate_send", 3072, NULL, 5, NULL);
    const esp_timer_create_args_t ta = {.callback = wifi_retry, .name = "wifi_retry"};
    ESP_ERROR_CHECK(esp_timer_create(&ta, &s_wifi_retry));

    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_t *netif = esp_netif_create_default_wifi_sta();
    esp_netif_set_hostname(netif, s->hostname);
    wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&init));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));   // credentials stay in our namespace only
    // Tunisia: channels 1-13, never 14, whatever the access point announces.
    wifi_country_t cc = {.cc = "TN", .schan = 1, .nchan = 13, .policy = WIFI_COUNTRY_POLICY_MANUAL};
    ESP_ERROR_CHECK(esp_wifi_set_country(&cc));
    esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, wifi_event, NULL);
    esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, wifi_event, NULL);
    wifi_config_t wc = {0};
    strncpy((char *)wc.sta.ssid, s->ssid, sizeof wc.sta.ssid);
    strncpy((char *)wc.sta.password, s->pass, sizeof wc.sta.password);
    wc.sta.threshold.authmode = s->pass[0] ? WIFI_AUTH_WPA2_PSK : WIFI_AUTH_OPEN;
    wc.sta.pmf_cfg.capable = true;
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &wc));
    ESP_ERROR_CHECK(esp_wifi_start());
}
