#include "hid_safety.h"
#include "keyboard_contract.h"
#include "stop_preemption.h"
#include <cstdlib>
#include <iostream>
#include <vector>

#define CHECK(x) do { if (!(x)) { std::cerr << __LINE__ << ": " #x << '\n'; std::exit(1); } } while (false)
using namespace localkvm_hid;

static void recover(ReleaseBarrier &barrier) {
    for (unsigned i = 0; i < 3; ++i) barrier.recover_one([] { return true; }, [](uint8_t) { return true; });
    CHECK(!barrier.pending());
}

int main() {
    ReleaseBarrier no_starvation;
    std::vector<uint8_t> attempted_neutrals;
    for (unsigned i = 0; i < 4; ++i) {
        no_starvation.recover_one([] { return true; }, [&](uint8_t slot) {
            attempted_neutrals.push_back(slot);
            return slot == 1; // keyboard repeatedly fails; mouse can still release
        });
    }
    CHECK(attempted_neutrals.size() >= 2 && attempted_neutrals[0] == 0 && attempted_neutrals[1] == 1);
    CHECK(no_starvation.pending());
    unsigned active_reports = 0;
    CHECK(no_starvation.transmit([] { return true; }, [&] {
        ++active_reports; return true;
    }) == Result::RECOVERING);
    CHECK(active_reports == 0);
    CHECK(no_starvation.recover_one([] { return true; }, [](uint8_t slot) { return slot == 0; }));
    ReleaseBarrier position_only_absolute;
    unsigned neutral_reports = 0;
    for (unsigned i = 0; i < 2; ++i) {
        position_only_absolute.recover_one([] { return true; }, [&](uint8_t slot) {
            CHECK(slot < 2); ++neutral_reports; return true;
        });
    }
    CHECK(!position_only_absolute.pending() && neutral_reports == 2);
    ReleaseBarrier barrier;
    unsigned sends = 0;
    CHECK(barrier.transmit([] { return true; }, [&] { ++sends; return true; }) == Result::RECOVERING);
    CHECK(sends == 0);
    std::vector<uint8_t> neutral;
    CHECK(!barrier.recover_one([] { return false; }, [&](uint8_t id) { neutral.push_back(id); return true; }));
    CHECK(neutral.empty());
    CHECK(!barrier.recover_one([] { return true; }, [&](uint8_t id) { neutral.push_back(id); return false; }));
    CHECK(barrier.pending());
    CHECK(!barrier.recover_one([] { return true; }, [&](uint8_t id) { neutral.push_back(id); return true; }));
    CHECK(neutral.size() == 2 && neutral[0] == 0 && neutral[1] == 1);
    recover(barrier);
    const uint32_t before = barrier.generation();
    CHECK(barrier.transmit([] { return false; }, [&] { ++sends; return true; }) == Result::NOT_READY);
    CHECK(sends == 0 && barrier.pending() && barrier.generation() != before);
    recover(barrier);
    CHECK(barrier.transmit([] { return true; }, [&] { ++sends; return false; }) == Result::FAILED);
    CHECK(sends == 1 && barrier.pending());
    CHECK(barrier.transmit([] { return true; }, [&] { ++sends; return true; }) == Result::RECOVERING);
    CHECK(sends == 1); // an uncertain press is never replayed
    recover(barrier);
    CHECK(barrier.transmit([] { return true; }, [&] { ++sends; return true; }) == Result::OK);
    CHECK(sends == 2);

    MouseButtons mouse;
    StuckKeyWatchdog watchdog(500);
    watchdog.on_input_held(10); // Ctrl remains held throughout unrelated mouse releases
    sync_mouse_watchdog(watchdog, mouse.buttons(), mouse.set(1, false), 20);
    CHECK(watchdog.get_held_count() == 1);
    uint8_t old = mouse.buttons();
    sync_mouse_watchdog(watchdog, old, mouse.set(3, true), 30);
    CHECK(watchdog.get_held_count() == 3);
    old = mouse.buttons();
    sync_mouse_watchdog(watchdog, old, mouse.set(3, true), 40);
    CHECK(watchdog.get_held_count() == 3);
    old = mouse.buttons();
    sync_mouse_watchdog(watchdog, old, mouse.set(1, false), 50);
    CHECK(watchdog.get_held_count() == 2);
    old = mouse.buttons();
    sync_mouse_watchdog(watchdog, old, mouse.set(1, false), 60);
    CHECK(watchdog.get_held_count() == 2);
    CHECK(watchdog.check_timeout(530));

    mouse.reset();
    CHECK(mouse.begin_click(1));
    CHECK(mouse.buttons() == 1);
    CHECK(!mouse.begin_click(2));
    CHECK(mouse.click_active());
    mouse.finish_click();
    CHECK(mouse.buttons() == 0 && !mouse.click_active());
    mouse.set(1, true);
    CHECK(!mouse.begin_click(2));
    mouse.reset();
    CHECK(!mouse.click_active() && mouse.buttons() == 0);

    uint8_t key = 0, mods = 0;
    for (unsigned value = 32; value < 127; ++value) CHECK(text_key(value, key, mods));
    CHECK(text_key('\t', key, mods) && key == 0x2B && mods == 0);
    CHECK(text_key('\n', key, mods) && key == 0x28);
    CHECK(text_key('\b', key, mods) && key == 0x2A);
    CHECK(!text_key('\r', key, mods));
    CHECK(!text_key(0, key, mods));
    CHECK(!text_key(0x80, key, mods));
    const uint8_t invalid[] = {'A', 0xFF};
    CHECK(!valid_text(invalid, sizeof(invalid)));
    const uint8_t click[] = {0x7F, 0xFF, 0, 0, 1};
    CHECK(command_error(CMD_MOUSE_CLICK, click, sizeof(click)) == nullptr);
    const uint8_t invalid_click[] = {0x80, 0, 0, 0, 1};
    CHECK(command_error(CMD_MOUSE_CLICK, invalid_click, sizeof(invalid_click)) != nullptr);
    const uint8_t invalid_button[] = {1, 3};
    CHECK(command_error(CMD_MOUSE_BUTTON, invalid_button, sizeof(invalid_button)) != nullptr);
    CHECK(command_error(0x70, nullptr, 0) != nullptr);
    CHECK(command_error(CMD_PING, click, 1) != nullptr);

    pockethid_keyboard::State keys;
    pockethid_keyboard::TapToken tap;
    const pockethid_keyboard::Command ctrl_c = {6, 1, 35};
    CHECK(keys.begin_tap(ctrl_c, tap) == pockethid_keyboard::Result::OK);
    CHECK(keys.report().modifiers == 1);
    keys.release_all();
    barrier.request();
    CHECK(!keys.finish_tap(tap));
    CHECK(!keys.has_inputs());
    // A requested 500ms tap must finish normally despite the 500ms idle watchdog
    // and initial USB-send latency. The lease belongs only to this live token.
    StuckKeyWatchdog pulse_watchdog(500);
    pockethid_keyboard::State pulse_keys;
    pockethid_keyboard::TapToken pulse;
    CHECK(pulse_keys.begin_tap(ctrl_c, pulse) == pockethid_keyboard::Result::OK);
    pulse_watchdog.on_input_held(0);
    uint32_t now = 10; // first report consumed time before the hold started
    pockethid_stop::preemptible_wait(500, [&] { return now; }, [&] {
        keep_tap_alive(pulse_keys, pulse, pulse_watchdog, now);
        if (pulse_watchdog.check_timeout(now)) pulse_keys.release_all();
    }, [&](uint32_t amount) { now += amount; }, [] { return false; });
    CHECK(pulse_keys.finish_tap(pulse));
    CHECK(pulse_keys.begin_tap(ctrl_c, pulse) == pockethid_keyboard::Result::OK);
    pulse_keys.release_all();
    pulse_watchdog.release_all();
    pulse_watchdog.on_input_held(600);
    keep_tap_alive(pulse_keys, pulse, pulse_watchdog, 1099);
    CHECK(pulse_watchdog.check_timeout(1100));
    std::cout << "PASS HID recovery, failure, ownership, watchdog, text and cancellation\n";
}
