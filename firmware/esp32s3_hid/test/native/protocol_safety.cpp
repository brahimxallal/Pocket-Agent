#include "command_history.h"
#include "uart_parser.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>

#define CHECK(value) do { if (!(value)) { std::fprintf(stderr, "%s:%d: %s\n", __FILE__, __LINE__, #value); std::exit(1); } } while (0)
using namespace localkvm_protocol;
static const Peer serial = {0, 0, 0};
static const Peer udp = {1, 0x01020304, 6000};
static const uint8_t key[] = {4};

static void pending_and_results() {
    CommandHistory<4> history;
    const Decision first = history.begin(serial, 10, CMD_KEY_PRESS, key, 1);
    CHECK(first.execute);
    CHECK(std::strcmp(history.begin(serial, 10, CMD_KEY_PRESS, key, 1).status, "ERR_PENDING") == 0);
    CHECK(history.finish(first.token, "ERR_USB_SEND"));
    CHECK(std::strcmp(history.begin(serial, 10, CMD_KEY_PRESS, key, 1).status, "ERR_USB_SEND") == 0);
    CHECK(!history.finish(first.token, "OK"));
    const Decision second = history.begin(serial, 11, CMD_KEY_PRESS, key, 1);
    CHECK(second.execute && history.finish(second.token, "OK"));
    const Decision copy = history.begin(serial, 11, CMD_KEY_PRESS, key, 1);
    CHECK(!copy.execute && std::strcmp(copy.status, "OK") == 0);
}

static void payload_collision() {
    CommandHistory<4> history;
    CHECK(history.begin(serial, 1, CMD_KEY_PRESS, key, 1).execute);
    const uint8_t other[] = {5};
    CHECK(std::strcmp(history.begin(serial, 1, CMD_KEY_PRESS, other, 1).status, "ERR_SEQ_COLLISION") == 0);
    CHECK(std::strcmp(history.begin(serial, 1, CMD_KEY_RELEASE, key, 1).status, "ERR_SEQ_COLLISION") == 0);
    CHECK(std::strcmp(history.begin(serial, 1, CMD_KEY_PRESS, nullptr, 0).status, "ERR_SEQ_COLLISION") == 0);
}

static void peer_isolation() {
    CommandHistory<4> history;
    CHECK(history.begin(serial, 1, CMD_KEY_PRESS, key, 1).execute);
    CHECK(history.begin(udp, 1, CMD_KEY_PRESS, key, 1).execute);
    const Peer second = {1, udp.address, 6001};
    CHECK(history.begin(second, 1, CMD_KEY_PRESS, key, 1).execute);
    const Peer third = {1, 0x05060708, 6001};
    const Decision final = history.begin(third, 1, CMD_KEY_PRESS, key, 1);
    CHECK(final.execute && history.finish(final.token, "OK"));
    // Repeated UDP reopen uses new source ports. Completed entries can recycle;
    // old, still-running commands must retain their reservation.
    for (uint16_t port = 6002; port < 6020; ++port) {
        const Peer reopened = {1, udp.address, port};
        const Decision next = history.begin(reopened, 1, CMD_KEY_PRESS, key, 1);
        CHECK(next.execute && history.finish(next.token, "OK"));
    }
    CHECK(std::strcmp(history.begin(serial, 1, CMD_KEY_PRESS, key, 1).status, "ERR_PENDING") == 0);
}

static void bounded_history() {
    CommandHistory<2> history;
    const Decision one = history.begin(serial, 1, CMD_KEY_PRESS, key, 1);
    const Decision two = history.begin(serial, 2, CMD_KEY_PRESS, key, 1);
    CHECK(one.execute && two.execute);
    CHECK(std::strcmp(history.begin(serial, 3, CMD_KEY_PRESS, key, 1).status, "ERR_HISTORY_FULL") == 0);
    CHECK(history.finish(one.token, "OK"));
    const Decision three = history.begin(serial, 3, CMD_KEY_PRESS, key, 1);
    CHECK(three.execute);
    CHECK(std::strcmp(history.begin(serial, 1, CMD_KEY_PRESS, key, 1).status, "ERR_HISTORY_FULL") == 0);
    CHECK(std::strcmp(history.begin(serial, 2, CMD_KEY_PRESS, key, 1).status, "ERR_PENDING") == 0);
    CHECK(!history.finish(one.token, "OK"));
    CHECK(history.finish(three.token, "OK"));
    // Honest boundary: an evicted request can execute again; no session ID exists.
    CHECK(history.begin(serial, 1, CMD_KEY_PRESS, key, 1).execute);
}

static void sequence_wrap() {
    CommandHistory<4> history;
    const Decision last = history.begin(serial, 65535, CMD_KEY_PRESS, key, 1);
    CHECK(last.execute && history.finish(last.token, "OK"));
    CHECK(history.begin(serial, 0, CMD_KEY_PRESS, key, 1).execute);
    // Random restart sequences do not permanently lock the controller out.
    CHECK(history.begin(serial, 65534, CMD_KEY_PRESS, key, 1).execute);
    CHECK(history.begin(serial, 32768, CMD_KEY_PRESS, key, 1).execute);
}

static void cancel_pending() {
    CommandHistory<4> history;
    const Decision completed = history.begin(serial, 1, CMD_KEY_PRESS, key, 1);
    CHECK(history.finish(completed.token, "ERR_BUSY"));
    const Decision active = history.begin(serial, 2, CMD_TYPE_TEXT, key, 1);
    history.cancel_pending();
    CHECK(!history.finish(active.token, "OK"));
    CHECK(std::strcmp(history.begin(serial, 2, CMD_TYPE_TEXT, key, 1).status, "ERR_CANCELLED") == 0);
    CHECK(std::strcmp(history.begin(serial, 1, CMD_KEY_PRESS, key, 1).status, "ERR_BUSY") == 0);
    CHECK(history.begin(serial, 3, CMD_KEY_PRESS, key, 1).execute);
}

static size_t frame(uint8_t *out, uint16_t seq, uint8_t cmd, const uint8_t *data = nullptr, uint8_t length = 0) {
    out[0] = SYNC_0; out[1] = SYNC_1; out[2] = seq >> 8; out[3] = seq;
    out[4] = cmd; out[5] = length;
    if (length) std::memcpy(out + 6, data, length);
    const uint32_t crc = crc32_ieee(out, 6 + length);
    for (unsigned i = 0; i < 4; ++i) out[6 + length + i] = static_cast<uint8_t>(crc >> (24 - i * 8));
    return 10U + length;
}

static void uart_fragmented() {
    UartParser parser;
    uint8_t input[265], out[265]; size_t length = 0;
    const size_t n = frame(input, 1, CMD_KEY_PRESS, key, 1);
    for (size_t i = 0; i < n; ++i) {
        CHECK(parser.push(input[i], static_cast<uint32_t>(i)));
        CHECK(parser.next(static_cast<uint32_t>(i), out, length) == (i + 1 == n));
    }
    CHECK(length == n && std::memcmp(input, out, n) == 0);
    CHECK(!parser.next(12, out, length));
}

static void uart_noise_crc() {
    UartParser parser;
    uint8_t input[265], out[265]; size_t length = 0;
    CHECK(parser.push(SYNC_0, 0)); CHECK(parser.push(SYNC_0, 0)); CHECK(parser.push(4, 0));
    size_t n = frame(input, 1, CMD_PING);
    input[n - 1] ^= 1;
    for (size_t i = 0; i < n; ++i) { CHECK(parser.push(input[i], 1)); CHECK(!parser.next(1, out, length)); }
    n = frame(input, 2, CMD_EMERGENCY_STOP);
    for (size_t i = 0; i < n; ++i) { CHECK(parser.push(input[i], 2)); CHECK(parser.next(2, out, length) == (i + 1 == n)); }
    CHECK(length == n && out[4] == CMD_EMERGENCY_STOP);
}

static void uart_timeout_stop() {
    UartParser parser;
    uint8_t input[265], out[265]; size_t length = 0;
    const uint8_t partial[] = {SYNC_0, SYNC_1, 0, 1, CMD_TYPE_TEXT, 255};
    for (uint8_t b : partial) CHECK(parser.push(b, 0xFFFFFFF0U));
    const size_t n = frame(input, 2, CMD_EMERGENCY_STOP);
    for (size_t i = 0; i < n; ++i) CHECK(parser.push(input[i], 0xFFFFFFF5U));
    CHECK(!parser.next(0x00000021U, out, length));
    CHECK(parser.next(0x00000022U, out, length)); // 50 ms, including wrap.
    CHECK(length == n && out[4] == CMD_EMERGENCY_STOP);

    // Several false headers already buffered must not each buy a new deadline.
    parser.clear();
    for (unsigned repeat = 0; repeat < 3; ++repeat)
        for (uint8_t b : partial) CHECK(parser.push(b, 100));
    for (size_t i = 0; i < n; ++i) CHECK(parser.push(input[i], 105));
    CHECK(parser.next(150, out, length));
    CHECK(out[4] == CMD_EMERGENCY_STOP);
}

static void uart_bounds_reset() {
    UartParser parser;
    uint8_t input[265], out[265], data[255] = {}; size_t length = 0;
    const size_t n = frame(input, 1, CMD_TYPE_TEXT, data, sizeof(data));
    for (size_t i = 0; i < n; ++i) CHECK(parser.push(input[i], 1));
    CHECK(!parser.push(0, 1));
    CHECK(parser.next(1, out, length) && length == sizeof(input));
    CHECK(parser.push(SYNC_0, 2));
    parser.clear();
    CHECK(!parser.next(100, out, length));
    const size_t stop_n = frame(input, 2, CMD_EMERGENCY_STOP);
    for (size_t i = 0; i < stop_n; ++i) CHECK(parser.push(input[i], 101));
    CHECK(parser.next(101, out, length) && out[4] == CMD_EMERGENCY_STOP);
}

int main(int argc, char **argv) {
    CHECK(argc == 2);
    struct Case { const char *name; void (*run)(); };
    const Case cases[] = {{"pending_and_results", pending_and_results}, {"payload_collision", payload_collision},
        {"peer_isolation", peer_isolation}, {"bounded_history", bounded_history}, {"sequence_wrap", sequence_wrap},
        {"cancel_pending", cancel_pending}, {"uart_fragmented", uart_fragmented}, {"uart_noise_crc", uart_noise_crc},
        {"uart_timeout_stop", uart_timeout_stop}, {"uart_bounds_reset", uart_bounds_reset}};
    for (const Case &test : cases) if (std::strcmp(argv[1], test.name) == 0) {
        test.run(); std::printf("PASS %s\n", test.name); return 0;
    }
    CHECK(false);
}
