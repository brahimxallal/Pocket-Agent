//! Pocket V3 gate node: shows what the agent is doing and is the only thing that can approve a
//! risky action, by a physical press. ESP32-C3 SuperMini, SH1106 128x64 OLED, one button.
//! A Rust port of the C node_gate firmware, with the same settings, wire format and behaviour.

mod button;
mod font;
mod gfx;
mod mac;
mod net;
mod proto;
mod settings;
mod sh1106;
mod ui;

use esp_idf_svc::eventloop::EspSystemEventLoop;
use esp_idf_svc::hal::peripherals::Peripherals;
use esp_idf_svc::nvs::EspDefaultNvsPartition;

use settings::Settings;

const TAG: &str = "gate";

fn main() {
    esp_idf_svc::sys::link_patches();
    esp_idf_svc::log::EspLogger::initialize_default();

    // No erase on a full or newer-layout partition: the approval key lives there, and a wiped
    // node must say SETUP rather than quietly lose it.
    let nvs = match EspDefaultNvsPartition::take_with(false) {
        Ok(p) => Some(p),
        Err(e) => {
            log::error!(target: TAG, "settings partition unreadable ({e}); reflash nvs.bin");
            None
        }
    };
    let set: &'static Settings = Box::leak(Box::new(Settings::load(nvs)));

    let mac_ok = mac::selftest();
    let can_approve = set.key_ok && mac_ok;
    if !set.key_ok {
        log::warn!(target: TAG, "no approval key in flash: asks are shown but nothing can be approved");
    }
    let net_ready = set.net_ok();

    let Ok(p) = Peripherals::take() else {
        log::error!(target: TAG, "peripherals already taken");
        return;
    };
    ui::start(set, can_approve, net_ready, p.i2c0);

    if !net_ready {
        log::warn!(target: TAG, "staying offline: {}", set.net_problem().unwrap_or("?"));
        return;
    }
    let started = EspSystemEventLoop::take().and_then(|sysloop| net::start(set, ui::post, p.modem, sysloop));
    match started {
        // The Wi-Fi driver and the event subscriptions live for the life of the program.
        Ok(handles) => core::mem::forget(handles),
        Err(e) => log::error!(target: TAG, "network start failed: {e}"),
    }
}
