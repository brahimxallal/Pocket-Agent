#pragma once

#include <stdint.h>

/**
 * Wi-Fi station backstop retry policy, as a pure step function of millis() stamps.
 *
 * The pinned core (Arduino-ESP32 2.0.17, WiFiGeneric.cpp) reconnects from its STA_DISCONNECTED
 * event after the first failed connect and for transient reasons (_isReconnectableReason), but
 * gives up on others, such as AUTH_FAIL while an access point restarts. main.cpp restarts such an
 * abandoned connection with WiFi.reconnect(). That call (esp_wifi_disconnect() then
 * esp_wifi_connect(), WiFiSTA.cpp) aborts any attempt in progress, so it must not fire while the
 * core (or the previous backstop retry) may still be connecting. It is due only when both hold:
 *  * the core has been quiet since its last station event, for a time that depends on which
 *    event came last:
 *     - STA_DISCONNECTED: kWifiQuietPeriodMs. Every failed attempt ends in this event, so a
 *       quiet core after it has abandoned the connection.
 *     - STA_CONNECTED: kWifiDhcpGraceMs. Association does NOT end the attempt: the core sets
 *       WL_IDLE_STATUS here and only STA_GOT_IP sets WL_CONNECTED. With DHCP (the default build,
 *       WIFI_STATIC_IP "") the lease follows later, and a reconnect would tear down the live
 *       association and restart DHCP, every quiet period, without end. A static address gets
 *       GOT_IP at once, so the grace only matters while a lease is pending (or after LOST_IP).
 *  * the backstop's own last attempt (or the link loss, or WiFi.begin() at boot) is at least
 *    kWifiQuietPeriodMs old.
 *
 * The quiet period is longer than a scan plus association plus handshake on the bench, and short
 * enough that an abandoned connection recovers in about 5 s. The grace is longer than a slow DHCP
 * exchange (the IDF client's own retransmissions span several seconds) and still bounds a
 * server that never answers to one retry per 30 s.
 *
 * Stamps are uint32_t millis(); intervals are taken modulo 2^32, so the decision is right across
 * the ~49.7-day wrap. A stamp newer than `now_ms` would read as almost 2^32 ms old, so the caller
 * must read the event stamp before millis(). The event handler stores the stamp, then the kind;
 * the caller loads the kind, then the stamp, so a new kind is never paired with an old stamp (an
 * old kind with a new stamp only delays the retry). Written as C++11 constexpr, like
 * net_config.h, so the host test harness runs the same code as the gnu++11 ESP32 toolchain.
 */
namespace pockethid_net {

constexpr uint32_t kWifiQuietPeriodMs = 5000;
constexpr uint32_t kWifiDhcpGraceMs = 30000;

// The last station event recorded by main.cpp's handler. Before any event the core counts as
// disconnected at millis() 0.
enum class StationEvent : uint8_t { Disconnected, Connected };

// Milliseconds from `since_ms` to `now_ms`, modulo 2^32.
constexpr uint32_t elapsed_ms(uint32_t now_ms, uint32_t since_ms) {
    return uint32_t(now_ms - since_ms);
}

// True when the backstop may call WiFi.reconnect(): the core is quiet for the time its last event
// calls for and the last own attempt is old enough. The caller checks that the link is down.
constexpr bool wifi_backstop_due(uint32_t now_ms, StationEvent last_event,
                                 uint32_t last_event_ms, uint32_t last_attempt_ms) {
    return elapsed_ms(now_ms, last_event_ms) >=
               (last_event == StationEvent::Connected ? kWifiDhcpGraceMs : kWifiQuietPeriodMs) &&
           elapsed_ms(now_ms, last_attempt_ms) >= kWifiQuietPeriodMs;
}

// State carried by main.cpp between loop() calls.
struct WifiRetryState {
    bool was_connected;        // WiFi.status() == WL_CONNECTED at the previous step
    uint32_t last_attempt_ms;  // link loss, the last backstop retry, or WiFi.begin() at boot
};

// What main.cpp does after one step. At most one of link_up, link_lost and reconnect is set.
struct WifiRetryStep {
    WifiRetryState next;
    bool link_up;    // rising edge: start the OTA listener
    bool link_lost;  // falling edge: release all inputs (fail safe)
    bool reconnect;  // call WiFi.reconnect()
};

// The first step runs right after setup(), so WiFi.begin() counts as the first attempt.
constexpr WifiRetryState wifi_retry_boot_state(uint32_t begin_ms) {
    return WifiRetryState{false, begin_ms};
}

namespace detail {
constexpr WifiRetryStep wifi_retry_finish(WifiRetryState state, bool connected, bool link_lost,
                                          bool reconnect, uint32_t now_ms) {
    return WifiRetryStep{
        WifiRetryState{connected, (link_lost || reconnect) ? now_ms : state.last_attempt_ms},
        connected && !state.was_connected, link_lost, reconnect};
}
}  // namespace detail

// One poll of the connectivity backstop. `connected` is WiFi.status() == WL_CONNECTED; the event
// kind and stamp are the handler's, read in the order documented above. A link loss is stamped
// as an attempt, so the backstop never retries on the falling edge itself.
constexpr WifiRetryStep wifi_retry_step(WifiRetryState state, bool connected,
                                        StationEvent last_event, uint32_t last_event_ms,
                                        uint32_t now_ms) {
    return detail::wifi_retry_finish(
        state, connected, !connected && state.was_connected,
        !connected && !state.was_connected &&
            wifi_backstop_due(now_ms, last_event, last_event_ms, state.last_attempt_ms),
        now_ms);
}

}  // namespace pockethid_net
