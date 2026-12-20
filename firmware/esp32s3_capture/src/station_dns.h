#pragma once
#include "esp_netif.h"
#include <atomic>

namespace station_dns {
inline std::atomic<int>& last_error() { static std::atomic<int> value(ESP_OK); return value; }
inline esp_err_t remember(esp_err_t result) { last_error().store(result); return result; }
inline esp_err_t set(esp_netif_t *station,const char *address) {
    if(!address[0]) return ESP_OK; // Preserve existing profiles without an explicit resolver.
    esp_netif_dns_info_t dns={}; dns.ip.type=ESP_IPADDR_TYPE_V4;
    if(esp_netif_str_to_ip4(address,&dns.ip.u_addr.ip4)!=ESP_OK || !dns.ip.u_addr.ip4.addr)
        return remember(ESP_ERR_INVALID_ARG);
    // IDF rejects zero DNS addresses. Replace all slots with the explicit resolver;
    // never leave a resolver from an earlier DHCP lease on the static network.
    const esp_netif_dns_type_t types[]={ESP_NETIF_DNS_MAIN,ESP_NETIF_DNS_BACKUP,ESP_NETIF_DNS_FALLBACK};
    for(const auto type : types) {
        const esp_err_t result=esp_netif_set_dns_info(station,type,&dns);
        if(result!=ESP_OK) return remember(result);
    }
    return remember(ESP_OK);
}
}
