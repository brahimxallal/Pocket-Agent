#pragma once
#include <stdint.h>
#include <stddef.h>
#include <deque>
#include <vector>
#define PROGMEM
static uint32_t fake_ms=100;
inline uint32_t millis() { return fake_ms; }
struct FakeSerial {
    std::deque<uint8_t> incoming;
    std::vector<uint8_t> outgoing;
    #ifndef TEST_UART_BAUD
    #define TEST_UART_BAUD 38400
    #endif
    void begin(int baud) { if(baud!=TEST_UART_BAUD) __builtin_abort(); }
    int available() { return int(incoming.size()); }
    int read() { int c=incoming.front(); incoming.pop_front(); return c; }
    size_t write(const uint8_t *p,size_t n) { outgoing.insert(outgoing.end(),p,p+n); return n; }
};
static FakeSerial Serial1;
struct FakeUSB { bool active=true; bool configured() const { return active; } };
static FakeUSB USBDevice;
