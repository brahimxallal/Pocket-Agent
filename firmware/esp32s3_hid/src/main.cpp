/**
 * LocalKVM — ESP32-S3-N16R8 TinyUSB Composite HID Bridge Firmware
 * License: MIT
 *
 * Implements:
 * 1. FreeRTOS Wi-Fi UDP task listening on port 6000. Static IPv4 (validated at compile time,
 *    net_config.h) or DHCP, mDNS `<OTA_HOSTNAME>.local`, modem sleep disabled.
 * 2. Hardware Serial0 (UART COM4 @ 921600 baud) framed parser.
 * 3. TinyUSB HID handlers:
 *    - KEY_PRESS (0x10), KEY_RELEASE (0x11), KEY_TAP (0x12), TYPE_TEXT (0x13)
 *    - MOUSE_MOVE_ABS (0x20 in [0, 32767]), MOUSE_BUTTON (0x21), MOUSE_CLICK (0x22),
 *      MOUSE_SCROLL (0x23), MOUSE_MOVE_REL (0x24, signed int8 dx/dy)
 *    - EMERGENCY_STOP (0xFF / 0x03), RELEASE_ALL (0x02)
 * 4. Bounded per-endpoint command/result history; retained retries do not actuate again.
 * 5. 500 ms stuck-key safety watchdog.
 * 6. GPIO 0 physical kill switch (BOOT button).
 * 7. Wi-Fi STA auto-reconnect (the core's event-driven reconnect plus a backstop that retries
 *    once the core has been quiet for 5 s after a disconnect, and gives an association still
 *    waiting for its DHCP lease a longer grace, wifi_retry.h); all inputs are released while the
 *    RF link is down.
 * 8. Authenticated, fail-safe OTA "update mode": on an update the board engages the kill
 *    switch and attempts neutral reports before flash writes. Failed releases remain pending.
 *    OTA is disabled unless a password hash is built in; dual slots do not verify HID health.
 * 9. Emergency-stop polling between 5 ms wait slices and bounded USB transfers.
 *    Incomplete UART candidates expire after 50 ms. These are not real-time guarantees.
 */

#include <Arduino.h>
#include <WiFi.h>
#include <ArduinoOTA.h>
#include <ESPmDNS.h>
#include <atomic>
#include <errno.h>
#include <esp_log.h>
#include "freertos/semphr.h"
#include "lwip/sockets.h"
#include "USB.h"
#include "USBHIDKeyboard.h"
#include "USBHIDMouse.h"

#include "protocol_defs.h"
#include "command_history.h"
#include "uart_parser.h"
#include "watchdog.h"
#include "stop_preemption.h"
#include "keyboard_contract.h"
#include "hid_safety.h"
#include "wifi_config_defaults.h"
#include "net_config.h"
#include "wifi_retry.h"
#include "USBHIDAbsoluteMouse.h"

USBHIDKeyboard Keyboard;
USBHIDMouse Mouse;
USBHIDAbsoluteMouse AbsMouse;
USBHID ReportHid; // send checked reports; Arduino's keyboard/mouse methods discard errors

static const int KILL_SWITCH_PIN = 0; // GPIO 0 (BOOT button, active LOW)

static std::atomic<bool> g_kill_switch_active(false);
static std::atomic<bool> g_update_mode(false);  // true while an OTA flash is in progress (halts all HID)
static bool g_ota_enabled = false;  // set at boot iff an OTA password hash is built in
static bool g_ota_attempted = false; // begin() returns void; this is not listener readiness
static localkvm_protocol::CommandHistory<32> g_history;
static portMUX_TYPE g_dedup_mux = portMUX_INITIALIZER_UNLOCKED;
static StuckKeyWatchdog g_watchdog(500);
static pockethid_keyboard::State g_keyboard_state;
static localkvm_hid::MouseButtons g_mouse_buttons;
static localkvm_hid::ReleaseBarrier g_release_barrier;
static std::atomic<bool> g_usb_invalidated(true);
static std::atomic<bool> g_wifi_invalidated(false);
static std::atomic<uint32_t> g_input_reset(1);
static bool g_wifi_enabled = false;
static SemaphoreHandle_t g_input_mutex = nullptr;

static int g_udp_socket = -1;

// The UDP task owns g_udp_socket: only it may read the socket, including the non-blocking drain
// that lets a STOP pre-empt its own long HID work. loop() (the serial path) runs concurrently.
static std::atomic<TaskHandle_t> g_udp_task(nullptr);
static pockethid_stop::DatagramQueue<struct sockaddr_in, 8> g_udp_held;  // UDP task only
static uint8_t g_udp_drain_buf[pockethid_stop::kDatagramBytes];          // UDP task only
static std::atomic<TaskHandle_t> g_uart_task(nullptr);
static localkvm_protocol::UartParser g_uart_parser;
static pockethid_stop::DatagramQueue<uint32_t, 8> g_uart_held;

// Static IPv4 plan from the build flags (net_config.h). A malformed override fails the build
// rather than falling back to DHCP at runtime.
constexpr pockethid_net::StaticIpStatus kStaticIp =
    pockethid_net::static_ip_status(WIFI_STATIC_IP, WIFI_GATEWAY, WIFI_NETMASK, WIFI_DNS);
static_assert(kStaticIp != pockethid_net::StaticIpStatus::BadAddress,
              "WIFI_STATIC_IP and WIFI_GATEWAY must both be strict dotted-quad IPv4 addresses");
static_assert(kStaticIp != pockethid_net::StaticIpStatus::BadNetmask,
              "WIFI_NETMASK must be contiguous with at least two host bits (e.g. 255.255.255.0)");
static_assert(kStaticIp != pockethid_net::StaticIpStatus::GatewayOffSubnet,
              "WIFI_GATEWAY must be on the same subnet as WIFI_STATIC_IP");
static_assert(kStaticIp != pockethid_net::StaticIpStatus::ReservedHost,
              "WIFI_STATIC_IP and WIFI_GATEWAY must be distinct, non-network, non-broadcast hosts");
static_assert(kStaticIp != pockethid_net::StaticIpStatus::BadDns,
              "WIFI_DNS must be empty (the gateway is used) or a strict dotted-quad IPv4 address");

static IPAddress ip_address(uint32_t addr) {
    return IPAddress(pockethid_net::octet(addr, 0), pockethid_net::octet(addr, 1),
                     pockethid_net::octet(addr, 2), pockethid_net::octet(addr, 3));
}

// Every state transition and its report are ordered together on UART and UDP.
// No application delay is permitted while this mutex is held. The USB API gets
// 10 ms per internal wait (mutex and completion); total time includes scheduling.
// Pulse pacing runs after unlocking.
static void clear_input_ownership_locked() {
    g_keyboard_state.release_all(); // cancels outstanding taps/text before the empty report
    g_mouse_buttons.reset();
    g_watchdog.release_all();
    ++g_input_reset;
}

static bool usb_ready() { return static_cast<bool>(USB) && ReportHid.ready(); }

static bool send_neutral(uint8_t slot) {
    if (slot == 0) {
        const hid_keyboard_report_t report = {};
        return ReportHid.SendReport(HID_REPORT_ID_KEYBOARD, &report, sizeof(report), 10);
    }
    const hid_mouse_report_t report = {};
    return ReportHid.SendReport(HID_REPORT_ID_MOUSE, &report, sizeof(report), 10);
}

static void invalidate_inputs_locked() {
    clear_input_ownership_locked();
    g_release_barrier.request();
}

static void consume_usb_event_locked() {
    const bool usb = g_usb_invalidated.exchange(false);
    const bool wifi = g_wifi_invalidated.exchange(false);
    if (usb || wifi) invalidate_inputs_locked();
}

static void on_usb_event(void *, esp_event_base_t, int32_t, void *) {
    // USB callbacks must not block or send reports. Owner tasks perform recovery.
    g_usb_invalidated = true;
}

static bool release_all_inputs_locked() {
    consume_usb_event_locked();
    invalidate_inputs_locked();
    for (unsigned attempt = 0; attempt < 2 && g_release_barrier.pending(); ++attempt) {
        g_release_barrier.recover_one(usb_ready, send_neutral);
    }
    consume_usb_event_locked();
    return !g_release_barrier.pending();
}

static const char *hid_preflight_locked(uint32_t expected_reset) {
    consume_usb_event_locked();
    if (expected_reset != g_input_reset.load()) return "ERR_CANCELLED";
    if (g_kill_switch_active || g_update_mode) return "KILLED";
    if (xTaskGetCurrentTaskHandle() == g_udp_task.load() && WiFi.status() != WL_CONNECTED) {
        invalidate_inputs_locked();
        return "ERR_LINK_DOWN";
    }
    if (!usb_ready()) {
        invalidate_inputs_locked();
        return "ERR_HID_NOT_READY";
    }
    for (unsigned attempt = 0; attempt < 2 && g_release_barrier.pending(); ++attempt) {
        g_release_barrier.recover_one(usb_ready, send_neutral);
    }
    consume_usb_event_locked();
    if (expected_reset != g_input_reset.load()) return "ERR_CANCELLED";
    return g_release_barrier.pending() ? "ERR_HID_RECOVERY" : nullptr;
}

template<class Send>
static const char *checked_hid_report_locked(Send send) {
    consume_usb_event_locked();
    const localkvm_hid::Result result = g_release_barrier.transmit(usb_ready, send);
    const bool usb_changed = g_usb_invalidated.load();
    if (usb_changed || g_wifi_invalidated.load()) {
        consume_usb_event_locked();
        return usb_changed ? "ERR_HID_NOT_READY" : "ERR_CANCELLED";
    }
    if (xTaskGetCurrentTaskHandle() == g_udp_task.load() && WiFi.status() != WL_CONNECTED) {
        invalidate_inputs_locked();
        return "ERR_LINK_DOWN";
    }
    if (result == localkvm_hid::Result::OK) return nullptr;
    clear_input_ownership_locked();
    if (result == localkvm_hid::Result::NOT_READY) return "ERR_HID_NOT_READY";
    if (result == localkvm_hid::Result::RECOVERING) return "ERR_HID_RECOVERY";
    return "ERR_HID_REPORT"; // possibly delivered: do not replay the action
}

static void release_all_inputs() {
    xSemaphoreTake(g_input_mutex, portMAX_DELAY);
    release_all_inputs_locked();
    xSemaphoreGive(g_input_mutex);
}

static void engage_kill_switch() {
    xSemaphoreTake(g_input_mutex, portMAX_DELAY);
    g_kill_switch_active = true;
    release_all_inputs_locked();
    xSemaphoreGive(g_input_mutex);
    portENTER_CRITICAL(&g_dedup_mux);
    g_history.cancel_pending();
    portEXIT_CRITICAL(&g_dedup_mux);
}

static const char *send_keyboard_report_locked() {
    const pockethid_keyboard::Report source = g_keyboard_state.report();
    hid_keyboard_report_t report = {};
    report.modifier = source.modifiers;
    memcpy(report.keycode, source.keys, sizeof(report.keycode));
    return checked_hid_report_locked([&] {
        return ReportHid.SendReport(HID_REPORT_ID_KEYBOARD, &report, sizeof(report), 10);
    });
}

static const char *send_mouse_report_locked(int8_t x = 0, int8_t y = 0, int8_t wheel = 0) {
    const hid_mouse_report_t report = {g_mouse_buttons.buttons(), x, y, wheel, 0};
    return checked_hid_report_locked([&] {
        return ReportHid.SendReport(HID_REPORT_ID_MOUSE, &report, sizeof(report), 10);
    });
}

static const char *keyboard_result(pockethid_keyboard::Result result) {
    switch (result) {
        case pockethid_keyboard::Result::OK: return "OK";
        case pockethid_keyboard::Result::BUSY: return "ERR_BUSY";
        case pockethid_keyboard::Result::CAPACITY: return "ERR_KEY_CAPACITY";
        default: return "ERR_KEYBOARD";
    }
}

static void sync_keyboard_watchdog_locked(unsigned before) {
    pockethid_keyboard::sync_watchdog(g_watchdog, before, g_keyboard_state.input_count(), millis());
}

// Waits while letting an emergency stop pre-empt the wait (defined after the ACK helpers).
static void preemptible_delay(uint32_t ms);
static void preemptible_tap_delay(uint32_t ms, const pockethid_keyboard::TapToken &tap);

static const char *execute_keyboard_command(uint8_t cmd, const uint8_t *payload, uint8_t len,
                                           uint32_t expected_reset) {
    pockethid_keyboard::Command command;
    if (!pockethid_keyboard::parse(cmd, payload, len, command)) return "ERR_KEYBOARD";
    pockethid_keyboard::TapToken tap;
    xSemaphoreTake(g_input_mutex, portMAX_DELAY);
    const char *error = hid_preflight_locked(expected_reset);
    if (error) {
        xSemaphoreGive(g_input_mutex);
        return error;
    }
    const unsigned before = g_keyboard_state.input_count();
    const pockethid_keyboard::Result result = cmd == CMD_KEY_PRESS ? g_keyboard_state.press(command) :
        (cmd == CMD_KEY_RELEASE ? g_keyboard_state.release(command) : g_keyboard_state.begin_tap(command, tap));
    if (result == pockethid_keyboard::Result::OK) {
        sync_keyboard_watchdog_locked(before);
        if (cmd != CMD_KEY_RELEASE && g_keyboard_state.has_inputs()) g_watchdog.feed(millis());
        error = send_keyboard_report_locked();
    }
    xSemaphoreGive(g_input_mutex);
    if (error) return error;
    if (result != pockethid_keyboard::Result::OK || cmd != CMD_KEY_TAP) return keyboard_result(result);
    preemptible_tap_delay(command.hold_ms, tap);
    xSemaphoreTake(g_input_mutex, portMAX_DELAY);
    consume_usb_event_locked();
    const unsigned before_cleanup = g_keyboard_state.input_count();
    const bool completed = g_keyboard_state.finish_tap(tap);
    if (completed) {
        sync_keyboard_watchdog_locked(before_cleanup);
        error = send_keyboard_report_locked();
    }
    xSemaphoreGive(g_input_mutex);
    return error ? error : (completed ? "OK" : "ERR_CANCELLED");
}

static const char *execute_text(const uint8_t *payload, uint8_t len, uint32_t expected_reset) {
    if (!localkvm_hid::valid_text(payload, len)) return "ERR_TEXT";
    uint32_t generation = 0;
    xSemaphoreTake(g_input_mutex, portMAX_DELAY);
    const char *error = hid_preflight_locked(expected_reset);
    if (error) {
        xSemaphoreGive(g_input_mutex);
        return error;
    }
    if (!g_keyboard_state.begin_text(generation)) {
        xSemaphoreGive(g_input_mutex);
        return "ERR_BUSY";
    }
    xSemaphoreGive(g_input_mutex);
    for (uint8_t i = 0; i < len; ++i) {
        xSemaphoreTake(g_input_mutex, portMAX_DELAY);
        consume_usb_event_locked();
        if (g_kill_switch_active || g_update_mode || !g_keyboard_state.text_current(generation)) {
            xSemaphoreGive(g_input_mutex);
            return "ERR_CANCELLED";
        }
        hid_keyboard_report_t report = {};
        localkvm_hid::text_key(payload[i], report.keycode[0], report.modifier);
        const unsigned inputs = 1 + localkvm_hid::button_count(report.modifier);
        pockethid_keyboard::sync_watchdog(g_watchdog, 0, inputs, millis());
        error = checked_hid_report_locked([&] {
            return ReportHid.SendReport(HID_REPORT_ID_KEYBOARD, &report, sizeof(report), 10);
        });
        xSemaphoreGive(g_input_mutex);
        if (error) return error;
        preemptible_delay(10);
        xSemaphoreTake(g_input_mutex, portMAX_DELAY);
        consume_usb_event_locked();
        if (!g_keyboard_state.text_current(generation)) {
            xSemaphoreGive(g_input_mutex);
            return "ERR_CANCELLED";
        }
        report = {};
        error = checked_hid_report_locked([&] {
            return ReportHid.SendReport(HID_REPORT_ID_KEYBOARD, &report, sizeof(report), 10);
        });
        if (!error) pockethid_keyboard::sync_watchdog(g_watchdog, inputs, 0, millis());
        xSemaphoreGive(g_input_mutex);
        if (error) return error;
        preemptible_delay(5);
    }
    xSemaphoreTake(g_input_mutex, portMAX_DELAY);
    consume_usb_event_locked();
    const bool completed = g_keyboard_state.text_current(generation);
    if (completed) {
        g_keyboard_state.end_text(generation);
    }
    xSemaphoreGive(g_input_mutex);
    return completed ? "OK" : "ERR_CANCELLED";
}

static size_t build_ack_frame(uint16_t seq, uint8_t cmd_code, const char *status_str, uint8_t *out_buf, size_t max_len) {
    uint8_t len = (uint8_t)strlen(status_str);
    if (6 + len + 4 > max_len) {
        return 0;
    }
    out_buf[0] = SYNC_0;
    out_buf[1] = SYNC_1;
    out_buf[2] = (uint8_t)((seq >> 8) & 0xFF);
    out_buf[3] = (uint8_t)(seq & 0xFF);
    // A kill discovered after receive-path admission must have the same global
    // opcode as a kill rejected before dispatch, so the controller latches it.
    out_buf[4] = get_ack_cmd(strcmp(status_str, "KILLED") == 0 ? static_cast<uint8_t>(CMD_EMERGENCY_STOP) : cmd_code);
    out_buf[5] = len;
    memcpy(&out_buf[6], status_str, len);
    uint32_t crc = crc32_ieee(out_buf, 6 + len);
    out_buf[6 + len + 0] = (uint8_t)((crc >> 24) & 0xFF);
    out_buf[6 + len + 1] = (uint8_t)((crc >> 16) & 0xFF);
    out_buf[6 + len + 2] = (uint8_t)((crc >> 8) & 0xFF);
    out_buf[6 + len + 3] = (uint8_t)(crc & 0xFF);
    return 6 + len + 4;
}

static void send_serial_ack_frame(uint16_t seq, uint8_t cmd_code, const char *status_str) {
    uint8_t buf[64];
    size_t sz = build_ack_frame(seq, cmd_code, status_str, buf, sizeof(buf));
    if (sz > 0) {
        Serial.write(buf, sz);
    }
}

static void send_udp_ack_frame(int sock, const struct sockaddr_in *dest_addr, socklen_t addr_len,
                               uint16_t seq, uint8_t cmd_code, const char *status_str) {
    uint8_t buf[64];
    size_t sz = build_ack_frame(seq, cmd_code, status_str, buf, sizeof(buf));
    if (sz > 0 && sock >= 0 && dest_addr != nullptr) {
        sendto(sock, buf, sz, 0, (const struct sockaddr *)dest_addr, addr_len);
    }
}

// ---- Emergency-stop pre-emption (stop_preemption.h) --------------------------------------
// Long HID work waits in kStopPollMs slices. Before each slice the BOOT button is read from
// whichever task runs the work, and the UDP task drains the datagrams already waiting on its
// own socket: a STOP latches the kill switch at once, other frames are held in order for the
// receive loop (beyond 8, dropped unanswered). Never called with g_input_mutex held.

static int udp_receive_now(uint8_t *buf, size_t cap, struct sockaddr_in &addr, uint32_t &addr_len) {
    socklen_t len = sizeof(addr);
    const int n = recvfrom(g_udp_socket, buf, cap, MSG_DONTWAIT, (struct sockaddr *)&addr, &len);
    addr_len = (uint32_t)len;
    return n;  // < 0: nothing waiting, or a socket error the receive loop handles next time
}

static void udp_stop_now(const uint8_t *frame, size_t n, const struct sockaddr_in &addr,
                         uint32_t addr_len) {
    (void)n;
    engage_kill_switch();
    send_udp_ack_frame(g_udp_socket, &addr, (socklen_t)addr_len, pockethid_stop::frame_seq(frame),
                       frame[4], "STOPPED");
}

// UART belongs to loopTask, including when it is inside a paced key/click/text.
// The parser never waits for bytes. Other complete commands are held until the
// current command finishes; STOP bypasses that bounded queue.
static bool service_uart_frames() {
    if (xTaskGetCurrentTaskHandle() != g_uart_task.load()) return true;
    static uint32_t seen_reset = g_input_reset.load();
    static bool draining = false;
    uint8_t frame[pockethid_stop::kDatagramBytes];
    size_t length = 0;
    uint32_t ignored_addr = 0;
    uint32_t ignored_len = 0;
    const uint32_t reset = g_input_reset.load();
    if (reset != seen_reset) {
        g_uart_parser.clear();
        while (g_uart_held.pop(frame, length, ignored_addr, ignored_len)) {}
        seen_reset = reset;
        draining = true;
    }
    auto extract = [&](uint32_t now) {
        while (g_uart_parser.next(now, frame, length)) {
            if (seen_reset != g_input_reset.load()) return false;
            if (pockethid_stop::is_stop_frame(frame, length)) {
                engage_kill_switch();
                send_serial_ack_frame(pockethid_stop::frame_seq(frame), frame[4], "STOPPED");
                return false;
            }
            // Overflow is unanswered, never a false definitive failure.
            if (!draining) g_uart_held.push(frame, length, seen_reset, 0);
        }
        return true;
    };
    if (!extract(millis())) return false;
    for (unsigned read = 0; read < pockethid_stop::kDatagramBytes && Serial.available(); ++read) {
        const int value = Serial.read();
        if (value < 0) break;
        if (seen_reset != g_input_reset.load()) break;
        g_uart_parser.push(static_cast<uint8_t>(value), millis());
        if (!extract(millis())) return false;
    }
    if (draining && !Serial.available()) {
        // Scan the discarded backlog for STOP even behind a malformed partial
        // header; no need to wait out that candidate when all ordinary data dies.
        if (!extract(millis() + localkvm_protocol::UartParser::kFrameTimeoutMs)) return false;
        g_uart_parser.clear();
        draining = false;
    }
    return !draining && seen_reset == g_input_reset.load();
}

// Owner-only fence. A successful ordinary ACK is published only after the
// reset's old RX backlog is discarded. Otherwise a fresh post-ACK command could
// be mistaken for pre-reset work. Under saturation withhold that ACK; its result
// remains cached for an exact retry after the fence closes.
static bool synchronize_udp_reset(uint32_t *snapshot = nullptr) {
    static uint32_t seen_reset = g_input_reset.load();
    static bool draining = false;
    uint8_t discarded_frame[pockethid_stop::kDatagramBytes];
    sockaddr_in addr;
    size_t length = 0;
    uint32_t addr_len = 0;
    const uint32_t reset = g_input_reset.load();
    if (reset != seen_reset) {
        while (g_udp_held.pop(discarded_frame, length, addr, addr_len)) {}
        seen_reset = reset;
        draining = true;
    }
    for (unsigned count = 0; draining && count < pockethid_stop::kMaxDrainPerPoll; ++count) {
        addr_len = sizeof(addr);
        const int discarded = udp_receive_now(discarded_frame, sizeof(discarded_frame), addr, addr_len);
        if (discarded < 0) { draining = false; break; }
        if (pockethid_stop::is_stop_frame(discarded_frame, static_cast<size_t>(discarded))) {
            udp_stop_now(discarded_frame, discarded, addr, addr_len);
        }
    }
    const bool ready = !draining && seen_reset == g_input_reset.load();
    if (ready && snapshot) *snapshot = seen_reset;
    return ready;
}

static void manage_connectivity_and_ota();

static void service_stop_sources() {
    if (digitalRead(KILL_SWITCH_PIN) == LOW) {
        engage_kill_switch();
    }
    xSemaphoreTake(g_input_mutex, portMAX_DELAY);
    consume_usb_event_locked();
    if (g_watchdog.check_timeout(millis())) release_all_inputs_locked();
    g_release_barrier.recover_one(usb_ready, send_neutral);
    xSemaphoreGive(g_input_mutex);
    service_uart_frames();
    if (xTaskGetCurrentTaskHandle() == g_uart_task.load()) manage_connectivity_and_ota();
    const TaskHandle_t udp_task = g_udp_task.load();
    if (udp_task == nullptr || xTaskGetCurrentTaskHandle() != udp_task || g_udp_socket < 0) {
        return;  // only the UDP task may read its own socket
    }
    // Overflow is dropped unanswered, like a lost packet (stop_preemption.h).
    pockethid_stop::drain_pending(g_udp_held, g_udp_drain_buf, udp_receive_now, udp_stop_now);
}

static uint32_t stop_clock_ms() { return (uint32_t)millis(); }
static void stop_sleep_ms(uint32_t ms) { delay(ms); }
static bool stop_latched() { return g_kill_switch_active.load(); }

static void preemptible_delay(uint32_t ms) {
    pockethid_stop::preemptible_wait(ms, stop_clock_ms, service_stop_sources, stop_sleep_ms,
                                  stop_latched);
}

static void preemptible_tap_delay(uint32_t ms, const pockethid_keyboard::TapToken &tap) {
    pockethid_stop::preemptible_wait(ms, stop_clock_ms, [&] {
        xSemaphoreTake(g_input_mutex, portMAX_DELAY);
        consume_usb_event_locked();
        localkvm_hid::keep_tap_alive(g_keyboard_state, tap, g_watchdog, millis());
        xSemaphoreGive(g_input_mutex);
        service_stop_sources();
    }, stop_sleep_ms, stop_latched);
}

static const char *execute_mouse_click(uint8_t buttons, bool position, uint16_t x, uint16_t y,
                                       uint32_t expected_reset) {
    xSemaphoreTake(g_input_mutex, portMAX_DELAY);
    const char *error = hid_preflight_locked(expected_reset);
    if (!error && !g_mouse_buttons.begin_click(buttons)) error = "ERR_BUSY";
    const uint32_t generation = g_release_barrier.generation();
    if (!error) {
        localkvm_hid::sync_mouse_watchdog(g_watchdog, 0, buttons, millis());
        if (position) error = checked_hid_report_locked([&] { return AbsMouse.move(x, y); });
        if (!error) error = send_mouse_report_locked();
    }
    xSemaphoreGive(g_input_mutex);
    if (error) return error;
    preemptible_delay(20);
    xSemaphoreTake(g_input_mutex, portMAX_DELAY);
    consume_usb_event_locked();
    if (generation != g_release_barrier.generation() || !g_mouse_buttons.click_active()) {
        xSemaphoreGive(g_input_mutex);
        return "ERR_CANCELLED";
    }
    g_mouse_buttons.finish_click();
    localkvm_hid::sync_mouse_watchdog(g_watchdog, buttons, 0, millis());
    error = send_mouse_report_locked();
    xSemaphoreGive(g_input_mutex);
    return error ? error : "OK";
}

/**
 * Execute a validated command. Wire CRC is integrity checking, not authentication.
 */
static const char *execute_hid_command(uint8_t cmd, const uint8_t *payload, uint8_t len,
                                       uint32_t expected_reset) {
    const char *error = localkvm_hid::command_error(cmd, payload, len);
    if (error) return error;
    if (pockethid_keyboard::is_command(cmd)) return execute_keyboard_command(cmd, payload, len, expected_reset);
    if (cmd == CMD_TYPE_TEXT) return execute_text(payload, len, expected_reset);
    if (cmd == CMD_MOUSE_CLICK) {
        const uint16_t x = len == 5 ? static_cast<uint16_t>((payload[0] << 8) | payload[1]) : 0;
        const uint16_t y = len == 5 ? static_cast<uint16_t>((payload[2] << 8) | payload[3]) : 0;
        return execute_mouse_click(payload[len - 1], len == 5, x, y, expected_reset);
    }
    if (cmd == CMD_MOUSE_BUTTON && payload[1] == 2) {
        return execute_mouse_click(payload[0], false, 0, 0, expected_reset);
    }
    xSemaphoreTake(g_input_mutex, portMAX_DELAY);

    if (g_update_mode || g_kill_switch_active) {
        xSemaphoreGive(g_input_mutex);
        return "KILLED";
    }
    // PING reports transport liveness; RELEASE_ALL is allowed to repair a failed USB path.
    if (cmd != CMD_PING && cmd != CMD_RELEASE_ALL) error = hid_preflight_locked(expected_reset);
    if (!error && g_mouse_buttons.click_active() &&
        (cmd == CMD_MOUSE_MOVE_ABS || cmd == CMD_MOUSE_MOVE_REL || cmd == CMD_MOUSE_SCROLL)) {
        error = "ERR_BUSY"; // do not turn another task's click into a drag
    }
    if (error) {
        xSemaphoreGive(g_input_mutex);
        return error;
    }

    switch (cmd) {
        case CMD_PING:
            break;

        case CMD_RELEASE_ALL:
            if (!release_all_inputs_locked()) error = "ERR_HID_RECOVERY";
            break;

        case CMD_EMERGENCY_STOP:
        case CMD_EMERGENCY_STOP_LEGACY:
            g_kill_switch_active = true;
            if (!release_all_inputs_locked()) error = "ERR_HID_RECOVERY";
            break;

        case CMD_MOUSE_MOVE_ABS:
            {
                uint16_t x = ((uint16_t)payload[0] << 8) | payload[1];
                uint16_t y = ((uint16_t)payload[2] << 8) | payload[3];
                error = checked_hid_report_locked([&] { return AbsMouse.move(x, y); });
            }
            break;

        case CMD_MOUSE_BUTTON:
            if (g_mouse_buttons.click_active()) {
                error = "ERR_BUSY";
            } else {
                const uint8_t before = g_mouse_buttons.buttons();
                const uint8_t after = g_mouse_buttons.set(payload[0], payload[1] == 1);
                localkvm_hid::sync_mouse_watchdog(g_watchdog, before, after, millis());
                if (payload[1] == 1 && after) g_watchdog.feed(millis());
                error = send_mouse_report_locked();
            }
            break;

        case CMD_MOUSE_SCROLL:
            error = send_mouse_report_locked(0, 0, (int8_t)payload[0]);
            break;

        case CMD_MOUSE_MOVE_REL:
            // Relative pointer move: payload is two signed int8 deltas [dx, dy] in [-127, 127].
            error = send_mouse_report_locked((int8_t)payload[0], (int8_t)payload[1], 0);
            break;

        default:
            error = "ERR_COMMAND";
            break;
    }
    xSemaphoreGive(g_input_mutex);
    return error ? error : "OK";
}

static void execute_with_history(const localkvm_protocol::Peer &peer, const uint8_t *frame,
                                 uint32_t expected_reset, char (&status)[32]) {
    if (g_kill_switch_active || g_update_mode) {
        snprintf(status, sizeof(status), "%s", "KILLED");
        return;
    }
    if (peer.transport == 1 && WiFi.status() != WL_CONNECTED) {
        snprintf(status, sizeof(status), "%s", "ERR_LINK_DOWN");
        return;
    }
    portENTER_CRITICAL(&g_dedup_mux);
    const localkvm_protocol::Decision decision = g_history.begin(
        peer, pockethid_stop::frame_seq(frame), frame[4], frame + 6, frame[5]);
    portEXIT_CRITICAL(&g_dedup_mux);
    if (!decision.execute) {
        memcpy(status, decision.status, sizeof(status));
        return;
    }
    const char *result = execute_hid_command(frame[4], frame + 6, frame[5], expected_reset);
    portENTER_CRITICAL(&g_dedup_mux);
    // Transient ERR_BUSY never emits a HID report; release the reservation so an
    // exact same-seq retry succeeds once the concurrent input finishes.
    const bool current = strcmp(result, "ERR_BUSY") == 0
        ? g_history.release(decision.token)
        : g_history.finish(decision.token, result);
    portEXIT_CRITICAL(&g_dedup_mux);
    snprintf(status, sizeof(status), "%s", current ? result : "ERR_CANCELLED");
}

/**
 * Opens the command socket bound to INADDR_ANY:UDP_LISTEN_PORT with a 10 ms receive timeout.
 * Retries instead of giving up: a failed socket() or bind() (for example while lwIP is short of
 * sockets during a reconnect) must not leave the board without its Wi-Fi path until a reset.
 * The INADDR_ANY binding survives link drops and address changes, so it is opened once.
 */
static int open_udp_socket() {
    while (true) {
        int sock = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
        if (sock >= 0) {
            struct sockaddr_in serv_addr;
            memset(&serv_addr, 0, sizeof(serv_addr));
            serv_addr.sin_family = AF_INET;
            serv_addr.sin_port = htons(UDP_LISTEN_PORT);
            serv_addr.sin_addr.s_addr = htonl(INADDR_ANY);

            if (bind(sock, (struct sockaddr *)&serv_addr, sizeof(serv_addr)) == 0) {
                struct timeval tv;
                tv.tv_sec = 0;
                tv.tv_usec = 10000;
                setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
                return sock;
            }
            close(sock);
        }
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
}

/**
 * FreeRTOS Wi-Fi UDP reception task (runs pinned to Core 0).
 */
static void wifi_udp_task(void *param) {
    (void)param;
    g_udp_task = xTaskGetCurrentTaskHandle();

    // Await Wi-Fi connection
    while (WiFi.status() != WL_CONNECTED) {
        vTaskDelay(pdMS_TO_TICKS(100));
    }

    g_udp_socket = open_udp_socket();

    uint8_t rx_buf[pockethid_stop::kDatagramBytes];
    unsigned noise_burst = 0;

    while (1) {
        uint32_t captured_reset = 0;
        if (!synchronize_udp_reset(&captured_reset)) {
            vTaskDelay(1);
            continue;
        }
        struct sockaddr_in client_addr;
        socklen_t client_len = sizeof(client_addr);
        int n;

        // Datagrams held while a long command ran are served first, in arrival order.
        size_t held_n = 0;
        uint32_t held_addr_len = 0;
        if (g_udp_held.pop(rx_buf, held_n, client_addr, held_addr_len)) {
            n = (int)held_n;
            client_len = (socklen_t)held_addr_len;
        } else {
            n = recvfrom(g_udp_socket, rx_buf, sizeof(rx_buf), 0, (struct sockaddr *)&client_addr, &client_len);
            if (n < 0 && errno != EAGAIN && errno != EWOULDBLOCK) {
                // A socket error, not the receive timeout: rebuild the socket instead of spinning.
                close(g_udp_socket);
                vTaskDelay(pdMS_TO_TICKS(100));
                g_udp_socket = open_udp_socket();
                noise_burst = 0;
                continue;
            }
        }
        if (n < 10) {
            if (n < 0) {
                noise_burst = 0;
            } else if (++noise_burst >= pockethid_stop::kMaxDrainPerPoll) {
                noise_burst = 0;
                vTaskDelay(1);
            }
            continue;
        }

        // Validate sync header
        if (rx_buf[0] != SYNC_0 || rx_buf[1] != SYNC_1) {
            if (++noise_burst >= pockethid_stop::kMaxDrainPerPoll) {
                noise_burst = 0;
                vTaskDelay(1);
            }
            continue;
        }

        uint16_t seq = ((uint16_t)rx_buf[2] << 8) | rx_buf[3];
        uint8_t cmd = rx_buf[4];
        uint8_t len = rx_buf[5];

        if ((size_t)n != (size_t)(6 + len + 4)) {
            send_udp_ack_frame(g_udp_socket, &client_addr, client_len, seq, 0xFF, "ERR_LEN");
            if (++noise_burst >= pockethid_stop::kMaxDrainPerPoll) {
                noise_burst = 0;
                vTaskDelay(1);
            }
            continue;
        }

        uint32_t rx_crc = ((uint32_t)rx_buf[6 + len + 0] << 24) |
                          ((uint32_t)rx_buf[6 + len + 1] << 16) |
                          ((uint32_t)rx_buf[6 + len + 2] << 8)  |
                          (uint32_t)rx_buf[6 + len + 3];

        if (rx_crc != crc32_ieee(rx_buf, 6 + len)) {
            send_udp_ack_frame(g_udp_socket, &client_addr, client_len, seq, 0xFF, "ERR_CRC");
            if (++noise_burst >= pockethid_stop::kMaxDrainPerPoll) {
                noise_burst = 0;
                vTaskDelay(1);
            }
            continue;
        }
        noise_burst = 0;

        // Emergency stop overrides everything
        if (cmd == CMD_EMERGENCY_STOP || cmd == CMD_EMERGENCY_STOP_LEGACY) {
            engage_kill_switch();
            send_udp_ack_frame(g_udp_socket, &client_addr, client_len, seq, cmd, "STOPPED");
            continue;
        }

        const localkvm_protocol::Peer peer = {1, client_addr.sin_addr.s_addr, client_addr.sin_port};
        char status[32];
        execute_with_history(peer, rx_buf, captured_reset, status);
        if (!synchronize_udp_reset()) {
            vTaskDelay(1);
            continue;
        }
        if (g_kill_switch_active || g_update_mode) snprintf(status, sizeof(status), "%s", "KILLED");
        send_udp_ack_frame(g_udp_socket, &client_addr, client_len, seq, cmd, status);
    }
}

// ---- OTA: authenticated, fail-safe "update mode" --------------------------
// Contract:
//  * Fail closed: OTA is disabled unless a non-empty MD5 password hash is built in
//    (OTA_PASSWORD_HASH, injected from the git-ignored platformio_override.ini).
//  * On an update handshake the board enters UPDATE MODE -- it engages the kill switch
//    and releases every input BEFORE any flash write, so no key or click can occur while
//    reflashing. No real-time operator action is required.
//  * Dual app slots are available, but Arduino marks a boot valid before setup;
//    automatic rollback therefore does not establish working HID or connectivity.
//  * Nothing is printed on Serial: that UART is the deterministic command channel.
static void ota_enter_update_mode() {
    xSemaphoreTake(g_input_mutex, portMAX_DELAY);
    g_update_mode = true;
    g_kill_switch_active = true;  // blocks all HID dispatch on both the serial and UDP paths
    release_all_inputs_locked();
    xSemaphoreGive(g_input_mutex);
    portENTER_CRITICAL(&g_dedup_mux);
    g_history.cancel_pending();
    portEXIT_CRITICAL(&g_dedup_mux);
}

static void ota_setup() {
    if (strlen(OTA_PASSWORD_HASH) == 0) {
        g_ota_enabled = false;  // no credential -> no OTA listener at all
        return;
    }
    g_ota_enabled = true;
    ArduinoOTA.setHostname(OTA_HOSTNAME);
    ArduinoOTA.setPort(OTA_PORT);
    ArduinoOTA.setPasswordHash(OTA_PASSWORD_HASH);
    ArduinoOTA.setMdnsEnabled(false);  // mDNS is owned by mdns_setup(), with or without OTA
    ArduinoOTA.onStart([]() { ota_enter_update_mode(); });
    ArduinoOTA.onError([](ota_error_t) { g_update_mode = false; });  // failed: stay killed until reset
}

// mDNS: `<OTA_HOSTNAME>.local` plus a `_pockethid-hid._udp` record for the command port. Started
// once: the IDF mDNS component registers its own Wi-Fi/IP event handlers and re-announces after
// every reconnect. Discovery is a convenience; the static address (or DHCP lease) works without it.
static void mdns_setup() {
    if (!MDNS.begin(OTA_HOSTNAME)) {
        return;
    }
    MDNS.addService("pockethid-hid", "udp", UDP_LISTEN_PORT);
    if (g_ota_enabled) {
        MDNS.enableArduino(OTA_PORT, true);  // espota discovery, formerly from ArduinoOTA.begin()
    }
}

// Wi-Fi reconnection backstop. The core reconnects from its STA_DISCONNECTED event for transient
// reasons (WiFiGeneric.cpp _isReconnectableReason, Arduino-ESP32 2.0.17) but gives up on others,
// such as AUTH_FAIL while an access point restarts. A reconnect() aborts the attempt in progress,
// so the former fixed 2 s polling could keep a slow association from ever completing. The
// backstop therefore retries only after the core has been quiet for kWifiQuietPeriodMs after a
// disconnect (kWifiDhcpGraceMs after an association still waiting for its DHCP lease) and its own
// last attempt is at least kWifiQuietPeriodMs old. The whole decision is the pure, unit-tested
// pockethid_net::wifi_retry_step (wifi_retry.h); this file only snapshots its inputs and acts.
//
// Last station event and its stamp, written by the Wi-Fi event task. The handler stores the
// stamp, then the kind; it only records them and must stay that small.
static std::atomic<uint32_t> g_last_station_event_ms(0);
static std::atomic<pockethid_net::StationEvent> g_last_station_event(
    pockethid_net::StationEvent::Disconnected);

static void on_station_event(arduino_event_id_t event) {
    if (event == ARDUINO_EVENT_WIFI_STA_DISCONNECTED) g_wifi_invalidated = true;
    g_last_station_event_ms = millis();
    g_last_station_event = event == ARDUINO_EVENT_WIFI_STA_CONNECTED
                               ? pockethid_net::StationEvent::Connected
                               : pockethid_net::StationEvent::Disconnected;
}

// Starts the OTA listener on the first connection, releases inputs on RF loss, restarts a
// connection attempt the core abandoned, and services OTA.
static void manage_connectivity_and_ota() {
    if (!g_wifi_enabled) return;
    // The first call runs right after setup(), so WiFi.begin() counts as the first attempt.
    static pockethid_net::WifiRetryState state = pockethid_net::wifi_retry_boot_state(millis());
    // Snapshot order (wifi_retry.h): the event kind, then its stamp, then millis(). A stamp newer
    // than `now` would look 2^32 ms old; a new kind with an old stamp could retry too early.
    const pockethid_net::StationEvent last_station_event = g_last_station_event;
    const uint32_t last_station_event_ms = g_last_station_event_ms;
    const bool connected = (WiFi.status() == WL_CONNECTED);
    const uint32_t now = millis();
    const pockethid_net::WifiRetryStep step = pockethid_net::wifi_retry_step(
        state, connected, last_station_event, last_station_event_ms, now);
    state = step.next;

    static uint32_t last_ota_begin_ms = 0;
    if (connected && g_ota_enabled && (!g_ota_attempted || now - last_ota_begin_ms >= 5000)) {
        // begin() returns void. The pinned core makes successful repeats no-ops;
        // retry periodically because a failed UDP bind leaves it uninitialized.
        ArduinoOTA.begin();
        g_ota_attempted = true;
        last_ota_begin_ms = now;
    }
    if (step.link_lost) {
        release_all_inputs();  // fail safe: hold nothing while the link is down
    }
    if (step.reconnect) {
        // reconnect() raises its own STA_DISCONNECTED (ASSOC_LEAVE), which restarts the quiet
        // period, so retries are spaced by at least one quiet period after each event.
        WiFi.reconnect();
    }

    if (connected && g_ota_attempted) {
        ArduinoOTA.handle();
    }
}

void setup() {
    pinMode(KILL_SWITCH_PIN, INPUT_PULLUP);
    Serial.begin(921600);
    Serial.setDebugOutput(false);
    esp_log_level_set("*", ESP_LOG_NONE);
    // UART0 carries the binary command protocol, so no log text may reach it. setDebugOutput(false)
    // detaches the core's log_printf()/ets_printf() from UART0; esp_log_level_set() silences the
    // IDF ESP_LOGx output (Wi-Fi, lwIP, mDNS, OTA) that goes to the UART0 console; and
    // -DCORE_DEBUG_LEVEL=0 (platformio.ini) compiles the Arduino log_x() calls out. Unavoidable:
    // the ROM boot text at reset, IDF logs before setup() (initArduino sets the ERROR level), and
    // panic/abort backtraces. The controller resynchronizes on SYNC bytes and CRC.
    g_input_mutex = xSemaphoreCreateMutex();
    if (g_input_mutex == nullptr) {
        g_kill_switch_active = true;
        while (true) delay(1000); // fail closed before any HID, Wi-Fi or parser task starts
    }
    g_uart_task = xTaskGetCurrentTaskHandle();

    Keyboard.begin();
    Mouse.begin();
    AbsMouse.begin();
    ReportHid.begin();
    USB.onEvent(on_usb_event);
    USB.begin();

    // Credential-free builds remain UART-only. Never repeatedly start/retry an
    // unconfigured radio or UDP task, and never open an unconfigured OTA service.
    g_wifi_enabled = WIFI_SSID[0] != '\0';
    if (!g_wifi_enabled) return;

    // Wi-Fi station. Call order matters with the pinned core (Arduino-ESP32 2.0.17):
    //  * setSleep() before the radio starts. The STA_START handler re-applies the core's stored
    //    sleep type (WIFI_PS_MIN_MODEM by default on the S3), which races a direct
    //    esp_wifi_set_ps(). Modem sleep holds frames for the station until its next beacon wake.
    //  * config() stops the DHCP client and sets the address on the interface before begin().
    //    The core's reconnect (disconnect() + begin()) keeps it: begin() only restarts DHCP when
    //    no static address is configured.
    //  * onEvent() before the event task starts, so the callback list is not modified while it
    //    runs and no early event is missed. Callbacks run after the core's own handling.
    WiFi.onEvent(on_station_event, ARDUINO_EVENT_WIFI_STA_DISCONNECTED);
    WiFi.onEvent(on_station_event, ARDUINO_EVENT_WIFI_STA_CONNECTED);
    WiFi.setSleep(WIFI_PS_NONE);
    WiFi.mode(WIFI_STA);
    if (kStaticIp == pockethid_net::StaticIpStatus::Static) {
        WiFi.config(ip_address(uint32_t(pockethid_net::parse_ipv4(WIFI_STATIC_IP))),
                    ip_address(uint32_t(pockethid_net::parse_ipv4(WIFI_GATEWAY))),
                    ip_address(uint32_t(pockethid_net::parse_ipv4(WIFI_NETMASK))),
                    ip_address(pockethid_net::dns_or_gateway(WIFI_DNS, WIFI_GATEWAY)));
    }
    WiFi.setAutoReconnect(true);  // the core reconnects from its disconnect event
    WiFi.begin(WIFI_SSID, WIFI_PASS);

    // Configure authenticated OTA (a no-op unless a password hash is built in), then mDNS.
    ota_setup();
    mdns_setup();

    // Start FreeRTOS Wi-Fi UDP task on Core 0. 6 KiB of stack: a pre-empting STOP is
    // acknowledged from inside TYPE_TEXT, deeper than the receive loop's own sendto().
    if (xTaskCreatePinnedToCore(
            wifi_udp_task,
            "wifi_udp_task",
            6144,
            NULL,
            5,
            NULL,
            0
        ) != pdPASS) {
        g_wifi_enabled = false;
        g_ota_enabled = false;
        WiFi.disconnect(true);
        engage_kill_switch();
    }
}

void loop() {
    // 1. Hardware Kill Switch check (BOOT button active LOW)
    if (digitalRead(KILL_SWITCH_PIN) == LOW) {
        engage_kill_switch();
    }

    // 2. 500 ms Stuck-Key Hardware Watchdog
    xSemaphoreTake(g_input_mutex, portMAX_DELAY);
    consume_usb_event_locked();
    if (g_watchdog.check_timeout(millis())) release_all_inputs_locked();
    g_release_barrier.recover_one(usb_ready, send_neutral);
    xSemaphoreGive(g_input_mutex);

    // 3. Wi-Fi self-heal + authenticated OTA servicing (enters update mode on a push)
    manage_connectivity_and_ota();

    // 4. Bounded nonblocking UART work, also called during paced operations.
    service_uart_frames();
    uint8_t frame[pockethid_stop::kDatagramBytes];
    size_t length = 0;
    uint32_t captured_reset = 0, ignored_len = 0;
    if (!g_uart_held.pop(frame, length, captured_reset, ignored_len)) return;
    const localkvm_protocol::Peer peer = {0, 0, 0};
    char status[32];
    execute_with_history(peer, frame, captured_reset, status);
    if (!service_uart_frames()) return;
    if (g_kill_switch_active || g_update_mode) snprintf(status, sizeof(status), "%s", "KILLED");
    send_serial_ack_frame(pockethid_stop::frame_seq(frame), frame[4], status);
}
