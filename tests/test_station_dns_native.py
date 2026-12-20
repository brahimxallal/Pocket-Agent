"""Exercise actual static-address setup with fake ESP-NETIF; never use networking."""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "firmware/esp32s3_capture/src"


def _braced(source, marker):
    start = source.index(marker)
    end = source.index("{", start) + 1
    depth = 1
    while depth:
        depth += {"{": 1, "}": -1}.get(source[end], 0)
        end += 1
    return source[start:end]


@pytest.mark.parametrize("route,case", [
    (route, case) for route in ("setup", "legacy")
    for case in ("explicit", "blank", "invalid", "zero", "dns_error", "dhcp")
] + [("setup", "saved_network"), ("setup", "dhcp_dns_error"), ("setup", "blank_dhcp")])
def test_static_address_has_explicit_dns(tmp_path, route, case):
    if route == "setup":
        body = _braced((SRC / "netsetup.cpp").read_text(), "static bool configure_ip(")
        call = "configure_ip(0)"
    else:
        body = _braced((SRC / "main.cpp").read_text(), "if(strlen(WK_IP)) {")
        body = "static bool configure_boot() { " + body + " return true; }"
        call = "configure_boot()"
    if case == "saved_network":
        call = "configure_ip(1)"
    helper = SRC / "station_dns.h"
    include = '#include "station_dns.h"\n' if helper.exists() else ""
    stubs = r'''
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cstdint>
using esp_err_t=int;
constexpr int ESP_OK=0, ESP_FAIL=-1, ESP_ERR_INVALID_ARG=258;
constexpr int ESP_ERR_ESP_NETIF_DHCP_ALREADY_STOPPED=1, ESP_ERR_ESP_NETIF_DHCP_ALREADY_STARTED=2;
constexpr int ESP_IPADDR_TYPE_V4=0;
enum esp_netif_dns_type_t { ESP_NETIF_DNS_MAIN, ESP_NETIF_DNS_BACKUP, ESP_NETIF_DNS_FALLBACK };
struct esp_netif_t {};
struct esp_ip4_addr_t { uint32_t addr=0; };
struct esp_netif_ip_info_t { esp_ip4_addr_t ip,gw,netmask; };
struct esp_netif_dns_info_t { struct { int type=0; union { esp_ip4_addr_t ip4; } u_addr={}; } ip; };
static esp_netif_t object;
static esp_netif_t *station=&object, *netif=&object;
static uint32_t addresses[3]={71,72,73};
static esp_netif_ip_info_t configured;
static unsigned dns_calls=0, dhcp_starts=0;
static int dns_error=ESP_OK;
static const char *static_ip="192.0.2.9", *resolver="192.0.2.53";
#define WK_TAILNET 1
#define WK_IP static_ip
#define WK_GATEWAY "192.0.2.1"
#define WK_NETMASK "255.255.255.0"
#define WK_DNS resolver
#define ESP_ERROR_CHECK(value) do { const int result=(value); if(result!=ESP_OK) throw result; } while(0)
inline int esp_netif_dhcpc_stop(esp_netif_t*) { return ESP_OK; }
inline int esp_netif_dhcpc_start(esp_netif_t*) { ++dhcp_starts; return ESP_OK; }
inline int esp_netif_str_to_ip4(const char *s,esp_ip4_addr_t *out) {
    if(!strcmp(s,WK_IP)) out->addr=9;
    else if(!strcmp(s,WK_GATEWAY)) out->addr=1;
    else if(!strcmp(s,WK_NETMASK)) out->addr=0xffffff00;
    else if(!strcmp(s,"192.0.2.53")) out->addr=53;
    else if(!strcmp(s,"0.0.0.0")) out->addr=0;
    else return ESP_ERR_INVALID_ARG;
    return ESP_OK;
}
inline int esp_netif_set_ip_info(esp_netif_t*,const esp_netif_ip_info_t *ip) {
    configured=*ip; return ESP_OK;
}
inline int esp_netif_set_dns_info(esp_netif_t*,esp_netif_dns_type_t type,esp_netif_dns_info_t *dns) {
    ++dns_calls;
    // ESP-IDF 5.5.3 rejects a null/ANY DNS address before entering lwIP.
    if(!dns || !dns->ip.u_addr.ip4.addr) return 0x5001;
    if(dns_error!=ESP_OK) return dns_error;
    addresses[type]=dns->ip.u_addr.ip4.addr; return ESP_OK;
}
'''
    setup, check = {
        "explicit": ("", "ok && configured.ip.addr==9 && configured.gw.addr==1 && addresses[0]==53 && addresses[1]==53 && addresses[2]==53 && dns_calls==3 && station_dns::last_error()==ESP_OK"),
        "blank": ('resolver="";', "ok && configured.ip.addr==9 && dns_calls==0 && addresses[0]==71 && addresses[1]==72 && addresses[2]==73"),
        "invalid": ('resolver="invalid";', "ok && configured.ip.addr==9 && dns_calls==0 && addresses[0]==71 && station_dns::last_error()==ESP_ERR_INVALID_ARG"),
        "zero": ('resolver="0.0.0.0";', "ok && configured.ip.addr==9 && dns_calls==0 && addresses[0]==71 && station_dns::last_error()==ESP_ERR_INVALID_ARG"),
        "dns_error": ("dns_error=ESP_FAIL;", "ok && configured.ip.addr==9 && dns_calls==1 && addresses[0]==71 && station_dns::last_error()==ESP_FAIL"),
        "dhcp": ('static_ip="";', "ok && configured.ip.addr==0 && dhcp_starts==1 && dns_calls==0 && addresses[0]==71 && addresses[1]==72 && addresses[2]==73"),
        "saved_network": ("", "ok && configured.ip.addr==0 && dhcp_starts==1 && dns_calls==0 && addresses[0]==71 && addresses[1]==72 && addresses[2]==73"),
        "dhcp_dns_error": ('static_ip=""; dns_error=ESP_FAIL;', "ok && configured.ip.addr==0 && dhcp_starts==1 && dns_calls==0 && station_dns::last_error()==ESP_OK"),
        "blank_dhcp": ('static_ip=""; resolver="";', "ok && configured.ip.addr==0 && dhcp_starts==1 && dns_calls==0 && addresses[0]==71"),
    }[case]
    if case == "dhcp" and route == "legacy":
        check = "ok && dns_calls==0 && configured.ip.addr==0"  # DHCP starts later during normal Wi-Fi setup.
    driver = '''
int main() {
    SETUP
    bool ok=false; try { ok=CALL; } catch(int) {}
    if(!(CHECK)) {
        fprintf(stderr,"Static-IP/DHCP DNS contract failed in the production path\\n");
        return 1;
    }
}
'''.replace("SETUP", setup).replace("CALL", call).replace("CHECK", check)
    # The real SDK header is substituted, not the production DNS implementation.
    (tmp_path / "esp_netif.h").write_text("#pragma once\n")
    cpp = tmp_path / "station.cpp"
    cpp.write_text(stubs + include + body + driver)
    binary = tmp_path / "station.exe"
    compiler = shutil.which("g++")
    assert compiler
    result = subprocess.run(
        [compiler, "-std=c++11", "-Wall", "-Wextra", "-Wno-unused-variable", "-Werror",
         "-I", str(tmp_path), "-I", str(SRC), str(cpp), "-o", str(binary)],
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stdout + result.stderr
