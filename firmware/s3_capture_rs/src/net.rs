//! Wi-Fi station; reconnects by itself.

use esp_idf_svc::eventloop::{EspSubscription, EspSystemEventLoop, System};
use esp_idf_svc::handle::RawHandle;
use esp_idf_svc::hal::modem::Modem;
use esp_idf_svc::netif::IpEvent;
use esp_idf_svc::nvs::EspDefaultNvsPartition;
use esp_idf_svc::sys;
use esp_idf_svc::wifi::{AuthMethod, ClientConfiguration, Configuration, EspWifi, ScanMethod, WifiEvent};

use crate::settings::Settings;

const TAG: &str = "pv2-net";

/// Everything the network keeps alive for the life of the program.
pub struct NetHandles {
    _wifi: EspWifi<'static>,
    _subs: [EspSubscription<'static, System>; 2],
}

pub fn start(
    s: &Settings,
    modem: Modem<'static>,
    sysloop: EspSystemEventLoop,
    nvs: Option<EspDefaultNvsPartition>,
) -> Result<NetHandles, sys::EspError> {
    let mut wifi = EspWifi::new(modem, sysloop.clone(), nvs)?;
    let host = std::ffi::CString::new(s.hostname.as_str()).unwrap_or_default();
    // SAFETY: the station netif exists once EspWifi is up; esp_netif copies the name.
    unsafe { sys::esp_netif_set_hostname(wifi.sta_netif().handle(), host.as_ptr()) };

    let wifi_sub = sysloop.subscribe::<WifiEvent, _>(|e| {
        if matches!(e, WifiEvent::StaStarted | WifiEvent::StaDisconnected(_)) {
            // SAFETY: Wi-Fi is initialised and started when these events arrive.
            unsafe { sys::esp_wifi_connect() };
        }
    })?;
    let ip_sub = sysloop.subscribe::<IpEvent, _>(|e| {
        if let IpEvent::DhcpIpAssigned(a) = e {
            log::info!(target: TAG, "address {}", a.ip());
        }
    })?;

    let conf = ClientConfiguration {
        ssid: s.ssid.as_str().try_into().unwrap_or_default(),
        password: s.pass.as_str().try_into().unwrap_or_default(),
        auth_method: AuthMethod::None, // no floor on the security mode, as in the C firmware
        scan_method: ScanMethod::FastScan,
        ..Default::default()
    };
    wifi.set_configuration(&Configuration::Client(conf))?;
    // SAFETY: Wi-Fi is initialised. Power save adds tens of ms per packet.
    sys::esp!(unsafe { sys::esp_wifi_set_ps(sys::wifi_ps_type_t_WIFI_PS_NONE) })?;
    wifi.start()?;
    Ok(NetHandles { _wifi: wifi, _subs: [wifi_sub, ip_sub] })
}
