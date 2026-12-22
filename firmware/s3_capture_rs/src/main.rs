//! Pocket V3 capture board (ESP32-S3): HDMI dongle in, pushed JPEG stream and HID relay out.
//! The application is Rust (Wi-Fi, NVS settings, HTTPS endpoints, the Pro Micro link); the
//! capture path stays C (Espressif's usb_host_uvc driver, the D7 hook, the frame slots) and is
//! called through components/pocket_capture. Settings come from flash; nothing setup-specific
//! is compiled in.

mod capture;
mod http;
mod net;
mod promicro;
mod settings;
mod wire;

use esp_idf_svc::eventloop::EspSystemEventLoop;
use esp_idf_svc::hal::peripherals::Peripherals;
use esp_idf_svc::hal::task::thread::ThreadSpawnConfiguration;
use esp_idf_svc::nvs::EspDefaultNvsPartition;

use settings::Settings;

const TAG: &str = "pv2";

/// Start a named FreeRTOS-backed thread with its own stack and priority. False if it didn't start.
pub fn spawn(name: &'static core::ffi::CStr, stack: usize, prio: u8, f: impl FnOnce() + Send + 'static) -> bool {
    let _ = ThreadSpawnConfiguration { name: Some(name), stack_size: stack, priority: prio, ..Default::default() }.set();
    let ok = std::thread::Builder::new().stack_size(stack).spawn(f).is_ok();
    let _ = ThreadSpawnConfiguration::default().set();
    if !ok {
        log::error!(target: TAG, "thread {name:?} not started");
    }
    ok
}

fn main() {
    esp_idf_svc::sys::link_patches();
    esp_idf_svc::log::EspLogger::initialize_default();

    // take() initialises NVS and erases it first if its layout is from another IDF version.
    let nvs = match EspDefaultNvsPartition::take() {
        Ok(p) => p,
        Err(e) => panic!("settings partition unusable: {e}"),
    };
    let set = Settings::load(Some(nvs.clone()));
    let p = Peripherals::take().expect("peripherals");

    capture::init_frames();
    capture::start(&set.capture_view());
    promicro::start(&set, p.uart1);
    if !set.provisioned() {
        log::error!(target: TAG, "not provisioned: flash the settings partition (tools/make_settings.py); network stays off");
        return;
    }
    let net = EspSystemEventLoop::take().and_then(|sysloop| net::start(&set, p.modem, sysloop, Some(nvs)));
    match net {
        // The Wi-Fi driver and its event subscriptions live for the life of the program.
        Ok(handles) => core::mem::forget(handles),
        Err(e) => panic!("Wi-Fi start failed: {e}"),
    }
    if let Err(e) = http::start(&set) {
        panic!("HTTPS server start failed: {e}");
    }
}
